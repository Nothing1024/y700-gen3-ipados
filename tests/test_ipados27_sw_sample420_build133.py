# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v14 keeps the v13 source, timings and asset, and returns two 420v prefixes."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_sw_prep_build121.py')))
BUILD, SW, WIRE, COMPARE = (OLD[k] for k in ('BUILD', 'SW', 'WIRE', 'COMPARE'))
OPTS = dict(OLD['OPTS'], sample420=True)
FLAGS = [*OLD['FLAGS'], '--swdecode-sample420']


class Sample420Build(unittest.TestCase):
    def test_explicit_switch_and_dependencies(self):
        for key in OPTS:
            for value in ((1, [], None, '1', 0) if key == 'sample420' else (1, False)):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    BUILD['build_executable'](None, **(OPTS | {key: value}))
        with patch.dict(BUILD['build'].__globals__, build_executable=lambda *a, **kw: kw):
            older = BUILD['build']('.', **OLD['OPTS'])
            self.assertNotIn('sample420', older)
            self.assertEqual(older, BUILD['build']('.', **dict(OPTS, sample420=False)))
            self.assertEqual(BUILD['build']('.', **OPTS), older | {'sample420': True})
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'out'
            p = subprocess.run([sys.executable, '-B', BUILD['__file__'], '--sample420', '--output', out],
                               cwd=tmp, capture_output=True, timeout=8)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b'--sample420 requires --pixel-prep', p.stderr)
            self.assertFalse(out.exists())

    def test_both_targets_and_readback(self):
        if not SW['APPLE'] or not all((SW['LAB']/f'decoder-{s}-neon/receipt.json').exists()
                                      for s in ('macosx','iphoneos')):
            self.skipTest('No local NEON cache')
        pair = COMPARE['pair']
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = BUILD['build_executable'](root/'host', host=True, **OPTS)
            ios = BUILD['build_executable'](root/'ios', **OPTS)
            name, movie = BUILD['early_fixture']()
            self.assertEqual((name, movie), (pair.HD_ASSET_NAME, pair.hd_asset()))

            def observe(code):
                p = subprocess.run([exe, '--host-test'], cwd=root, env=SW['ENV'],
                                   capture_output=True, timeout=8)
                self.assertEqual(p.returncode, code, (p.stderr, p.stdout[-1199:]))
                self.assertLessEqual(len(p.stdout), 4096)
                with self.assertRaises(ValueError):
                    WIRE['parse_swdecode_stream'](p.stdout)
                result = WIRE['_validate_progress'](p.stdout, host=True)
                self.assertEqual((result['version'],result['progress'][0]['step']), (14,'px420v'))
                return result

            for invalid in (None, movie[:-1], movie[:-1]+bytes([movie[-1]^1])):
                if invalid is not None:
                    (root/name).write_bytes(invalid)
                failure = observe(1)
                self.assertEqual(failure['status'], 'asset_error')
                self.assertEqual([m['step'] for m in failure['progress']], ['px420v','gate'])
                self.assertTrue(all(c['stage']=='skipped' and not c['buf_end_us'] for c in failure['clips']))
            (root/name).write_bytes(movie)
            result = observe(0)
            self.assertTrue(result['ok'])
            rows = result['progress']
            self.assertEqual([m['codec'] for m in rows], [0]*2+[265]*8+[264]*13)
            self.assertEqual([i for i,m in enumerate(rows) if 'prep' in m], [2])
            self.assertLess(rows[2]['prep'][0] + sum(c['elapsed_us'] for c in result['clips']),1500000)
            self.assertRegex(result['core'], r'^[0-7?]{60}$')
            for index,c in enumerate(result['clips']):
                self.assertEqual((c['codec'],c['frames'],c['checked']), (264+index,30,93312000))
                self.assertEqual(c['crc32'], WIRE['HD_PREFIX'][index][30])
                self.assertEqual(c['buf_crc32'], c['crc32'])
                self.assertNotIn('rgb_crc32', c)
                self.assertNotIn('rgb_end_us', c)
                self.assertEqual((len(c['frame_end_us']),len(c['buf_end_us'])), (30,30))
                self.assertTrue(all(a<b for a,b in zip(c['frame_end_us'], c['buf_end_us'])))
            raw = ios.read_bytes()
            pair.verify_clips(raw, **OPTS)
            with self.assertRaises(ValueError):
                pair.verify_clips(raw, **OLD['OPTS'])
            for token in (b'TB321FU_SW_SAMPLE420_133\0', b'TB321FU_SW_PIXEL_PREP_121\0',
                          b'\0px420v\0', b'"version":14', b'"buf36"', b'"buf_crc32"', b'\0sbuf\0'):
                self.assertIn(token,raw)
                with self.subTest(token=token), self.assertRaises(ValueError):
                    pair.verify_clips(raw.replace(token,bytes(len(token))), **OPTS)
            for key in (b'"rgb36"', b'"rgb_crc32"', b'\0pxprep\0'):
                self.assertNotIn(key,raw)
            imports = set(subprocess.run(['nm','-uj',ios],timeout=8,check=True,capture_output=True).stdout.splitlines())
            self.assertTrue({b'_CVPixelBufferCreateWithPlanarBytes', b'_CVPixelBufferLockBaseAddress',
                             b'_CMSampleBufferCreateReadyWithImageBuffer', b'_CMSampleBufferGetImageBuffer',
                             b'_CMVideoFormatDescriptionMatchesImageBuffer'} <= imports)
            self.assertFalse({b'_CGImageCreate', b'_VTDecompressionSessionDecodeFrame'} & imports)


if __name__ == '__main__':
    unittest.main()
