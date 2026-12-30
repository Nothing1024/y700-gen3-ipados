# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the A750 VSC allocation policy in a private NativeMetal checkout."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NM = (ROOT.parent / 'refs/NativeMetal' if (ROOT.parent / 'refs/NativeMetal').is_dir() else ROOT.parent / 'refs-ipados27/NativeMetal')
REV = '60018118a0ca668852f2dfb896ca17b0f2a80468'
PATCH = ROOT / 'package/native-metal25/skip-empty-vsc.patch'
FFI = 'rust/native-metal-v2-ffi/src/lib.rs'
PLAN = 'rust/metal-plan/src/batch_builder.rs'

# The upstream mock skips LRZ and VSC setup entirely. Compile the *actual*
# Phase 1 VSC block inside a test-only function with MockXnuTransport. No
# replacement policy, real GPU connection or changes to the checkout.
RUST = r'''
#[cfg(test)]
mod vsc25 {
    use super::*;
    use native_metal_schema::ADRENO750_CHIP_ID;
    use metal_plan::{PreparedInProcessBatch, PrepareScratch, PreparedVecs};

    fn allocate(d: &NmV2Device, taken_plan: &CommandPlan,
                opt_prepared: Option<&PreparedInProcessBatch>) -> (u64, u32) {
        let mut g = d.inner.lock().unwrap();
        let as_gen = g.backend.address_space_generation();
        let (mut vsc_va, mut vsc_bytes) = (0u64, 0u32);
        @VSC@
        (vsc_va, vsc_bytes)
    }

    fn resource(dev: *mut NmV2Device, fmt: PixelFormat) -> NmResourceToken {
        let (kind, w, h, row) = match fmt {
            PixelFormat::None => (ResourceKind::Buffer, 65536, 1, 65536),
            _ => (ResourceKind::Texture2D, 128, 64, 512),
        };
        let mut info = NmV2ResourceInfo::default();
        let layout = if fmt == PixelFormat::Depth32Float {
            ImageLayout::Tiled6_3
        } else {
            ImageLayout::Linear
        };
        assert_eq!(nm_v2_resource_alloc_with_layout(dev, kind as u16, (h*row) as u64, 4096,
            fmt as u16, layout as u16, w, h, row, 0, &mut info), NM_V2_OK);
        token_from_raw(info.token_id, info.token_generation, info.token_kind, info.token_flags)
    }

    #[derive(Clone, Copy, Debug, PartialEq)]
    enum Op { Copy, Clear, Direct, Indexed, Indirect, IndexedIndirect, Depth, Mixed }
    use Op::*;

    #[derive(Clone, Copy, Debug, PartialEq)]
    enum Route { InPlace, PinnedLocked, PinnedUnlocked }

    fn prepare(d: &NmV2Device, p: &mut CommandPlan, route: Route, bytes: u32)
        -> PreparedInProcessBatch {
        let mut scratch = PrepareScratch::default();
        let mut vecs = PreparedVecs::default();
        let mut g = d.inner.lock().unwrap();
        let DeviceInner { registry, cache, .. } = &mut *g;
        if route == Route::InPlace {
            return p.prepare_inprocess_in_place_with_scratch(registry, cache, 1,
                &mut scratch, vecs).unwrap();
        }
        scratch.reset(16, p.pass_count() + 1);
        vecs.prepare_for_batch(16, p.op_count().max(16));
        p.pin_and_snapshot_with_scratch(registry, &mut scratch, &mut vecs,
            &mut Vec::new()).unwrap();
        if route == Route::PinnedLocked {
            return p.prepare_inprocess_after_pin_locked_with_scratch(registry, cache, 1,
                &mut scratch, vecs, false).unwrap();
        }
        assert!(scratch.resolved_meta.can_unlock);
        drop(g);
        assert_eq!(allocate(d, p, None).1, bytes);
        p.prepare_inprocess_unlocked_with_scratch(1, &mut scratch, vecs).unwrap()
    }

    #[test]
    fn cold_cached_stale_and_failed_allocations() {
        let setting = std::env::var("NATIVE_METAL_DISABLE_HW_VSC").ok();
        for chip in [ADRENO750_CHIP_ID, ADRENO740_CHIP_ID] {
            let mut dev = core::ptr::null_mut();
            assert_eq!(nm_v2_device_create(0, &mut dev), NM_V2_OK);
            unsafe { (*dev).chip_id = chip; }
            let rt = resource(dev, PixelFormat::Rgba8Unorm);
            let second = resource(dev, PixelFormat::Rgba8Unorm);
            let ds = resource(dev, PixelFormat::Depth32Float);
            let src = resource(dev, PixelFormat::None);
            let dst = resource(dev, PixelFormat::None);
            let d = unsafe { &*dev };
            let attach = |texture| RenderPassAttachment {
                texture, resolve_texture: None, load_action: LoadAction::Clear,
                store_action: StoreAction::Store, clear_value: [0; 4],
            };
            let new_plan = || {
                let mut p = CommandPlan::new(1, BackendKind::XnuAdreno, 0, XNU_BATCH_FLAGS);
                p.set_chip_id(chip);
                p
            };
            let mut p = new_plan();
            let mut clear = new_plan();
            clear.begin_render_pass_from_parts(&[attach(rt)], None, 128, 64, 1,
                RenderMode::Sysmem, 0, 0, false, 1).unwrap();
            clear.end_render_pass().unwrap();
            let tri = PrimitiveType::TriangleList;
            let idx = IndexType::UInt16;
            let cases = [Direct, Clear, Indexed, Copy, Indirect, IndexedIndirect, Depth, Mixed];
            let routes = [Route::InPlace, Route::PinnedLocked, Route::PinnedUnlocked];
            for (route, op) in routes.into_iter().flat_map(|r| cases.map(|op| (r, op))) {
                p.reset_for_reuse(2, BackendKind::XnuAdreno, 0, XNU_BATCH_FLAGS);
                if op == Copy {
                    p.blit_copy_buffer(src, 0, dst, 0, 32768);
                } else {
                    p.begin_render_pass_from_parts(&[attach(rt)], (op == Depth).then(|| attach(ds)),
                        128, 64, 1, RenderMode::Sysmem, 0, 0, false, 1).unwrap();
                    match op {
                        Direct => p.draw_primitives(tri, 0, 3, 1, 0).unwrap(),
                        Indexed => p.draw_indexed_primitives(tri, src, 0, idx, 3, 1, 0, 0).unwrap(),
                        Indirect => p.draw_primitives_indirect(tri, src, 0, 2, 16).unwrap(),
                        IndexedIndirect => p.draw_indexed_primitives_indirect(
                            tri, src, 0, idx, dst, 0, 2, 20).unwrap(),
                        _ => (),
                    }
                    p.end_render_pass().unwrap();
                    if op == Clear {
                        p.blit_copy_texture_to_buffer(rt,0,128,64,512,0,0,128,64,dst,0,512).unwrap();
                        p.blit_copy_buffer_to_texture(src,0,512,second,0,128,64,512,0,0,128,64).unwrap();
                        p.blit_copy_texture_to_buffer(second,0,128,64,512,0,0,128,64,dst,32768,512).unwrap();
                    }
                    if op == Mixed {
                        let mut tail = new_plan();
                        tail.begin_render_pass_from_parts(&[attach(second)], None, 128, 64, 1,
                            RenderMode::Sysmem, 0, 0, false, 1).unwrap();
                        tail.draw_primitives(tri, 0, 3, 1, 0).unwrap();
                        tail.end_render_pass().unwrap();
                        p.append_from(&mut tail).unwrap();
                    }
                }
                let a750 = chip == ADRENO750_CHIP_ID;
                let enabled = setting.as_deref().map_or(a750, |v| v == "0");
                let need = enabled && op != Copy && !(a750 && op == Clear);
                let bytes = if need { (if a750 { 82 } else { 8 }) << 20 } else { 0 };
                let draws = !matches!(op, Clear | Copy | Depth);
                assert_eq!(p.has_draw_op(), draws);
                assert_eq!(p.has_depth_pass(), op == Depth);
                let batch = prepare(d, &mut p, route, bytes);
                assert_eq!(p.has_draw_op(), draws);
                assert_eq!(p.has_depth_pass(), op == Depth);
                assert_eq!(batch.telemetry.sysmem_pass_count + batch.telemetry.gmem_pass_count,
                    p.pass_count() as u64);
                let cached = allocate(d, &p, Some(&batch));
                assert_eq!(cached.1, bytes, "prepared {chip:x} {op:?} {route:?}");
                assert_eq!(cached.0 != 0, need);
                if need {
                    assert_eq!(allocate(d, &clear, None), cached);
                    let tok = {
                        let mut g = d.inner.lock().unwrap();
                        g.vsc_commit_pins = 1;
                        let slot = g.vsc_bo.as_mut().unwrap();
                        slot.0 += 1;
                        slot.1
                    };
                    let replacement = allocate(d, &clear, None);
                    assert_eq!(replacement.1, if a750 { 0 } else { bytes });
                    let mut g = d.inner.lock().unwrap();
                    assert_eq!(g.pending_vsc_bo_frees, vec![tok]);
                    assert!(g.backend.bo_descriptor(tok).is_some());
                    g.vsc_commit_pins = 0;
                    g.drain_pending_vsc_bo_frees();
                    assert!(g.backend.bo_descriptor(tok).is_none());
                }
                assert_eq!(nm_v2_device_purge_pools(dev), NM_V2_OK);
                d.inner.lock().unwrap().backend.transport_mut().fail_method =
                    Some(backend_xnu_adreno::abi::method::BO_ALLOC);
                assert_eq!(allocate(d, &p, Some(&batch)), (0, 0));
                d.inner.lock().unwrap().backend.transport_mut().fail_method = None;
                let frozen = batch.serialize_inprocess().unwrap();
                if route != Route::InPlace {
                    let mut g = d.inner.lock().unwrap();
                    assert!(g.registry.unpin_prepared_leases(&frozen.leases).is_empty());
                    for (tok, _) in frozen.leases.iter() {
                        assert_eq!(g.registry.get_live(tok).unwrap().active_leases, 0);
                    }
                }
            }
            nm_v2_device_destroy(dev);
        }
    }
}
'''


