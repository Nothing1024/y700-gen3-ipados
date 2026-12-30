# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the CPU1 prefix at both ends and through the complete reader."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import tb321fu_ipados27_gate2 as gate
import tb321fu_ipados27_live as live
import tb321fu_ipados27_load_history as history
from tb321fu_ipados27_results import summarize

CPU = runpy.run_path(str(TESTS / 'test_ipados27_load_stats26.py'))
counts = runpy.run_path(str(TESTS / 'test_ipados27_sensor_counts26.py'))['counts']
packet, triple = CPU['packet'], CPU['triple']


class LoadHistoryTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_c_prefix_publishes_complete_rows(self):
        code = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"
static struct tb_load_history h;
int main(void) {
    uint32_t buf[18 * 48], sum[64];
    assert(!tb_load_prefix(&h, buf));
    for (unsigned j = 1; j <= 18; ++j) {
        assert(fread(sum, 1, 256, stdin) == 256);
        uint32_t *r = tb_load_begin(&h, sum, 1);
        assert(r && r[2] == 5*j);
        tb_load_core(r, 8, 1, 1, 1, 1);
        tb_load_core(r, 0, (uint64_t)UINT32_MAX + 1, 1, 1, 1);
        assert(r[4] == 0 && !r[8]);
        for (unsigned i=0; i<8; i++)
            tb_load_core(r, i, sum[3]*200, sum[3]*100, sum[3]*700, (i+1)*sum[3]);
        r[6] = 63;
        for (unsigned i=0; i<6; i++) r[40+i] = (i+1)*sum[3];
        if (j > 1) {
            memset(buf, 0xfa, sizeof buf);
            assert(tb_load_prefix(&h, buf) == j-1);
            for (unsigned k=(j-1)*48; k<18*48; ++k) assert(!buf[k]);
        }
        tb_load_commit(&h, r);
        assert(!tb_load_begin(&h, sum, 1));
    }
    for (unsigned i=0; i<=100; i++) {
        sum[2] = i;
        assert(!tb_load_begin(&h, sum, 1));
    }
    assert(tb_load_prefix(&h, buf) == 18);
    return fwrite(buf, 1, sizeof buf, stdout) != sizeof buf;
}
'''
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'load'
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-I', ROOT / 'package',
                            '-x', 'c', '-', '-o', exe], input=code, text=True, check=True)
            anchors = [triple(t) for t in range(5, 91, 5)]
            got = subprocess.check_output([exe], input=b''.join(s[:256] for s in anchors), timeout=12)
            self.assertEqual(got, b''.join(packet(s) for s in anchors))

    def test_append_only_and_unpaired_slots(self):
        a, b = triple(85), triple(90)
        both = bytes(16*192) + packet(a) + packet(b)
        first = history.merge(history.EMPTY, both, 85)
        self.assertEqual(first, both[:-192] + bytes(192))
        self.assertEqual(history.merge(first, history.EMPTY, 90), first)
        self.assertEqual(history.merge(first, both, 90), both)
        for bad in (both[:-1], both + b'\0', both[:-1] + bytes([both[-1] ^ 1]),
                    both[:-192] + packet(a), bytes(16*192) + packet(a, cores=1) + packet(b)):
            with self.assertRaises(ValueError):
                history.merge(first, bad, 90)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / 't085.bin').write_bytes(a)
            result = history.summarize(both, p, 95)
            self.assertEqual(result['unbound_s'], [90])
            self.assertFalse(result['complete'])
            (p / 't090.bin').write_bytes(triple(90, 90500))
            with self.assertRaises(ValueError):
                history.summarize(both, p, 95)

    def test_replay_interrupted_read_preserves_prefix(self):
        a, b = triple(85), triple(90)
        both = bytes(16*192) + packet(a) + packet(b)
        route = mock.Mock(phase=2, port=4)
        options = dict(seconds=95, sensor_stats=True, load_stats=True, video=False, perf=False)
        frames = [a + counts(a) + history.EMPTY, a + counts(a) + both, KeyboardInterrupt()]
        with (tempfile.TemporaryDirectory() as td, mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=frames),
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            p = Path(td)
            with self.assertRaises(KeyboardInterrupt):
                live.observe_once(route, options, p, None)
            self.assertFalse((p / 'live.json').exists())
            first = history.merge(history.EMPTY, both, 85)
            self.assertEqual((p / 'load_history.bin').read_bytes(), first)
            partial = history.inspect_prefix(p)
            self.assertEqual(partial['samples_s'], [85])
            self.assertFalse(partial['complete'])
            self.assertEqual(partial['missing_s'][-1], 90)
            with mock.patch.object(Path, 'replace', side_effect=OSError('interrupted commit')):
                with self.assertRaises(OSError):
                    history.checkpoint(p, both)
            self.assertEqual((p / 'load_history.bin').read_bytes(), first)
            self.assertEqual(list(p.glob('*.part')), [])
            history.checkpoint(p, both)
            self.assertEqual(history.inspect_prefix(p)['unbound_s'], [90])
            (p / 't090.bin').write_bytes(b)
            self.assertFalse(history.inspect_prefix(p)['complete'])
            with self.assertRaises(ValueError):
                history.checkpoint(p, b'bad')
            self.assertEqual((p / 'load_history.bin').read_bytes(), both)

    def test_replay_after_transient(self):
        a, b = triple(85), triple(90)
        both = bytes(16*192) + packet(a) + packet(b)
        frames = [a + counts(a) + history.EMPTY, a + counts(a) + both, b + counts(b) + both]
        route = mock.Mock(phase=2, port=4)
        n = 0
        def seen(node):
            nonlocal n
            n += 1
            if n > len(frames):
                route.phase = -1
        route.seen.side_effect = seen
        options = dict(seconds=95, sensor_stats=True, load_stats=True, video=False, perf=False)
        with (tempfile.TemporaryDirectory() as td, mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=frames) as receive,
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            p = Path(td)
            for name in ('before', 'after'):
                (p / (name + '.json')).write_text(json.dumps(dict(build='24A446', ok=True,
                    sda17_header_matches_backup=True, data=dict(generation=1, seed_identity_sha256='test',
                                                               pages=45, present_pages=20))))
            (p / 'image.json').write_text(json.dumps(options))
            result = live.observe_once(route, options, p, None)
            self.assertTrue(result['load']['complete'])
            self.assertEqual(receive.call_args_list, [mock.call(route, 'snapshot_load')]*3)
            self.assertEqual(summarize(p)['load'], result['load'])
            (p / 'load_history.bin').write_bytes(history.EMPTY)
            with self.assertRaisesRegex(ValueError, 'differ'):
                summarize(p)
            (p / 'load_history.bin').unlink()
            with self.assertRaisesRegex(ValueError, 'Missing'):
                summarize(p)

    def test_modes_and_version(self):
        with self.assertRaises(ValueError):
            gate.validate_extra(['tb-ld=1'])
        with tempfile.TemporaryDirectory() as td, mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            path = Path(td)/'t_live.img'
            report = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                          early_telemetry=True, load_stats=True, sensor_stats=True,
                          addon_files=['wifi-bin/tb321fu-telemetry27'])
            args = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 tb-sn=1 tb-ld=1'
            report['variants'] = dict(live=dict(kernel_args=args))
            for change in ({}, dict(early_telemetry=False), dict(load_stats=1),
                           dict(load_stats=False), dict(sensor_stats=False), dict(app_phases=True)):
                (Path(td)/'t_report.json').write_text(json.dumps({**report, **change}))
                if change:
                    with self.assertRaises(ValueError):
                        live.config(path)
                else:
                    self.assertTrue(live.config(path)['load_stats'])
        for version in range(4, 11):
            for targeted in range(4, 11):
                opts = dict(seconds=95, app_media=True, app_suite=targeted >= 5, app_phases=targeted >= 6,
                            app_mtu=targeted >= 7, app_text_steps=targeted >= 8, app_pcm=targeted >= 9,
                            app_rate=targeted == 10)
                row = dict(t=45, version=version)
                if targeted == version:
                    live.check_probe_mode('app', row, opts)
                else:
                    with self.assertRaises(ValueError):
                        live.check_probe_mode('app', row, opts)
