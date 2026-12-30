# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One triangle, thermal gates and a read-only, bounded Metal trace."""
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-draw27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
parse = runpy.run_path(str(TOOL / 'protocol.py'))['parse_draw']
builder = runpy.run_path(str(TOOL / 'build.py'))
NAMES = ('load device library vertex fragment pipeline queue target command render '
         'bind draw blit ready commit status').split()


def line(**changes):
    row = dict(platform='ipados', version=1, t=65, gpu_mc=79999, command=-1)
    return (json.dumps({**row, **changes}, separators=(',', ':')) + '\n').encode()


def step(name, at, command=-1, **changes):
    return line(stage=name, elapsed_us=at, command=command, **changes)


def finish(**changes):
    row = dict(status='ok', ok=True, command=4, error_code=0, init_us=135, compile_us=5,
               pipeline_us=9, commit_us=1030, checked=32768, mismatches=0, draw_errors=0, clear_errors=0)
    return line(**{**row, **changes})


def failed(name, **changes):
    row = dict(ok=False, status=name, command=-1, init_us=0, compile_us=0,
               pipeline_us=0, commit_us=0, checked=0)
    return finish(**{**row, **changes})


STEPS = [step(name, i * 10) for i, name in enumerate(NAMES)]
SUBMITTED = b''.join(STEPS)
PENDING = SUBMITTED + step('observed', 170, 2)
COMPLETE = PENDING + step('observed', 185, 3) + step('observed', 1165, 4)
READ = COMPLETE + step('error', 1166, 4) + step('readback', 1167, 4)


