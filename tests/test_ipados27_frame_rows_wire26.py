# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v15 single-pass full-size row comparison streams and replay."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock

V13 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_single720_26.py')))
V14 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_neon_wire26.py')))
live, results = V14['live'], V14['results']
PARSE, MEMORY, STEPS, MARKS, line, STOPS = (V13[k] for k in ('PARSE', 'MEMORY', 'STEPS', 'MARKS', 'line', 'STOPS'))
MODES = (*V14['MODES'], 'frame_full_res', 'frame_stripes', 'frame_single')


def prefix(last='done', **kw):
    return V13['prefix'](last, **kw).replace(b'"v":13', b'"v":15')


def report(stop=None, offset=0, *, stage='readback', stripes=1):
    return dict(V13['report'](stop, offset, stage=stage, stripes=stripes), version=15, row_pair=True,
                color_us=[[800,900,810,930,4100], [880,300,850,240,3400]])


def upper_bound():
    # Both terminal and progress newlines, maximal widths even if mutually exclusive.
    r = json.loads(V13['upper_bound']().splitlines()[-1])
    r.update(version=15, row_pair=True, color_us=[[37999999]*5]*2)
    return prefix(sample=(55,150000,-40000), us=37999999) + line(r)


def during_decode(i, j, stage='convert'):
    last, r = V13['V11']['during_decode'](i, j, stage)
    del r['baseline']
    r['clips'][i]['failed_frame'] = j
    return last, dict(r, version=15, row_pair=True, color_us=V14['during_decode'](i, j)[1]['color_us'])


