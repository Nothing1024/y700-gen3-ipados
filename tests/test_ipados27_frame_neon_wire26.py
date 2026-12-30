# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v14 frame streams, image metadata and replay. No platform tools."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_live as live
import tb321fu_ipados27_results as results

BASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_full720_26.py')))
PARSE, MEMORY, line, STEPS, BLOCKS = (BASE[k] for k in ('PARSE', 'MEMORY', 'line', 'STEPS', 'BLOCKS'))
MODES = ('frame_progress', 'frame_deferred', 'frame_compact', 'frame_all', 'frame_profile',
         'frame_pair', 'frame_poll', 'frame_notify')
CONFLICTS = ('frame_color_pair', 'frame_full_res', 'frame_stripes', 'frame_single')


def prefix(last='done', **kw):
    return BASE['prefix'](14, last, **kw)


def report(stop=None, offset=0):
    return dict(BASE['report'](10, stop, offset), version=14, neon_pair=True)


def during_decode(i, j):
    r = report()
    r.update(status='convert', stage='idle', ok=False)
    for codec in (0, 1):
        n = 30 if codec < i else j if codec == i else 0
        first = sum(1 for k in range(n) if (k ^ codec) % 2 == 0)
        r['color_us'][codec] = [2*first, 3*first, 4*(n-first), 5*(n-first), 10*n]
        stage = 'prepared' if codec < i else 'convert' if codec == i else 'skipped'
        for group in ('clips', 'baseline'):
            r[group][codec] = BASE['movie'](10, codec, group == 'baseline', fault=stage,
                                            frames=n+int(i == codec), packed=n)
    return ('h264', 'hevc')[i] + '-' + str(29 if j == 29 else j//15*15), r


def upper_bound():
    # Maximal widths, even for mutually exclusive error states. Keep the v10
    # denominator and both the progress and terminal newlines in the budget.
    r = report()
    for c in r['clips'] + r['baseline']:
        c.update(stage='prepared', error=-2147483648, packed_bytes=90968, mismatches=921600,
                 failed_frame=29, slow_frames=30, slow_metal_frames=30, max_metal_us=999999)
        for k in ('crc32', 'source_crc32', 'readback_crc32'):
            c[k] = 4294967295
        for k in ('decode_us', 'draw_us', 'max_draw_us', 'prep_us', 'submit_us', 'wait_us', 'verify_us'):
            c[k] = 37999999
        if 'notify_us' in c:
            c.update(notify_us=37999999, max_notify_us=999999, notify_calls=1920,
                     notify_timeouts=1920, notify_immediate=30, notify_fallback=30)
        else:
            c.update(sleep_us=37999999, sleep_calls=37999999, sleep_over_5ms=37999999, max_sleep_us=37999999)
    r.update(ok=False, status='snapshot', stage='exception', elapsed_us=37999999, cpu_mc=150000,
             gpu_mc=-40000, color_us=[[37999999]*5]*2)
    return prefix(sample=(55,150000,-40000), us=37999999) + line(r)


def triple(t, cpu=74200, audio=0):
    def record(tag, fields):
        data = bytearray(tag + bytes(248))
        for word, value in ({2:t, 3:1000*t} | fields).items():
            struct.pack_into('<I', data, 4*word, value)
        struct.pack_into('<I', data, 252, zlib.crc32(data[:252]))
        return bytes(data)
    p = record(b'TBG2SUM4', {4:0x101, 5:(5000 << 16) | t//5, 34:3, 35:cpu, 36:63100})
    link = int.from_bytes(p[252:], 'little')
    return p + record(b'TBG2AUX5', {52:100, 62:link}) + record(b'TBG2RAD1', {4:1, 60:audio, 62:link})


class NeonWire(unittest.TestCase):
    def test_only_exact_v14(self):
        valid = prefix()+line(report())
        self.assertEqual(PARSE(valid), report())
        self.assertEqual(tuple(MEMORY(valid)), STEPS)
        for v in (9, 10, 11):
            old = BASE['report'](v)
            self.assertEqual(PARSE(BASE['prefix'](v) + line(old)), old)
            for raw in (prefix()+line(old), BASE['prefix'](v)+line(report()),
                        BASE['prefix'](v)+line(dict(old, neon_pair=True))):
                with self.assertRaises(ValueError):
                    PARSE(raw)
        for flag in (1, 0, False, None, 'true', [], {}):
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(dict(report(), neon_pair=flag)))
        for key in ('neon_pair', 'color_us', 'clips', 'baseline'):
            bad = report()
            del bad[key]
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(bad))
        with self.assertRaises(ValueError):
            PARSE(valid.replace(b'"neon_pair":true', b'"neon_pair":true,"neon_pair":true'))

    def test_color_timings_and_shared_work(self):
        for i in (0, 1):
            for j in range(30):
                last, r = during_decode(i, j)
                self.assertEqual(PARSE(prefix(last)+line(r)), r)
                for k, valid in enumerate(r['color_us'][i]):
                    r['color_us'][i][k] = 0 if valid else 1
                    with self.assertRaises(ValueError):
                        PARSE(prefix(last)+line(r))
                    r['color_us'][i][k] = valid
        for group in ([], [100]*4, [100]*6, [15, 15, 15, 15, 59], [15, 15, 15, 15, 50001],
                      *([n, 15, 15, 15, 90] for n in (14, -1, True, 15.0, '15', None))):
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(dict(report(), color_us=[group, group])))
        # Both NEON sweeps and the containing extra time are already in decode_us.
        self.assertTrue(PARSE(prefix()+line(dict(report(), color_us=[[15]*4+[50000]]*2)))['ok'])
        for elapsed in (2739999, 6000000, 38000000):
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(dict(report(), elapsed_us=elapsed)))
        for field, value in (('source_crc32',0), ('checked',110592000), ('prefetched',1), ('notify_calls',1921)):
            r = report()
            r['clips'][0][field] = value
            with self.assertRaises(ValueError):
                PARSE(prefix()+line(r))

    def test_all_readback_failures_and_prefixes(self):
        for k, stop in enumerate(BLOCKS):
            for offset in range(15):
                r = report(stop, offset)
                self.assertEqual(PARSE(prefix(stop)+line(r)), r)
                with self.assertRaises(ValueError):
                    PARSE(prefix(BLOCKS[(k+1) % 8])+line(r))
        for i, step in enumerate(STEPS):
            row = PARSE(prefix(step))
            self.assertEqual((row['ok'], row['version'], row['stage'], row['status']),
                             (False, 14, step, 'interrupted'))
            for key in ('neon_pair', 'color_us', 'clips', 'baseline'):
                self.assertNotIn(key, row)
            self.assertEqual(tuple(MEMORY(prefix(step))), STEPS[:i+1])
            data = prefix().splitlines(keepends=True)
            del data[i]
            with self.assertRaises(ValueError):
                PARSE(b''.join(data)+line(report()))

    def test_budget_and_heat(self):
        data = prefix()+line(report())
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertTrue(PARSE(data.rjust(4096))['ok'])
        for bad in (data.rjust(4097), data[:-1], data.replace(b'"v":14', b'"v":10', 1),
                    data.replace(b'"us":25000000', b'"us":38000000', 1),
                    data.replace(b'"kb":4294967295', b'"kb":4294967296', 1)):
            with self.assertRaises(ValueError):
                PARSE(bad)
        for sample in ((40,1,1), (45,80000,1), (50,1,80000), (55,0,0)):
            with self.assertRaises(ValueError):
                PARSE(prefix(sample=sample))
        for sample, reason in (((0,0,0),'snapshot'), ((55,80000,-40000),'thermal')):
            r = dict(report(), t=sample[0], cpu_mc=sample[1], gpu_mc=sample[2], stage='idle',
                     status=reason, ok=False, elapsed_us=0, color_us=[[0]*5]*2)
            for group in ('clips', 'baseline'):
                r[group] = [BASE['movie'](10, i, group == 'baseline', fault='skipped', frames=0, packed=0)
                            for i in (0,1)]
            self.assertEqual(PARSE(prefix('sample', sample=sample)+line(r)), r)
        host = line(dict(report(), platform='macos', t=0, cpu_mc=0, gpu_mc=0))
        self.assertTrue(BASE['WIRE']['_parse_stream'](prefix(host=True, sample=(0,0,0), us=7999999)+host,
                                                    host=True)['ok'])


