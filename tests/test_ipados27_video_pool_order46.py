# SPDX-License-Identifier: BSD-2-Clause-Patent
"""First-IDR output pool comparison. Local synthetic fixtures and unsigned cross-link only."""
from pathlib import Path
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/tb321fu-video27'
BUILD = runpy.run_path(str(TOOL / 'build.py'))
parse = runpy.run_path(str(TOOL / 'pool_order.py'))['parse_pool_order']
MODES = 'none1 read1 read1 none1 read2 none2 none2 read2'.split()
GOOD = [0, 0, 1, 0, 0, 1, 7, 875704438, 1]


def fixture():
    return [dict(probe='pool_order', version=1, platform='ipados', mode=mode, codec=264 + i%2,
                 t=45, us=i+1, stage=0, status=0, hardware=True, skip=None, steps=[GOOD.copy()],
                 query=[0, 1] if mode.startswith('read') else None) for i, mode in enumerate(MODES)]


def encode(rows):
    return b''.join(json.dumps(r, separators=(',', ':')).encode('ascii') + b'\n' for r in rows)


def stopped(rows, first):
    for r in rows[first:]:
        r.update(stage=16, status=0, query=None, steps=[], skip='thermal', hardware=None)


class Wire(unittest.TestCase):
    def test_order_and_independent_verdicts(self):
        rows = fixture()
        rows[0].update(hardware=None)
        rows[1].update(query=[-12900, 0], hardware=False)
        rows[2].update(stage=9, status=-12911, steps=[[0, 0, 1, -12911, 4, 0, 7, 0, 0]])
        rows[3].update(stage=15, steps=[GOOD[:-1] + [0]])
        rows[4].update(stage=11, status=-1, steps=[GOOD[:7] + [0xffffffff, 0]])
        got = parse(encode(rows))
        self.assertEqual([(x['query_ok'], x['images'], x['frames'], x['decode_ok'], x['ok']) for x in got[:5]], [
            (None, 1, 1, True, True), (False, 1, 1, True, False), (True, 0, 0, False, False),
            (None, 1, 0, False, False), (True, 1, 0, False, False)])
        self.assertIsNone(got[0]['hardware'])
        self.assertIs(got[1]['hardware'], False)
        rows = fixture()
        for r in rows:
            r.update(platform='macos', t=0)
        self.assertTrue(all(r['ok'] for r in parse(encode(rows), platform='macos')))
        with self.assertRaises(ValueError):
            parse(encode(rows))

    def test_skip_and_late_callback(self):
        for i in range(8):
            rows = fixture()
            stopped(rows, i)
            self.assertEqual(sum(r['ok'] for r in parse(encode(rows))), i)
            rows[i] = fixture()[i] | dict(skip='thermal', hardware=None)
            r = parse(encode(rows))[i]
            self.assertEqual((r['ok'], r['decode_ok'], r['images'], r['frames']), (False, False, 1, 1))
        rows = fixture()
        stopped(rows, 1)
        rows[1]['query'] = [0, 1]  # stopped after release and before submit
        self.assertTrue(parse(encode(rows))[1]['query_ok'])
        for change in [dict(skip='snapshot'), dict(query=[0, 1]), dict(t=50), fixture()[2]]:
            with self.assertRaises(ValueError):
                parse(encode(rows[:2] + [rows[2] | change] + rows[3:]))
        stopped(rows, 0)
        for t, stop in ((0, 'snapshot'), (75, 'deadline')):
            got = parse(encode([r | dict(t=t, skip=stop) for r in rows]))
            self.assertFalse(any(r['ok'] for r in got))

    def test_exact_shape_and_consistency(self):
        data = encode(fixture())
        for wire in (data[:-1], data+b'\n', b' '*4096+data, data.replace(b'\n', b'\r\n'),
                     data.replace(b'"t":45', b'"t":45,"t":45', 1), encode(fixture()[1:])):
            with self.assertRaises(ValueError):
                parse(wire)
        bad = [dict(query=q) for q in (None, [], True, [0], [0, 1, 1], [-1, 1], [True, 1], [0, True],
                                        [0, -1], [0, 3], [2**31, 0], [-2**31-1, 0])]
        bad += [dict(version=True), dict(probe='negotiation'), dict(version=2), dict(mode='none2'), dict(t=0),
                dict(codec=264), dict(t=44), dict(t=50), dict(us=0), dict(us=10**7), dict(us=True),
                dict(steps=[]), dict(steps=[GOOD, GOOD]), dict(stage=16), dict(status=1), dict(hardware=1),
                dict(ok=True), dict(stage=6, steps=[], hardware=None, query=None), dict(stage=9),
                dict(skip='thermal'), dict(stage=8, status=False), dict(stage=3, steps=[], hardware=None)]
        for i, val in enumerate((-1, 1, 2, -12911, 16, 0, 5, 0, 0)):
            step = GOOD.copy()
            step[i] = val
            bad.append(dict(steps=[step]))
        for change in bad:
            rows = fixture()
            rows[1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                parse(encode(rows))
        rows = fixture()
        rows[0]['query'] = [0, 1]
        with self.assertRaises(ValueError):
            parse(encode(rows))

    def test_exclusive_options(self):
        build = BUILD['build']
        with tempfile.TemporaryDirectory() as td:
            runner = Mock()
            with patch.dict(build.__globals__, build_executable=runner):
                exe = build(td, pool_order=True)
            runner.assert_called_once_with(exe, async_decode=False, compare_software=False, negotiation=False,
                                           pool_order=True)
            for name in ('colors', 'negotiation', 'compare_software', 'async_decode', 'pool_order'):
                opts = dict(pool_order=True)
                opts[name] = 1 if name == 'pool_order' else True
                with self.assertRaises(ValueError), patch('subprocess.run', side_effect=AssertionError):
                    build(td, **opts)


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
class Replay(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.env = dict(os.environ, TMPDIR=td.name, CLANG_MODULE_CACHE_PATH=td.name)
        self.env.pop('SDKROOT', None)
        hd = runpy.run_path(str(ROOT / 'scripts/make-tb321fu-video-hd.py'))
        (self.tmp / 'Tb321fuVideoClips.h').write_text(hd['header'](json.loads(hd['CLIPS'].read_bytes())))

    def run_local(self, *args):
        return subprocess.check_output(list(args), env=self.env, cwd=self.tmp, timeout=35)

    def check_imports(self, exe, ios=False):
        names = set(self.run_local('xcrun', 'nm', '-uj', exe).decode().split())
        self.assertIn('_kVTDecompressionPropertyKey_PixelBufferPool', names)
        self.assertFalse(any(n.startswith(('_AV', '_Audio', '_nw_', '_connect', '_IOSurface')) for n in names))
        for name in (b'CopyBlackPixelBuffer', b'PixelBufferPoolCreatePixelBuffer', b'PixelBufferPoolIsShared',
                     b'PoolGetPixelBufferAttributes', b'kern.tb321fu.vtdelivery27'):
            self.assertNotIn(name, exe.read_bytes())
        if not ios:
            self.assertFalse(names & {'_socket', '_getifaddrs', '_sysctlbyname'})

    def compile(self, source, ios):
        exe = self.tmp / ('arm64e' if ios else 'faults')
        flags = (['-target', 'arm64e-apple-ios27.0', '-Wl,-no_adhoc_codesign', '-DTB_VIDEO_POOL_ORDER=1', '-O2']
                 if ios else ['-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-O1'])
        self.run_local('xcrun', '--sdk', 'iphoneos' if ios else 'macosx', 'clang', *flags,
                       '-Wall', '-Wextra', '-Werror', '-Wunguarded-availability-new', '-I', self.tmp,
                       '-I', ROOT / 'patches/video', '-I', TOOL, source, '-framework', 'CoreFoundation',
                       '-framework', 'CoreVideo', '-framework', 'VideoToolbox',
                       *(['-lz'] if ios else ['-framework', 'CoreMedia']), '-o', exe)
        self.check_imports(exe, ios)
        return exe

    def test_unsigned_cross_link_only(self):
        exe = self.compile(TOOL / 'TbVideo27.c', True)
        self.assertNotIn(b'LC_CODE_SIGNATURE', self.run_local('xcrun', 'otool', '-l', exe))
        self.assertEqual(self.run_local('xcrun', 'lipo', '-archs', exe).strip(), b'arm64e')
        self.assertIn(b'kern.tb321fu.snapshot27', exe.read_bytes())
        self.assertNotIn(b'--host-pool-order', exe.read_bytes())

    def test_real_mac(self):
        exe = self.tmp / 'probe'
        self.run_local(sys.executable, '-B', TOOL / 'build.py', '--host', '--video-pool-order', '--output', exe)
        self.check_imports(exe)
        data = self.run_local(exe, '--host-pool-order')
        rows = parse(data, platform='macos')
        self.assertTrue(all(r['ok'] for r in rows))
        self.assertEqual(sum(r['frames'] for r in rows), 8)
        self.assertEqual(sum(r['query_ok'] is True for r in rows), 4)
        with self.assertRaises(ValueError):
            parse(data)

    def test_query_failures_do_not_suppress_real_decode(self):
        exe = self.compile(ROOT / 'tests/test-ipados27-video-pool-order46.c', False)
        individual = self.run_local(exe).splitlines()
        self.assertEqual(len(individual), 64)
        observed = []
        for line in individual:
            item = json.loads(line)
            # Only synthetic in-memory rows feed the iOS wire parser.
            rows = fixture()
            i = next(i for i,r in enumerate(rows) if (r['mode'],r['codec']) == (item['mode'],item['codec']))
            rows[i].update(item, t=45, us=i+1, platform='ipados')
            if item['skip']:
                stopped(rows, i+1)
            observed.append(parse(encode(rows))[i])
        bad = [r for r in observed if r['query_ok'] is False]
        self.assertEqual(len(bad), 8)
        self.assertTrue(all(r['decode_ok'] and r['frames'] == 1 and not r['ok'] for r in bad))
        self.assertTrue(any(r['query_ok'] and r['stage']==9 and not r['images'] for r in observed))


if __name__ == '__main__':
    unittest.main()
