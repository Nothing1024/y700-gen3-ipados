# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build both HD targets. Only the Mac readers run against the fixed silent files."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

BOARD = Path(__file__).resolve().parents[1]
TOOL = BOARD / 'tools/tb321fu-av27'
BUILD = runpy.run_path(str(TOOL / 'build.py'))
PROTOCOL = runpy.run_path(str(TOOL / 'protocol.py'))
FILE = runpy.run_path(str(BOARD / 'scripts/tb321fu_ipados27_gate2.py'))


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires Apple SDKs')
class AVHDReader(unittest.TestCase):
    def test_ios_syntax(self):
        self.ios_syntax(hevc=False)

    def test_hevc_ios_syntax(self):
        self.ios_syntax(hevc=True)

    def test_delivery_ios_syntax(self):
        self.ios_syntax(hevc=True, delivery=True)

    def ios_syntax(self, *, hevc, delivery=False):
        macros = ['-DTB_AV_HEVC90=1'] if hevc else []
        if delivery:
            macros.append('-DTB_AV_DELIVERY92=1')
        subprocess.run(['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                        '-fobjc-arc', '-fblocks', '-O2', '-Wall', '-Wextra', '-Werror', '-fsyntax-only',
                        '-DTB_AV_HD89=1', '-DTB_AV_LOCAL=1', *macros, TOOL/'TbAvHD89.m',
                        TOOL.parent/'tb321fu-check27/SystemHD82.m'], check=True, timeout=45)

    def test_local_read_and_rejections(self):
        self.check_local(hevc=False)

    def test_hevc_local_read_and_rejections(self):
        self.check_local(hevc=True)

    def test_delivery_local_read_and_rejections(self):
        self.check_local(hevc=True, delivery=True)

    def test_delivery_needs_an_explicit_hevc_request(self):
        for delta in (dict(delivery=1), dict(delivery=None), dict(delivery=0), dict(hd_hevc=False),
                      dict(hd=False), dict(local=False), dict(sequence=True)):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None, **(dict(delivery=True, hd=True, hd_hevc=True, local=True) | delta))

    def check_local(self, *, hevc, delivery=False):
        version = 10 if delivery else 9 if hevc else 8
        slot, codec, length, crcs, total = PROTOCOL['HD_REFERENCE'][version]
        self.assertEqual(total, 0x77217939 if hevc else 0xc23d2372)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            exe = BUILD['build_executable'](d/'av', host=True, local=True, hd=True, hd_hevc=hevc, delivery=delivery)
            bad = subprocess.run([exe, '--timed-probe'], capture_output=True, timeout=10)
            self.assertEqual((bad.returncode, bad.stdout), (2, b''))
            movie = FILE['hd_asset'](hevc=hevc)
            path = d/FILE['HD_HEVC_NAME' if hevc else 'HD_ASSET_NAME']
            self.assertEqual(len(movie), length)

            def check(*allowed):
                p = subprocess.run([exe, '--host-test'], capture_output=True, timeout=15)
                with self.assertRaises(ValueError):
                    PROTOCOL['parse_av'](p.stdout)
                data = json.loads(p.stdout)
                self.assertEqual((data['platform'], data['version'], data['cpu_mc'], data['t']),
                                 ('macos', version, 0, 0))
                self.assertEqual(p.returncode, 0 if data['status'] == 'ok' else 1)
                row, = data['results']
                self.assertIn(row['stage'], allowed)
                self.assertNotIn('luma160', row)
                self.assertEqual((row['slot'], row['codec']), (slot, codec))
                self.assertEqual(PROTOCOL['_check_hd'](row, version), data['status'])
                self.assertIs('marker_info' in row, hevc)
                self.assertIs('delivery' in row, delivery)
                if delivery:
                    self.assertEqual(row['delivery'], [None, None, None])
                if hevc:
                    self.assertEqual(len(row['marker_info']), row['empty_markers'])
                self.assertIs(data['ok'], row['stage'] == 'ok')
                return row

            check('local_file')
            for invalid in (movie[:-1], movie+b'X'):
                path.write_bytes(invalid)
                check('local_file')
            path.write_bytes(movie[:-1]+bytes([movie[-1]^1]))
            check('sha256')
            other = d/'other.mp4'
            other.write_bytes(movie)
            path.unlink()
            path.symlink_to(other)
            check('local_file')
            path.unlink()
            path.write_bytes(movie)
            row = check('decoded_pts', 'ok')
            self.assertTrue(row['completed'] and row['luma_verified'])
            self.assertEqual((row['frames'], row['pts_match'], row['crc_match']), (30, 30, 30))
            self.assertEqual(row['nv12_bytes'], 93312000)
            self.assertEqual(row['all'], total)
            self.assertEqual(tuple(row['crc']), tuple(crcs))
            self.assertEqual(path.read_bytes(), movie)
