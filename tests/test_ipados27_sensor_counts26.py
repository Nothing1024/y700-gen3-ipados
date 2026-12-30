# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Send synthetic SUM4 and count records through the real C and Python encoders."""
import errno
import json
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zlib

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import tb321fu_ipados27_live as live
from tb321fu_ipados27_results import summarize
from tb321fu_ipados27_sensor_stats import decode, summarize_counts

snapshot = runpy.run_path(str(TESTS / 'test_ipados27_results25.py'))['snapshot']


def counts(b, **changes):
    values = [0]*63
    values[:4] = struct.unpack('<4I', b'TBG2SNS1' + b[8:16])
    values[5:17] = [1, 2, 3, 4, 0, 31, 15, 0, 0, 0, 0, 1]
    values[62] = struct.unpack_from('<I', b, 252)[0]
    for key, value in changes.items():
        values[int(key[1:])] = value
    data = struct.pack('<63I', *values)
    return data + struct.pack('<I', zlib.crc32(data))


class CountChecks(unittest.TestCase):
    def test_crc_and_scoping(self):
        b = snapshot(85)
        raw = counts(b)
        self.assertEqual(decode(raw, b)['counts'], dict(als=1, accel=2, gyro=3, mag=4, hall=0))
        for bad in (raw[:-1], raw+b'\0', counts(b, w17=1), counts(b, w4=errno.ENOENT),
                    counts(b, w62=5), counts(b, w2=90), counts(b, w3=42), counts(b, w10=32),
                    counts(b, w10=2, w11=4), counts(b, w0=0)):
            with self.assertRaises(ValueError):
                decode(bad, b)
        for ix in range(256):
            bad = bytearray(raw)
            bad[ix] ^= 1
            with self.assertRaises(ValueError):
                decode(bytes(bad), b)
        with self.assertRaises(ValueError):
            decode(raw, snapshot(90))

    def test_summary_and_errors(self):
        first, end = snapshot(45), snapshot(90)
        good = decode(counts(first), first)
        last = decode(counts(end, w6=405), end)
        error = dict(t=85, read_errno=errno.ENOENT)
        r = summarize_counts([good, error, last], 95)
        self.assertTrue(r['complete'])
        self.assertEqual(r['delta'], dict(als=0, accel=403, gyro=0, mag=0, hall=0))
        self.assertNotIn('hall', r['queued'])
        self.assertEqual(r['missed_s'], [85])
        for rows in ([], [last], [good, error], [good, decode(counts(end, w6=1), end)]):
            self.assertFalse(summarize_counts(rows, 95)['complete'])
        with self.assertRaises(ValueError):
            summarize_counts([last, good], 95)

    def test_raw_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            def save(name, obj):
                (p / (name + '.json')).write_text(json.dumps(obj))
            save('image', dict(seconds=95, sensor_stats=True))
            for file in ('before', 'after'):
                save(file, dict(build='24A446', ok=True, sda17_header_matches_backup=True,
                                data=dict(generation=1, seed_identity_sha256='test', pages=45, present_pages=20)))
            rows, stats = [], []
            for t in (45, 85, 90):
                raw = snapshot(t)
                packet = counts(raw, w7=t)
                (p/f't{t:03}.bin').write_bytes(raw)
                (p/f'sns{t:03}.bin').write_bytes(packet)
                rows.append(live.DECODER['decode_live'](raw))
                stats.append(decode(packet, raw))
            save('live', dict(snapshots=rows, read_diagnostics={}, sensors=summarize_counts(stats, 95)))
            self.assertEqual(summarize(p)['sensors']['delta']['gyro'], 45)
            (p/'sns090.bin').write_bytes(counts(raw, w7=91))
            with self.assertRaisesRegex(ValueError, 'differ'):
                summarize(p)
            (p/'sns090.bin').unlink()
            with self.assertRaisesRegex(ValueError, 'differ'):
                summarize(p)

    def test_observer_accepts_same_interval_recovery_once(self):
        # First reader crosses a 5 s boundary. Retry from the same exact
        # SUM4, then duplicate that sample and advance to the last interval.
        a, b = snapshot(85), snapshot(90)
        miss = counts(a, w4=errno.EINTR, **{f'w{i}': 0 for i in range(5, 17)})
        frames = [a + miss, a + counts(a), a + counts(a, w5=8), b + counts(b, w6=14)]
        route = mock.Mock(phase=2, port=4)
        n = 0
        def seen(node):
            nonlocal n
            n += 1
            if n > len(frames):
                route.phase = -1
        route.seen.side_effect = seen
        options = dict(seconds=95, video=False, sensor_stats=True, perf=False)
        with (tempfile.TemporaryDirectory() as td,
              mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=frames) as receive,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'),
              mock.patch('builtins.print')):
            result = live.observe_once(route, options, Path(td), None)
            self.assertTrue(result['fresh'])
            self.assertEqual(result['sensors']['samples_s'], [85, 90])
            self.assertEqual(result['sensors']['delta']['accel'], 12)
            self.assertEqual((Path(td)/'sns085.bin').read_bytes(), counts(a))
            self.assertEqual(receive.call_args_list, [mock.call(route, 'snapshot_sensors')]*4)

    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_c_wire_format_and_transients(self):
        source = (ROOT / 'tools/tb321fu-telemetry27/telemetry.c').read_text()
        def part(begin, end):
            start = source.index(begin)
            return source[start:source.index(end, start)]
        unit = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <assert.h>
