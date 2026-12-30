# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v17 NV12 strip prefetch and v16 replay. No Metal or device required."""
import json
from pathlib import Path
import runpy
import unittest

V16 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_yuv_wire26.py')))
line, parse, memory, live, results = (V16[k] for k in ('line', 'parse', 'memory', 'live', 'results'))


def prefix(last='done', **kw):
    return V16['prefix'](last, **kw).replace(b'"v":16', b'"v":17')


def report(*args, **kw):
    row = dict(V16['report'](*args, **kw), version=17, nv12_prefetch=True)
    for clip in row['clips']:
        clip.update(prefetched=3*clip['drawn'], prefetch_us=200*clip['drawn'])
    return row


def upper_bound():
    row = json.loads(V16['V13']['upper_bound']().splitlines()[-1])
    row.update(version=17, nv12_prefetch=True, yuv_gpu=True, nv12_bytes=[3572, 96242])
    for clip in row['clips']:
        clip.update(prefetch_us=37999999, prefetched=90)
    return prefix(sample=(55,150000,-40000), us=37999999) + line(row)


class PrefetchWire(unittest.TestCase):
    def test_progress_only_and_exact_terminal(self):
        r = report()
        data = prefix()+line(r)
        self.assertEqual(parse(data), r)
        self.assertEqual(tuple(memory(data)), V16['steps'])
        host = dict(r, platform='macos', t=0, cpu_mc=0, gpu_mc=0)
        sample = prefix(host=True, sample=(0,0,0), us=7999999) + line(host)
        self.assertEqual(V16['V13']['WIRE']['_parse_stream'](sample, host=True), host)
        with self.assertRaises(ValueError):
            parse(sample)
        for step in V16['steps']:
            obs = parse(prefix(step))
            self.assertEqual((obs['version'], obs['status'], obs['stage']), (17, 'interrupted', step))
            self.assertFalse(obs['ok'] or set(obs) & {'clips', 'nv12_prefetch', 'yuv_gpu', 'nv12_bytes'})
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertEqual(parse(data.rjust(4096)), r)
        for bad in (data.rjust(4097), data[:-1], data.replace(b'"v":17', b'"v":16', 1),
                    data.replace(b'"nv12_prefetch":', b'"nv12_prefetch":true,"nv12_prefetch":'),
                    prefix()+line(V16['report']()), V16['prefix']()+line(r)):
            with self.assertRaises(ValueError):
                parse(bad)
        for change in (*({'nv12_prefetch': x} for x in (False, 1, None)), dict(extra=0),
                       dict(yuv_gpu=False), dict(nv12_bytes=[3572,96241]), dict(elapsed_us=6000000)):
            with self.assertRaises(ValueError):
                parse(prefix()+line(r | change))
        with self.assertRaises(ValueError):
            parse(prefix()+line({k:v for k,v in r.items() if k != 'nv12_prefetch'}))

    def test_wait_partitions_and_immediate_completion(self):
        r = report()
        c = r['clips'][0]
        spare = c['wait_us'] - c['notify_us']
        for count, duration in ((0,0), (1,1), (90,1), (90,spare)):
            c.update(prefetched=count, prefetch_us=duration)
            self.assertEqual(parse(prefix()+line(r)), r)
        for count, duration in ((-1,1), (1,-1), (1,0), (0,1), (91,1), (1,spare+1),
                                (True,1), (1,True), (1.0,1), (1,1.0), (None,0)):
            c.update(prefetched=count, prefetch_us=duration)
            with self.assertRaises(ValueError):
                parse(prefix()+line(r))
        # All four commands can already be complete on first inspection.
        c.update(notify_immediate=120, notify_calls=0, notify_us=0, max_notify_us=0,
                 prefetched=90, prefetch_us=c['wait_us'])
        self.assertEqual(parse(prefix()+line(r)), r)
        c['prefetch_us'] += 1
        with self.assertRaises(ValueError):
            parse(prefix()+line(r))

    def test_count_uses_complete_frames_in_each_clip(self):
        for i in range(2):
            for n in range(30):
                base = 29 if n == 29 else (n//5)*5
                mark = f'notify{264+i}-{base}'
                start = prefix(mark)
                r = report(mark, n-base, stripes=4)
                c = r['clips'][i]
                self.assertEqual(c['drawn'], n)
                self.assertEqual(parse(start+line(r)), r)
                for count, duration in ((3*n+1, 1), (0,1), (1,0)):
                    c.update(prefetched=count, prefetch_us=duration)
                    with self.assertRaises(ValueError):
                        parse(start+line(r))
            last, r = V16['during_pack'](i, 29)
            r.update(version=17, nv12_prefetch=True)
            self.assertEqual(parse(prefix(last)+line(r)), r)
            r['clips'][i].update(prefetched=1, prefetch_us=1)
            with self.assertRaises(ValueError):
                parse(prefix(last)+line(r))

    def test_v16_still_forbids_prefetch(self):
        r = V16['report']()
        self.assertEqual(parse(V16['prefix']()+line(r)), r)
        with self.assertRaises(ValueError):
            parse(V16['prefix']()+line(dict(r, nv12_prefetch=False)))
        for count, duration in ((1,1), (0,1), (90,1), (1,0)):
            r['clips'][0].update(prefetched=count, prefetch_us=duration)
            with self.assertRaises(ValueError):
                parse(V16['prefix']()+line(r))


class PrefetchReplay(unittest.TestCase):
    def setUp(self):
        self.v16 = V16['GpuColorReplay']()
        self.v16.setUp()
        self.addCleanup(self.v16.doCleanups)

    def test_mode_selection(self):
        opts = self.v16.config(frame_nv12_prefetch=True)
        self.assertIs(opts['frame_nv12_prefetch'], True)
        for old in (self.v16.config(), self.v16.config(frame_nv12_prefetch=False)):
            self.assertNotIn('frame_nv12_prefetch', old)
            for data in (prefix('target'), prefix()+line(report())):
                parsed = live.parse_probe('frame', data, opts)
                live.check_probe_mode('frame', parsed, opts)
                with self.assertRaises(ValueError):
                    live.check_probe_mode('frame', parsed, old)
        with self.assertRaises(ValueError):
            live.check_probe_mode('frame', V16['report'](), opts)
        for bad in (0, 1, 1.0, None, 'true', []):
            with self.assertRaises(ValueError):
                self.v16.config(frame_nv12_prefetch=bad)
        for key in ('frame_paired_pack', 'frame_yuv_gpu', 'muted_adsp', *V16['V15']['MODES']):
            for value in (False, 1):
                with self.assertRaises(ValueError):
                    self.v16.config(frame_nv12_prefetch=True, **{key:value})

    def test_replay_binding_and_failures(self):
        opts = self.v16.config(frame_nv12_prefetch=True)
        base = self.v16.base
        data = prefix()+line(report())
        failure = prefix('notify265-0')+line(report('notify265-0', 1, stage='unpack', stripes=3))
        base.fixture(opts, None)
        self.assertFalse(results.summarize(base.root)['capture_and_probes_ok'])
        base.save('image', opts | dict(frame_nv12_prefetch=1))
        with self.assertRaises(ValueError):
            results.summarize(base.root)
        for raw, changes, expected in ((data, {}, True), (failure, {}, False), (prefix(), {}, False),
                                       (data, dict(end='timeout'), False), (data, dict(cpu=74201), False),
                                       (data, dict(audio=1), False)):
            base.fixture(opts, raw, **changes)
            self.assertIs(results.summarize(base.root)['capture_and_probes_ok'], expected)
        for bad in (dict(frame_nv12_prefetch=1), dict(frame_nv12_prefetch=False), dict(frame_yuv_gpu=False),
                    dict(frame_paired_pack=False), dict(seconds=90), dict(frame_row_pair=True), dict(muted_adsp=1)):
            base.fixture(opts | bad, data)
            with self.assertRaises(ValueError):
                results.summarize(base.root)
        receipt = base.fixture(opts, data)
        receipt['probes']['frame']['nv12_prefetch'] = 1
        base.save('live', receipt)
        with self.assertRaises(ValueError):
            results.summarize(base.root)


if __name__ == '__main__':
    unittest.main()
