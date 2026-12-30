# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure Python v13 stream fixtures. No media, compilation or hardware."""
import json
from pathlib import Path
import runpy
import unittest


V12 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_stripes26.py')))
V11, PARSE, MEMORY, line, STOPS = (V12[k] for k in ('V11', 'PARSE', 'MEMORY', 'line', 'STOPS'))
WIRE = V11['WIRE']
PICKS = (0, 5, 10, 15, 20, 25, 29)
MARKS = tuple(f'notify{codec}-{j}' for codec in (264, 265) for j in PICKS)
STEPS = tuple(('main qualify sample allocate h264 h264-0 h264-15 h264-29 '
               'hevc hevc-0 hevc-15 hevc-29 closed metal target').split()) + MARKS + ('done',)
STRIPE, FRAME = 921600, 3686400


def prefix(last='done', *, sample=(45,74200,63100), us=25000000, host=False):
    rows = []
    for step in STEPS[:STEPS.index(last)+1]:
        row = dict(v=13, step=step, us=us, kb=4294967295)
        if step == 'main':
            row['p'] = 'macos' if host else 'ipados'
        if step == 'sample':
            row.update(t=sample[0], cpu_mc=sample[1], gpu_mc=sample[2])
        rows.append(line(row))
    return b''.join(rows)


def report(stop=None, offset=0, *, stage='readback', stripes=1):
    r = V12['report']()
    del r['baseline']
    r.update(version=13, elapsed_us=1420000)
    if stop:
        codec, start = map(int, stop.removeprefix('notify').split('-'))
        r.update(status=stage, ok=False, stage='driver' if stage == 'metal' else 'ok')
        if codec == 264:
            r['clips'][1] = V11['movie'](11, 1, False)
        j = start + offset
        c = V11['movie'](11, codec-264, False, j, 'readback')
        c.update(stage=stage, checked=FRAME*j + STRIPE*stripes, mismatches=STRIPE if stage == 'readback' else 0,
                 notify_calls=4*j, max_notify_us=2500 if j else 0)
        r['clips'][codec-264] = c
    return r


def upper_bound():
    # Maximal field widths, including mutually exclusive error states.
    r = json.loads(V12['upper_bound']().splitlines()[-1])
    del r['baseline']
    r['version'] = 13
    return prefix(sample=(55,150000,-40000), us=37999999) + line(r)


