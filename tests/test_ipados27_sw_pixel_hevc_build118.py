# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the HEVC-first picture worker on Mac and check the exact matching arm64e payload."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
V11 = runpy.run_path(str(TESTS/'test_ipados27_sw_pixel_map_build113.py'))
CAP, BUILD, SW, WIRE, COMPARE = (V11[k] for k in ('CAP', 'BUILD', 'SW', 'WIRE', 'COMPARE'))
QOS = CAP['QOS']
OPTS = dict(V11['OPTS'], pixel_user=True, pixel_hevc=True)
MODE = '--swdecode-pixel-hevc'
FLAGS = [*QOS['FLAGS'], CAP['MODE'], QOS['USER'], MODE]


class ReversePixelBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.control = CAP['PixelMapBinding']()
        cls.control.setUpClass()

    def metadata(self):
        original, before = self.control.simulate(True)
        with patch.object(self.control.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.control.gates.simulate(*FLAGS, kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, OPTS)
        self.assertEqual(meta, original | dict(swdecode_pixel_hevc=True))
        self.assertEqual(opts, before | dict(swdecode_pixel_hevc=True))
        self.assertEqual(self.control.live.enabled_probes(opts), ['swdecode'])
        return meta

    def test_flags_and_staging(self):
        self.metadata()
        full = CAP['BASE']['CLI']['BASE'] + ['--swdecode-probe', *FLAGS]
        gates = self.control.gates
        for parent in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *FLAGS[:-1]):
            with self.subTest(parent=parent):
                gates.reject([k for k in full if k != parent])
        for flag in ['--autoreset=90', '--frame-probe', '--av-probe', '--video-probe', '--app-probe',
                     *('--swdecode-'+k.replace('_', '-') for k in QOS['CAP']['OTHER'])]:
            with self.subTest(flag=flag):
                gates.reject(full+[flag])
        for key in OPTS:
            for v in ([None, [], '', 0, 1] if key == 'pixel_hevc' else [False, 1]):
                bad = OPTS | {key: v}
                with self.subTest(key=key, v=v):
                    with self.assertRaises(ValueError):
                        BUILD['build_executable'](None, **bad)
                    with self.assertRaises(ValueError):
                        gates.pack['stage_live_tools']([], None, swdecode=True, video=False,
                                                       **{'swdecode_'+k: x for k, x in bad.items()})
        for key in QOS['CAP']['OTHER']:
            with self.subTest(conflict=key), self.assertRaises(ValueError):
                BUILD['build_executable'](None, **(OPTS | {key: True}))
        with patch.dict(BUILD['build'].__globals__, build_executable=lambda *a, **kw: kw):
            actual = BUILD['build']('.', **OPTS)
            self.assertEqual({k for k, v in actual.items() if v}, set(OPTS))
            old = BUILD['build']('.', **dict(OPTS, pixel_hevc=False))
            self.assertNotIn('pixel_hevc', old)
            self.assertEqual(actual, old | dict(pixel_hevc=True))

    def test_command_line_dependencies(self):
        opts = ['--'+k.replace('_', '-') for k in OPTS]
        for change in (['--pixel-hevc'], [k for k in opts if k != '--pixel-user'],
                       [k for k in opts if k != '--pixel-map'], [*opts, '--hevc-first']):
            with self.subTest(change=change), TemporaryDirectory() as tmp:
                out = Path(tmp)/'out'
                proc = subprocess.run([sys.executable, '-B', BUILD['__file__'], *change, '--output', out],
                                      capture_output=True, timeout=8, cwd=tmp)
                self.assertEqual(proc.returncode, 2)
                self.assertIn(b'--pixel-hevc requires', proc.stderr)
                self.assertFalse(out.exists())

    def test_run_and_bind_to_actual_payload(self):
        if not SW['APPLE'] or not all((SW['LAB']/f'decoder-{s}-neon/receipt.json').exists()
                                      for s in ('macosx', 'iphoneos')):
            self.skipTest('No local NEON cache')
        flags = {k: v for k, v in self.metadata().items() if k.startswith('swdecode_') or k == 'muted_adsp'}
        pair = COMPARE['pair']
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = BUILD['build_executable'](root/'host', host=True, **OPTS)
            raw = BUILD['build_executable'](root/'ios', **OPTS).read_bytes()
            name, movie = BUILD['early_fixture']()
            self.assertEqual((name, movie), (pair.HD_ASSET_NAME, pair.hd_asset()))

            def run(code):
                p = subprocess.run([exe, '--host-test'], capture_output=True, timeout=8, env=SW['ENV'], cwd=root)
                self.assertEqual(p.returncode, code, (p.stderr, p.stdout[-1199:]))
                self.assertLessEqual(len(p.stdout), 4096)
                self.assertLess(len(p.stdout.splitlines(keepends=True)[-1]), 1200)
                with self.assertRaises(ValueError):
                    WIRE['parse_swdecode_stream'](p.stdout)
                result = WIRE['_validate_progress'](p.stdout, host=True)
                self.assertEqual((result['version'], result['progress'][0]['step']), (12, 'pxhevc'))
                return result

            missing = run(1)
            self.assertEqual((missing['status'], missing['core'], missing['qos']),
                             ('asset_error', '.'*60, V11['NONE']))
            self.assertEqual([c['stage'] for c in missing['clips']], ['skipped', 'skipped'])
            (root/name).write_bytes(movie)
            result = run(0)
            self.assertTrue(result['ok'])
            self.assertEqual([m['codec'] for m in result['progress']], [0]*2 + [265]*8 + [264]*13)
            orig, offset, during, after, *observed = result['qos']
            self.assertTrue(-15 <= offset <= 0)
            self.assertEqual((during, after), (25, orig or 9))
            self.assertRegex(result['core'], r'^[0-7?]{60}$')
            for i, clip in enumerate(result['clips']):
                self.assertEqual((clip['codec'], clip['stage'], clip['frames'], clip['checked']),
                                 (264+i, 'ok', 30, 93312000))
                self.assertEqual(clip['crc32'], WIRE['HD_PREFIX'][i][30])
                self.assertEqual(clip['rgb_crc32'], (0xb862e2cc, 0x4e3d7a83)[i])
                self.assertEqual(len(clip['rgb_end_us']), 30)
                thread, first, last = observed[3*i:3*i+3]
                self.assertTrue(-1 <= thread <= clip['elapsed_us'])
                self.assertTrue(first in range(-1, 8) and last in range(-1, 8))
            pair.verify_clips(raw, **OPTS)
            self.assertNotIn(b'\0pxmove\0', raw)
            for delta in [dict(pixel_hevc=False), dict(pixel_user=False), dict(pixel_map=False), dict(hevc_first=True)]:
                with self.subTest(delta=delta), self.assertRaises(ValueError):
                    pair.verify_clips(raw, **(OPTS | delta))
            for token in (b'TB321FU_SW_PIXEL_HEVC_118\0', b'TB321FU_SW_PIXEL_MAP_113\0',
                          b'TB321FU_SW_PIXEL_USER_112\0', b'TB321FU_SW_PIXEL_QOS_112\0',
                          b'\0pxhevc\0', b'"version":12', b',"core":"%s"', b'_pthread_set_qos_class_self_np'):
                self.assertIn(token, raw)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token, bytes(len(token))), **OPTS)
            path = 'wifi-bin/'+name
            blob, fixed = COMPARE['CompareTests'].addon_fixture(
                {pair.SW: 0o755, path: 0o644}, **{pair.SW: raw, path: movie})
            with patch.object(pair, 'code_hash', return_value='5'*40):
                pair.addon(blob, fixed | flags, root)
                for key in ('swdecode_pixel_hevc', 'swdecode_pixel_map', 'swdecode_pixel_user', 'muted_adsp'):
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        pair.addon(blob, fixed | flags | {key: False}, root)


if __name__ == '__main__':
    unittest.main()
