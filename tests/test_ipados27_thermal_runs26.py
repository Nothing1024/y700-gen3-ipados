# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent THR1 counters, binding, immutable history and TMP1 cross-checks."""
from itertools import product
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_thermal_peaks as peaks
import tb321fu_ipados27_thermal_runs as runs


TIMES = list(range(5, 91, 5))
LIMIT = (1 << 32) - 1
FIELDS = ('cpu_valid', 'cpu_hot', 'cpu_starts', 'cpu_current', 'cpu_longest',
          'gpu_valid', 'gpu_hot', 'gpu_starts', 'gpu_current', 'gpu_longest')
CPU = dict(cpu_d0=94900, cpu_d1=40000, cpu_d2=50000, cpu_d3=30000, cpuss=60000)


def counters(sequence):
    # H is valid and hot, C valid and cool, X invalid. Both C and X break a run.
    parts = sequence.replace('C', 'X').split('X')
    return (len(sequence) - sequence.count('X'), sequence.count('H'), sum(map(bool, parts)),
            len(parts[-1]), max(map(len, parts)))


def observation(t, cpu, gpu=None):
    if gpu is None:
        gpu = cpu
    assert len(cpu) == len(gpu)
    row = dict(t=t, elapsed_ms=t*1000, thermal_samples=len(cpu))
    if cpu:
        row.update(zip(FIELDS, counters(cpu) + counters(gpu), strict=True))
    return row


def update(block, fields):
    data = bytearray(block)
    for index, value in fields.items():
        struct.pack_into('<I', data, index*4, value & LIMIT)
    struct.pack_into('<I', data, len(data)-4, zlib.crc32(data[:-4]))
    return bytes(data)


