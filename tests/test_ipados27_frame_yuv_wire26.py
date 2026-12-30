# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v16 NV12 prefixes, v13 paired packing and offline capture replay."""
import json
from pathlib import Path
import runpy
import unittest

V15 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_rows_wire26.py')))
V13, V14, live, results = (V15[k] for k in ('V13', 'V14', 'live', 'results'))
parse, memory, line, steps = (V13[k] for k in ('PARSE', 'MEMORY', 'line', 'STEPS'))
CONFLICTS = ('frame_color_pair', 'frame_neon_pair', 'frame_row_pair')


def prefix(last='done', **kw):
    return V13['prefix'](last, **kw).replace(b'"v":13', b'"v":16')


def report(*args, **kw):
    return dict(V13['report'](*args, **kw), version=16, yuv_gpu=True, nv12_bytes=[3572, 96242])


def during_pack(i, n):
    last, r = V15['during_decode'](i, n, 'pack')
    del r['row_pair'], r['color_us']
    # Independent cumulative lengths at the fixture's compression boundaries.
    avc = 92 + (n-1)*120 if n else 0
    hevc = (0, 3341, 6939)[n] if n < 3 else 10265 + 3305*(min(n,28)-3) + 1676*max(n-28,0)
    return last, dict(r, version=16, yuv_gpu=True, nv12_bytes=[3572, hevc] if i else [avc, 0])


class GpuColorWire(unittest.TestCase):
    def test_one_pass_progress_and_budget(self):
        r = report()
        data = prefix()+line(r)
        self.assertEqual(parse(data), r)
        self.assertEqual(r['clips'], V13['report']()['clips'])
        self.assertEqual(sum(c['checked'] for c in r['clips']), 221184000)
        self.assertEqual(sum(r['nv12_bytes']), 99814)
        self.assertEqual(tuple(memory(data)), steps)
        for step in steps:
            partial = parse(prefix(step))
            self.assertEqual((partial['version'], partial['stage'], partial['status']), (16, step, 'interrupted'))
            self.assertFalse(partial['ok'] or set(partial) & {'clips', 'nv12_bytes', 'yuv_gpu'})
        maximum = json.loads(V13['upper_bound']().splitlines()[-1])
        maximum.update(version=16, yuv_gpu=True, nv12_bytes=r['nv12_bytes'])
        bound = prefix(sample=(55,150000,-40000), us=37999999) + line(maximum)
        self.assertLessEqual(len(bound), 4096)
        self.assertTrue(parse(data.rjust(4096))['ok'])
        for bad in (data.rjust(4097), data[:-1], data.replace(b'"v":16', b'"v":13', 1),
                    data.replace(b'"nv12_bytes":', b'"nv12_bytes":null,"nv12_bytes":')):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_strict_fields_and_versions(self):
        r = report()
        for old in (V13, V14, V15):
            with self.assertRaises(ValueError):
                parse(old['prefix']()+line(r))
            with self.assertRaises(ValueError):
                parse(prefix()+line(old['report']()))
        for key in ('yuv_gpu', 'nv12_bytes'):
            with self.assertRaises(ValueError):
                parse(prefix()+line({k:v for k,v in r.items() if k != key}))
        for bad in (*({'yuv_gpu': v} for v in (None, False, 1, 'true')),
                    *({'nv12_bytes': v} for v in (None, {}, 99814, [3572], [3572,96242,0], [96242,3572],
                                                  [3572.0,96242], [3572,96242.0], [0,0], [-1,96242])),
                    dict(row_pair=True), dict(neon_pair=True), dict(color_us=[]), dict(baseline=[]),
                    dict(paired_pack=True), dict(elapsed_us=6000000)):
            with self.assertRaises(ValueError):
                parse(prefix()+line(r | bad))

    def test_pack_counts_only_complete_frames(self):
        for i in (0, 1):
            for n in range(30):
                last, r = during_pack(i, n)
                start = prefix(last)
                self.assertEqual(parse(start+line(r)), r)
                self.assertEqual((r['clips'][i]['frames'], r['clips'][i]['packed']), (n+1, n))
                old = r['nv12_bytes'][i]
                next_size = (during_pack(i, n+1)[1] if n < 29 else report())['nv12_bytes'][i]
                for invalid in (old+1, next_size, False):
                    r['nv12_bytes'][i] = invalid
                    with self.assertRaises(ValueError):
                        parse(start+line(r))

    def test_unpack_and_readback_keep_both_packed_totals(self):
        for last in ('notify264-0', 'notify265-29'):
            for stage, count in (('unpack', 3), ('readback', 4)):
                r = report(last, stage=stage, stripes=count)
                self.assertEqual(parse(prefix(last)+line(r)), r)
                r['nv12_bytes'][1] -= 1676
                with self.assertRaises(ValueError):
                    parse(prefix(last)+line(r))
        for field in ('packed_bytes', 'source_crc32', 'crc32', 'readback_crc32', 'notify_calls', 'checked'):
            r = report()
            r['clips'][0][field] -= 1
            with self.assertRaises(ValueError):
                parse(prefix()+line(r))


