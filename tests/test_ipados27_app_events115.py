# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic app v23 CPU-event and power records. No runtime queries."""
from pathlib import Path
import runpy
import unittest


V22 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_apng114.py')))
line = V22['line']
WIRE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27/protocol.py'))
parse_app, bind_power_state = WIRE['parse_app'], WIRE['bind_power_state']
FAILURES = ('host', 'query', 'shape', 'release', 'counter', 'clock', 'inactive')


def inactive(reason):
    return dict(V22['inactive'](reason), version=23, cpu_events=[None]*5)


def packet(stage='ok', *, index=2):
    """A full run, a missing or failed event at index, or a v22 work failure."""
    if stage in ('thermal', 'snapshot'):
        return inactive(stage)
    if stage in ('apng', 'storage', 'repeat'):
        row = V22['packet']('pixels' if stage == 'apng' else 'ok', read_only=stage == 'storage')
        if stage == 'repeat':
            row.update(late=None, status='repeat', ok=False, power_state=[None]*5)
        return dict(row, version=23, cpu_events=[None]*5)
    if (stage not in ('ok', 'missing', 'events', 'power_missing', *FAILURES) or
            not 0 <= index < 5 or index == 0 and stage in ('inactive', 'counter')):
        raise ValueError('Invalid synthetic stop')
    events = [['base', 10, 0, 0, 0, 0, 0]]
    events.extend(['ok', 10+i, 5000000, 8000+i, i*200, i*50, 1500] for i in range(1, 5))
    row = dict(V22['packet'](), version=23, cpu_events=events)
    if stage != 'ok':
        row.update(status='events', ok=False)
        events[index:] = [None]*(5-index)
        if stage in FAILURES:
            events[index] = [stage, 10, 0, 0, 0, 0, 0]
        if stage == 'power_missing':
            row['power_state'][index] = None
    return row


