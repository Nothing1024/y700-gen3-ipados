# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the independent small-draw VSC patch on an isolated NativeMetal archive."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NM = (ROOT.parent / 'refs/NativeMetal' if (ROOT.parent / 'refs/NativeMetal').is_dir() else ROOT.parent / 'refs-ipados27/NativeMetal')
REV = '60018118a0ca668852f2dfb896ca17b0f2a80468'
PATCH = ROOT / 'package/native-metal25/skip-small-vsc.patch'
FFI = 'rust/native-metal-v2-ffi/src/lib.rs'
PLAN = 'rust/metal-plan/src/batch_builder.rs'

# The host-mock commit path omits the VSC block. Compile the original block
# against its real DeviceInner and the mock transport in the temporary tree.
RUST = r'''
#[cfg(test)]
mod small_vsc25 {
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
        let (kind, w, h, row, layout) = match fmt {
            PixelFormat::None => (ResourceKind::Buffer, 65536, 1, 65536, ImageLayout::Linear),
            PixelFormat::Stencil8 => (ResourceKind::Texture2D, 128, 64, 128, ImageLayout::Tiled6_3),
            PixelFormat::Depth32Float => (ResourceKind::Texture2D, 128, 64, 512, ImageLayout::Tiled6_3),
            _ => (ResourceKind::Texture2D, 128, 64, 512, ImageLayout::Linear),
        };
        let mut info = NmV2ResourceInfo::default();
        assert_eq!(nm_v2_resource_alloc_with_layout(dev, kind as u16, (h*row) as u64, 4096,
            fmt as u16, layout as u16, w, h, row, 0, &mut info), NM_V2_OK);
        token_from_raw(info.token_id, info.token_generation, info.token_kind, info.token_flags)
    }

    #[derive(Clone, Copy, Debug, PartialEq)]
    enum Case {
        Blit, Clear, One, TwoIndexed, ThreeMixed, Four, FourIndexed, Eight, TwoPlusTwo,
        Indirect, IndexedIndirect, Depth, Stencil,
    }
    use Case::*;

    #[derive(Clone, Copy, Debug, PartialEq)]
    enum Route { InPlace, PinnedLocked, PinnedUnlocked }

    #[test]
    fn allocation_matrix() {
        let mode = std::env::var("TB_VSC_EXPECT").unwrap();
        for chip in [ADRENO750_CHIP_ID, ADRENO740_CHIP_ID] {
            let mut dev = core::ptr::null_mut();
            assert_eq!(nm_v2_device_create(0, &mut dev), NM_V2_OK);
            unsafe { (*dev).chip_id = chip; }
            let d = unsafe { &*dev };
            let rt = resource(dev, PixelFormat::Rgba8Unorm);
            let ds = resource(dev, PixelFormat::Depth32Float);
            let st = resource(dev, PixelFormat::Stencil8);
            let src = resource(dev, PixelFormat::None);
            let dst = resource(dev, PixelFormat::None);
            let attachment = |texture, load_action| RenderPassAttachment {
                texture, resolve_texture: None, load_action,
                store_action: StoreAction::Store, clear_value: [0; 4],
            };
            let new_plan = || {
                let mut p = CommandPlan::new(1, BackendKind::XnuAdreno, 0, XNU_BATCH_FLAGS);
                p.set_chip_id(chip);
                p
            };
            let tri = PrimitiveType::TriangleList;
            let idx = IndexType::UInt16;
            let direct = |p: &mut CommandPlan, n| {
                for _ in 0..n { p.draw_primitives(tri, 0, 3, 1, 0).unwrap(); }
            };
            let mut small = new_plan();
            small.begin_render_pass_from_parts(&[attachment(rt, LoadAction::Clear)], None,
                128, 64, 1, RenderMode::Sysmem, 0, 0, false, 1).unwrap();
            direct(&mut small, 1);
            small.end_render_pass().unwrap();
            let a750 = chip == ADRENO750_CHIP_ID;
            let bytes = (if a750 { 82 } else { 8 }) << 20;
            let enabled = mode == "forced" || (mode != "off" && a750);
            let filtered = mode == "default" && a750;
            let mut p = new_plan();
            let cases = [Blit, Clear, One, TwoIndexed, ThreeMixed, Four, FourIndexed,
                         Eight, TwoPlusTwo, Indirect, IndexedIndirect, Depth, Stencil];
            for route in [Route::InPlace, Route::PinnedLocked, Route::PinnedUnlocked] {
                for case in cases {
                    p.reset_for_reuse(2, BackendKind::XnuAdreno, 0, XNU_BATCH_FLAGS);
                    if case == Blit {
                        p.blit_copy_buffer(src, 0, dst, 0, 32768);
                    } else {
                        let depth = match case { Depth => Some(ds), Stencil => Some(st), _ => None };
                        p.begin_render_pass_from_parts(&[attachment(rt, LoadAction::Clear)],
                            depth.map(|t| attachment(t, LoadAction::Clear)), 128, 64, 1,
                            RenderMode::Sysmem, 0, 0, false, 1).unwrap();
                        match case {
                            One => p.draw_primitives(tri, 0, 3, 64, 0).unwrap(),
                            TwoIndexed | FourIndexed => {
                                let n = if case == TwoIndexed { 2 } else { 4 };
                                p.draw_indexed_primitives_multi(n, (0..n).map(|_|
                                    (tri, src, 0, idx, 3, 1, 0, 0, 0, 0))).unwrap();
                            }
                            ThreeMixed => {
                                direct(&mut p, 2);
                                p.draw_indexed_primitives(tri, src, 0, idx, 3, 1, 0, 0).unwrap();
                            }
                            Four => direct(&mut p, 4),
                            Eight => direct(&mut p, 8),
                            TwoPlusTwo => direct(&mut p, 2),
                            Indirect => p.draw_primitives_indirect(tri, src, 0, 1, 16).unwrap(),
                            IndexedIndirect => p.draw_indexed_primitives_indirect(
                                tri, src, 0, idx, dst, 0, 1, 20).unwrap(),
                            Stencil => direct(&mut p, 1),
                            _ => (),
                        }
                        p.end_render_pass().unwrap();
                        if case == TwoPlusTwo {
                            let mut tail = new_plan();
                            tail.begin_render_pass_from_parts(&[attachment(rt, LoadAction::Load)],
                                None, 128, 64, 1, RenderMode::Sysmem, 0, 0, false, 1).unwrap();
                            direct(&mut tail, 2);
                            tail.end_render_pass().unwrap();
                            p.append_from(&mut tail).unwrap();
                        }
                        if case == Clear {
                            p.blit_copy_texture_to_buffer(rt,0,128,64,512,0,0,128,64,dst,0,512).unwrap();
                        }
                    }
                    let possible = !matches!(case, Blit | Clear | One | TwoIndexed | ThreeMixed);
                    let need = enabled && case != Blit && (!filtered || possible);
                    let expected = if need { bytes } else { 0 };
                    assert_eq!(p.may_need_a750_vsc(), possible, "{case:?}");
                    let mut scratch = PrepareScratch::default();
                    let mut vecs = PreparedVecs::default();
                    let mut g = d.inner.lock().unwrap();
                    assert!(g.vsc_bo.is_none());
                    let DeviceInner { registry, cache, .. } = &mut *g;
                    let batch = if route == Route::InPlace {
                        let b = p.prepare_inprocess_in_place_with_scratch(registry, cache, 1,
                            &mut scratch, vecs).unwrap();
                        drop(g);
                        b
                    } else {
                        scratch.reset(16, p.pass_count() + 1);
                        vecs.prepare_for_batch(16, p.op_count().max(16));
                        p.pin_and_snapshot_with_scratch(registry, &mut scratch, &mut vecs,
                            &mut Vec::new()).unwrap();
                        if route == Route::PinnedLocked {
                            let b = p.prepare_inprocess_after_pin_locked_with_scratch(
                                registry, cache, 1, &mut scratch, vecs, false).unwrap();
                            drop(g);
                            b
                        } else {
                            assert!(scratch.resolved_meta.can_unlock);
                            drop(g);
                            assert_eq!(allocate(d, &p, None).1, expected, "{chip:x} {case:?}");
                            p.prepare_inprocess_unlocked_with_scratch(1, &mut scratch, vecs).unwrap()
                        }
                    };
                    assert_eq!(p.may_need_a750_vsc(), possible, "{route:?} {case:?}");
                    if case == Stencil {
                        assert_eq!(batch.telemetry.depth_pass_count, 0);
                        assert!(p.has_depth_pass());
                    }
                    let result = allocate(d, &p, Some(&batch));
                    assert_eq!(result.1, expected, "{mode} {chip:x} {route:?} {case:?}");
                    assert_eq!(result.0 != 0, need);
                    if need && case == Four {
                        // Warm reuse and stale removal are separate decisions.
                        d.inner.lock().unwrap().vsc_last_used = None;
                        assert_eq!(allocate(d, &small, None), result);
                        let old = {
                            let mut g = d.inner.lock().unwrap();
                            assert!(g.vsc_last_used.is_some());
                            g.vsc_commit_pins = 1;
                            let slot = g.vsc_bo.as_mut().unwrap();
                            slot.0 += 1;
                            slot.1
                        };
                        assert_eq!(allocate(d, &small, None).1, if filtered { 0 } else { bytes });
                        let mut g = d.inner.lock().unwrap();
                        assert_eq!(g.pending_vsc_bo_frees, vec![old]);
                        assert!(g.backend.bo_descriptor(old).is_some());
                        g.vsc_commit_pins = 0;
                        g.drain_pending_vsc_bo_frees();
                        assert!(g.backend.bo_descriptor(old).is_none());
                    }
                    assert_eq!(nm_v2_device_purge_pools(dev), NM_V2_OK);
                    if need && case == Four {
                        d.inner.lock().unwrap().backend.transport_mut().fail_method =
                            Some(backend_xnu_adreno::abi::method::BO_ALLOC);
                        assert_eq!(allocate(d, &p, Some(&batch)), (0, 0));
                        d.inner.lock().unwrap().backend.transport_mut().fail_method = None;
                    }
                    let frozen = batch.serialize_inprocess().unwrap();
                    if route != Route::InPlace {
                        let mut g = d.inner.lock().unwrap();
                        assert!(g.registry.unpin_prepared_leases(&frozen.leases).is_empty());
                    }
                }
            }
            nm_v2_device_destroy(dev);
        }
    }
}
'''


