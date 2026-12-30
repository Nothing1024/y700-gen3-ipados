# SPDX-License-Identifier: BSD-2-Clause-Patent
"""FNS1 is opt-in, attached to one CPU2 prefix and never infers missing work."""
import copy
import json
from pathlib import Path
import runpy
import socket
import struct
import unittest
from unittest.mock import ANY, Mock, patch
import zlib

B = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_commit_capture47.py')))
T = B['T']
live = T['THERMAL']['live']
stats = live.fence_stats
summarize = T['THERMAL']['summarize']
ARGS = [*B['ARGS'], '--gpu-fences']
FLAG = 'gpu_fences'
ERROR = FLAG + '_history_invalid'


def block(cpu, states):
    n = len(states)
    packed = sum(s << (4 * i) for i, s in enumerate(states)) | (n << 72)
    data = b'TBG2FNS1' + packed.to_bytes(12, 'little') + cpu[n * 192 - 8:n * 192 - 4]
    return data + struct.pack('<I', zlib.crc32(data))


def row(t, code, a=0, b=0):
    return dict(t=t, elapsed_ms=t * 1000, status=code, submitted=a, retired=b)


class FenceWire(unittest.TestCase):
    def setUp(self):
        case = B['BatchCapture']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.batch = case
        self.runs = case.case.runs
        self.runs.opts = dict(self.runs.opts, gpu_fences=True)
        self.runs.save('image', self.runs.opts)
        self.root = self.runs.root
        self.path = self.root / 'gpu_fences_history.bin'
        self.cpu = self.runs.base.cpu
        self.shots = self.runs.base.shots
        self.raw = block(self.cpu, [5] * 18)

    def capture(self, damage=None, **opts):
        def extend(i, t, data):
            n = t // 5
            cpu = self.cpu[:n * 192].ljust(3456, b'\0')
            data = data[:1024] + cpu + data[4480:] + block(cpu, [5] * n)
            self.assertEqual(len(data), 12284)
            return damage(i, t, data) if damage else data
        return self.runs.capture(extend, timing=self.batch.history, **opts)

    def test_exact_receive_and_replay(self):
        route = Mock()
        route.match.return_value = 42
        with (patch.object(live.usb, 'mux_socket') as mux,
              patch.object(live.usb, 'call', side_effect=[{}, dict(MessageType='Result', Number=0)]) as ask,
              patch.object(live.usb, 'exact', return_value=bytes(12284)) as read):
            self.assertEqual(len(live.get_payload(route, 'snapshot_gpu_fences')), 12284)
            read.assert_called_once_with(ANY, 12284)
            self.assertEqual(mux.call_count, 2)
            self.assertEqual(ask.call_args.args[1]['PortNumber'], socket.htons(43271))
        observed, result = self.capture(start=25)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(observed[FLAG], result[FLAG])
        self.assertEqual(result[FLAG]['valid_s'], list(stats.TIMES))
        self.assertEqual(len(result[FLAG]['intervals']), 17)
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertEqual(self.runs.path.read_bytes(), self.runs.detail)
        for key, value in ((FLAG, False), (FLAG, 1), (FLAG, None), ('bt_commit', False),
                           ('thermal_runs', False), ('muted_adsp', False), ('seconds', 90)):
            self.runs.save('image', self.runs.opts | {key: value})
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.runs.save('image', self.runs.opts)
        for key in ('complete', 'valid_s', 'intervals', 'observations'):
            altered = copy.deepcopy(observed)
            altered[FLAG][key] = 1 if key == 'complete' else []
            self.runs.save('live', altered)
            with self.assertRaises(ValueError):
                summarize(self.root)
        self.runs.save('live', observed)
        self.path.write_bytes(block(self.cpu, [5] * 17 + [3]))
        with self.assertRaises(ValueError):
            summarize(self.root)

    def test_bad_read_keeps_earlier_histories_and_vetoes_acceptance(self):
        def corrupt(i, t, data):
            if t == 20:
                return data[:-28]
            if t == 30:
                return data + b'x'
            if t == 45:
                return data[:-28] + block(self.cpu, [5] * 8)
            if t == 50:
                return data[:-28] + block(self.cpu, [3] + [5] * 9)
            return data
        observed, result = self.capture(corrupt)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertEqual(result['diagnostics'][ERROR], 4)
        self.assertTrue(observed[FLAG]['complete'])
        self.assertTrue(result['bt_timing']['complete'])
        self.assertEqual(self.path.read_bytes(), self.raw)

    def test_missing_final_read_and_late_anchors(self):
        observed, result = self.capture(lambda i, t, data: data[:-28] if t == 90 else data,
                                        start=25, missing_anchor=True)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertFalse(observed[FLAG]['complete'])
        self.assertEqual(observed[FLAG]['unbound_s'], [5])
        self.assertEqual(observed[FLAG]['valid_s'], list(range(10, 90, 5)))
        self.assertEqual(self.path.read_bytes(), block(self.cpu, [5] * 17))

    def test_exact_pair_crc_offsets_and_sparse_slots(self):
        stream = stats.Stream()
        submit = lambda raw, cpu=self.cpu: stream.merge(raw, cpu, cpu, self.shots, 90)
        for k in range(28):
            with self.assertRaises(ValueError):
                submit(self.raw[:k])
        for i in range(224):
            data = bytearray(self.raw)
            data[i // 8] ^= 1 << (i % 8)
            with self.assertRaises(ValueError):
                submit(bytes(data))
        for i in (0, 3, 9, 17):
            cpu = bytearray(self.cpu)
            cpu[192 * i + 151] ^= 1
            with self.assertRaises(ValueError):
                submit(self.raw, bytes(cpu))
        update = B['update']
        for words in ({4: 0x2055}, {4: 0x1355}, {4: 0x3255}, {4: 0x1155}, {4: 0x1205},
                      {2: 0x55555558}, {3: 0x50555555}, {5: 17}, {0: 0}):
            with self.assertRaises(ValueError):
                submit(update(self.raw, words))
        hole = self.cpu[:192] + bytes(192) + self.cpu[384:]
        with self.assertRaises(ValueError):
            submit(self.raw, hole)
        sparse = block(hole, [5, 0] + [5] * 16)
        self.assertEqual(submit(sparse, hole), sparse)
        partial = stats.summarize_bytes(sparse, hole, self.shots, 95)
        self.assertFalse(partial['complete'])
        self.assertNotIn(10, partial['samples_s'])
        self.assertEqual(len(partial['intervals']), 15)
        with self.assertRaises(ValueError):
            submit(self.raw)  # Cannot fill a genuine hole below the acquired mark.

    def test_newer_prefix_must_wait_and_stay_identical(self):
        stream = stats.Stream()
        before = self.cpu[:192] + bytes(3456 - 192)
        next_cpu = self.cpu[:384] + bytes(3456 - 384)
        raw = block(self.cpu, [1, 5])
        self.assertIsNone(stream.merge(raw, next_cpu, before, {5: self.shots[5]}, 5))
        for wrong in ([1], [1, 3], [2, 5]):
            bad = before if len(wrong) == 1 else next_cpu
            with self.assertRaises(ValueError):
                stream.merge(block(bad, wrong), bad, bad, self.shots, 10)
        with self.assertRaises(ValueError):
            stream.merge(raw, next_cpu, before, self.shots, 10)
        with self.assertRaises(ValueError):
            stream.bind({10: self.shots[5]})
        self.assertEqual(stream.merge(raw, next_cpu, next_cpu, self.shots, 10), raw)
        self.assertEqual(stats.summarize_bytes(raw, self.cpu, self.shots, 95)['valid_s'], [10])

    def test_status_and_deltas(self):
        samples = [row(5, 'S'), row(10, 'P'), row(15, 'L'), row(20, 'U', 4, 8), row(25, 'V'),
                   row(30, 'V', 6, 6), row(35, 'L'), row(40, 'V', 4, 3), row(45, 'V', 5, 5),
                   row(50, 'V', 6, 6), row(55, 'R', 7, 8), row(60, 'X')]
        result = stats.summarize_rows(samples, 95)
        self.assertEqual(result['valid_s'], [25, 30, 45, 50])
        self.assertEqual(result['decreases_s'], [40])
        self.assertEqual([r['submitted'] for r in result['intervals']], [6, 1])
        for code, a, b in [('S', 1, 1), ('P', 0, 1), ('L', 1, 0), ('R', 1, 1), ('V', 1, 2),
                           ('V', True, 1), ('V', 1 << 32, 1), ('U', -1, 0), ('', 0, 0), ('PV', 0, 0)]:
            with self.assertRaises(ValueError):
                stats.summarize_rows([row(5, code, a, b)], 95)
        for code in 'SPLUVRX':
            samples = [row(t, code, 0, int(code == 'R')) for t in stats.TIMES]
            self.assertEqual(stats.summarize_rows(samples, 95)['complete'], code not in 'RX')
        for ms in (3999, 4000, 6000, 6001):
            rows = [row(5, 'V'), dict(row(10, 'V'), elapsed_ms=ms + 5000)]
            self.assertEqual(len(stats.summarize_rows(rows, 95)['intervals']), int(4000 <= ms <= 6000))


class FencePack(unittest.TestCase):
    def test_explicit_chain_kernel_tool_and_manifest(self):
        case = T['TimingPack']()
        case.setUpClass()
        for missing in ('--bt-commit', '--bt-accept', '--bt-timing', '--idle-detail', '--thermal-runs'):
            case.reject([k for k in ARGS if k != missing])
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path/'bin/tb321fu-telemetry27'))
        base = case.gate.SILENT_KERNEL + b' tb-gi\0 tb-th\0 tb-bm\0 TBG2BTT2\0 TBG2BTT3\0'
        for partial in (b'', b' tb-fn\0', b' TBG2FNS1\0', b' tb-fn\0 TBG2FNS1bad\0'):
            with (patch.object(case.gate, 'SILENT_KERNEL', base + partial),
                  self.assertRaisesRegex(SystemExit, 'GPU progress history')):
                case.harness.simulate(case, ARGS, reader=reader, peaks_kernel=True)
        reader.assert_not_called()
        with patch.object(case.gate, 'SILENT_KERNEL', base + b' tb-fn\0 TBG2FNS1\0'):
            _, report, opts = case.harness.simulate(case, ARGS, reader=reader, peaks_kernel=True)
        for obj in (reader.call_args.kwargs, report, opts):
            for flag in ('gpu_fences', 'bt_commit', 'bt_accept', 'bt_timing'):
                self.assertIs(obj[flag], True)
        line = report['variants']['live']['kernel_args']
        self.assertEqual([a for a in line.split() if a.startswith('tb-fn')], ['tb-fn=1'])
        gate = case.gate
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1)
        prefix = ' '.join(f'{k}={v}' for k, v in gate.REQUIRED.items()) + ' '

        def check(cmd):
            gate.validate_args(prefix + cmd, init=False, features=features, allow_audio=True)

        def reject(bad):
            with (patch.object(Path, 'read_bytes', return_value=json.dumps(bad).encode()),
                  self.assertRaises(ValueError)):
                case.live.config(Path('mock_live.img'))

        check(line)
        for field in ('gpu_fences', 'bt_commit'):
            for bad in (0, 1, False, None, '1'):
                reject(report | {field: bad})
        for bad in ('tb-fn', 'tb-fn=', 'tb-fn=0', 'tb-fn=01', 'tb-fn=2', 'tb-fn=1 tb-fn=1', ''):
            changed = copy.deepcopy(report)
            cmd = line.replace('tb-fn=1', bad)
            changed['variants']['live']['kernel_args'] = cmd
            reject(changed)
            if bad:
                with self.assertRaises(ValueError):
                    check(cmd)
        for bad in ('tb-fn=1', 'tb-fn=0', 'tb-fn'):
            with self.assertRaises(ValueError):
                gate.validate_extra([bad], allow_audio=True)
        for bad in ('tb-bm=1', 'tb-bm=2', ''):
            with self.assertRaises(ValueError):
                check(line.replace('tb-bm=3', bad))
        for value in (1, True, None):
            with self.assertRaises(ValueError):
                case.pack['stage_live_tools']([], None, video=False, gpu_fences=value)


if __name__ == '__main__':
    unittest.main()
