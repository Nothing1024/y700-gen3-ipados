# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Optional kernel_task accounting over the existing fixed-size capture."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tb321fu_ipados27_gate2 as gate
import tb321fu_ipados27_live as live
import tb321fu_ipados27_load_history as history
from tb321fu_ipados27_results import summarize
from tb321fu_ipados27_load_stats import decode, summarize_load

cpu = runpy.run_path(str(ROOT / 'tests/test_ipados27_load_stats26.py'))
update, packet, triple = cpu['update'], cpu['packet'], cpu['triple']


def wire(t, us):
    return update(packet(triple(t)), {1: 0x32555043, 7: 0 if us is None else us + 1})


def observation(t, us):
    return decode(wire(t, us), triple(t), kernel_time=True)


class KernelTimeTests(unittest.TestCase):
    def test_retry_and_complete_capture(self):
        counts = runpy.run_path(str(ROOT / 'tests/test_ipados27_sensor_counts26.py'))['counts']
        route = mock.Mock(phase=2, port=4)
        options = dict(seconds=95, sensor_stats=True, load_stats=True, kernel_time=True,
                       video=False, perf=False)
        raw = b''.join(wire(t, 300000 * t) for t in range(5, 95, 5))
        frames = [triple(t) + counts(triple(t)) + raw for t in range(5, 95, 5)]
        frames.insert(0, frames[0][:1024] + history.EMPTY)
        def seen(node):
            if not frames:
                route.phase = -1
        route.seen.side_effect = seen
        with (tempfile.TemporaryDirectory() as td, mock.patch.object(live, 'records', return_value=[dict(locationID=4)]),
              mock.patch.object(live, 'get_payload', side_effect=lambda *_: frames.pop(0)),
              mock.patch.object(live.time, 'monotonic', side_effect=range(1000)),
              mock.patch.object(live.time, 'sleep'), mock.patch('builtins.print')):
            folder = Path(td)
            for name in ('before', 'after'):
                (folder / (name + '.json')).write_text(json.dumps(dict(build='24A446', ok=True,
                    sda17_header_matches_backup=True, data=dict(generation=1, seed_identity_sha256='test',
                                                               pages=45, present_pages=20))))
            image = folder / 'image.json'
            image.write_text(json.dumps(options))
            data = live.observe_once(route, options, folder, None)
            self.assertEqual((folder / 'load_history.bin').read_bytes(), raw)
            self.assertTrue(data['load']['complete'])
            self.assertEqual(summarize(folder)['load'], data['load'])
            self.assertFalse(history.inspect_prefix(folder)['complete'])
            image.write_text(json.dumps(dict(options, kernel_time=False)))
            with self.assertRaisesRegex(ValueError, 'CPU history slot'):
                summarize(folder)

    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_wire_sentinels(self):
        code = r'''
#include <assert.h>
#include "Tb321fuLoad27.h"
int main(void) {
    uint32_t r[48] = {};
    tb_load_kernel_task(r, 0); assert(r[1] == 0x32555043 && r[7] == 1);
    tb_load_kernel_task(r, UINT32_MAX - 1); assert(r[7] == UINT32_MAX);
    tb_load_kernel_task(r, UINT32_MAX); assert(!r[7]);
    tb_load_kernel_task(r, UINT64_MAX); assert(!r[7]);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'test'
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-x', 'c', '-',
                            '-I', ROOT / 'package', '-o', exe], input=code, text=True, check=True)
            subprocess.run([exe], check=True)

    def test_wire_mismatch_and_invalid_data(self):
        snap = triple(5)
        for us in (None, 0, 10, (1 << 32) - 2):
            self.assertEqual(observation(5, us)['kernel_task_us'], us)
            with self.assertRaises(ValueError):
                decode(wire(5, us), snap)
        with self.assertRaises(ValueError):
            decode(packet(snap), snap, kernel_time=True)
        first = observation(5, 0)
        for bad in (True, -1, 2**32 - 1, 2.5, '17'):
            with self.assertRaises(ValueError):
                summarize_load([dict(first, kernel_task_us=bad)], 95)
        with self.assertRaises(ValueError):
            summarize_load([first, decode(packet(triple(10)), triple(10))], 95)

    def test_intervals(self):
        first = observation(5, 50)
        for v, issue in ((None, 'missing'), (49, 'regression'), (12000051, 'exceeds_active')):
            result = summarize_load([first, observation(10, v)], 95)
            item = result['intervals'][0]
            self.assertEqual(item['kernel_task_issue'], issue)
            self.assertTrue(item['comparable'])
            self.assertNotIn('kernel_task_us', item)
            self.assertFalse(result['complete'])
        gap = summarize_load([first, observation(15, 90)], 95)['intervals'][0]
        self.assertFalse(gap['comparable'])
        self.assertNotIn('kernel_task_us', gap)
        result = summarize_load([observation(t, 300000 * t) for t in range(5, 91, 5)], 95)
        self.assertTrue(result['complete'])
        self.assertEqual(len(result['intervals']), 17)
        for item in result['intervals']:
            self.assertEqual(item['kernel_task_us'], 1500000)
            self.assertEqual(item['kernel_task_pct'], 12.5)
        self.assertFalse(summarize_load(result['observations'][1:], 95)['complete'])

    def test_prefix_and_selection(self):
        both = wire(5, 0) + wire(10, 3000) + bytes(16 * 192)
        first = history.merge(history.EMPTY, both, 5, kernel_time=True)
        self.assertEqual(first, wire(5, 0) + bytes(17 * 192))
        for bad in (both, first):
            with self.assertRaises(ValueError):
                history.merge(history.EMPTY, bad, 10)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            d = Path(td)
            for t in (5, 10):
                (d / f't{t:03}.bin').write_bytes(triple(t))
            history.checkpoint(d, both, kernel_time=True)
            with self.assertRaises(ValueError):
                history.inspect_prefix(d)
            (d / 'image.json').write_text(json.dumps(dict(kernel_time=True)))
            self.assertEqual(history.inspect_prefix(d)['intervals'][0]['kernel_task_us'], 3000)
            path = d / 't_live.img'
            base = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 tb-sn=1 tb-ld=1'
            report = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                          early_telemetry=True, load_stats=True, sensor_stats=True, kernel_time=True,
                          addon_files=['wifi-bin/tb321fu-telemetry27'])
            for args, change in ((base + ' tb-kt=1', {}), (base, {}), (base+' tb-kt=0', {}),
                                  (base+' tb-kt=1', dict(kernel_time=1)),
                                  (base+' tb-kt=1', dict(kernel_time=False)),
                                  (base.replace('tb-ld=1', 'tb-kt=1'), dict(load_stats=False))):
                (d/'t_report.json').write_text(json.dumps(dict(report, **change,
                                                              variants=dict(live=dict(kernel_args=args)))))
                if change or args != base + ' tb-kt=1':
                    with self.assertRaises(ValueError):
                        live.config(path)
                else:
                    self.assertTrue(live.config(path)['kernel_time'])

    def test_gate_requires_muted_load(self):
        with self.assertRaises(ValueError):
            gate.validate_extra(['tb-kt=1'])
        config = tomllib.loads((ROOT / 'board.toml').read_text())
        args = config['os_overrides']['ipados-27.0.1-24A446']['payload']['kernel_args']
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1, audio=0)
        args = [a for a in args if not a.startswith('autoreset=')] + features
        args += ['autoreset=95', 'tb-g2=2', 'tb-fb=3', 'tb-live=1', 'tb-sn=1', 'tb-ld=1', 'tb-kt=1']
        line = ' '.join(args)
        gate.validate_args(line, init=False, features=features, allow_audio=True)
        for token in ('tb-ld=1', 'tb-sn=1', 'tb-live=1', 'autoreset=95', 'tb-g2=2', 'tb-kt=1'):
            substitutes = ('tb-kt=0', 'tb-kt=2') if token == 'tb-kt=1' else ('',)
            for substitute in substitutes:
                with self.assertRaises(ValueError):
                    gate.validate_args(line.replace(token, substitute), init=False, features=features,
                                       allow_audio=True)