class SmallVsc25(unittest.TestCase):
    def test_patch_scope(self):
        lines = PATCH.read_text().splitlines()
        self.assertIn('Base: ' + REV, lines)
        self.assertEqual([s[6:] for s in lines if s.startswith('+++ b/')], [PLAN, FFI])
        self.assertEqual([s.strip('- ') for s in lines if s.startswith('- ')], ['_ => has_rp,'])

    @unittest.skipUnless((NM / '.git').exists() and shutil.which('cargo'),
                         'requires the NativeMetal reference and Rust host toolchain')
    def test_real_planner_and_mock_transport(self):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'
               and not k.startswith(('NATIVE_METAL_', 'NM_', 'CARGO_TARGET_', 'CARGO_BUILD_TARGET'))}
        archive = subprocess.check_output(
            ['git', '-C', NM, 'archive', REV, 'Cargo.toml', 'Cargo.lock', 'rust', 'schema'],
            env=env, timeout=20)
        with tempfile.TemporaryDirectory(prefix='tb-small-vsc25-') as temp:
            cwd = Path(temp)
            subprocess.run(['tar', '-xf', '-'], cwd=cwd, input=archive, check=True, env=env)
            subprocess.run(['git', 'apply', '--whitespace=error', PATCH], cwd=cwd, check=True, env=env)
            # On Apple hosts also check the intact production commit function.
            if sys.platform == 'darwin':
                check = subprocess.run(
                    ['cargo', 'check', '--offline', '--locked', '--lib', '--target-dir', cwd / 'target',
                     '-p', 'native-metal-v2-ffi'], cwd=cwd, env=env, timeout=120, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(check.returncode, 0, check.stdout)
            ffi = cwd / FFI
            source = ffi.read_text()
            start = source.index('static VSC_OVERRIDE:')
            end = source.index('\n            }\n            let mut prof_va', start)
            ffi.write_text(source + RUST.replace('@VSC@', source[start:end]))
            cmd = ['cargo', 'test', '--offline', '--locked', '--lib', '--target-dir', cwd / 'target',
                   '-p', 'native-metal-v2-ffi', '--features', 'host-mock', '--', 'small_vsc25::',
                   'test_vsc_bo_commit_pin_deferred_free_and_size_override',
                   'test_cd88bp_lock_split_batch_pools_pending_destroys_and_pin_disarm',
                   'committed_plans_are_pooled_and_reused_by_the_next_command_buffer',
                   '--test-threads=1']
            # Launch a fresh process per setting because the driver caches env switches.
            for mode, vsc, cb in [('default', None, None), ('forced', '0', None),
                                  ('off', '1', '1'), ('concurrent', None, '1'),
                                  ('default', None, '0suffix')]:
                with self.subTest(mode=mode, vsc=vsc, cb=cb):
                    runenv = dict(env, TB_VSC_EXPECT=mode)
                    if vsc is not None:
                        runenv['NATIVE_METAL_DISABLE_HW_VSC'] = vsc
                    if cb is not None:
                        runenv['NM_A750_CONCURRENT_BIN'] = cb
                    proc = subprocess.run(cmd, cwd=cwd, env=runenv, timeout=120, text=True,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    self.assertEqual(proc.returncode, 0, proc.stdout)
                    self.assertIn('4 passed; 0 failed', proc.stdout)


if __name__ == '__main__':
    unittest.main()