class Single720(unittest.TestCase):
    def test_one_pass_only(self):
        r = report()
        raw = prefix() + line(r)
        self.assertEqual(PARSE(raw), r)
        self.assertEqual(tuple(MEMORY(raw)), STEPS)
        self.assertEqual(len(STEPS), 30)
        self.assertEqual(sum(c['drawn'] for c in r['clips']), 60)
        self.assertEqual(sum(c['checked'] for c in r['clips']), 221184000)
        self.assertEqual(sum(c['notify_calls'] for c in r['clips']), 240)
        self.assertEqual(r['clips'], V12['report']()['clips'])
        for changes in (dict(baseline=[]), dict(baseline=V12['report']()['baseline']),
                        dict(color_us=[[0]*5]*2), dict(clips=V12['report']()['baseline']),
                        dict(clips=r['clips'][::-1]), dict(clips=r['clips'][:1])):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(r, **changes)))
        for v in (9, 10, 11, 12):
            old = V12['report']() if v == 12 else V11['report'](v)
            legacy = V11['prefix'](v)
            self.assertEqual(PARSE(legacy + line(old)), old)
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(old))
            with self.assertRaises(ValueError):
                PARSE(legacy + line(r))
        bad = report()
        bad['clips'][0] = V11['movie'](11, 0, False, 15)
        with self.assertRaises(ValueError):
            WIRE['_validate'](line(dict(bad, status='timeout', ok=False)), version=13)

    def test_all_failed_frames_and_stripes(self):
        for i in (0, 1):
            for j in range(30):
                base = 29 if j == 29 else 5 * (j//5)
                stop = f'notify{264+i}-{base}'
                start = prefix(stop)
                for stage in STOPS:
                    for stripe in range(4):
                        n = stripe + int(stage == 'readback')
                        r = report(stop, j-base, stage=stage, stripes=n)
                        self.assertEqual(PARSE(start + line(r)), r)
                        active = r['clips'][i]
                        self.assertEqual(active['failed_frame'], j)
                        self.assertEqual(active['drawn'], j)
                        self.assertEqual(active['checked'], FRAME*j + STRIPE*n)
                        self.assertEqual(r['clips'][1-i]['stage'], 'ok' if i else 'prepared')
                        active['checked'] += 1
                        with self.assertRaises(ValueError):
                            PARSE(start + line(r))

    def test_marker_intervals_and_decode_order(self):
        # The draw marker precedes its frame, including the isolated final frame.
        for i, mark in enumerate(MARKS):
            limit = (5, 5, 5, 5, 5, 4, 1)[i % 7]
            for offset in range(limit):
                r = report(mark, offset)
                for other in (*MARKS, 'target', 'done'):
                    if other != mark:
                        with self.assertRaises(ValueError):
                            PARSE(prefix(other) + line(r))
            r = report(mark)
            other = 1 if i < 7 else 0
            for invalid in (V11['movie'](11, other, False, fault='skipped', frames=0, packed=0),
                            report()['clips'][other] if other else V11['movie'](11, other, False)):
                r['clips'][other] = invalid
                with self.assertRaises(ValueError):
                    PARSE(prefix(mark) + line(r))
            r = report(mark)
            r['status'] = 'unpack'
            with self.assertRaises(ValueError):
                PARSE(prefix(mark) + line(r))
        for marker in ('metal', 'target'):
            r = report()
            r.update(ok=False, status='metal', stage='pipeline',
                     clips=[V11['movie'](11, i, False) for i in range(2)])
            self.assertEqual(PARSE(prefix(marker) + line(r)), r)
            with self.assertRaises(ValueError):
                PARSE(prefix(MARKS[0]) + line(r))

    def test_decode_and_pack_remain_full_size(self):
        for i in range(2):
            for j in range(30):
                for fault in ('pack', 'convert', 'timeout'):
                    step, r = V11['during_decode'](i, j, fault)
                    del r['baseline']
                    r['version'] = 13
                    r['clips'][i]['failed_frame'] = j
                    raw = prefix(step)
                    self.assertEqual(PARSE(raw + line(r)), r)
                    r['clips'][i]['packed_bytes'] += 1
                    with self.assertRaises(ValueError):
                        PARSE(raw + line(r))
        for stage in ('closed', 'target'):
            r = report()
            r.update(ok=False, status='timeout', stage='idle' if stage == 'closed' else 'ok',
                     clips=[V11['movie'](11, i, False) for i in range(2)])
            self.assertEqual(PARSE(prefix(stage) + line(r)), r)
            r['clips'][0]['checked'] = STRIPE
            with self.assertRaises(ValueError):
                PARSE(prefix(stage) + line(r))

    def test_partial_bytes_only_on_failed_frame(self):
        for stop in ('notify264-0', 'notify265-29'):
            for stage in STOPS:
                wrong = (0, 5) if stage == 'readback' else (-1, 4)
                for count in wrong:
                    with self.assertRaises(ValueError):
                        PARSE(prefix(stop) + line(report(stop, stage=stage, stripes=count)))
            r = report(stop, stripes=4)
            row = r['clips'][0 if stop.endswith('-0') else 1]
            for name, value in (('mismatches', 0), ('mismatches', STRIPE+1), ('failed_frame', -1),
                                ('notify_immediate', 4*row['drawn']+1), ('readback_crc32', row['source_crc32'])):
                prev = row[name]
                row[name] = value
                with self.assertRaises(ValueError):
                    PARSE(prefix(stop) + line(r))
                row[name] = prev
        for name, value in (('checked', 27648000), ('notify_calls',119), ('notify_calls',7681),
                            ('notify_immediate',121), ('notify_fallback',121), ('prefetched',1),
                            ('max_metal_us',1000000), ('slow_frames',31), ('source_crc32',0)):
            r = report()
            r['clips'][0][name] = value
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(r))

    def test_limits_and_temperature(self):
        for elapsed in (1420000, 5999999):
            self.assertTrue(PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))['ok'])
        for elapsed in (1419999, 6000000, 38000000):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))
        late = dict(report(), ok=False, status='timeout', elapsed_us=6000000)
        self.assertFalse(PARSE(prefix() + line(late))['ok'])
        for sample in ((40,1,1), (55,0,0), (45,80000,1), (50,1,80000), (60,1,1)):
            with self.assertRaises(ValueError):
                PARSE(prefix(sample=sample))
        for sample, reason in (((0,0,0), 'snapshot'), ((55,80000,-40000), 'thermal')):
            r = dict(report(), status=reason, stage='idle', ok=False, t=sample[0], cpu_mc=sample[1],
                     gpu_mc=sample[2], elapsed_us=0)
            r['clips'] = [V11['movie'](11, i, False, fault='skipped', frames=0, packed=0) for i in range(2)]
            self.assertEqual(PARSE(prefix('sample', sample=sample) + line(r)), r)
        host = line(dict(report(), platform='macos', t=0, cpu_mc=0, gpu_mc=0))
        self.assertTrue(WIRE['_parse_stream'](prefix(host=True, sample=(0,0,0), us=7999999)+host,
                                              host=True)['ok'])
        with self.assertRaises(ValueError):
            WIRE['_parse_stream'](prefix(host=True, sample=(0,0,0), us=8000000)+host, host=True)

    def test_progress_and_budget(self):
        lines = prefix().splitlines(keepends=True)
        for i, step in enumerate(STEPS):
            row = PARSE(prefix(step))
            self.assertEqual((row['version'], row['stage'], row['status'], row['ok']),
                             (13, step, 'interrupted', False))
            self.assertNotIn('clips', row)
            self.assertEqual(tuple(MEMORY(prefix(step))), STEPS[:i+1])
            for replacement in ([], [lines[i], lines[i]], [lines[i].replace(b'"v":13', b'"v":12')]):
                with self.assertRaises(ValueError):
                    PARSE(b''.join(lines[:i] + replacement + lines[i+1:]) + line(report()))
        data = prefix() + line(report())
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertTrue(PARSE(data.rjust(4096))['ok'])
        for bad in (data.rjust(4097), data[:-1], data.replace(b'"us":25000000', b'"us":38000000', 1),
                    data.replace(b'notify264-5', b'notify264-4'), data.replace(b'notify265-0', b'adaptive265-0'),
                    data.replace(b'"drawn":30', b'"drawn":30,"drawn":30', 1)):
            with self.assertRaises(ValueError):
                PARSE(bad)


if __name__ == '__main__':
    unittest.main()
