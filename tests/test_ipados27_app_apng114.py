# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v22 APNG and volume observations. No media, device or filesystem queries."""
from pathlib import Path
import runpy
import unittest


V21 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_jpeg_protocol102.py')))
parse_app, line = V21['parse_app'], V21['line']
EMPTY = ('skipped', 'budget', 'stopped', 'guard', 'exception')
PREP = ('source', 'type', 'count', 'memory', 'color')
PARTIAL = ('decode', 'layout', 'context', 'render')
FULL = ('pixels', 'timing_missing', 'timing', 'ok')
STAGES = EMPTY + PREP + PARTIAL + FULL
DELAYS = (80000, 130000, 210000)


def animation(stage, frames):
    n = 3 if stage in FULL else frames if stage in PARTIAL else 0
    delays = list(DELAYS[:n]) + [None]*(3-n)
    if stage == 'timing_missing':
        delays[1] = None
    if stage == 'timing':
        delays[0] -= 501
    return dict(stage=stage, frames=n, delay_us=delays, copy_errors=0,
                over_errors=int(stage == 'pixels'), elapsed_us=0 if stage in EMPTY else 500)


def packet(stage='ok', *, read_only=False, frames=1):
    """Return one synthetic v22 result. Use read_only=None for unavailable storage."""
    row = V21['packet']('skipped' if stage == 'skipped' else 'ok')
    del row['jpeg420']
    status = ('orientation' if stage == 'skipped' else 'apng' if stage != 'ok' else
              'storage' if read_only is not False else 'ok')
    row.update(version=22, status=status, ok=status == 'ok', apng=animation(stage, frames),
               var_read_only=read_only)
    if read_only is not None:
        row.update(var_status='ok', var_total_mib=131072, var_available_mib=65536)
    if status != 'ok':
        row['power_state'] = [None]*5
    return row


def inactive(reason):
    row = V21['inactive'](reason)
    del row['jpeg420']
    return dict(row, version=22, var_read_only=None, apng=animation('skipped', 0))


