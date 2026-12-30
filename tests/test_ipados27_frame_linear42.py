# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Mac-only readback control using actual pinned MP4s. No device build or installation."""
from pathlib import Path
import os
import platform
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/tb321fu-frame27'
MAC = platform.system() == 'Darwin' and platform.machine() == 'arm64'
LAB = ROOT.parent / 'runtime_capture/round25/ffmpeg-lab/decoder-macosx-neon'
FLAGS = dict(progress=True, deferred=True, compact=True, all_frames=True, profile=True, pair=True,
             poll=True, notify=True, full_res=True, stripes=True, single=True, local=True, paced=True,
             deadlines=True, motion=True, rows180=True, lead=True, reader_wake=True, reorder=True, linear_target=True)
WIRE = runpy.run_path(str(TOOL / 'protocol.py'))


def replace_in(file, old, new):
    text = file.read_text()
    if text.count(old) != 1:
        raise AssertionError(old)
    file.write_text(text.replace(old, new))


def fault_probe(destination):
    # Affect only private compiler inputs. The same build function still
    # checks shader entries, archives, permitted frameworks and AArch64.
    copy = destination / 'src'
    shutil.copytree(TOOL, copy)
    loader = runpy.run_path(str(TOOL / 'build.py'))
    build = loader['build_executable']
    build.__globals__['HERE'] = copy
    metal = copy / 'TbFrameMetal27.m'
    replace_in(copy / 'TbFrame27.c', 'static const char *stopped;', '''static const char *stopped;
void test_stop(void) { stopped = "timeout"; }''')
    replace_in(metal, 'static bool ready;', '''static bool ready;
extern void test_stop(void);
static unsigned passID, fault;
''')
    replace_in(metal, 'if (!align || Row % align)', '''fault = atoi(getenv("FRAME_TEST_FAULT"));
    if (fault == 1 || !align || Row % align)''')
    replace_in(metal, 'if (!target || target.buffer != result',
               'if (fault == 2) target = nil;\n    if (!target || target.buffer != result')
    replace_in(metal, 'target.bufferBytesPerRow != Row',
               'target.bufferBytesPerRow != Row + (fault == 3)')
    replace_in(metal, 'const uint64_t begin = micros();', '''++passID;
    if (fault == 4) rgba = result.contents;
    if (fault == 5) info->deadline_us = 0;
    const uint64_t begin = micros();''')
    replace_in(metal, '[render drawPrimitives:', 'if (fault != 6) [render drawPrimitives:')
    replace_in(metal, 'METAL_STEP(7, "status");', '''METAL_STEP(7, "status");
    if (fault == 7) { test_stop(); return fail("gate"); }
    if (fault == 8) end = micros() + 30000;''')
    replace_in(metal, 'MTLCommandBufferStatus status = cb.status;', '''MTLCommandBufferStatus status = cb.status;
        if (fault == 8) status = MTLCommandBufferStatusScheduled;
        if (fault == 9) status = MTLCommandBufferStatusError;''')
    replace_in(metal, 'info->pixels = pixels;', '''if (fault == 10 && passID == 4) ((uint8_t *)sentinel)[Plane - 1] ^= 1;
    if (fault == 11 && passID == 5) ((uint8_t *)sentinel)[0] ^= 1;
    info->pixels = pixels;''')
    return build, loader['fixtures']


