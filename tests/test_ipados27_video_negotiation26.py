# SPDX-License-Identifier: BSD-2-Clause-Patent
"""A bounded, synchronous VideoToolbox attribute and preroll comparison."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
TOOL = ROOT / 'tools' / 'tb321fu-video27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
sys.path.insert(0, str(SCRIPTS))
try:
    from tb321fu_ipados27_live import video_for_image
    from tb321fu_ipados27_video import evaluate, parse_video
finally:
    del sys.path[0]

MODE = dict(video=True, muted_adsp=True, seconds=95, video_negotiation=True)
NORMAL = [0, 0, 1, 0, 0, 1, 7, 875704438, 1]
HIDDEN = [0, 0, 1, 0, 0, 0, 7, 0, 0]
AUX = dict(irisObserved=1, irisStage=6, irisAttach=1, vtStage=2, irisError=0, irisFirmware=0,
           irisSmmuFault=0, vtHostErrors=0, mediaDrops=0, mediaFailedSessions=0,
           vtDrops=0, decodeError=0, vtSessions=8, decodeInputQueued=16,
           decodeOutputQueued=12, decodePayload=12)


def control():
    return [dict(probe='negotiation', platform='ipados', codec=codec, mode=mode,
                 t=45, hardware=True, stage=0, status=0, skip=None,
                 steps=[list(HIDDEN if mode.endswith('-preroll') else NORMAL), list(NORMAL)],
                 host=None)
            for mode in ('auto', '420v', 'auto-preroll', '420v-preroll') for codec in (264, 265)]


def encode(rows):
    return b''.join(json.dumps(r, separators=(',', ':')).encode('ascii') + b'\n' for r in rows)


class Negotiation(unittest.TestCase):
    def test_success_modes_and_counters(self):
        rows = control()
        for i, r in enumerate(rows, 1):
            r['host'] = [i, 2 * i, 2 * i, 0, 0, 0, 0, 2 * i]
        parsed = video_for_image(encode(rows), MODE)
        self.assertEqual([r['frames'] for r in parsed], [2] * 4 + [1] * 4)
        self.assertEqual(sum(r['callbacks'] for r in parsed), 16)
        summary = evaluate(parsed, AUX)
        self.assertEqual(summary['negotiation'], rows)
        self.assertTrue(summary['ok'])
        self.assertFalse(summary['skipped'])
        for key in ('vtSessions', 'decodePayload', 'decodeInputQueued', 'decodeOutputQueued'):
            less = dict(AUX, **{key: AUX[key]-1})
            self.assertFalse(evaluate(parsed, less)['ok'])
        # Hardware is reported independently by VT. No image can be
        # established by an attribute, a callback status or a global counter.
        rows[0]['hardware'] = None
        rows[1]['hardware'] = False
        rows[1]['steps'][1][4] = 1
        self.assertTrue(evaluate(parse_video(encode(rows)), AUX)['ok'])

    def test_missing_image_is_not_preroll(self):
        for i in range(8):
            rows = control()
            r = rows[i]
            r.update(stage=9, status=-12911, steps=[[0, 0, 1, -12911, 0, 0, 7, 0, 0]])
            summary = evaluate(parse_video(encode(rows)), AUX)
            self.assertFalse(summary['ok'])
            self.assertEqual(summary['failed_clips'], [f"{r['mode']}/{r['codec']}"])
            r.update(status=0, steps=[HIDDEN])
            if i < 4:
                self.assertFalse(evaluate(parse_video(encode(rows)), AUX)['ok'])
            else:
                with self.assertRaises(ValueError):
                    parse_video(encode(rows))
        rows = control()
        rows[5].update(stage=9, steps=[HIDDEN, HIDDEN])
        self.assertEqual(parse_video(encode(rows))[5]['frames'], 0)

    def test_first_failure_and_sticky_stop(self):
        cases = [
            (8, -10, [-10, 0, 0, 0, 0, 0, 0, 0, 0]),
            (9, -12, [-10, 0, 1, -12, 0, 0, 7, 0, 0]),
            (9, 0, [0, 0, 1, 0, 2, 0, 7, 0, 0]),
            (10, 0, [0]*9),
            (10, 0, [0, 0, 1, 0, 0, 1, 3, 0, 0]),
            (11, 0x42475241, [0, 0, 1, 0, 0, 1, 7, 0x42475241, 0]),
            (12, -6662, [*NORMAL[:-1], 0]),
            (13, 0, [*NORMAL[:-1], 0]),
            (15, 0, [*NORMAL[:-1], 0])]
        for stage, status, step in cases:
            rows = control()
            rows[2].update(stage=stage, status=status, steps=[NORMAL, step])
            result = parse_video(encode(rows))[2]
            self.assertFalse(result['ok'])
            self.assertEqual(result['frames'], 1)
        for reason in ('thermal', 'snapshot', 'deadline'):
            rows = control()
            for r in rows[1:]:
                r.update(stage=16, skip=reason, steps=[], hardware=None)
            rows[1]['steps'] = [NORMAL]
            summary = evaluate(parse_video(encode(rows)), AUX)
            self.assertEqual(len(summary['skipped']), 7)
            self.assertEqual(len(summary['failed_clips']), 7)
            self.assertFalse(summary['ok'])
            rows[-1] = control()[-1]
            with self.assertRaises(ValueError):
                parse_video(encode(rows))

    def test_envelope_and_mutations(self):
        source = encode(control())
        for bad in (source[:-1], source + source, source[:-1]+b' '*4096+b'\n',
                    b'\n'.join(source.splitlines()[:-1])+b'\n', source.replace(b'{',b'{"t":45,',1)):
            with self.assertRaises(ValueError):
                parse_video(bad)
        for mode in (dict(MODE, video_negotiation=False), dict(MODE, seconds=90),
                     dict(MODE, vt_fixture=True), dict(MODE, muted_adsp=False)):
            with self.assertRaises(ValueError):
                video_for_image(source, mode)
        for index in range(8):
            for k, v in [('probe','software'), ('platform','macos'), ('t',0), ('t',46), ('codec',264.0),
                         ('mode','wrong'), ('stage',True), ('status',1), ('skip','snapshot'),
                         ('host', [0]*7), ('host', [False]*8), ('hardware',1), ('steps',[]),
                         ('steps',[HIDDEN]), ('steps',[NORMAL]*3), ('steps',[NORMAL, HIDDEN]),
                         ('ok',True)]:
                rows = control()
                rows[index][k] = v
                with self.subTest(index=index, key=k), self.assertRaises(ValueError):
                    parse_video(encode(rows))
            for field, value in enumerate((-1, 2, 2, -12911, 2, 0, 6, 0, False)):
                rows = control()
                rows[index]['steps'][1][field] = value
                with self.subTest(index=index, field=field), self.assertRaises(ValueError):
                    parse_video(encode(rows))

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires Apple frameworks')
    def test_real_mac_control_and_ios_build(self):
        builder = runpy.run_path(str(TOOL / 'build.py'))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            mac, ios = out / 'control', out / 'device'
            builder['build_executable'](mac, host=True, negotiation=True)
            builder['build_executable'](ios, negotiation=True)
            self.assertEqual(subprocess.check_output(['lipo', '-archs', ios], env=ENV).strip(), b'arm64e')
            self.assertNotIn(b'--host-negotiation', ios.read_bytes())
            result = subprocess.run([mac, '--host-negotiation'], env=ENV, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout[:512])
            self.assertLess(len(result.stdout), 4096)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(rows), 8)
            self.assertTrue(all(r['platform'] == 'macos' and r['t'] == 0 for r in rows))
            with self.assertRaises(ValueError):
                parse_video(result.stdout)
            # Re-encode only the host label and a synthetic kernel time to
            # exercise the full receiver. No record is written as device data.
            for row in rows:
                row.update(platform='ipados', t=45)
            trials = video_for_image(encode(rows), MODE)
            self.assertEqual(sum(r['frames'] for r in trials), 12)
            self.assertTrue(evaluate(trials, AUX)['ok'])

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires Apple frameworks')
    def test_real_format_and_simulated_vt_returns(self):
        generator = runpy.run_path(str(SCRIPTS / 'make-tb321fu-video-hd.py'))
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            (out / 'Tb321fuVideoClips.h').write_text(
                generator['header'](json.loads(generator['CLIPS'].read_bytes())))
            exe = out / 'replay'
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-std=gnu11', '-Wall', '-Wextra',
                            '-Werror', '-O1', '-I', out, '-I', ROOT / 'patches/video', '-I', TOOL,
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            ROOT / 'tests/test-ipados27-video-negotiation26.c', '-framework', 'CoreMedia',
                            '-framework', 'CoreVideo', '-framework', 'CoreFoundation', '-o', exe],
                           env=ENV, check=True, timeout=60)
            subprocess.run([exe], check=True, env=ENV, timeout=20)


if __name__ == '__main__':
    unittest.main()
