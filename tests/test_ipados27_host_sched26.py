# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline SNS3 tests using synthetic data and the mocked 6784-byte capture."""
import copy
import json
from pathlib import Path
import runpy
import struct
import sys
import unittest
from unittest import mock
import zlib

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / 'scripts'))
import tb321fu_ipados27_host_sched as sched
import tb321fu_ipados27_live as live
import tb321fu_ipados27_sensor_stats as sensor
from tb321fu_ipados27_results import summarize

SNS2 = runpy.run_path(str(TESTS / 'test_ipados27_host_vm26.py'))
snapshot = SNS2['snapshot']
OPTIONS = dict(host_vm=True, host_sched=True)
TIMES = tuple(range(30, 95, 5))
MAX = (1 << 32) - 1


def zero(*indexes):
    return {f'w{i}': 0 for i in indexes}


NO_PSET = dict(w49=5, **zero(*range(50, 54)))
NO_EXPIRED = dict(w21=5, **zero(47, 48, *range(54, 62)))
NO_VM = dict(w20=5, **zero(19, *range(22, 47)))


def update(source, **changes):
    b = bytearray(source)
    for key, n in changes.items():
        struct.pack_into('<I', b, 4*int(key[1:]), n)
    struct.pack_into('<I', b, 252, zlib.crc32(b[:252]))
    return bytes(b)


def frame(primary, **changes):
    t, = struct.unpack_from('<I', primary, 8)
    b = bytearray(SNS2['frame'](primary))
    b[:8] = b'TBG2SNS3'
    struct.pack_into('<5I4Q', b, 49*4, 0, 500-t, 800+t, 2412-t, 6000+t,
                     2**33+3*t, 2**35+t, 0, 5*t)
    return update(b, **changes)


def row(t, **changes):
    raw = snapshot(t)
    return sensor.decode(frame(raw, **changes), raw, **OPTIONS)


def collect(**changes):
    rows = [row(t, **(changes if t == 35 else {})) for t in TIMES]
    return sensor.summaries(rows, 95, **OPTIONS)


