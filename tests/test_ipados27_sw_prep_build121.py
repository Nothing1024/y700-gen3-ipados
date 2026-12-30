# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Require the v12 mode, retain both checksums and publish preparation exactly once."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
V12 = runpy.run_path(str(TESTS/'test_ipados27_sw_pixel_hevc_build118.py'))
CAP, BUILD, SW, WIRE, COMPARE = (V12[k] for k in ('CAP', 'BUILD', 'SW', 'WIRE', 'COMPARE'))
OPTS = dict(V12['OPTS'], pixel_prep=True)
FLAGS = [*V12['FLAGS'], '--swdecode-pixel-prep']


class PreparationBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control = V12['ReversePixelBuild']()
        cls.control.setUpClass()

    def metadata(self):
        original = self.control.metadata()
        binding = self.control.control
        with patch.object(binding.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = binding.gates.simulate(*FLAGS, kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, OPTS)
        self.assertEqual(meta, original | dict(swdecode_pixel_prep=True))
        self.assertIs(opts['swdecode_pixel_prep'], True)
        self.assertEqual(binding.live.enabled_probes(opts), ['swdecode'])
        return meta

    def test_required_flags_and_preserved_settings(self):
        self.metadata()
        full = CAP['BASE']['CLI']['BASE'] + ['--swdecode-probe', *FLAGS]
        gates = self.control.control.gates
        for flag in ('--muted','--live-only','--live-telemetry','--swdecode-probe',*FLAGS[:-1]):
            with self.subTest(removed=flag):
                gates.reject([k for k in full if k != flag])
        for flag in ('--autoreset=90', '--frame-probe', '--video-probe', '--av-probe', '--app-probe',
                     *('--swdecode-'+k.replace('_','-') for k in V12['QOS']['CAP']['OTHER'])):
            with self.subTest(added=flag):
                gates.reject(full+[flag])
        for k in OPTS:
            for v in ((None, [], 0, 1, '1') if k == 'pixel_prep' else (False, 1)):
                bad = OPTS | {k:v}
                with self.subTest(k=k, value=v):
                    with self.assertRaises(ValueError):
                        BUILD['build_executable'](None, **bad)
                    with self.assertRaises(ValueError):
                        gates.pack['stage_live_tools']([], None, swdecode=True, video=False,
                                                       **{'swdecode_'+x:y for x,y in bad.items()})
        with patch.dict(BUILD['build'].__globals__, build_executable=lambda *a, **kw: kw):
            newer = BUILD['build']('.', **OPTS)
            older = BUILD['build']('.', **V12['OPTS'])
            self.assertNotIn('pixel_prep', older)
            self.assertEqual(older, BUILD['build']('.', **dict(OPTS, pixel_prep=False)))
            self.assertEqual(newer, older | dict(pixel_prep=True))
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'out'
            proc = subprocess.run([sys.executable, '-B', BUILD['__file__'], '--pixel-prep', '--output', out],
                                  capture_output=True, timeout=8, cwd=tmp)
            self.assertEqual(proc.returncode, 2)
            self.assertIn(b'--pixel-prep requires --pixel-hevc', proc.stderr)
            self.assertFalse(out.exists())

    def test_early_asset_and_payload(self):
        if not SW['APPLE'] or not all((SW['LAB']/f'decoder-{s}-neon/receipt.json').exists()
                                      for s in ('macosx','iphoneos')):
            self.skipTest('No local NEON cache')
        flags = {k:v for k,v in self.metadata().items() if k.startswith('swdecode_') or k == 'muted_adsp'}
        pair = COMPARE['pair']
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = BUILD['build_executable'](root/'host', host=True, **OPTS)
            raw = BUILD['build_executable'](root/'ios', **OPTS).read_bytes()
            name, movie = BUILD['early_fixture']()
            self.assertEqual((name, movie), (pair.HD_ASSET_NAME, pair.hd_asset()))

            def observe(code):
                p = subprocess.run([exe, '--host-test'], capture_output=True, timeout=8, cwd=root, env=SW['ENV'])
                self.assertEqual(p.returncode, code, (p.stderr, p.stdout[-1199:]))
                self.assertLessEqual(len(p.stdout), 4096)
                with self.assertRaises(ValueError):
                    WIRE['parse_swdecode_stream'](p.stdout)
                report = WIRE['_validate_progress'](p.stdout, host=True)
                self.assertEqual((report['version'], report['progress'][0]['step']), (13,'pxprep'))
                self.assertNotIn('prep',report)
                return report

            for invalid in (None, movie[:-1], movie[:-1]+bytes([movie[-1]^1])):
                if invalid is not None:
                    (root/name).write_bytes(invalid)
                failure = observe(1)
                self.assertEqual(failure['status'], 'asset_error')
                self.assertEqual([m['step'] for m in failure['progress']], ['pxprep','gate'])
                self.assertTrue(all(c['stage']=='skipped' for c in failure['clips']))
            (root/name).write_bytes(movie)
            result = observe(0)
            self.assertTrue(result['ok'])
            rows = result['progress']
            self.assertEqual([m['codec'] for m in rows], [0]*2+[265]*8+[264]*13)
            self.assertEqual([i for i,m in enumerate(rows) if 'prep' in m], [2])
            self.assertEqual(rows[2]['step'], 'open')
            asset, dispatch, file, init, cleanup, cpu = rows[2]['prep']
            self.assertLessEqual(dispatch+file+init+cleanup, asset)
            self.assertLessEqual(asset, rows[2]['us']-rows[1]['us'])
            self.assertLess(asset+sum(c['elapsed_us'] for c in result['clips']), 1500000)
            self.assertTrue(cpu is None or 0 <= cpu <= init)
            self.assertEqual(result['qos'][2:4], [25, result['qos'][0] or 9])
            self.assertRegex(result['core'], r'^[0-7?]{60}$')
            for index,c in enumerate(result['clips']):
                self.assertEqual((c['codec'],c['frames'],c['checked']), (264+index,30,93312000))
                self.assertEqual(c['crc32'], WIRE['HD_PREFIX'][index][30])
                self.assertEqual(c['rgb_crc32'], (0xb862e2cc,0x4e3d7a83)[index])
                self.assertEqual(len(c['rgb_end_us']),30)
            pair.verify_clips(raw, **OPTS)
            for token in (b'TB321FU_SW_PIXEL_PREP_121\0', b'TB321FU_SW_PIXEL_HEVC_118\0', b'\0pxprep\0',
                          b',"prep":[%u,%u,%u,%u,%u,%s]}\n\0', b'"version":13'):
                self.assertIn(token,raw)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token,bytes(len(token))),**OPTS)
            with self.assertRaises(ValueError):
                pair.verify_clips(raw, **V12['OPTS'])
            path = 'wifi-bin/'+name
            blob, fixed = COMPARE['CompareTests'].addon_fixture(
                {pair.SW:0o755, path:0o644}, **{pair.SW:raw,path:movie})
            with patch.object(pair,'code_hash',return_value='5'*40):
                pair.addon(blob, fixed | flags, root)
                for key in ('swdecode_pixel_prep','swdecode_pixel_hevc','swdecode_pixel_map','muted_adsp'):
                    with self.subTest(flag=key), self.assertRaises(ValueError):
                        pair.addon(blob, fixed | flags | {key:False}, root)


if __name__ == '__main__':
    unittest.main()