class APNG114(unittest.TestCase):
    def accept(self, row):
        self.assertEqual(parse_app(line(row)), row)

    def reject(self, row):
        with self.assertRaises(ValueError):
            parse_app(line(row))

    def test_exact_types_fields_and_single_bounded_line(self):
        row = packet()
        item = row['apng']
        for key in ('apng', 'var_read_only', 'orientation', 'power_state', 'var_status'):
            self.reject({k: v for k, v in row.items() if k != key})
        for key in item:
            self.reject(dict(row, apng={k: v for k, v in item.items() if k != key}))
            for bad in (True, False, 1.0, '1', None, {}, []):
                self.reject(dict(row, apng=dict(item, **{key: bad})))
        for bad in (True, 0, [], {}, None, 'ok', dict(item, late=False), dict(item, stage='timeout')):
            self.reject(dict(row, apng=bad))
        data = line(row)
        self.assertEqual(parse_app(data.rjust(4095)), row)
        for bad in (data.rjust(4096), data.rjust(4097), data[:-1], data + data, data[:-1]+b'\r\n',
                    data.replace(b'"delay_us":', b'"delay_us":null,"delay_us":'),
                    data.replace(b'"var_read_only":', b'"var_read_only":false,"var_read_only":'),
                    data.replace(b'"apng":', b'"apng":{},"apng":')):
            with self.assertRaises(ValueError):
                parse_app(bad)

    def test_unavailable_storage_and_capacity_binding(self):
        for readonly in (False, True, None):
            row = packet(read_only=readonly)
            self.accept(row)
            self.assertEqual(row['status'], 'ok' if readonly is False else 'storage')
            for bad in (0, 1, 0.0, 'False', {}, []):
                self.reject(dict(row, var_read_only=bad))
            self.reject(dict(row, var_read_only=False if readonly is None else None))
            if readonly is not None:
                self.accept(dict(row, var_total_mib=1, var_available_mib=0))
                self.reject(dict(row, var_total_mib=1, var_available_mib=2))
            else:
                self.reject(dict(row, var_total_mib=1, var_available_mib=0))
            if readonly is not False:
                self.reject(dict(row, status='ok', ok=True))
                self.reject(dict(row, power_state=packet()['power_state']))
                self.reject(dict(row, status='repeat', late=None))
                self.accept(dict(row, late=None))
        self.reject(dict(packet(), ok=False, status='storage', power_state=[None]*5))

    def test_disabled_and_nonpublishing_stages(self):
        for reason in ('thermal', 'snapshot'):
            row = inactive(reason)
            self.accept(row)
            self.reject(dict(row, var_read_only=False))
            self.reject(dict(row, apng=animation('stopped', 0)))
        for stage in EMPTY:
            row = packet(stage)
            self.accept(row)
            for key in ('elapsed_us', 'copy_errors', 'over_errors', 'frames'):
                self.reject(dict(row, apng=dict(row['apng'], **{key: 1})))
            self.reject(dict(row, apng=dict(row['apng'], delay_us=[0, None, None])))
        skipped = packet('skipped', read_only=None)
        self.accept(skipped)
        for stage in STAGES[1:]:
            self.reject(dict(skipped, apng=animation(stage, 0)))
        self.reject(dict(packet('budget'), apng=animation('skipped', 0)))
        self.reject(dict(skipped, status='storage'))
        # A phase timeout before orientation cannot publish any APNG result.
        skipped.update(status='suite', text_steps=0)
        skipped['suite'].update(ok=False, text=dict(status='budget', glyphs=0, missing=0, layout=False))
        skipped['phases']['text'].update(state='not_started', queue_us=None, call_us=None)
        skipped['orientation']['status'] = 'skipped'
        self.accept(skipped)
        self.reject(dict(skipped, apng=animation('exception', 0)))

    def test_structure_failures_report_only_complete_frames(self):
        for stage in PREP + PARTIAL:
            for n in (range(3) if stage in PARTIAL else (0,)):
                row = packet(stage, frames=n)
                self.accept(row)
                item = row['apng']
                self.assertEqual(item['frames'], n)
                # Prior images can have mismatches or missing delays.
                self.accept(dict(row, apng=dict(item, copy_errors=512*n, over_errors=512*n,
                                                delay_us=[None]*3)))
                for field in ('copy_errors', 'over_errors'):
                    for value in (-1, 512*n+1):
                        self.reject(dict(row, apng=dict(item, **{field: value})))
                for i in range(n, 3):
                    delays = item['delay_us'].copy()
                    delays[i] = 0
                    self.reject(dict(row, apng=dict(item, delay_us=delays)))
                for value in (-1, 1 if stage in PREP else 3, 4):
                    self.reject(dict(row, apng=dict(item, frames=value)))

    def test_delay_bounds_and_exact_full_frame_precedence(self):
        for i in range(3):
            for value in (None, 0, DELAYS[i]-501, DELAYS[i]-500, DELAYS[i],
                          DELAYS[i]+500, DELAYS[i]+501, 10000000):
                expected = ('timing_missing' if value is None else
                            'ok' if abs(value-DELAYS[i]) <= 500 else 'timing')
                for stage in FULL:
                    row = packet(stage)
                    row['apng'].update(delay_us=list(DELAYS), over_errors=0)
                    row['apng']['delay_us'][i] = value
                    (self.accept if stage == expected else self.reject)(row)
            for bad in (False, True, 1.0, -1, 10000001, '1', [], {}):
                row = packet('pixels')
                row['apng']['delay_us'][i] = bad
                self.reject(row)
        for bad in ([], [None]*2, [None]*4, '000'):
            self.reject(dict(packet(), apng=dict(packet()['apng'], delay_us=bad)))
        for stage in FULL:
            row = packet(stage)
            item = row['apng']
            self.reject(dict(row, apng=dict(item, frames=2, delay_us=[None]*3)))
            for copy, over in ((0, 0), (0, 1), (1, 0), (1536, 1536)):
                # Missing metadata takes precedence over a bad delay, after pixels.
                item.update(delay_us=[10000000, None, 0], copy_errors=copy, over_errors=over)
                expected = 'pixels' if copy or over else 'timing_missing'
                (self.accept if stage == expected else self.reject)(row)
            for key in ('copy_errors', 'over_errors'):
                self.reject(dict(row, apng=dict(item, **{key: 1537})))

    def test_failure_priority_and_power(self):
        for ro in (False, True, None):
            for stage in STAGES:
                row = packet(stage, read_only=ro)
                self.accept(row)
                failed = dict(row, ok=False, power_state=[None]*5)
                fallback = ('orientation' if stage == 'skipped' else 'apng' if stage != 'ok'
                            else 'storage' if ro is not False else 'repeat')
                for claim in ('orientation', 'apng', 'storage', 'repeat'):
                    (self.accept if claim == fallback else self.reject)(dict(failed, late=None, status=claim))
                suite = dict(row['suite'], ok=False, sqlite=dict(status='open', rows=0))
                mtu = dict(row['mtu'], get=1400, status='mismatch')
                self.accept(dict(failed, suite=suite, status='suite'))
                self.accept(dict(failed, mtu=mtu, status='mtu'))
                self.reject(dict(failed, suite=suite, status='apng'))
                self.reject(dict(failed, mtu=mtu, status='storage'))
                jpeg = dict(failed, jpeg_errors=1, jpeg_max_error=4, late=None)
                self.accept(dict(jpeg, status='jpeg'))
                self.reject(dict(jpeg, status='apng'))
                if not row['ok']:
                    self.reject(dict(row, power_state=packet()['power_state']))
                    self.reject(dict(row, ok=True, status='ok'))
        self.accept(dict(packet(), power_state=[None]*5))
        self.assertEqual(packet('pixels', read_only=True)['status'], 'apng')

    def test_pre_suite_failure_blocks_repeat_but_not_measurements(self):
        cases = {
            'js': dict(js_ok=False, js_result=0),
            'rgba': dict(rgba_errors=1),
            'png': dict(png_errors=1),
            'jpeg': dict(jpeg_errors=1, jpeg_max_error=4),
            'path': dict(path='invalid'),
            'interface': dict(en0='unavailable', en0_up=False,
                              media=dict(status='unavailable', errno=0, type=None, flags=None),
                              mtu=dict(status='unavailable', errno=0, get=None, current=None, min=None, max=None)),
        }
        for status, changes in cases.items():
            for stage in ('ok', 'pixels', 'timing_missing', 'budget'):
                row = dict(packet(stage, read_only=True), status=status, late=None, **changes)
                self.accept(row)
                self.reject(dict(row, late=packet()['late']))
                for claim in ('repeat', 'storage', 'apng'):
                    self.reject(dict(row, status=claim))

    def test_elapsed_caps_early_repeat_and_shared_deadline(self):
        for stage in PREP + PARTIAL + FULL:
            row = packet(stage)
            for us in (1, 100000, 0, 100001, -1):
                check = self.accept if 1 <= us <= 100000 else self.reject
                check(dict(row, apng=dict(row['apng'], elapsed_us=us)))
        for t in (45, 50, 55, 75, 80, 85):
            row = packet()
            row['t'] = t
            if t >= 55:
                self.reject(row)
                row.update(status='repeat', late=None, ok=False, power_state=[None]*5)
            cap = 750000 if t >= 75 else 2250000
            row['apng']['elapsed_us'] = 100000
            row['phases']['sqlite'].update(queue_us=300000, call_us=50000)
            row['phases']['pdf'].update(queue_us=100000, call_us=200000)
            row['phases']['text'].update(queue_us=0, call_us=cap-750000)
            self.accept(row)
            row['phases']['pdf']['queue_us'] += 1
            self.reject(row)
            row['apng']['elapsed_us'] -= 1
            self.accept(row)
        self.reject(dict(packet(), cpu_mc=80000))
        self.reject(dict(packet(), t=40))
        self.reject(dict(packet('pixels'), late=dict(packet()['late'], t=75)))

    def test_v16_to_v21_keep_original_shapes_and_limit(self):
        common = V21['packet']()
        del common['jpeg420']
        webp = dict(stage='ok', checked=512, changed=0, errors=0, peak_rgb=0,
                    alpha_errors=0, elapsed_us=100, late=False)
        heic = dict(webp, checked=8192)
        eager = dict(heic, create_us=10, fill_rgb=0, fill_alpha=0, fill_rgba=0)
        rgb = dict(stage='rgbOK', checked=8192, changed=0, errors=0, peak_rgb=0,
                   elapsed_us=100, create_us=25, copy_us=25)
        for old in (dict(common, version=16), dict(common, version=17, webp=webp, heic=heic),
                    dict(common, version=18, webp=webp, heic=eager),
                    dict(common, version=19, text_timing=[[10, None]]*5),
                    dict(common, version=20, webp=webp, heic_rgb=rgb), V21['packet']()):
            self.accept(old)
            self.assertEqual(parse_app(line(old).rjust(4096)), old)
            for extra in (dict(var_read_only=None), dict(apng=packet()['apng']), dict(version=22)):
                self.reject(dict(old, **extra))
            self.reject(dict(packet(), version=old['version']))
        for key in ('jpeg420', 'text_timing', 'webp', 'heic', 'heic_rgb', 'pcm', 'resume'):
            self.reject(dict(packet(), **{key: None}))


if __name__ == '__main__':
    unittest.main()