class SchedChecks(unittest.TestCase):
    def test_three_versions_crc_binding_and_reserves(self):
        raw = snapshot(30)
        modes = ({}, {'host_vm':True}, OPTIONS)
        packets = (SNS2['fixture']['counts'](raw), SNS2['frame'](raw), frame(raw))
        for i, packet in enumerate(packets):
            for j, mode in enumerate(modes):
                if i == j:
                    self.assertEqual(sensor.decode(packet, raw, **mode)['t'], 30)
                else:
                    with self.assertRaises(ValueError):
                        sensor.decode(packet, raw, **mode)
        for packet, mode, start in zip(packets[:2], modes[:2], (17, 49)):
            for i in range(start, 62):
                with self.assertRaises(ValueError):
                    sensor.decode(update(packet, **{f'w{i}':1}), raw, **mode)
        packet = packets[2]
        for i in range(256):
            bad = bytearray(packet)
            bad[i] ^= 1
            for candidate in (bytes(bad), packet[:i]):
                with self.assertRaises(ValueError):
                    sensor.decode(candidate, raw, **OPTIONS)
        for bad in (packet + b'\0', frame(snapshot(35)), update(packet, w3=3),
                    update(packet, w62=0), update(packet, w2=32), update(packet, w4=5)):
            with self.assertRaises(ValueError):
                sensor.decode(bad, raw, **OPTIONS)
        for bad in (dict(host_sched=True), dict(host_vm=1, host_sched=True),
                    dict(host_vm=True, host_sched=1), dict(host_vm=True, host_sched=None)):
            with self.assertRaises(ValueError):
                sensor.decode(packet, raw, **bad)
            with self.assertRaises(ValueError):
                sensor.summaries([], 95, **bad)

    def test_masks_and_bounded_types(self):
        for k in range(50,54):
            for value in ((0, 1 << 31, MAX) if k < 52 else (1 << 31, MAX)):
                with self.assertRaises(ValueError):
                    row(30, **{f'w{k}':value})
        edge = row(30, w50=1, w51=(1<<31)-1, w52=0, w53=(1<<31)-1,
                   w54=MAX, w55=MAX, w56=0, w57=0)['host_sched']
        self.assertEqual(edge['wakeups']['task_interrupt_wakeups'], (1 << 64)-1)
        self.assertEqual(edge['wakeups']['task_platform_idle_wakeups'], 0)
        self.assertEqual(edge['load_average'], 0)
        for flags, slots in ((NO_PSET, range(50,54)), (NO_EXPIRED, (47,48,*range(54,62))),
                             (NO_VM, (19,*range(22,47)))):
            for k in slots:
                with self.assertRaises(ValueError):
                    row(35, **(flags | {f'w{k}':1}))
        # Negative Mach/MIG status codes are reported as unsigned bit patterns.
        point = row(30, **(NO_PSET | NO_EXPIRED | dict(w49=MAX, w21=MAX)))['host_sched']
        self.assertEqual(point['pset_status'], MAX)
        self.assertEqual(point['expired_status'], MAX)
        self.assertNotIn('task_count', point)
        self.assertNotIn('wakeups', point)

    def test_changes_and_deltas(self):
        fields = collect()
        host = fields['host_sched']
        self.assertTrue(all(section['complete'] for section in fields.values()))
        self.assertEqual(host['samples_s'], list(TIMES))
        self.assertEqual(host['missing_s'], [])
        self.assertEqual(host['failed_s'], [])
        self.assertEqual(host['observations'][0]['wakeups']['task_platform_idle_wakeups'], 2**35+30)
        i = host['intervals'][0]
        self.assertEqual(i['change'], dict(task_count=-5, thread_count=5, load_average=-5, mach_factor=5))
        self.assertEqual(i['delta'], dict(task_interrupt_wakeups=15, task_platform_idle_wakeups=5,
                                          task_timer_wakeups_bin_1=0, task_timer_wakeups_bin_2=25))
        self.assertEqual(i['elapsed_ms'], 5000)
        legacy = sensor.summaries([SNS2['row'](t) for t in TIMES], 95, host_vm=True)
        for key in ('sensors','host_vm'):
            self.assertEqual(legacy[key], fields[key])
        self.assertEqual(sched.LOAD_SCALE, 1000)

    def test_independent_missing_fields(self):
        m = collect(**NO_PSET)
        self.assertTrue(m['host_vm']['complete'])
        self.assertTrue(m['sensors']['complete'])
        s = m['host_sched']
        self.assertFalse(s['complete'])
        self.assertEqual(s['failed_s'], [35])
        for i in s['intervals'][:2]:
            self.assertEqual(i['issues'], ['pset_unavailable'])
            self.assertNotIn('change', i)
            self.assertIn('delta', i)
        m = collect(**NO_EXPIRED)
        self.assertFalse(m['host_vm']['complete'])
        self.assertIn('pages', m['host_vm']['observations'][1])
        self.assertNotIn('expired_cpu_us', m['host_vm']['observations'][1])
        for i in m['host_sched']['intervals'][:2]:
            self.assertEqual(i['issues'], ['expired_unavailable'])
            self.assertNotIn('delta', i)
            self.assertIn('change', i)
        m = collect(**NO_VM)
        self.assertFalse(m['host_vm']['complete'])
        self.assertTrue(m['host_sched']['complete'])
        m = collect(w4=2, **zero(*range(5,17)))
        self.assertEqual(m['sensors']['missed_s'], [35])
        self.assertTrue(m['host_sched']['complete'] and m['host_vm']['complete'])
        m = collect(w47=1)
        self.assertTrue(m['host_sched']['complete'])
        self.assertFalse(m['host_vm']['complete'])

    def test_cumulative_regression_and_application_clock(self):
        for i in range(54,62,2):
            change = zero(i,i+1)
            if i == 58:
                change['w58'] = 1
            fields = collect(**change)
            self.assertTrue(fields['host_vm']['complete'])
            host = fields['host_sched']
            self.assertFalse(host['complete'])
            bad = next(k for k in host['intervals'] if 'wakeups_decreased' in k['issues'])
            self.assertNotIn('delta', bad)
            self.assertIn('change', bad)
        wrapped = sched.summarize([row(30,w17=2**32-2000),row(35,w17=3000)],95)
        self.assertEqual(wrapped['intervals'][0]['elapsed_ms'],5000)
        self.assertTrue(wrapped['intervals'][0]['comparable'])
        for second, issue in ((row(40),'missing_tick'), (row(35,w17=30234),'clock'),
                              (row(35,w17=30000),'clock'), (row(35,w18=95000001),'clock')):
            i = sched.summarize([row(30),second],95)['intervals'][0]
            self.assertIn(issue, i['issues'])
            self.assertNotIn('change', i)
            self.assertNotIn('delta', i)
        self.assertEqual(sched.summarize([],95)['missing_s'], list(TIMES))
        for rows in ([row(30),row(30)], [row(40),row(35)]):
            with self.assertRaises(ValueError):
                sched.summarize(rows,95)

    def test_invalid_json_types_and_mixed_groups(self):
        for field, wrong in (('start_ms',0), ('duration_us',1), ('expired_status',True),
                             ('pset_status',0.0), ('task_count',True), ('thread_count',0),
                             ('load_average',-1), ('mach_factor',2**31), ('unknown',0)):
            reading = row(30)
            reading['host_sched'][field] = wrong
            with self.assertRaises(ValueError):
                sensor.summaries([reading],95,**OPTIONS)
        for bad in (-1, 1 << 64, 1.0, False, None):
            reading = row(30)
            reading['host_sched']['wakeups'][sched.WAKEUPS[0]] = bad
            with self.assertRaises(ValueError):
                sensor.summaries([reading],95,**OPTIONS)
        for key, val in (('start_ms',False), ('expired_status',0.0), ('expired_cpu_us',True)):
            reading = row(30)
            reading['host_vm'][key] = val
            with self.assertRaises(ValueError):
                sensor.summaries([reading],95,**OPTIONS)
        for bad in (True,95.0,90,None):
            with self.assertRaises(ValueError):
                sensor.summaries([row(30)],bad,**OPTIONS)
        with self.assertRaises(ValueError):
            sensor.summaries([row(30), SNS2['row'](35)],95,**OPTIONS)
        with self.assertRaises(ValueError):
            sensor.summaries([row(30)],95,host_vm=True)