class RowWire(unittest.TestCase):
    def test_one_pass_only(self):
        r = report()
        data = prefix() + line(r)
        self.assertEqual(PARSE(data), r)
        self.assertEqual(tuple(MEMORY(data)), STEPS)
        self.assertEqual(len(STEPS), 30)
        self.assertEqual(r['clips'], V13['report']()['clips'])
        self.assertEqual(sum(c['drawn'] for c in r['clips']), 60)
        self.assertEqual(sum(c['checked'] for c in r['clips']), 221184000)
        self.assertEqual(sum(c['notify_calls'] for c in r['clips']), 240)
        for old in (V13, V14):
            legacy = old['report']()
            self.assertEqual(PARSE(old['prefix']() + line(legacy)), legacy)
            for broken in (old['prefix']() + line(r), prefix() + line(legacy),
                           old['prefix']() + line(dict(legacy, row_pair=True))):
                with self.assertRaises(ValueError):
                    PARSE(broken)
        for changes in (dict(row_pair=1), dict(row_pair=False), dict(row_pair=None), dict(neon_pair=True),
                        dict(baseline=V14['report']()['baseline']), dict(clips=V14['report']()['clips']),
                        dict(clips=r['clips'][::-1]), dict(clips=r['clips'][:1])):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(r, **changes)))
        for missing in ('row_pair', 'color_us'):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line({k:v for k,v in r.items() if k != missing}))

    def test_color_times_within_decode_once(self):
        r = report()
        for timing in ([15]*4+[60], [15]*4+[50000]):
            ok = dict(r, color_us=[timing]*2)
            self.assertEqual(PARSE(prefix() + line(ok)), ok)
        for timing in ([15]*4+[59], [15]*4+[50001], [15]*4+[True], [15]*4+[60.0],
                       [14,15,15,15,60], [True,15,15,15,60], [15]*4, [15]*6, None):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(r, color_us=[timing]*2)))
        for group in (None, [], [r['color_us'][0]], r['color_us']*2):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(r, color_us=group)))

    def test_all_decode_failures(self):
        for i in range(2):
            for j in range(30):
                for fault in ('convert', 'pack', 'timeout'):
                    last, r = during_decode(i, j, fault)
                    start = prefix(last)
                    self.assertEqual(PARSE(start + line(r)), r)
                    counts = r['color_us'][i]
                    if j == 1:
                        self.assertEqual(counts[:4], [0,0,4,5] if i else [2,3,0,0])
                    counts[2*i] = 0 if j else 1
                    with self.assertRaises(ValueError):
                        PARSE(start + line(r))

    def test_draw_frame_stripes_and_marker_intervals(self):
        for i in range(2):
            for j in range(30):
                base = 29 if j == 29 else 5*(j//5)
                mark = f'notify{264+i}-{base}'
                start = prefix(mark)
                for stage in STOPS:
                    for stripe in range(4):
                        n = stripe + int(stage == 'readback')
                        r = report(mark, j-base, stage=stage, stripes=n)
                        self.assertEqual(PARSE(start + line(r)), r)
                        active = r['clips'][i]
                        self.assertEqual(active['checked'], 3686400*j + 921600*n)
                        self.assertEqual(active['drawn'], j)
                        self.assertEqual(r['clips'][1-i]['stage'], 'ok' if i else 'prepared')
                        active['checked'] += 1
                        with self.assertRaises(ValueError):
                            PARSE(start + line(r))
                r = report(mark, j-base)
                for other in (*MARKS, 'target', 'done'):
                    if other != mark:
                        with self.assertRaises(ValueError):
                            PARSE(prefix(other) + line(r))
        for key, value in (('checked', 27648000), ('notify_calls',119), ('notify_calls',7681),
                           ('notify_immediate',121), ('notify_fallback',121), ('max_metal_us',1000000),
                           ('prefetched',1), ('source_crc32',0), ('packed_bytes',0)):
            r = report()
            r['clips'][0][key] = value
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(r))

    def test_only_terminal_completes_and_stream_is_bounded(self):
        lines = prefix().splitlines(keepends=True)
        for i, step in enumerate(STEPS):
            row = PARSE(prefix(step))
            self.assertEqual((row['version'], row['stage'], row['status'], row['ok']),
                             (15, step, 'interrupted', False))
            self.assertFalse(set(row) & {'row_pair', 'color_us', 'clips', 'baseline'})
            self.assertEqual(tuple(MEMORY(prefix(step))), STEPS[:i+1])
            for replacement in ([], [lines[i], lines[i]], [lines[i].replace(b'"v":15', b'"v":13')]):
                with self.assertRaises(ValueError):
                    PARSE(b''.join(lines[:i]+replacement+lines[i+1:]) + line(report()))
        data = prefix() + line(report())
        self.assertLessEqual(len(data), len(upper_bound()))
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertTrue(PARSE(data.rjust(4096))['ok'])
        for bad in (data.rjust(4097), data[:-1], data.replace(b'"us":25000000', b'"us":38000000', 1),
                    data.replace(b'"row_pair":true', b'"row_pair":true,"row_pair":true'),
                    data.replace(b'notify264-5', b'notify264-4'), data.replace(b'notify265-0', b'adaptive265-0')):
            with self.assertRaises(ValueError):
                PARSE(bad)

    def test_success_bounds_and_qualification(self):
        for elapsed in (1420000, 5999999):
            self.assertTrue(PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))['ok'])
        for elapsed in (1419999, 6000000, 38000000):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))
        for t, cpu, gpu in ((45,80000,1), (50,1,80000), (55,0,0), (60,70000,70000)):
            with self.assertRaises(ValueError):
                PARSE(prefix(sample=(t,cpu,gpu)) + line(dict(report(), t=t, cpu_mc=cpu, gpu_mc=gpu)))
        host = line(dict(report(), platform='macos', t=0, cpu_mc=0, gpu_mc=0))
        parser = V13['WIRE']['_parse_stream']
        self.assertTrue(parser(prefix(host=True, sample=(0,0,0), us=7999999)+host, host=True)['ok'])
        with self.assertRaises(ValueError):
            parser(prefix(host=True, sample=(0,0,0), us=8000000)+host, host=True)