class AppEvents115(unittest.TestCase):
    def accept(self, row):
        self.assertEqual(parse_app(line(row)), row)

    def reject(self, row):
        with self.assertRaises(ValueError):
            parse_app(line(row))

    def test_valid_prefix_can_stop_once_without_losing_power(self):
        self.accept(packet())
        for i in range(5):
            for stage in ('missing', 'power_missing', *FAILURES):
                if i == 0 and stage in ('counter', 'inactive'):
                    continue
                row = packet(stage, index=i)
                self.accept(row)
                self.assertTrue(all(p is not None for p in row['power_state'][i+1:]))
                self.reject(dict(row, status='ok', ok=True))
                for j in range(i+1, 5):
                    for replacement in (packet()['cpu_events'][j], ['query', 1, 0, 0, 0, 0, 0]):
                        events = row['cpu_events'].copy()
                        events[j] = replacement
                        self.reject(dict(row, cpu_events=events))
                if stage in FAILURES:
                    row['power_state'][i] = None
                    self.reject(row)
            row = packet()
            row['power_state'][i] = None
            self.reject(row)
        all_missing = packet('events', index=0)
        self.accept(dict(all_missing, power_state=[None]*5))
        self.reject(dict(packet(), status='events', ok=False))

    def test_stage_position_and_no_invented_deltas(self):
        for i in range(5):
            for stage in ('host', 'query', 'shape', 'release', 'clock', 'counter', 'inactive',
                          'base', 'ok', 'budget', 'timeout', 'unavailable', 'error', ''):
                row = packet('missing', index=i)
                row['cpu_events'][i] = [stage, 1, 0, 0, 0, 0, 0]
                valid = (stage in FAILURES and (i or stage not in ('counter', 'inactive')) or
                         i == 0 and stage == 'base')
                (self.accept if valid else self.reject)(row)
                if valid:
                    for j in range(2, 7):
                        row['cpu_events'][i][j] = 1
                        self.reject(row)
                        row['cpu_events'][i][j] = 0
        no_base = packet()
        no_base['cpu_events'][0] = no_base['cpu_events'][1]
        self.reject(no_base)

    def test_shape_strict_integers_and_duplicate_fields(self):
        row = packet()
        self.reject({k: v for k, v in row.items() if k != 'cpu_events'})
        events = row['cpu_events']
        for bad in (None, True, 5, {}, '', [], events[:-1], events+[None]):
            self.reject(dict(row, cpu_events=bad))
        for i in range(5):
            point = events[i]
            for bad in (False, 'ok', [], {}, 0, point[:-1], point+[0]):
                events[i] = bad
                self.reject(row)
            events[i] = point
            for j in range(7):
                saved = point[j]
                for bad in (None, True, False, [], {}, -1, 1.0, '0'):
                    point[j] = bad
                    self.reject(row)
                point[j] = saved
        for bad in (dict(row, event=True), dict(row, version=23.0), dict(row, power_state=None)):
            self.reject(bad)
        data = line(row)
        self.assertEqual(parse_app(data.rjust(4095)), row)
        for bad in (data.rjust(4096), data.rjust(4097), data+data, data[:-1], data[:-1]+b'\r\n',
                    data.replace(b'"cpu_events":', b'"cpu_events":null,"cpu_events":'),
                    data.replace(b'"power_state":', b'"power_state":[],"power_state":')):
            with self.assertRaises(ValueError):
                parse_app(bad)

    def test_joint_deadline_including_base_and_failed_queries(self):
        for i in range(5):
            for row in (packet(), packet('clock', index=i)):
                event = row['cpu_events'][i]
                power = row['power_state'][i]
                for duration in (1, 100000, 249999):
                    power[7] = duration
                    event[1] = 250000-duration
                    self.accept(row)
                    event[1] += 1
                    self.reject(row)
                    event[1] = 0
                    self.reject(row)
                power[7], event[1] = 250000, 1
                self.reject(row)
            # Power can use the full allowance if the event observation is absent.
            row = packet('events', index=i)
            row['power_state'][i][7] = 250000
            self.accept(row)

    def test_exact_unsigned_aggregate_and_peak_limits(self):
        maximum = 2**32-1
        total = 8*maximum
        for span in (1, 10000000):
            for irq, peak in ((1, 1), (8, 1), (9, 2), (maximum, maximum), (total, maximum)):
                for ipi, timer in ((0, 0), (0, total), (total, 0), (total, total)):
                    row = packet()
                    row['cpu_events'][1] = ['ok', 1, span, irq, ipi, timer, peak]
                    self.accept(row)
        for position, bad in ((2, 0), (2, 10000001), (3, 0), (3, total+1), (4, total+1),
                              (5, total+1), (6, 0), (6, maximum+1), (6, maximum-1)):
            row = packet()
            row['cpu_events'][1] = ['ok', 1, 1, total, total, total, maximum]
            row['cpu_events'][1][position] = bad
            self.reject(row)
        for irq, peak in ((1, 2), (9, 1), (0, 0), (65537, 8192)):
            row = packet()
            row['cpu_events'][4] = ['ok', 10, 5000000, irq, 0, 0, peak]
            self.reject(row)

    def test_old_work_failure_precedes_events(self):
        for stage in ('thermal', 'snapshot', 'repeat', 'storage', 'apng'):
            row = packet(stage)
            self.accept(row)
            self.assertEqual(row['cpu_events'], [None]*5)
            self.reject(dict(row, status='events'))
            self.reject(dict(row, power_state=packet()['power_state']))
            self.reject(dict(row, cpu_events=packet()['cpu_events']))
        for stage in V22['STAGES']:
            for readonly in (True, False, None):
                old = V22['packet'](stage, read_only=readonly)
                if old['ok']:
                    continue
                row = dict(old, version=23, cpu_events=[None]*5)
                self.accept(row)
                self.reject(dict(row, status='events', power_state=packet()['power_state']))
        for cause in ('js', 'jpeg', 'path', 'suite', 'mtu'):
            row = packet('events', index=0)
            row.update(status=cause, power_state=[None]*5)
            if cause in ('js', 'jpeg', 'path'):
                row['late'] = None
            if cause == 'js':
                row.update(js_ok=False, js_result=0)
            elif cause == 'jpeg':
                row.update(jpeg_errors=1, jpeg_max_error=4)
            elif cause == 'path':
                row.update(path='invalid')
            elif cause == 'suite':
                row['suite'].update(ok=False, sqlite=dict(status='open', rows=0))
            else:
                row['mtu'].update(status='mismatch', get=1400)
            self.accept(row)
            self.reject(dict(row, status='events'))
            self.reject(dict(row, power_state=packet()['power_state']))
        # A final missing repeat cannot be hidden by complete event points.
        self.reject(dict(packet(), late=None))
        self.reject(dict(packet('events'), late=None))

    def test_power_shape_and_anchor_binding_remain_independent(self):
        row = packet('release', index=4)
        self.accept(row)
        anchors = {55: {'auxiliaryTerminal': {'thermalSamples': 1}}}
        for i, (t, elapsed, cpu, gpu, speed, *_) in enumerate(row['power_state']):
            anchors[t] = dict(compact=dict(version=4, sampleCount=t//5, powerValid=3, t=t,
                                           elapsedMs=elapsed, cpuMaxMC=cpu, gpuMC=gpu),
                              auxiliaryTerminal=dict(thermalStage=2, thermalSamples=i+2, speedLimitPct=speed))
        self.assertTrue(bind_power_state(row, anchors)['complete'])
        self.assertFalse(row['ok'])
        anchors[80]['compact']['elapsedMs'] += 1
        bound = bind_power_state(packet(), anchors)
        self.assertEqual(bound['mismatch_s'], [80])
        self.assertFalse(bound['complete'])
        for j, bad in enumerate((85, 79999, 0, 150001, 0, 4, 2, 0)):
            row = packet('events')
            row['power_state'][4][j] = bad
            self.reject(row)

    def test_pre_v23_packets_exclude_all_new_fields(self):
        for old in (V22['packet'](), V22['packet']('guard'), V22['inactive']('thermal')):
            self.accept(old)
            self.reject(dict(old, version=23))
            self.reject(dict(old, cpu_events=[None]*5))
            self.reject(dict(old, status='events', ok=False))
        row = packet()
        for v in range(1, 23):
            self.reject(dict(row, version=v))
        self.reject(dict(row, version=24))
        self.reject({k: v for k, v in row.items() if k != 'apng'})
        self.reject({k: v for k, v in row.items() if k != 'var_read_only'})


if __name__ == '__main__':
    unittest.main()