class NeonCapture(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def save(self, name, value):
        (self.root / (name+'.json')).write_text(json.dumps(value))

    def config(self, **changes):
        args = 'autoreset=95 tb-g2=2 tb-live=1 tb-fb=3 adsp=2 battery=1 audio=0'
        opts = dict(kernel_sha256='a'*64, audio_workers_disabled=True, muted_adsp=True,
                    metal_lab='small', metal_executable_sha256='b'*64, frame_probe=True,
                    variants=dict(live=dict(kernel_args=args+changes.pop('extra', ''))),
                    addon_files=['wifi-bin/tb321fu-telemetry27', 'wifi-bin/tb321fu-frame27'],
                    frame_neon_pair=True, **dict.fromkeys(MODES, True))
        self.save('check_report', opts | changes)
        with patch.object(live, 'verify_live_image', return_value='c'*64):
            return live.config(self.root / 'check_live.img')

    def test_mode_and_image_constraints(self):
        opts = self.config()
        self.assertIs(opts['frame_neon_pair'], True)
        old = self.config(frame_neon_pair=False, frame_color_pair=True)
        self.assertNotIn('frame_neon_pair', old)
        for raw in (prefix('target'), prefix()+line(report())):
            parsed = live.parse_probe('frame', raw, opts)
            live.check_probe_mode('frame', parsed, opts)
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame', parsed, old)
        for v in range(1,14):
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=v), opts)
        for key in ('frame_probe', 'muted_adsp', 'audio_workers_disabled', *MODES):
            for bad in (False, 1):
                with self.assertRaises(ValueError):
                    self.config(**{key:bad})
        for extra in (*({k: True} for k in CONFLICTS), dict(extra=' audio=1'), dict(metal_lab=None),
                      dict(frame_neon_pair=1), dict(frame_neon_pair=0), dict(frame_neon_pair=None),
                      dict(variants=dict(live=dict(kernel_args='autoreset=90 tb-g2=2 tb-live=1 tb-fb=3 audio=0')))):
            with self.assertRaises(ValueError):
                self.config(**extra)

    def test_progress_is_not_a_completion_receipt(self):
        opts = self.config()
        raw = prefix()+line(report())
        for image, parts, end in ((opts, [raw[:37], raw[37:], b''], 'eof'),
                                  (opts, [prefix(), b'{"incomplete"', ConnectionResetError()], 'reset'),
                                  (opts, [raw, TimeoutError()], 'timeout'),
                                  (self.config(frame_neon_pair=False, frame_color_pair=True), [raw,b''], 'eof')):
            monitor, stream, receipt, output = live.FrameProgress(image), Mock(), {}, StringIO()
            stream.recv.side_effect = parts
            with redirect_stdout(output):
                read = live.read_probe(stream, 'frame', receipt, monitor)
                monitor.flush()
            self.assertEqual(receipt['end'],end)
            self.assertEqual(read, prefix() if end == 'reset' else raw)
            self.assertEqual([s.split()[3] for s in output.getvalue().splitlines()],
                             list(STEPS) if image == opts else [])
            self.assertNotIn('neon_pair', output.getvalue())
            self.assertNotIn('ok', output.getvalue())

    def fixture(self, opts, data, *, end='eof', cpu=74200, audio=0):
        self.save('image', opts)
        meta = dict(ok=True, sda17_header_matches_backup=True, build='24A446',
                    data=dict(generation=1, seed_identity_sha256='a'*64, pages=1, present_pages=1))
        for key in ('before', 'after'):
            self.save(key, meta)
        snapshots = []
        for t in (45,90):
            b = triple(t, cpu, audio)
            (self.root / f't{t:03}.bin').write_bytes(b)
            snapshots.append(live.DECODER['decode_live'](b))
        if data:
            (self.root / 'frame.jsonl').write_bytes(data)
        probes = {'frame':PARSE(data)} if data else {}
        rec = dict(probes=probes, snapshots=snapshots, transport=dict(frame=dict(end=end)), read_diagnostics={})
        self.save('live', rec)
        return rec

    def test_replay_eof_temperature_and_silence(self):
        opts = self.config()
        self.fixture(opts, None)
        self.assertFalse(results.summarize(self.root)['capture_and_probes_ok'])
        raw = prefix()+line(report())
        for data, changes, good in ((raw, {}, True), (prefix(), {}, False), (raw, dict(end='reset'), False),
                                    (raw, dict(end='timeout'), False), (raw, dict(cpu=74201), False),
                                    (raw, dict(audio=1), False),
                                    (prefix(BLOCKS[0])+line(report(BLOCKS[0])), {}, False)):
            self.fixture(opts, data, **changes)
            r = results.summarize(self.root)
            self.assertIs(r['capture_and_probes_ok'], good)
            self.assertEqual(tuple(r['frame_memory_kib']), tuple(MEMORY(data)))
        old = self.config(frame_neon_pair=False, frame_color_pair=True)
        self.fixture(old, BASE['prefix'](10)+line(BASE['report'](10)))
        self.assertTrue(results.summarize(self.root)['capture_and_probes_ok'])

    def test_replay_rejects_flag_conflicts_and_typed_changes(self):
        opts = self.config()
        raw = prefix()+line(report())
        for key in ('neon_pair','ok'):
            rec = self.fixture(opts, raw)
            rec['probes']['frame'][key] = 1
            self.save('live', rec)
            with self.assertRaises(ValueError):
                results.summarize(self.root)
        for conflict in (*({k:True} for k in (*CONFLICTS, 'app', 'perf', 'video')), *({k:False} for k in MODES),
                         dict(seconds=90), dict(frame=False), dict(muted_adsp=1), dict(metal_lab=None)):
            self.fixture(opts | conflict, raw)
            with self.assertRaises(ValueError):
                results.summarize(self.root)

    def test_replay_uses_one_raw_frame_for_terminal_and_memory(self):
        raw = prefix()+line(report())
        self.fixture(self.config(), raw)
        read, calls = Path.read_bytes, []
        def observe(path):
            if path.name == 'frame.jsonl':
                calls.append(path)
            return read(path)
        with patch.object(Path, 'read_bytes', observe):
            self.assertTrue(results.summarize(self.root)['capture_and_probes_ok'])
        self.assertEqual(len(calls),1)


if __name__ == '__main__':
    unittest.main()