class DrawProtocol(unittest.TestCase):
    def test_offline_version_exclusive_per_stream(self):
        for version in (2, 3):
            offline = (READ + finish()).replace(b'"version":1', f'"version":{version}'.encode())
            self.assertTrue(parse(offline)['ok'])
            self.assertEqual(parse(offline)['version'], version)
            self.assertEqual(parse(step('load', 0, version=version))['status'], 'interrupted')
            self.assertEqual(parse(failed('thermal', gpu_mc=81000, version=version))['version'], version)
        for bad in (step('load', 0, version=4), step('load', 0, version=True),
                    step('load', 0, version=2) + step('device', 1, version=3),
                    step('load', 0, version=3) + step('device', 1, version=2),
                    STEPS[0] + step('device', 10, version=2),
                    STEPS[0] + failed('snapshot', t=0, gpu_mc=None, version=2),
                    READ + finish(version=2)):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_triple_requires_offline(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, 'requires offline'):
                builder['build'](temp, triple=True)
            self.assertFalse(list(Path(temp).iterdir()))

    def test_offline_compiler_failure_never_falls_back(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch('subprocess.run', side_effect=subprocess.CalledProcessError(1, 'metal')) as compiler:
                with self.assertRaises(subprocess.CalledProcessError):
                    builder['build'](temp, offline=True)
            self.assertEqual(compiler.call_count, 1)
            args = compiler.call_args.args[0]
            self.assertEqual(args[:6], ['xcrun', '--sdk', 'iphoneos', 'metal', '-target',
                                       'air64-apple-ios27.0'])
            self.assertIn(TOOL / 'Triangle27.metal', args)
            self.assertEqual(list((Path(temp) / 'bin').iterdir()), [])

    def test_success_prefix_and_fault(self):
        stream = READ + finish()
        self.assertLess(len(stream), 4096)
        self.assertTrue(parse(stream)['ok'])
        prefix = b''
        for part in READ.splitlines(keepends=True):
            prefix += part
            row = parse(prefix)
            self.assertEqual(row['status'], 'interrupted')
            self.assertFalse(row['ok'])
            self.assertEqual(row['stage'], json.loads(part)['stage'])
        self.assertEqual(parse(PENDING)['command'], 2)
        self.assertEqual(parse(PENDING + b'{"fault":"SIGBUS","image":"native"}\n')['status'], 'fault')

    def test_compiler_pipeline_status_and_pixel_failures(self):
        for name in ('library', 'pipeline'):
            prefix = b''.join(STEPS[:NAMES.index(name)+1])
            row = parse(prefix + failed(name, init_us=120, error_code=-5))
            self.assertEqual((row['stage'], row['status'], row['error_code']), (name, name, -5))
        error = PENDING + step('observed', 178, 5) + step('error', 179, 5)
        self.assertEqual(parse(error + failed('driver', command=5, error_code=-7,
                                             init_us=135, commit_us=39))['command'], 5)
        slow = PENDING + failed('timeout', command=2, init_us=135, commit_us=2500015)
        self.assertEqual(parse(slow)['status'], 'timeout')
        for field in ('clear_errors', 'draw_errors'):
            row = parse(READ + finish(ok=False, status='verify', mismatches=8, **{field: 8}))
            self.assertFalse(row['ok'])
            self.assertEqual(row[field], 8)

    def test_gates(self):
        self.assertEqual(parse(failed('thermal', gpu_mc=80000))['stage'], 'gate')
        self.assertEqual(parse(failed('snapshot', t=0, gpu_mc=None))['stage'], 'gate')
        for where in ('device', 'fragment', 'ready'):
            prefix = b''.join(STEPS[:NAMES.index(where)+1])
            self.assertEqual(parse(prefix + failed('thermal', t=70, gpu_mc=81000,
                                                   init_us=175))['stage'], where)
            self.assertEqual(parse(prefix + failed('snapshot', t=0, gpu_mc=None,
                                                   init_us=175))['stage'], where)
        next_sample = READ.replace(b'"t":65', b'"t":70') + finish(t=70)
        before = b''.join(STEPS[:2])
        self.assertTrue(parse(before + next_sample[len(before):])['ok'])

    def test_invalid_sequences_fields_and_bounds(self):
        for bad in (b'', b'{}\n', b'[' + b' ' * 4096 + b']\n', b'{"stage":"load"}\n',
                    READ + finish()[:-1], READ + finish() + finish(), READ + finish(ok=1),
                    STEPS[0].replace(b'"version":1', b'"version":1,"version":1'),
                    step('load', True), step('load', 0, platform='macos'), step('load', 0, t=61),
                    step('load', 0, gpu_mc=80000), step('load', 0, gpu_mc=-40001),
                    STEPS[0] + step('device', 10, t=70), STEPS[0] + step('device', 8, gpu_mc=79500),
                    STEPS[0] + failed('thermal'), STEPS[0] + failed('library', init_us=10),
                    SUBMITTED + step('observed', 0, 4), SUBMITTED + step('observed', 155, 1),
                    PENDING + step('observed', 180, 2), PENDING + step('error', 175, 2),
                    PENDING + step('readback', 180, 4), COMPLETE + step('observed', 1200, 5),
                    READ + finish(checked=0), READ + finish(mismatches=1), READ + finish(error_code=1),
                    READ + finish(init_us=180), READ + finish(commit_us=2500001), READ + finish(command=2),
                    READ + finish(compile_us=-1), READ + finish(draw_errors=8193, mismatches=8193),
                    READ + finish(ok=False, status='verify'), READ + finish(extra='abc'),
                    PENDING + b'{"fault":"not-sent","image":"metal"}\n',
                    PENDING + b'{"fault":"SIGTRAP","image":"native","details":"abc"}\n'):
            with self.subTest(tail=bad[-90:]), self.assertRaises(ValueError):
                parse(bad)


@unittest.skipUnless(sys.platform == 'darwin', 'Apple SDK and macOS controls')
class Native(unittest.TestCase):
    def require_toolchain(self):
        if subprocess.run(['xcrun', '--sdk', 'iphoneos', '--find', 'metallib'],
                          capture_output=True, env=ENV, timeout=10).returncode:
            self.skipTest('Xcode Metal toolchain not available')

    def test_offline_build_and_draw(self):
        self.require_toolchain()
        with tempfile.TemporaryDirectory() as temp:
            path = builder['build'](temp, offline=True)
            data = path.read_bytes()
            self.assertEqual(data.count(b'MTLB'), 1)
            start = data.index(b'MTLB')
            length = struct.unpack_from('<Q', data, start + 16)[0]
            lib = data[start:start+length]
            self.assertEqual(len(lib), length)
            self.assertIn(b'tb_vertex\0TYPE\x01\x00\x00', lib)
            self.assertIn(b'tb_fragment\0TYPE\x01\x00\x01', lib)
            self.assertIn(b'newLibraryWithData:error:', data)
            self.assertNotIn(b'drawIndexedPrimitives:', data)
            self.assertNotIn(b'newLibraryWithSource:options:error:', data)
            self.assertNotIn(b'#include <metal_stdlib>', data)
            self.assertEqual(list(path.parent.iterdir()), [path])
        self.check_host_draw(offline=True)

    def test_triple_build_and_draw(self):
        self.require_toolchain()
        with tempfile.TemporaryDirectory() as temp:
            path = builder['build'](temp, offline=True, triple=True)
            data = path.read_bytes()
            self.assertEqual(struct.unpack_from('<3I', data)[2] & 0xffffff, 2)
            self.assertIn(b'newLibraryWithData:error:', data)
            self.assertNotIn(b'newLibraryWithSource:options:error:', data)
            self.assertIn(b'drawPrimitives:vertexStart:vertexCount:', data)
            self.assertIn(b'drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:', data)
            self.assertEqual(list(path.parent.iterdir()), [path])
        self.check_host_draw(offline=True, triple=True)

    def test_triple_each_draw_is_required(self):
        self.require_toolchain()
        # Omit one draw in turn in a private host-only source copy. The
        # unmodified verifier must detect every omitted strip individually.
        source = (TOOL / 'TbDraw27.m').read_text()
        left = source.index('[render drawPrimitives:')
        middle = source.index('[render drawIndexedPrimitives:')
        right = source.rindex('[render drawPrimitives:')
        self.assertLess(left, middle)
        self.assertLess(middle, right)
        with tempfile.TemporaryDirectory() as temp:
            here = Path(temp)
            (here / 'Triangle27.metal').write_bytes((TOOL / 'Triangle27.metal').read_bytes())
            with patch.dict(builder['build_executable'].__globals__, {'HERE': here}):
                for pos, errors in ((left, 1024), (middle, 1280), (right, 1792)):
                    changed = source[:pos] + source[source.index('];', pos) + 2:]
                    (here / 'TbDraw27.m').write_text(changed)
                    with self.subTest(missing=pos):
                        self.check_host_draw(offline=True, triple=True, errors=errors)

    def test_arm64e_signature_and_imports(self):
        with tempfile.TemporaryDirectory() as temp:
            path = builder['build'](Path(temp))
            self.assertEqual(path, Path(temp) / 'bin/tb321fu-draw27')
            self.assertIn((TOOL / 'Triangle27.metal').read_bytes(), path.read_bytes())
            self.assertNotIn(b'newLibraryWithData:error:', path.read_bytes())
            magic, cpu, subtype = struct.unpack_from('<3I', path.read_bytes())
            self.assertEqual((magic, cpu, subtype & 0xffffff), (0xfeedfacf, 0x100000c, 2))
            imports = set(subprocess.check_output(['nm', '-uj', path], text=True, env=ENV).split())
            self.assertTrue({'_sysctlbyname', '_send', '_bind', '_accept', '_listen', '_alarm'} <= imports)
            self.assertFalse({'_recv', '_connect', '_system', '_execve', '_posix_spawn', '_open',
                              '_MTLCreateSystemDefaultDevice', '_setenv'} & imports)

    def test_time_temperature_and_all_pixels(self):
        src = (TOOL / 'TbDraw27.m').read_text()
        snippet = r'''
#include <assert.h>
#include "Thermal27.h"
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
static uint64_t us;
static struct TbSample snapshot;
static unsigned step, speed = 100, cpu = 62000, alarmed;
#define usleep tb_test_advance
static void tb_test_advance(unsigned n) {
    us += n;
    if (!step) return;
    snapshot.t += step;
    snapshot.elapsed += 1000 * step;
    ++snapshot.samples;
}
static uint64_t now_us(void) { return us; }
static int sysctlbyname(const char *key, void *data, size_t *len, void *write, size_t n) {
    assert(!strcmp(key,"kern.tb321fu.snapshot27") && *len == 768 && !write && !n);
    uint32_t (*rows)[64] = data;
    memset(data, 0, *len);
    const char *tags[] = {"TBG2SUM4","TBG2AUX5","TBG2RAD1"};
    rows[0][5] = snapshot.t / 5;
    rows[0][34] = 3; rows[0][35] = cpu; rows[0][36] = snapshot.gpu;
    rows[1][48] = 2; rows[1][49] = snapshot.samples; rows[1][50] = alarmed;
    rows[1][51] = snapshot.critical; rows[1][52] = speed;
    for (int i=0; i<3; ++i) {
        memcpy(rows[i],tags[i],8);
        rows[i][2]=snapshot.t; rows[i][3]=snapshot.elapsed;
        if (i) rows[i][62]=rows[0][63];
        rows[i][63]=crc32(0,(const Bytef *)rows[i],252);
    }
    return 0;
}
#include "MetalWindow27.h"
@RESULT@
@RECORD@
@RECHECK@
enum { Width=128, Height=64, Row=4*Width, Plane=Row*Height };
@VERIFY@
int main(void) {
    struct Result r = {0};
    step = 5;
    snapshot = (struct TbSample){35,35000,1,79999,false};
    assert(!qualify(&r) && r.t == 45);
    r = (struct Result){0};
    snapshot = (struct TbSample){40,40000,1,80000,false};
    assert(!strcmp(qualify(&r), "thermal") && r.t == 55);
    r = (struct Result){0};
    snapshot = (struct TbSample){55,55000,1,58000,false};
    assert(!strcmp(qualify(&r), "snapshot") && r.t == 0);
    step = 10;
    snapshot = (struct TbSample){35,35000,1,58000,false};
    assert(!strcmp(qualify(&r), "snapshot") && r.t == 0);
    step = 0;
    us = 0;
    snapshot = (struct TbSample){40,40000,1,58000,false};
    assert(!strcmp(qualify(&r), "snapshot") && us == 20000000);
    step = 5;
    us = 0;
    struct TbSample initial = {40,40000,1,79999,false};
    snapshot = initial;
    assert(!qualify(&r) && r.t == 45);
    const uint64_t observed = us;
    us = observed + 5000000;
    assert(!recheck(&r));
    ++us;
    assert(!strcmp(recheck(&r), "snapshot") && r.t == 0);
    for (unsigned test=0; test<8; ++test) {
        r=(struct Result){0};
        snapshot = initial;
        speed = 100; cpu = 62000; alarmed = 0;
        assert(!qualify(&r) && r.t == 45);
        snapshot = (struct TbSample){50,50000,3,62000,false};
        switch (test) {
          case 0: snapshot.gpu=80000; break;
          case 1: snapshot.critical=true; break;
          case 2: cpu=80000; break;
          case 3: speed=99; break;
          case 4: alarmed=1; break;
          case 5: snapshot.samples=2; break;
          case 6: snapshot=(struct TbSample){60,60000,4,62000,false}; break;
          case 7: assert(!recheck(&r) && r.t==50);
                  snapshot=(struct TbSample){55,55000,4,62000,false};
                  assert(!recheck(&r) && r.t==55);
                  snapshot=(struct TbSample){60,60000,5,62000,false}; break;
        }
        assert(!strcmp(recheck(&r),test<5 ? "thermal" : "snapshot"));
    }

    uint8_t pixels[Plane];
    for (unsigned y=0;y<64;++y) for (unsigned x=0;x<128;++x) {
        bool green = x>=32 && x<96 && y>=16 && y<48;
        uint8_t color[] = {green ? 0 : 255, green ? 255 : 0, 0, 255};
        memcpy(&pixels[512*y+4*x],color,4);
    }
    verify(&r,pixels);
    assert(r.checked==32768 && !r.drawErrors && !r.clearErrors);
    pixels[16*512+32*4] ^= 1;
    pixels[47*512+96*4] ^= 1;
    verify(&r,pixels);
    assert(r.drawErrors==1 && r.clearErrors==1);
    r=(struct Result){0};
    memset(pixels,0x5a,sizeof pixels);
    verify(&r,pixels);
    assert(r.drawErrors==8192 && r.clearErrors==24576);
}
'''
        for key, start, stop in (('RESULT', 'struct Result {', 'static uint64_t now_us'),
                                 ('RECORD', 'static const char *gate_status', 'static const char *recheck'),
                                 ('RECHECK', 'static const char *recheck', 'static int observer'),
                                 ('VERIFY', 'static void verify', 'static int finish')):
            snippet = snippet.replace('@' + key + '@', src[src.index(start):src.index(stop)])
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / 'verify'
            subprocess.run(['clang', '-x', 'c', '-std=c11', '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-I', TOOL.parent / 'tb321fu-gpu27',
                            '-o', exe, '-', '-lz'], env=ENV, input=snippet, text=True, check=True)
            subprocess.run([exe], env=ENV, check=True, timeout=10)

    def test_host_draw(self):
        self.check_host_draw(offline=False)

    def check_host_draw(self, offline, triple=False, errors=0):
        with tempfile.TemporaryDirectory() as temp:
            exe = builder['build_executable'](Path(temp) / 'host', True, offline=offline, triple=triple)
            self.assertEqual(subprocess.run([exe, '--timed-probe'], env=ENV, timeout=5).returncode, 2)
            proc = subprocess.run([exe, '--host-test'], capture_output=True, env=ENV, timeout=12)
            lines = [json.loads(line) for line in proc.stdout.splitlines()]
            self.assertTrue(lines)
            if lines[-1].get('status') == 'device':
                self.skipTest('No host Metal device')
            self.assertEqual(proc.returncode, int(bool(errors)), proc.stdout)
            self.assertEqual(lines[-1]['platform'], 'macos')
            self.assertEqual(lines[-1]['version'], 3 if triple else 2 if offline else 1)
            self.assertEqual(lines[-1]['checked'], 32768)
            self.assertEqual(lines[-1]['status'], 'verify' if errors else 'ok')
            self.assertEqual(lines[-1]['clear_errors'], 0)
            self.assertEqual(lines[-1]['draw_errors'], errors)
            self.assertEqual(lines[-1]['mismatches'], errors)
            # Only a test fixture supplies the missing board temperature.
            fixture = b''.join(line(**{**row, 'platform': 'ipados', 't': 65, 'gpu_mc': 77000})
                               for row in lines)
            self.assertEqual(parse(fixture)['ok'], errors == 0)
            with self.assertRaises(ValueError):
                parse(proc.stdout)


if __name__ == '__main__':
    unittest.main()