class RowCapture(unittest.TestCase):
    def setUp(self):
        self.base = V14['NeonCapture']('test_mode_and_image_constraints')
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)

    def config(self, **changes):
        opts = dict(frame_neon_pair=False, frame_row_pair=True, frame_single=True,
                    frame_full_res=True, frame_stripes=True)
        return self.base.config(**(opts | changes))

    def test_image_options_and_mode(self):
        opts = self.config()
        self.assertIs(opts['frame_row_pair'], True)
        self.assertNotIn('frame_neon_pair', opts)
        legacy = self.config(frame_row_pair=False)
        self.assertNotIn('frame_row_pair', legacy)
        for raw in (prefix('target'), prefix()+line(report())):
            parsed = live.parse_probe('frame', raw, opts)
            live.check_probe_mode('frame', parsed, opts)
            for old in (legacy, self.base.config()):
                with self.assertRaises(ValueError):
                    live.check_probe_mode('frame', parsed, old)
        for v in range(1,15):
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=v), opts)
        for key in ('frame_probe', 'muted_adsp', 'audio_workers_disabled', *MODES):
            for bad in (False, 1):
                with self.assertRaises(ValueError):
                    self.config(**{key:bad})
        for bad in (dict(extra=' audio=1'), dict(metal_lab=None), dict(frame_color_pair=True),
                    dict(frame_neon_pair=True), dict(frame_row_pair=1), dict(frame_row_pair=0),
                    dict(variants=dict(live=dict(kernel_args='autoreset=90 tb-g2=2 tb-live=1 tb-fb=3 audio=0')))):
            with self.assertRaises(ValueError):
                self.config(**bad)

    def test_progress_monitor_and_truncated_transport(self):
        opts = self.config()
        raw = prefix()+line(report())
        for image, parts, end in ((opts, [raw[:37], raw[37:], b''], 'eof'),
                                  (opts, [prefix(), b'{"incomplete"', ConnectionResetError()], 'reset'),
                                  (opts, [raw, TimeoutError()], 'timeout'), (self.base.config(), [raw,b''], 'eof')):
            monitor, stream, receipt, output = live.FrameProgress(image), Mock(), {}, StringIO()
            stream.recv.side_effect = parts
            with redirect_stdout(output):
                read = live.read_probe(stream, 'frame', receipt, monitor)
                monitor.flush()
            self.assertEqual(receipt['end'], end)
            self.assertEqual(read, prefix() if end == 'reset' else raw)
            self.assertEqual([s.split()[3] for s in output.getvalue().splitlines()],
                             list(STEPS) if image == opts else [])
            self.assertNotIn('row_pair', output.getvalue())
            self.assertNotIn('ok', output.getvalue())

    def test_raw_replay_and_compatibility(self):
        opts = self.config()
        self.base.fixture(opts, None)
        self.assertFalse(results.summarize(self.base.root)['capture_and_probes_ok'])
        raw = prefix() + line(report())
        for data, changes, good in ((raw, {}, True), (prefix(), {}, False), (raw, dict(end='reset'), False),
                                    (raw, dict(end='timeout'), False), (raw, dict(cpu=74201), False),
                                    (raw, dict(audio=1), False),
                                    (prefix(MARKS[0])+line(report(MARKS[0])), {}, False)):
            self.base.fixture(opts, data, **changes)
            r = results.summarize(self.base.root)
            self.assertIs(r['capture_and_probes_ok'], good)
            self.assertEqual(tuple(r['frame_memory_kib']), tuple(MEMORY(data)))
        for old, img in ((V13, self.config(frame_row_pair=False)), (V14, self.base.config())):
            self.base.fixture(img, old['prefix']()+line(old['report']()))
            self.assertTrue(results.summarize(self.base.root)['capture_and_probes_ok'])

    def test_raw_replay_rejects_metadata_and_type_mismatch(self):
        opts = self.config()
        raw = prefix()+line(report())
        for key in ('row_pair', 'ok', 'color_us'):
            rec = self.base.fixture(opts, raw)
            parsed = rec['probes']['frame']
            if key == 'color_us':
                parsed[key][0][0] = float(parsed[key][0][0])
            else:
                parsed[key] = 1
            self.base.save('live', rec)
            with self.assertRaises(ValueError):
                results.summarize(self.base.root)
        for conflict in (*({k:True} for k in ('frame_neon_pair', 'frame_color_pair', 'app', 'perf', 'video')),
                         *({k:False} for k in MODES), dict(seconds=90), dict(frame=False),
                         dict(muted_adsp=1), dict(frame_row_pair=1), dict(metal_lab=None)):
            self.base.fixture(opts | conflict, raw)
            with self.assertRaises(ValueError):
                results.summarize(self.base.root)


if __name__ == '__main__':
    unittest.main()