static int mode;
static uint32_t primary[64];
static int sysctlbyname(const char *name, void *dst, size_t *size, void *input, size_t len) {
    assert(strcmp(name, "kern.tb321fu.sensorcounts27")==0 && *size==60 && !input && !len);
    uint32_t words[15] = {primary[2],primary[3],primary[63],1,2,3,4,0,31,15,0,0,0,0,1};
    if (mode==1) { errno=ENOENT; return -1; }
    if (mode==2) *size-=4;
    if (mode==3) words[0]+=5;
    memcpy(dst,words,*size); return 0;
}
''' + part('struct snapshot {', 'struct early_history {') + part(
            'static uint32_t crc32_record', 'static int coherent') + part(
            'struct sensor_packet {', '\n#endif\n\n#if TB_LOAD_STATS') + r'''
int main(void) {
    struct snapshot sample;
    struct sensor_packet packet;
    assert(fread(&sample,1,sizeof sample,stdin)==sizeof sample);
    memcpy(primary,sample.words[0],sizeof primary);
    for (mode=0;mode<4;++mode) {
        add_sensor_counts(&packet,&sample);
        assert(fwrite(&packet,1,sizeof packet,stdout)==sizeof packet);
    }
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'counts'
            subprocess.run(['clang', '-x', 'c', '-std=c11', '-Wall', '-Werror', '-fsanitize=address,undefined',
                            '-o', exe, '-'], input=unit, text=True, check=True)
            b = snapshot(85)
            data = subprocess.check_output([exe], input=b, timeout=8)
            self.assertEqual(len(data), 4096)
            self.assertEqual(data[:1024], b + counts(b))
            for i, expected in enumerate((0, errno.ENOENT, errno.EMSGSIZE, errno.EINTR)):
                chunk = data[i*1024:(i+1)*1024]
                self.assertEqual(chunk[:768], b)
                row = decode(chunk[768:], b)
                self.assertEqual(row['read_errno'], expected)
                self.assertEqual('counts' in row, not expected)

    def test_image_mode(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            path = Path(tmp)/'s_live.img'
            report = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                          addon_files=['wifi-bin/tb321fu-telemetry27'])
            for flag, enabled, ok in [('', False, True), (' tb-sn=1', True, True),
                                      ('', True, False), (' tb-sn=1', False, False), (' tb-sn=1', 1, False)]:
                args = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2' + flag
                report.update(variants=dict(live=dict(kernel_args=args)), sensor_stats=enabled)
                (Path(tmp)/'s_report.json').write_text(json.dumps(report))
                if ok:
                    self.assertIs(live.config(path).get('sensor_stats', False), enabled)
                else:
                    with self.assertRaises(ValueError):
                        live.config(path)