class Options(unittest.TestCase):
    def test_closed_dependencies(self):
        build = runpy.run_path(str(TOOL / 'build.py'))['build_executable']
        for key in FLAGS.keys() - {'linear_target'}:
            with self.subTest(key=key), self.assertRaises(ValueError):
                build(None, host=True, **(FLAGS | {key: False}))
        for value in (None, 0, 1, "yes"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build(None, host=True, **(FLAGS | {'linear_target': value}))
        bad = subprocess.run([sys.executable, '-B', TOOL / 'build.py', '--host', '--linear-target',
                              '--output', 'unused'], capture_output=True, timeout=5)
        self.assertEqual(bad.returncode, 2)
        self.assertIn(b'--linear-target requires --frame-reorder', bad.stderr)


@unittest.skipUnless(MAC and (LAB / 'receipt.json').exists(), 'Mac Metal and verified host NEON cache required')
class LinearTarget(unittest.TestCase):
    def host(self, exe, fault=0):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        env['FRAME_TEST_FAULT'] = str(fault)
        proc = subprocess.run([exe, '--host-test'], capture_output=True, env=env, timeout=12)
        # Keep the complete bounded report, including version, status and failed stage.
        self.assertEqual(proc.returncode, int(bool(fault)), (proc.stderr, proc.stdout[:4096]))
        self.assertLessEqual(len(proc.stdout), 4096)
        report = WIRE['_parse_stream'](proc.stdout, host=True)
        self.assertEqual(report['ok'], not fault)
        self.assertEqual(report['stripes'], 4)
        if report['version'] == 26:
            lines = proc.stdout.splitlines(keepends=True)
            parse = WIRE['_parse_stream']
            prefix = b''.join(lines[:-1])
            short = parse(prefix, host=True)
            self.assertEqual((short['ok'], short['status'], short['version']), (False, 'interrupted', 26))
            with self.assertRaises(ValueError):
                parse(lines[0].replace(b'"v":26', b'"v":25') + b''.join(lines[1:]), host=True)
            if fault == 9:
                # A v25 driver can fail in the blit stage. A v26 driver cannot.
                data = proc.stdout.replace(b'"stage":"driver"', b'"stage":"blit"')
                with self.assertRaises(ValueError):
                    parse(data, host=True)
                v25 = data.replace(b'"v":26', b'"v":25').replace(b'"version":26', b'"version":25')
                self.assertEqual(parse(v25, host=True)['stage'], 'blit')
        return report

    def test_same_abi_separate_versions(self):
        build = runpy.run_path(str(TOOL / 'build.py'))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name, raw in build['fixtures'](motion=True, reorder=True).items():
                (work / name).write_bytes(raw)
            for linear in (False, True):
                exe = build['build_executable'](work / 'app', host=True, **(FLAGS | {'linear_target': linear}))
                r = self.host(exe)
                self.assertEqual(r['version'], 26 if linear else 25)
                self.assertLess(r['elapsed_us'], 6000000)
                for row in r['clips']:
                    self.assertEqual((row['drawn'], row['commands'], row['checked']), (30, 120, 110592000))
                    self.assertEqual(row['source_crc32'], row['output_crc32'])
                    self.assertEqual((row['submitted'], row['b_frames'], row['eof']), (31, 14, True))

    def test_faults_never_publish_partial_stripes(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            build, fixtures = fault_probe(work)
            exe = build(work / 'app', host=True, **FLAGS)
            for name, raw in fixtures(motion=True, reorder=True).items():
                (work / name).write_bytes(raw)
            self.host(exe)  # Prove that injecting dormant probes left this path operational.
            expect = {
                1: ('metal', 'target'), 2: ('metal', 'target'), 3: ('metal', 'target'),
                4: ('metal', 'upload'), 5: ('metal', 'timeout'), 6: ('readback', 'ok'),
                7: ('timeout', 'gate'), 8: ('metal', 'timeout'), 9: ('metal', 'driver'),
                10: ('readback', 'ok'), 11: ('readback', 'ok'),
            }
            for case, expected in expect.items():
                with self.subTest(case=case):
                    r = self.host(exe, case)
                    self.assertEqual((r['status'], r['stage']), expected)
                    first, second = r['clips']
                    n = int(case == 11)
                    self.assertEqual((first['drawn'], first['commands'], first['checked']), (n, 4*n, 3686400*n))
                    self.assertEqual(second['stage'], 'skipped')


if __name__ == '__main__':
    unittest.main()