class Vsc25(unittest.TestCase):
    def test_patch_scope(self):
        lines = PATCH.read_text().splitlines()
        self.assertIn('Base: ' + REV, lines)
        self.assertEqual([s[6:] for s in lines if s.startswith('+++ b/')], [PLAN, FFI])
        self.assertEqual([s.strip('- ') for s in lines if s.startswith('- ')], ['_ => has_rp,'])

    @unittest.skipUnless((NM / '.git').exists() and shutil.which('cargo'),
                         'requires the NativeMetal reference and Rust host toolchain')
    def test_real_planner_and_mock_transport(self):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'
               and not k.startswith(('NATIVE_METAL_', 'NM_V2_', 'CARGO_TARGET_'))}
        archive = subprocess.check_output(
            ['git', '-C', NM, 'archive', REV, 'Cargo.toml', 'Cargo.lock', 'rust', 'schema'],
            env=env, timeout=20)
        with tempfile.TemporaryDirectory(prefix='tb-vsc25-') as temp:
            cwd = Path(temp)
            subprocess.run(['tar', '-xf', '-'], cwd=cwd, input=archive, check=True, env=env)
            subprocess.run(['git', 'apply', '--whitespace=error', PATCH], cwd=cwd, check=True, env=env)
            ffi = cwd / FFI
            source = ffi.read_text()
            start = source.index('static VSC_OVERRIDE:')
            end = source.index('\n            }\n            let mut prof_va', start)
            ffi.write_text(source + RUST.replace('@VSC@', source[start:end]))
            cmd = ['cargo', 'test', '--offline', '--locked', '--lib', '--target-dir', cwd / 'target',
                   '-p', 'native-metal-v2-ffi', '--features', 'host-mock', '--', 'vsc25::',
                   'test_vsc_bo_commit_pin_deferred_free_and_size_override',
                   'test_cd88bp_lock_split_batch_pools_pending_destroys_and_pin_disarm',
                   'committed_plans_are_pooled_and_reused_by_the_next_command_buffer',
                   '--test-threads=1']
            for flag in [None, '0', '1']:
                if flag is not None:
                    env['NATIVE_METAL_DISABLE_HW_VSC'] = flag
                proc = subprocess.run(cmd, cwd=cwd, env=env, timeout=120, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(proc.returncode, 0, proc.stdout)
                self.assertIn('4 passed; 0 failed', proc.stdout)


if __name__ == '__main__':
    unittest.main()