class GpuColorReplay(unittest.TestCase):
    def setUp(self):
        self.base = V14['NeonCapture']()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def config(self, **changes):
        opts = dict(frame_neon_pair=False, frame_full_res=True, frame_stripes=True, frame_single=True,
                    frame_paired_pack=True, frame_yuv_gpu=True)
        return self.base.config(**(opts | changes))

    def test_strict_flags_and_legacy_single_pass(self):
        opts = self.config()
        self.assertIs(opts['frame_yuv_gpu'], True)
        self.assertIs(opts['frame_paired_pack'], True)
        for paired in (True, False):
            old = self.config(frame_yuv_gpu=False, frame_paired_pack=paired)
            self.assertNotIn('frame_yuv_gpu', old)
            self.assertEqual('frame_paired_pack' in old, paired)
            live.check_probe_mode('frame', V13['report'](), old)
            for payload in (prefix('target'), prefix()+line(report())):
                row = live.parse_probe('frame', payload, opts)
                live.check_probe_mode('frame', row, opts)
                with self.assertRaises(ValueError):
                    live.check_probe_mode('frame', row, old)
        for version in range(1, 16):
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=version), opts)
        for field in ('frame_paired_pack', 'frame_yuv_gpu'):
            for bad in (0, 1, None, 'true'):
                with self.assertRaises(ValueError):
                    self.config(**{field:bad})
        with self.assertRaises(ValueError):
            self.config(frame_paired_pack=False)
        for gpu in (False, True):
            for changes in (*({k:True} for k in CONFLICTS), *({k:False} for k in V15['MODES']),
                            dict(muted_adsp=False), dict(frame_probe=False), dict(extra=' audio=1')):
                with self.assertRaises(ValueError):
                    self.config(frame_yuv_gpu=gpu, **changes)

    def test_summary_revalidates_raw_and_metadata(self):
        opts = self.config()
        data = prefix()+line(report())
        for legacy in (True, False):
            old = self.config(frame_yuv_gpu=False, frame_paired_pack=legacy)
            self.base.fixture(old, V13['prefix']()+line(V13['report']()))
            self.assertTrue(results.summarize(self.base.root)['capture_and_probes_ok'])
        for raw, changes, expected in ((data, {}, True), (prefix(), {}, False), (data, dict(end='reset'), False),
                                       (data, dict(cpu=74201), False), (data, dict(audio=1), False)):
            self.base.fixture(opts, raw, **changes)
            self.assertIs(results.summarize(self.base.root)['capture_and_probes_ok'], expected)
        for key, bad in (('yuv_gpu', 1), ('nv12_bytes', [3572, 96242.0])):
            receipt = self.base.fixture(opts, data)
            receipt['probes']['frame'][key] = bad
            self.base.save('live', receipt)
            with self.assertRaises(ValueError):
                results.summarize(self.base.root)
        for bad in (*({k:True} for k in (*CONFLICTS, 'video', 'app')), *({k:1} for k in V15['MODES']),
                    dict(frame_paired_pack=1), dict(frame_paired_pack=False), dict(frame_yuv_gpu=False),
                    dict(frame_yuv_gpu=1), dict(seconds=90), dict(muted_adsp=False), dict(metal_lab=None)):
            self.base.fixture(opts | bad, data)
            with self.assertRaises(ValueError):
                results.summarize(self.base.root)


if __name__ == '__main__':
    unittest.main()