class SchedCapture(unittest.TestCase):
    def setUp(self):
        self.boot = SNS2['fixture']['StartupCapture']('test_complete_replay')
        self.boot.setUp()
        self.addCleanup(self.boot.doCleanups)
        self.root = self.boot.root
        self.boot.opts.update(OPTIONS)
        self.save('image', self.boot.opts)

    def save(self, name, value):
        (self.root / (name+'.json')).write_text(json.dumps(value))

    def capture(self, wire=frame):
        with mock.patch.dict(self.boot.capture.__globals__, counts=wire):
            return self.boot.capture()

    def test_complete_replay_and_strict_comparison(self):
        prior = self.capture()
        r = summarize(self.root)
        self.assertTrue(r['capture_and_probes_ok'])
        self.assertEqual(r['host_sched'], prior['host_sched'])
        for key in ('host_vm','host_sched'):
            self.assertNotIn(key, r['sensors']['observations'][0])
        self.assertNotIn('wakeups', r['host_vm']['observations'][0])
        for key in ('host_sched','host_vm','startup_stats','kernel_time','load_stats','sensor_stats'):
            self.save('image', self.boot.opts | {key:False})
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('image', self.boot.opts)
        for group, key, val in (('host_sched','pset_status',False), ('host_sched','task_count',495.0),
                                ('host_vm','expired_status',False), ('sensors','read_errno',False)):
            bad = copy.deepcopy(prior)
            bad[group]['observations'][0][key] = val
            self.save('live', bad)
            with self.assertRaises(ValueError):
                summarize(self.root)
        for bad in (-1, False, 1.0):
            self.save('live', dict(prior, read_diagnostics=dict(host_sched_changed=bad)))
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.save('live', dict(prior, read_diagnostics=dict(host_sched_changed=1)))
        self.assertFalse(summarize(self.root)['capture_and_probes_ok'])

    def test_independent_failure_keeps_sns2_and_cpu2(self):
        def wire(primary):
            t, = struct.unpack_from('<I', primary, 8)
            return frame(primary, **(NO_PSET if t == 35 else {}))
        self.capture(wire)
        r = summarize(self.root)
        self.assertFalse(r['capture_and_probes_ok'])
        self.assertEqual(r['host_sched']['failed_s'], [35])
        self.assertTrue(all(r[k]['complete'] for k in ('host_vm','sensors','load','startup')))
        self.assertEqual(len(r['samples_s']),18)

    def test_duplicate_tick_keeps_first_copy(self):
        seen = set()
        def wire(primary):
            t, = struct.unpack_from('<I', primary, 8)
            # The mocked stream requests one extra copy of the first tick.
            changed = t in seen
            seen.add(t)
            return frame(primary) if changed else frame(primary, w50=55)
        recorded = self.capture(wire)
        self.assertEqual(recorded['read_diagnostics']['host_sched_changed'],1)
        self.assertNotIn('host_vm_changed',recorded['read_diagnostics'])
        self.assertEqual(recorded['host_sched']['observations'][0]['task_count'],495)
        self.assertTrue(recorded['host_vm']['complete'])
        self.assertFalse(summarize(self.root)['capture_and_probes_ok'])

    def test_live_mode_requires_sns2(self):
        flags = dict(kernel_sha256='b'*64, audio_workers_disabled=True, muted_adsp=True,
                     early_telemetry=True, load_stats=True, sensor_stats=True, kernel_time=True,
                     startup_stats=True, host_vm=True, host_sched=True, addon_files=['wifi-bin/tb321fu-telemetry27'])
        args = 'autoreset=95 tb-g2=2 tb-fb=3 tb-live=1 audio=0 battery=1 adsp=2 tb-sn=1 tb-ld=1 tb-kt=1 tb-su=1'
        def parse(values):
            self.save('t_report', dict(values,variants=dict(live=dict(kernel_args=args))))
            return live.config(self.root / 't_live.img')
        with mock.patch.object(live, 'verify_live_image', return_value='a'*64):
            self.assertTrue(parse(flags)['host_sched'])
            self.assertNotIn('host_sched_on_tick', parse(flags))
            self.assertNotIn('host_sched_on_tick', parse(dict(flags, host_sched_on_tick=False)))
            self.assertIs(parse(dict(flags, host_sched_on_tick=True))['host_sched_on_tick'], True)
            self.assertNotIn('host_sched',parse(dict(flags,host_sched=False)))
            for bad in (dict(host_sched=0), dict(host_sched=1), dict(host_vm=False),
                        dict(host_sched_on_tick=1), dict(host_sched_on_tick=None),
                        dict(host_sched=False, host_sched_on_tick=True),
                        dict(muted_adsp=False), dict(startup_stats=False), dict(audio_workers_disabled=False)):
                with self.assertRaises(ValueError):
                    parse(flags | bad)


if __name__ == '__main__':
    unittest.main()
