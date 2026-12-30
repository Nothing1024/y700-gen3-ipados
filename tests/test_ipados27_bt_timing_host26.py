# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT1 first-event latches, exact SUM4 binding and loss-aware host summaries."""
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
import tb321fu_ipados27_bt_timing as timing
import tb321fu_ipados27_thermal_runs as runs


TIMES = list(range(5, 91, 5))
FIELDS = ('first_rx_us', 'first_ext_tx_us', 'first_ext_ok_us')


def update(block, words):
    data = bytearray(block)
    for i, value in words.items():
        struct.pack_into('<I', data, i * 4, value)
    struct.pack_into('<I', data, len(data) - 4, zlib.crc32(data[:-4]))
    return bytes(data)


def triple(t, marker=0, ms=None):
    clock = {2: t, 3: t * 1000 if ms is None else ms}
    primary = update(b'TBG2SUM4' + bytes(248), {**clock, 4: 65, 5: 5001 << 16 | (t // 5), 7: marker})
    common = {**clock, 62: int.from_bytes(primary[252:], 'little')}
    aux = update(b'TBG2AUX5' + bytes(248), common)
    radio = update(b'TBG2RAD1' + bytes(248), {**common, 4: 1, 5: 901234567})
    return primary + aux + radio


def observation(t, state=(0, 0, 0), ms=None):
    # Fixture convention only. A negative entry models a pre-start event.
    row = dict(t=t, elapsed_ms=t*1000 if ms is None else ms,
               pre_start_mask=sum(1 << i for i, v in enumerate(state) if v < 0))
    row.update(zip(FIELDS, (max(0, v) for v in state), strict=True))
    return row


def packet(anchor, row):
    words = {2: row['t'], 3: row['elapsed_ms'], 7: row['pre_start_mask'],
             8: int.from_bytes(anchor[252:256], 'little')}
    words.update((4 + i, row[k]) for i, k in enumerate(FIELDS))
    return update(b'TBG2BTT1' + bytes(32), words)


def slots(raw):
    return b''.join(raw.get(t, bytes(40)) for t in TIMES)


class BluetoothTiming(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.anchors = {t: triple(t) for t in TIMES}
        self.rows = {t: observation(t, (-1, 10000001 if t >= 15 else 0, 9999999 if t >= 10 else 0))
                     for t in TIMES}
        self.raw = {t: packet(self.anchors[t], self.rows[t]) for t in TIMES}

    def publish(self, skip=()):
        for t, snapshot in self.anchors.items():
            if t not in skip:
                (self.folder / f't{t:03}.bin').write_bytes(snapshot)

    def test_complete_and_anonymous(self):
        self.publish()
        self.assertEqual((timing.FIELDS, timing.ROW_BYTES, timing.HISTORY_BYTES, timing.EMPTY),
                         (FIELDS, 40, 720, bytes(720)))
        data = timing.summarize(slots(self.raw), self.folder, 95)
        self.assertTrue(data['complete'])
        self.assertEqual(data['samples_s'], TIMES)
        self.assertEqual(data['observations'], list(self.rows.values()))
        self.assertEqual(data['first_seen_s'], dict(zip(FIELDS, (5, 15, 10))))
        self.assertEqual(data['timestamps_us'], dict(first_ext_tx_us=10000001, first_ext_ok_us=9999999))
        self.assertEqual(data['pre_start_mask'], 1)
        self.assertEqual(data['unobserved'], [])
        self.assertEqual(len(data['intervals']), 17)
        self.assertTrue(all(r['comparable'] for r in data['intervals']))
        text = json.dumps(data)
        self.assertEqual(timing.summarize_rows(json.loads(text)['observations'], 95), data)
        self.assertFalse(timing.summarize_rows(data['observations'], 90)['complete'])
        for private in ('901234567', 'pid', 'payload', 'address', 'path', str(self.folder)):
            self.assertNotIn(private, text.lower())

    def test_valid_no_events_and_no_history_are_different(self):
        self.publish()
        history = slots({t: packet(a, observation(t)) for t, a in self.anchors.items()})
        full = timing.summarize(history, self.folder, 95)
        self.assertTrue(full['complete'])
        self.assertEqual(full['first_seen_s'], {})
        self.assertEqual(full['timestamps_us'], {})
        self.assertEqual(full['unobserved'], list(FIELDS))
        empty = timing.summarize(timing.EMPTY, self.folder, 95)
        self.assertFalse(empty['complete'])
        self.assertEqual(empty['missing_s'], TIMES)
        self.assertEqual(empty['observations'], [])
        early = timing.summarize_rows([observation(5, (-1, -1, -1))], 95)
        self.assertEqual(early['pre_start_mask'], 7)
        self.assertEqual(early['timestamps_us'], {})
        self.assertEqual(early['unobserved'], [])

    def test_exact_triple_and_crc(self):
        raw, anchor = self.raw[5], self.anchors[5]
        other = triple(5, marker=42)
        for bad in (other, self.anchors[10], anchor[:-1], anchor+b'x', bytearray(anchor),
                    anchor[:256]+other[256:], anchor[:512]+other[512:]):
            with self.assertRaises(ValueError):
                timing.decode(raw, bad)
        for block in range(3):
            bad = bytearray(anchor)
            bad[256*block+40] ^= 1
            with self.assertRaises(ValueError):
                timing.decode(raw, bytes(bad))
        for bad in (raw[:-1], raw+b'x', bytearray(raw), raw[:-1]+bytes([raw[-1]^1]),
                    update(raw, {1: 0}), update(raw, {2: 10}), update(raw, {3: 5001}),
                    update(raw, {7: 8}), update(raw, {7: 0x80000000}), update(raw, {8: 0})):
            with self.assertRaises(ValueError):
                timing.decode(bad, anchor)
        (self.folder / 't005.bin').write_bytes(other)
        with self.assertRaises(ValueError):
            timing.summarize(slots(self.raw), self.folder, 95)

    def test_endpoint_and_no_cross_field_order(self):
        for state in ((1, 1, 1), (5000999, 0, 1), (0, 41, 7), (0, 0, 73),
                      (1, -1, 0), (0, -1, -1), (-1, 1, 1), (0, 0, -1)):
            row = observation(5, state)
            anchor = self.anchors[5]
            self.assertEqual(timing.decode(packet(anchor, row), anchor), row)
        anchor = triple(5, ms=5001)
        for i in range(3):
            state = [0]*3
            state[i] = 5001999
            row = observation(5, state, ms=5001)
            raw = packet(anchor, row)
            self.assertEqual(timing.decode(raw, anchor), row)
            for fields in ({i+4: 5002000}, {i+4: 0xffffffff}, {7: 1 << i}):
                with self.assertRaises(ValueError):
                    timing.decode(update(raw, fields), anchor)

    def test_all_slot_transitions(self):
        # Exhaust pending, pre-start and two distinct times independently.
        states = list(product((0, -1, 1, 4300), repeat=3))
        valid = 0
        for a, b in product(states, repeat=2):
            pair = [observation(5, a), observation(15, b)]
            if all(not old or old == new for old, new in zip(a, b)):
                timing.summarize_rows(pair, 95)
                valid += 1
            else:
                with self.assertRaises(ValueError):
                    timing.summarize_rows(pair, 95)
        self.assertEqual(valid, 7**3)

    def test_missing_and_unbound(self):
        self.publish(skip=(10, 15))
        del self.raw[20]
        data = timing.summarize(slots(self.raw), self.folder, 95)
        self.assertFalse(data['complete'])
        self.assertEqual(data['missing_s'], [20])
        self.assertEqual(data['unbound_s'], [10, 15])
        self.assertEqual(data['first_seen_s'][FIELDS[1]], 25)
        self.assertEqual(data['timestamps_us'][FIELDS[1]], 10000001)
        self.assertEqual(data['intervals'][0], dict(from_s=5, to_s=25, elapsed_ms=20000,
                                                    comparable=False, issues=['gap']))
        unbound = timing.summarize(slots({10: self.raw[10]}), self.folder, 95)
        self.assertEqual(unbound['first_seen_s'], {})
        self.assertEqual(unbound['timestamps_us'], {})
        self.raw[10] = update(self.raw[10], {6: 89})
        with self.assertRaises(ValueError):
            timing.summarize(slots(self.raw), self.folder, 95)

    def test_bad_rows_and_time(self):
        row = self.rows[5]
        missing = dict(row)
        del missing[FIELDS[0]]
        for bad in (None, [], missing, dict(row, extra=0), dict(row, t=1), dict(row, elapsed_ms=0),
                    dict(row, first_rx_us=False), dict(row, pre_start_mask=-1), dict(row, first_ext_tx_us=3.0),
                    dict(row, elapsed_ms=1 << 32), dict(row, first_rx_us=1), dict(row, pre_start_mask=8)):
            with self.assertRaises(ValueError):
                timing.summarize_rows([bad], 95)
        for rows in ((row,), [row, row], [self.rows[10], row],
                     [row, dict(self.rows[10], elapsed_ms=5000, first_ext_ok_us=0)]):
            with self.assertRaises(ValueError):
                timing.summarize_rows(rows, 95)
        for bad in (True, -1, 0.0):
            with self.assertRaises(ValueError):
                timing.summarize_rows([], bad)
            with self.assertRaises(ValueError):
                timing.merge(timing.EMPTY, timing.EMPTY, bad)
        for bad in (None, [True], [5], [3], [10, 10], [15, 10]):
            with self.assertRaises(ValueError):
                timing.summarize_rows([row], 95, unbound_s=bad)

    def test_merge_and_checkpoint(self):
        full = slots(self.raw)
        prefix = timing.merge(timing.EMPTY, full, 10)
        self.assertEqual(prefix, full[:80]+bytes(640))
        self.assertEqual(timing.merge(timing.EMPTY, full, 0), timing.EMPTY)
        self.assertEqual(timing.merge(prefix, timing.EMPTY, 20), prefix)
        self.assertEqual(timing.merge(full, prefix, 5), full)
        self.assertEqual(timing.merge(prefix, full, 90), full)
        for t in (10, 15):
            changed = slots({t: packet(self.anchors[t], observation(t))})
            with self.assertRaises(ValueError):
                timing.merge(prefix, changed, t)
        for bad in (bytearray(full), full[:-1], full+b'x', full[:-40]+self.raw[85], bytes(1224),
                    full[:-40]+update(self.raw[90], {3: 85000})):
            for action in (lambda: timing.merge(bad, full, 90), lambda: timing.merge(prefix, bad, 90),
                           lambda: timing.checkpoint(self.folder, bad), lambda: timing.summarize(bad, self.folder, 95)):
                with self.assertRaises(ValueError):
                    action()
        dest = self.folder / 'bt_timing_history.bin'
        timing.checkpoint(self.folder, prefix)
        with mock.patch.object(Path, 'replace', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                timing.checkpoint(self.folder, full)
        self.assertEqual(dest.read_bytes(), prefix)
        self.assertEqual(list(self.folder.iterdir()), [dest])
        timing.checkpoint(self.folder, full)
        self.assertEqual(dest.read_bytes(), full)

    def test_validate_runs_shared_endpoint(self):
        timing_summary = timing.summarize_rows([self.rows[5]], 95)
        missing = dict(t=5, elapsed_ms=5000, thermal_samples=0)
        timing.validate_runs(timing_summary, runs.summarize_rows([missing], 95))
        timing.validate_runs(timing_summary, runs.summarize_rows([], 95))
        timing.validate_runs(timing_summary, runs.summarize_rows([dict(missing, t=10, elapsed_ms=10000)], 95))
        for invalid in (None, {}, {'observations': [dict(missing, thermal_samples=True)]},
                        runs.summarize_rows([dict(missing, elapsed_ms=5001)], 95)):
            with self.assertRaises(ValueError):
                timing.validate_runs(timing_summary, invalid)
        with self.assertRaises(ValueError):
            timing.validate_runs({'observations': [dict(self.rows[5], pre_start_mask=8)]},
                                 runs.summarize_rows([missing], 95))


if __name__ == '__main__':
    unittest.main()
