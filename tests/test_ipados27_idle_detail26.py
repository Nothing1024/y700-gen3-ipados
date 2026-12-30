# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent IDL1 fixtures, history recovery and co-observed GOV1 constraints."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_governor_stats as gov
import tb321fu_ipados27_idle_detail as idle


TIMES = list(range(5, 91, 5))
LIMIT = (1 << 32) - 1
DETAIL = (1, 2, 3, 1, 12, 251, 1, 8, 1)
GOV = (0, 5_000_000, 9, 250, 6, 5, 12, 1, 2)


def update(raw, changes):
    data = bytearray(raw)
    for word, value in changes.items():
        struct.pack_into('<I', data, word * 4, value)
    struct.pack_into('<I', data, len(data) - 4, zlib.crc32(data[:-4]))
    return bytes(data)


def triple(t, marker=0):
    clock = {2: t, 3: t * 1000}
    base = update(b'TBG2SUM4' + bytes(248), {**clock, 4: 65, 5: 5000 << 16 | t // 5, 7: marker})
    common = {**clock, 62: int.from_bytes(base[252:], 'little')}
    aux = update(b'TBG2AUX5' + bytes(248), common)
    radio = update(b'TBG2RAD1' + bytes(248), {**common, 4: 1, 5: 901234567})
    return base + aux + radio


def packet(t, seq=1, *, governor=False, fields=None):
    tag, values = (b'TBG2GOV1', GOV) if governor else (b'TBG2IDL1', DETAIL)
    data = {2: t, 3: 1000*t, 4: seq, 14: int.from_bytes(triple(t)[252:256], 'little')}
    if seq:
        data.update(enumerate(values, 5))
    return update(tag + bytes(56), {**data, **(fields or {})})


def slots(rows):
    return b''.join(rows.get(t, bytes(64)) for t in TIMES)


class IdleHistory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.rows = {t: packet(t, i // 2) for i, t in enumerate(TIMES)}
        self.raw = slots(self.rows)

    def publish(self, skip=()):
        for t in TIMES:
            if t not in skip:
                (self.folder / f't{t:03}.bin').write_bytes(triple(t))

    def test_complete_roundtrip_and_window_coverage(self):
        self.publish()
        self.assertEqual((idle.ROW_BYTES, idle.HISTORY_BYTES, idle.EMPTY), (64, 1152, bytes(1152)))
        result = idle.summarize(self.raw, self.folder, 95)
        self.assertTrue(result['complete'])
        self.assertEqual(result['samples_s'], TIMES)
        self.assertEqual(result['unpublished_s'], [5, 10])
        self.assertEqual(result['repeated_s'], TIMES[3::2])
        self.assertEqual(result['window_count'], 8)
        self.assertEqual(result['windows'], result['observations'][2::2])
        self.assertEqual(result['observations'][0], dict(t=5, elapsed_ms=5000, seq=0))
        self.assertEqual(result['observations'][3], dict(
            t=20, elapsed_ms=20000, seq=1, unavailable_mask=1, regressed_mask=2,
            first_incomplete=3, max_regressed_us=1, excess_mask=12, max_excess_us=251,
            outside_ticks=1, outside_mask=8, max_outside_us=1))
        text = json.dumps(result)
        self.assertEqual(result, idle.summarize_rows(json.loads(text)['observations'], 95))
        for private in ('901234567', 'pid', 'address', 'path', str(self.folder)):
            self.assertNotIn(private, text.lower())
        self.assertFalse(idle.summarize_rows(result['observations'], 90)['complete'])

    def test_missing_unbound_and_unpublished_are_distinct(self):
        self.publish(skip=(15,))
        result = idle.summarize(bytes(64) + self.raw[64:], self.folder, 95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['missing_s'], [5])
        self.assertEqual(result['unbound_s'], [15])
        self.assertEqual(result['unpublished_s'], [10])
        self.assertEqual(result['windows'][0]['t'], 20)
        self.assertEqual(result, idle.summarize_rows(result['observations'], 95, unbound_s=[15]))
        self.assertEqual(idle.summarize(idle.EMPTY, self.folder, 95)['missing_s'], TIMES)
        self.publish()
        raw = slots({t: packet(t, 0) for t in TIMES})
        result = idle.summarize(raw, self.folder, 95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['unpublished_s'], TIMES)
        self.assertEqual(result['windows'], [])
        last = raw[:-64] + packet(90, LIMIT)
        self.assertTrue(idle.summarize(last, self.folder, 95)['complete'])

    def test_masks_positive_durations_and_subset(self):
        sample = triple(5)
        zero = dict.fromkeys(range(5, 14), 0)
        for valid in (zero, {**zero, 5: 128, 7: 1}, {**zero, 9: 255, 10: 1},
                      {5: 255, 6: 255, 8: LIMIT, 9: 255, 10: LIMIT, 11: LIMIT, 12: 255, 13: LIMIT}):
            self.assertEqual(idle.decode(packet(5, fields=valid), sample)['seq'], 1)
        for word in range(5, 14):
            with self.assertRaises(ValueError):
                idle.decode(packet(5, 0, fields={word: 1}), sample)
        for bad in ({2: 0}, {2: 95}, {3: 0}, {5: 256}, {6: 256}, {9: 268}, {12: 256},
                    {5: 0, 6: 0, 8: 0}, {7: 0}, {6: 0}, {8: 0}, {9: 0}, {10: 0}, {11: 0},
                    {12: 0}, {12: 1}, {13: 0}, {13: 252}, {**zero, 10: 1}, {**zero, 9: 1}):
            with self.subTest(fields=bad), self.assertRaises(ValueError):
                idle.decode(packet(5, fields=bad), sample)

    def test_full_anchor_binding_and_wire_integrity(self):
        sample, raw, other = triple(5), packet(5), triple(5, 99)
        for wrong in (sample[:-1], sample + b'x', bytearray(sample), other, triple(10),
                      sample[:256] + other[256:], sample[:512] + other[512:]):
            with self.assertRaises(ValueError):
                idle.decode(raw, wrong)
        for block in range(3):
            bad = bytearray(sample)
            bad[256 * block + 40] ^= 1
            with self.assertRaises(ValueError):
                idle.decode(raw, bytes(bad))
        for bad in (bytearray(raw), raw[:-1], raw + b'x', raw[:-1] + bytes([raw[-1] ^ 1]),
                    update(raw, {14: 0}), update(raw, {3: 5002}), update(raw, {2: 10}),
                    packet(5, governor=True), update(b'TBG2TMP1' + bytes(52), {})):
            with self.assertRaises(ValueError):
                idle.decode(bad, sample)
        with self.assertRaises(ValueError):
            gov.decode(raw, sample)
        (self.folder / 't005.bin').write_bytes(other)
        with self.assertRaises(ValueError):
            idle.summarize(self.raw, self.folder, 95)

    def test_late_immutable_replies_and_atomic_checkpoint(self):
        prefix = idle.merge(idle.EMPTY, self.raw, 15)
        self.assertEqual(prefix, self.raw[:192] + bytes(960))
        self.assertEqual(idle.merge(prefix, idle.EMPTY, 20), prefix)
        self.assertEqual(idle.merge(self.raw, prefix, 10), self.raw)
        self.assertEqual(idle.merge(prefix, self.raw, 90), self.raw)
        self.assertEqual(idle.merge(idle.EMPTY, self.raw, 0), idle.EMPTY)
        with self.assertRaises(ValueError):
            idle.merge(prefix, slots({15: packet(15, 2)}), 15)
        for bad in (True, 1.5, -1):
            with self.assertRaises(ValueError):
                idle.merge(idle.EMPTY, self.raw, bad)
        dest = self.folder / 'idle_detail_history.bin'
        idle.checkpoint(self.folder, prefix)
        with mock.patch.object(Path, 'replace', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                idle.checkpoint(self.folder, self.raw)
        self.assertEqual(dest.read_bytes(), prefix)
        self.assertEqual(list(self.folder.iterdir()), [dest])
        idle.checkpoint(self.folder, self.raw)
        self.assertEqual(dest.read_bytes(), self.raw)

    def test_invalid_slots_disjoint_replies_and_repeated_windows(self):
        for bad in (self.raw[:-1], self.raw+b'x', bytearray(self.raw), self.raw[:-64]+self.rows[85],
                    self.raw[:-64]+packet(90, governor=True), bytes(1080)):
            for action in (lambda: idle.merge(idle.EMPTY, bad, 5), lambda: idle.merge(bad, idle.EMPTY, 5),
                           lambda: idle.checkpoint(self.folder, bad), lambda: idle.summarize(bad, self.folder, 95)):
                with self.assertRaises(ValueError):
                    action()
        self.assertFalse(list(self.folder.iterdir()))
        first = slots({5: packet(5, 3)})
        self.assertEqual(idle.merge(first, slots({10: packet(10, 9)}), 10)[:64], first[:64])
        wrong = [packet(10, 0), packet(10, 2), packet(10, 4, fields={3: 5000})]
        for i, value in enumerate((3, 1, 2, 2, 8, 250, 2, 4, 2), 5):
            wrong.append(packet(10, 3, fields={i: value}))
        for bad in wrong:
            with self.assertRaises(ValueError):
                idle.merge(first, slots({10: bad}), 10)
            with self.assertRaises(ValueError):
                idle.summarize(first[:64] + bad + bytes(1024), self.folder, 95)

    def test_strict_summary(self):
        row = idle.decode(packet(5), triple(5))
        for bad in (dict(row, seq=True), dict(row, t=5.0), dict(row, extra=0), dict(row, outside_ticks=-1),
                    dict(row, seq=0), dict(row, first_incomplete=LIMIT+1), {'t': 5, 'elapsed_ms': 5000, 'seq': 3}):
            with self.assertRaises(ValueError):
                idle.summarize_rows([bad], 95)
        for times in ([5], [10, 5], [10, 10], [False], [95], None):
            with self.assertRaises(ValueError):
                idle.summarize_rows([row], 95, unbound_s=times)
        for seconds in (False, 0, -1, 95.0):
            with self.assertRaises(ValueError):
                idle.summarize_rows([row], seconds)
        with self.assertRaises(ValueError):
            idle.summarize_rows([row, row], 95)


class IdleCrossCheck(unittest.TestCase):
    def setUp(self):
        self.d = idle.decode(packet(5), triple(5))
        self.g = gov.decode(packet(5, governor=True), triple(5))

    def check(self, detail, governor):
        a = idle.summarize_rows([detail], 95)
        b = gov.summarize_rows([governor], 95)
        self.assertIsNone(idle.validate_governor(a, b))

    def test_only_common_bound_slots_match(self):
        detail = idle.summarize_rows([self.d], 95, unbound_s=[10])
        other = gov.summarize_rows([dict(self.g, t=10, elapsed_ms=10000, seq=2)], 95)
        before = json.dumps([detail, other])
        idle.validate_governor(detail, other)
        idle.validate_governor(idle.summarize_rows([], 95), other)
        idle.validate_governor(detail, gov.summarize_rows([], 95))
        self.assertEqual(before, json.dumps([detail, other]))
        zero = dict(t=5, elapsed_ms=5000, seq=0)
        self.check(zero, zero)
        for d, g in ((zero, self.g), (self.d, zero), (self.d, dict(self.g, seq=2)),
                     (self.d, dict(self.g, elapsed_ms=5001))):
            with self.assertRaises(ValueError):
                self.check(d, g)
        a = idle.summarize_rows([self.d, dict(self.d, t=10, elapsed_ms=10000)], 95)
        b = gov.summarize_rows([self.g, dict(self.g, t=10, elapsed_ms=10001, age_us=5_000_000)], 95)
        with self.assertRaises(ValueError):
            idle.validate_governor(a, b)  # Must check repeated observations too.
        for bad in (None, {}, {'observations': None}, {'observations': [dict(self.g, ticks=True)]}):
            with self.assertRaises(ValueError):
                idle.validate_governor(detail, bad)

    def test_cross_window_counts_and_rounding(self):
        self.check(self.d, self.g)
        self.check(dict(self.d, first_incomplete=8), self.g)
        self.check(dict(self.d, outside_ticks=6), self.g)
        self.check(dict(self.d, max_excess_us=1), dict(self.g, max_span_us=0, max_lower_us=0))
        self.check(dict(self.d, max_excess_us=LIMIT, max_outside_us=LIMIT),
                   dict(self.g, max_span_us=LIMIT, max_lower_us=LIMIT))
        no_excess = dict(self.d, excess_mask=0, max_excess_us=0, outside_ticks=0,
                         outside_mask=0, max_outside_us=0)
        quiet = dict(self.g, excess_ticks=0, paired_ticks=0, max_lower_us=0, max_lower_permille=0)
        self.check(no_excess, quiet)
        no_invalid = dict(self.d, unavailable_mask=0, regressed_mask=0, first_incomplete=0, max_regressed_us=0)
        self.check(no_invalid, dict(self.g, incomplete_ticks=0))
        inside = dict(self.d, outside_ticks=0, outside_mask=0, max_outside_us=0)
        self.check(inside, dict(self.g, max_span_us=251))
        for d, g in ((self.d, quiet), (no_excess, self.g), (self.d, dict(self.g, incomplete_ticks=0)),
                     (no_invalid, self.g), (dict(self.d, first_incomplete=9), self.g),
                     (dict(self.d, outside_ticks=7), self.g), (inside, self.g),
                     (self.d, dict(self.g, max_span_us=249)), (self.d, dict(self.g, max_lower_us=252))):
            with self.subTest(d=d, g=g), self.assertRaises(ValueError):
                self.check(d, g)

    def test_tick_counts_are_not_core_counts(self):
        # Two incomplete CPUs, two excess CPUs and a single outside tick.
        d = dict(self.d, first_incomplete=1)
        g = dict(self.g, ticks=1, excess_ticks=1, incomplete_ticks=1, paired_ticks=0,
                 max_lower_us=0, max_lower_permille=0)
        self.check(d, g)
        for bad in (dict(d, unavailable_mask=2), dict(d, unavailable_mask=4), dict(d, regressed_mask=4)):
            with self.assertRaises(ValueError):
                self.check(bad, g)
        overlap = dict(d, unavailable_mask=8, regressed_mask=8)
        self.check(overlap, dict(g, ticks=3, incomplete_ticks=2))
        with self.assertRaises(ValueError):
            self.check(overlap, dict(g, ticks=2, incomplete_ticks=2))


if __name__ == '__main__':
    unittest.main()