def triple(t, count, *, stage=2, cpu=None, gpu=None, marker=0):
    clock = {2: t, 3: t*1000}
    mask = int(cpu is not None) | (int(gpu is not None) << 1)
    primary = update(b'TBG2SUM4' + bytes(248), {**clock, 4: 65, 5: 5000 << 16 | (t//5), 7: marker,
                     34: mask, 35: cpu or 0, 36: gpu or 0})
    common = {**clock, 62: int.from_bytes(primary[252:], 'little')}
    aux = update(b'TBG2AUX5' + bytes(248), {**common, 48: stage, 49: count})
    radio = update(b'TBG2RAD1' + bytes(248), {**common, 4: 1, 5: 901234567})
    return primary + aux + radio


def packet(anchor, row):
    fields = {2: row['t'], 3: row['elapsed_ms'], 4: row['thermal_samples'],
              15: int.from_bytes(anchor[252:256], 'little')}
    fields.update((i, row.get(k, 0)) for i, k in enumerate(FIELDS, 5))
    return update(b'TBG2THR1' + bytes(60), fields)


def slots(rows):
    return b''.join(rows.get(t, bytes(68)) for t in TIMES)


def check_pair(row, values):
    match = {k: row[k] for k in ('t', 'elapsed_ms', 'thermal_samples')}
    if row['thermal_samples']:
        match['peaks_mc'] = values
    return runs.validate_peaks(runs.summarize_rows([row], 95), peaks.summarize_rows([match], 95))


class ThermalRuns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.anchors = {t: triple(t, t) for t in TIMES}
        self.rows = {t: observation(t, 'H'*t, 'HCXCH'*(t//5)) for t in TIMES}
        self.raw = {t: packet(self.anchors[t], row) for t, row in self.rows.items()}

    def publish(self, skip=()):
        for t, sample in self.anchors.items():
            if t not in skip:
                (self.folder / f't{t:03}.bin').write_bytes(sample)

    def test_full_capture_anonymous_and_deltas(self):
        self.publish()
        self.assertEqual((runs.ROW_BYTES, runs.HISTORY_BYTES, runs.EMPTY), (68, 1224, bytes(1224)))
        self.assertEqual(runs.FIELDS, FIELDS)
        data = runs.summarize(slots(self.raw), self.folder, 95)
        self.assertTrue(data['complete'])
        self.assertEqual(data['observations'], list(self.rows.values()))
        self.assertEqual(data['samples_s'], TIMES)
        self.assertEqual(len(data['intervals']), 17)
        self.assertEqual(data['intervals'][0], dict(
            from_s=5, to_s=10, elapsed_ms=5000, comparable=True, issues=[],
            delta=dict(thermal_samples=5, cpu_valid=5, cpu_hot=5, cpu_starts=0,
                       gpu_valid=4, gpu_hot=2, gpu_starts=1)))
        self.assertEqual(data['observations'][-1]['cpu_longest'], 90)
        text = json.dumps(data)
        self.assertEqual(runs.summarize_rows(json.loads(text)['observations'], 95), data)
        for private in ('901234567', 'pid', 'address', 'path', str(self.folder)):
            self.assertNotIn(private, text.lower())
        self.assertFalse(runs.summarize_rows(data['observations'], 90)['complete'])

    def test_full_binding_and_wire_format(self):
        anchor, raw = self.anchors[5], self.raw[5]
        other = triple(5, 5, marker=999)
        for bad in (bytearray(anchor), anchor[:-1], anchor+b'x', other, self.anchors[10],
                    anchor[:256]+other[256:], anchor[:512]+other[512:],
                    triple(5, 6), triple(5, 5, stage=1)):
            with self.assertRaises(ValueError):
                runs.decode(raw, bad)
        for block in range(3):
            bad = bytearray(anchor)
            bad[256*block+40] ^= 1
            with self.assertRaises(ValueError):
                runs.decode(raw, bytes(bad))
        for bad in (raw[:-1], raw+b'x', bytearray(raw), raw[:-1]+bytes([raw[-1] ^ 1]),
                    update(raw, {1: 0}), update(raw, {2: 10}), update(raw, {3: 0}),
                    update(raw, {15: 0}), update(raw, {4: 6}), update(raw, {14: 10})):
            with self.assertRaises(ValueError):
                runs.decode(bad, anchor)
        with self.assertRaises(ValueError):
            peaks.decode(raw, anchor)
        (self.folder/'t005.bin').write_bytes(other)
        with self.assertRaises(ValueError):
            runs.summarize(slots(self.raw), self.folder, 95)

    def test_current_temperatures_partial_cpu_and_equal_thresholds(self):
        for cpu, gpu, cm, gm in (('H', 'H', 95000, 80000), ('C', 'C', 94900, 79900),
                                ('X', 'C', 99000, -20000), ('HX', 'HX', 97000, None),
                                ('XH', 'CH', 110000, 80000), ('CC', 'HC', -100, 0)):
            row = observation(5, cpu, gpu)
            anchor = triple(5, len(cpu), cpu=cm, gpu=gm)
            self.assertEqual(runs.decode(packet(anchor, row), anchor), row)
        for cpu, gpu, cm, gm in (('H', 'C', 94900, 79900), ('C', 'C', 95000, 0),
                                ('X', 'H', None, 79900), ('X', 'C', None, 80000),
                                ('H', 'X', 95000, 0), ('HX', 'HX', 95000, 79900)):
            anchor = triple(5, len(cpu), cpu=cm, gpu=gm)
            with self.assertRaises(ValueError):
                runs.decode(packet(anchor, observation(5, cpu, gpu)), anchor)

    def test_missing_unbound_failed_read_and_repeated_generation(self):
        del self.raw[15]
        self.raw[20] = packet(self.anchors[20], dict(self.rows[10], t=20, elapsed_ms=20000))
        self.raw[25] = packet(self.anchors[25], observation(25, ''))
        for anchor in (triple(5, 0, stage=0), triple(5, 5), triple(5, 2, stage=1)):
            row = observation(5, '')
            raw = packet(anchor, row)
            self.assertEqual(runs.decode(raw, anchor), row)
            for i in range(5, 15):
                with self.assertRaises(ValueError):
                    runs.decode(update(raw, {i: 1}), anchor)
        self.anchors[30] = triple(30, 10)
        self.publish(skip=(20,))
        self.raw[30] = packet(self.anchors[30], dict(self.rows[10], t=30, elapsed_ms=30000))
        result = runs.summarize(slots(self.raw), self.folder, 95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['missing_s'], [15])
        self.assertEqual(result['unbound_s'], [20])
        self.assertEqual(result['unpublished_s'], [25])
        self.assertEqual(result['repeated_s'], [30])
        self.assertEqual(result['intervals'][1]['issues'], ['gap', 'unpublished'])
        self.assertEqual(result['intervals'][2]['delta'], {})
        self.assertFalse(result['intervals'][2]['comparable'])
        self.assertEqual(result, runs.summarize_rows(result['observations'], 95, unbound_s=[20]))
        self.assertEqual(runs.summarize(runs.EMPTY, self.folder, 95)['missing_s'], TIMES)
        for cpu, gpu, complete in (('', '', False), ('X', 'C', False), ('C', 'X', False), ('C', 'C', True)):
            rows = [observation(t, cpu, gpu) for t in TIMES]
            rows[1] = observation(10, '')
            report = runs.summarize_rows(rows, 95)
            self.assertEqual(report['complete'], complete)
            self.assertEqual(report['intervals'][-1]['issues'], ['repeated' if cpu else 'unpublished'])
            self.assertEqual(report['intervals'][-1]['delta'], {})

    def test_no_wrap_no_reset_and_exact_transitions(self):
        cold = observation(5, 'C')
        maximum = {**cold, 'thermal_samples': LIMIT, 'cpu_valid': LIMIT, 'gpu_valid': LIMIT}
        self.assertFalse(runs.summarize_rows([maximum], 95)['complete'])
        for a, b in ((maximum, observation(15, 'C')),
                     (observation(5, 'XH'), observation(15, 'HHH')),
                     (observation(5, 'HC'), observation(15, 'CH')),
                     (observation(5, 'HHX'), observation(15, 'CHHH')),
                     (observation(5, 'HXH'), observation(15, 'HHXH'))):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                runs.summarize_rows([a, observation(10, ''), b], 95)
        before = observation(5, 'HH')
        for seq in ('HHH', 'HHXH', 'HHHXHH', 'HHHHXHC', 'HHHHHXHHC', 'HHHHXHHHHH'):
            runs.summarize_rows([before, observation(10, seq)], 95)
        for row in (dict(cold, extra=0), dict(cold, t=5.0), dict(cold, cpu_hot=True),
                    dict(cold, cpu_valid=-1), dict(cold, thermal_samples=LIMIT+1),
                    dict(cold, gpu_current=1), dict(cold, thermal_samples=0), {}):
            with self.assertRaises(ValueError):
                runs.summarize_rows([row], 95)
        for invalid in (0, False, 95.0, -1):
            with self.assertRaises(ValueError):
                runs.summarize_rows([cold], invalid)
        for times in ([5], [10, 10], [15, 10], [False], [95], None):
            with self.assertRaises(ValueError):
                runs.summarize_rows([cold], 95, unbound_s=times)

    def test_all_short_run_transitions_with_unavailable_readings(self):
        for n in range(1, 7):
            for seq in product('CHX', repeat=n):
                s = ''.join(seq)
                for k in range(1, n):
                    runs.summarize_rows([observation(5, s[:k]), observation(10, s)], 95)

    def test_immutable_and_atomic_history(self):
        raw = slots(self.raw)
        seed = runs.merge(runs.EMPTY, raw, 10)
        self.assertEqual(seed, raw[:136] + bytes(1088))
        self.assertEqual(runs.merge(seed, runs.EMPTY, 20), seed)
        self.assertEqual(runs.merge(raw, seed, 5), raw)
        self.assertEqual(runs.merge(seed, raw, 90), raw)
        self.assertEqual(runs.merge(runs.EMPTY, raw, 0), runs.EMPTY)
        for bad in (True, -1, 0.0):
            with self.assertRaises(ValueError):
                runs.merge(runs.EMPTY, raw, bad)
        for t in (10, 15):
            other = slots({t: packet(self.anchors[t], observation(t, 'C'*t))})
            with self.assertRaises(ValueError):
                runs.merge(seed, other, 15)
        for bad in (bytearray(raw), raw[:-1], raw+b'x', raw[:-68]+self.raw[85],
                    raw[:-68]+update(self.raw[90], {3: 85000}), bytes(1152), bytes(1080)):
            for action in (lambda: runs.merge(bad, raw, 5), lambda: runs.merge(seed, bad, 10),
                           lambda: runs.checkpoint(self.folder, bad), lambda: runs.summarize(bad, self.folder, 95)):
                with self.assertRaises(ValueError):
                    action()
        dest = self.folder/'thermal_runs_history.bin'
        runs.checkpoint(self.folder, seed)
        with mock.patch.object(Path, 'replace', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                runs.checkpoint(self.folder, raw)
        self.assertEqual(dest.read_bytes(), seed)
        self.assertEqual(list(self.folder.iterdir()), [dest])
        runs.checkpoint(self.folder, raw)
        self.assertEqual(dest.read_bytes(), raw)

    def test_peak_evidence_cannot_give_duration(self):
        high = dict(CPU, cpuss=95000, gpu=80000)
        for seq in ('H', 'HC', 'XHCXH', 'HHHCHH', 'CHCHC', 'HHHHHH'):
            self.assertIsNone(check_pair(observation(5, seq), high))
        # A high CPU peak can come from an incomplete group publication.
        check_pair(observation(5, 'X', 'C'), dict(cpu_d2=95000, gpu=79900))
        check_pair(observation(5, 'XC', 'XC'), dict(high, gpu=79900))
        check_pair(observation(5, 'XX', 'XX'), dict(CPU, cpu_d2=100000))
        check_pair(observation(5, 'C', 'X'), CPU)
        check_pair(observation(5, 'X'), {})
        check_pair(observation(5, ''), {})
        for cpu, gpu, values in (('C', 'H', high), ('H', 'H', dict(CPU, gpu=80000)),
                                 ('C', 'H', dict(cpu_d0=10000, gpu=80000)), ('H', 'H', dict(high, gpu=79900)),
                                 ('H', 'C', high), ('H', 'X', high), ('C', 'C', CPU), ('X', 'X', CPU)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                check_pair(observation(5, cpu, gpu), values)

    def test_peak_binding_skips_unmatched_slots_only(self):
        detail = runs.summarize_rows([observation(5, 'C')], 95)
        base = dict(t=5, elapsed_ms=5000, thermal_samples=1, peaks_mc=dict(CPU, gpu=50000))
        for bad in (dict(base, elapsed_ms=5001), dict(base, thermal_samples=2),
                    dict(t=5, elapsed_ms=5000, thermal_samples=0)):
            with self.assertRaises(ValueError):
                runs.validate_peaks(detail, peaks.summarize_rows([bad], 95))
        runs.validate_peaks(detail, peaks.summarize_rows([], 95))
        runs.validate_peaks(detail, peaks.summarize_rows([dict(base, t=10, elapsed_ms=10000)], 95))
        runs.validate_peaks(runs.summarize_rows([], 95), peaks.summarize_rows([base], 95))
        for bad in (None, {}, {'observations': [dict(base, thermal_samples=True)]}):
            with self.assertRaises(ValueError):
                runs.validate_peaks(detail, bad)


if __name__ == '__main__':
    unittest.main()
