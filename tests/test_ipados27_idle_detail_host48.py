# SPDX-License-Identifier: BSD-2-Clause-Patent
"""IDL2 wire, capture and same-core adjacent-tick regression tests. No device I/O."""
from itertools import product
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_governor_stats as gov
import tb321fu_ipados27_idle_detail as idle

V2 = idle.IDL2
PAIRS = ('regress_then_outside_mask', 'outside_then_regress_mask',
         'regress_then_outside_bounded_mask', 'outside_then_regress_bounded_mask')
WORDS = (5, 6, 9, 12)
HIGH = (0xc2, 0x32, 0x40, 0x02)
LOW = (1, 0xf6, 2, 7, 0xff, 12, 4, 0xf2, 8)


def seal(data, changes=None):
    raw = bytearray(data)
    for word, value in (changes or {}).items():
        struct.pack_into('<I', raw, 4*word, value)
    struct.pack_into('<I', raw, len(raw)-4, zlib.crc32(raw[:-4]))
    return bytes(raw)


def anchor(t, variant=0):
    time = {2: t, 3: 1000*t}
    main = seal(b'TBG2SUM4'+bytes(248), {**time, 4: 65, 5: 5000 << 16 | t//5, 7: variant})
    aux = {**time, 62: int.from_bytes(main[-4:], 'little')}
    return main + seal(b'TBG2AUX5'+bytes(248), aux) + seal(b'TBG2RAD1'+bytes(248), {**aux, 4: 1})


def row(t=5, seq=1, *, high=HIGH, low=LOW, magic=b'TBG2IDL2'):
    values = list(low if seq else (0,)*9)
    if seq:
        for word, extra in zip(WORDS, high, strict=True):
            values[word-5] |= extra << 8
    binding = int.from_bytes(anchor(t)[252:256], 'little')
    return seal(struct.pack('<8s14I', magic, t, t*1000, seq, *values, binding, 0))


def archive(packets):
    return b''.join(packets.get(t, bytes(64)) for t in range(5, 91, 5))


class IdleWire(unittest.TestCase):
    def test_version_and_separation(self):
        self.assertEqual((V2.ROW_BYTES, V2.HISTORY_BYTES, V2.EMPTY), (64, 1152, bytes(1152)))
        self.assertEqual(V2.FIELDS, (*idle.FIELDS, *PAIRS))
        self.assertEqual(V2.MASKS, (*idle.MASKS, *PAIRS))
        old = row(high=(0,)*4, magic=b'TBG2IDL1')
        raw, sample = row(), anchor(5)
        base = idle.decode(old, sample)
        self.assertEqual(idle.IDL1.decode(old, sample), base)
        self.assertEqual(tuple(base[k] for k in idle.FIELDS), LOW)
        self.assertEqual(V2.decode(raw, sample), base | dict(zip(PAIRS, HIGH)))
        self.assertEqual(V2.decode(row(high=(0,)*4), sample), base | dict.fromkeys(PAIRS, 0))
        for codec, other in ((V2, old), (idle, row(high=(0,)*4)), (idle, row(magic=b'TBG2IDL1'))):
            with self.assertRaises(ValueError):
                codec.decode(other, sample)
        with self.assertRaises(ValueError):
            V2.summarize_rows([base], 95)
        with self.assertRaises(ValueError):
            idle.summarize_rows([V2.decode(raw, sample)], 95)

    def test_masks_reserved_bits_and_strict_summary(self):
        sample, raw = anchor(5), row()
        d = V2.decode(raw, sample)
        full = row(low=(255, 255, 1, 1, 255, 1, 2, 255, 1), high=(255,)*4)
        self.assertTrue(all(V2.decode(full, sample)[k] == 255 for k in V2.MASKS))
        for i, (word, key) in enumerate(zip(WORDS, PAIRS)):
            for bit in range(16, 32):
                with self.assertRaises(ValueError):
                    V2.decode(seal(raw, {word: LOW[word-5] | HIGH[i] << 8 | 1 << bit}), sample)
            for value in (False, True, 1.0, None, '1', [], -1, 256, 2**32):
                with self.assertRaises(ValueError):
                    V2.summarize_rows([{**d, key: value}], 95)
            with self.assertRaises(ValueError):
                V2.summarize_rows([{k: v for k, v in d.items() if k != key}], 95)
        for invalid in ((1, 0, 0, 0), (4, 0, 0, 0), (0, 4, 0, 0), (0, 1, 0, 0),
                        (2, 16, 16, 0), (2, 16, 0, 2)):
            with self.assertRaises(ValueError):
                V2.decode(row(high=invalid), sample)
        for low in ((0, 0xf2, 1, 1, 0xf6, 1, 1, 0xf6, 1),  # outside only
                    (0, 0xf6, 1, 1, 0xf6, 1, 1, 0xf2, 1)):  # regression only
            with self.assertRaises(ValueError):
                V2.decode(row(low=low, high=(4, 0, 0, 0)), sample)
        for change in ({7: 0}, {8: 0}, {10: 0}, {11: 0}, {13: 13}):
            with self.assertRaises(ValueError):
                V2.decode(seal(raw, change), sample)

    def test_anchor_crc_and_unpublished(self):
        sample, raw = anchor(5), row()
        zero = dict(t=5, elapsed_ms=5000, seq=0)
        self.assertEqual(V2.decode(row(seq=0), sample), zero)
        for word in range(5, 14):
            with self.assertRaises(ValueError):
                V2.decode(seal(row(seq=0), {word: 256}), sample)
        for key in PAIRS:
            with self.assertRaises(ValueError):
                V2.summarize_rows([{**zero, key: 0}], 95)
        for bad in (bytearray(raw), raw[1:], raw+b'x', raw[:-1]+bytes([raw[-1] ^ 1]),
                    seal(raw, {14: 0}), seal(raw, {2: 10}), seal(raw, {3: 5001})):
            with self.assertRaises(ValueError):
                V2.decode(bad, sample)
        for bad in (sample[1:], bytearray(sample), anchor(5, 1), anchor(10),
                    sample[:256]+anchor(5, 1)[256:], sample[:512]+anchor(5, 1)[512:]):
            with self.assertRaises(ValueError):
                V2.decode(raw, bad)
        for offset in (64, 320, 576):
            bad = bytearray(sample)
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                V2.decode(raw, bytes(bad))

    def test_history_gaps_repeat_and_binding(self):
        history = archive({t: row(t, t//10) for t in V2.TIMES})
        first = V2.merge(V2.EMPTY, history, 10)
        self.assertEqual(first, history[:128]+bytes(1024))
        self.assertEqual(V2.merge(first, history, 90), history)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            V2.checkpoint(folder, first)
            dest = out/'idle_detail_history.bin'
            for malformed in (history[:-1], history+b'x', archive({5: row(10)}),
                              archive({5: row(), 10: row(10, magic=b'TBG2IDL1', high=(0,)*4)})):
                with self.assertRaises(ValueError):
                    V2.checkpoint(folder, malformed)
                self.assertEqual(dest.read_bytes(), first)
            for t in V2.TIMES:
                (out/f't{t:03}.bin').write_bytes(anchor(t))
            result = V2.summarize(history, folder, 95)
            self.assertTrue(result['complete'])
            self.assertEqual(result['unpublished_s'], [5])
            self.assertEqual(result['repeated_s'], list(range(15, 86, 10)))
            self.assertEqual(result['windows'], result['observations'][1::2])
            self.assertEqual(result['window_count'], 9)
            self.assertEqual(result, V2.summarize_rows(json.loads(json.dumps(result['observations'])), 95))
            (out/'t010.bin').unlink()
            partial = V2.summarize(history[:-64]+bytes(64), folder, 95)
            self.assertFalse(partial['complete'])
            self.assertEqual((partial['missing_s'], partial['unbound_s']), ([90], [10]))
            self.assertEqual(partial['windows'][0]['t'], 15)

    def test_disjoint_replies_cannot_change_a_repeated_window(self):
        first = archive({5: row()})
        for i, change in enumerate((0x42, 0x22, 0, 0)):
            high = list(HIGH)
            high[i] = change
            for t in (5, 20):
                new = archive({t: row(t, high=high)})
                V2._slots(new)
                with self.assertRaises(ValueError):
                    V2.merge(first, new, 90)
        # A new window has no pair with a regression in a previous window.
        one = row(low=(0, 1, 1, 1, 0, 0, 0, 0, 0), high=(0,)*4)
        two = row(10, 2, low=(0, 0, 0, 0, 1, 1, 1, 1, 1), high=(0,)*4)
        self.assertEqual(len(V2._slots(archive({5: one, 10: two}))), 2)
        with self.assertRaises(ValueError):
            V2._slots(archive({5: one, 10: seal(two, {5: 256})}))


def trace(left, right):
    """Two cores in one fresh window. N=dt, R=-1 us, O=dt+3 us, U=unavailable."""
    n = len(left)
    assert n == len(right)
    dt = (5_000_000+n-1)//n

    def mask(pattern):
        return int(pattern in left) | (int(pattern in right) << 1)

    incomplete = [i for i, tick in enumerate(zip(left, right), 1) if 'U' in tick or 'R' in tick]
    outside = sum('O' in tick for tick in zip(left, right))
    # Span is zero. Each RO/OR net increase of dt+2 fits in 2*dt.
    # A normal tick uses all of dt, so no pending excess is paired.
    clock = dict(t=5, elapsed_ms=5001, seq=1)
    d = dict(clock, unavailable_mask=mask('U'), regressed_mask=mask('R'),
             first_incomplete=incomplete[0] if incomplete else 0, max_regressed_us=int(bool(mask('R'))),
             excess_mask=mask('O'), max_excess_us=3 if outside else 0, outside_ticks=outside,
             outside_mask=mask('O'), max_outside_us=3 if outside else 0,
             **dict(zip(PAIRS, (mask('RO'), mask('OR'))*2)))
    g = dict(clock, age_us=0, window_us=dt*n, ticks=n, max_span_us=0, excess_ticks=outside,
             paired_ticks=0, max_lower_us=0, max_lower_permille=0, incomplete_ticks=len(incomplete))
    return d, g


class IdleTicks(unittest.TestCase):
    def check(self, d, g):
        V2.validate_governor({'observations': [d]}, {'observations': [g]})

    def test_two_core_short_windows(self):
        # Exhaust all 4**(2*n) endpoint choices. A missing endpoint
        # invalidates that tick and the next tick on its own core only.
        checked = 0
        for n in range(1, 5):
            lanes = [''.join('U' if i and lane[i-1] == 'U' else c for i, c in enumerate(lane))
                     for lane in product('NROU', repeat=n)]
            for left, right in product(lanes, repeat=2):
                self.check(*trace(left, right))
                checked += 1
        self.assertEqual(checked, 69904)

    def test_two_orders_can_overlap_across_cores(self):
        d, g = trace('RO', 'OR')
        self.assertEqual((d[PAIRS[0]], d[PAIRS[1]]), (1, 2))
        self.check(d, g)
        # Same core cannot exhibit both orders in two ticks.
        with self.assertRaises(ValueError):
            self.check({**d, PAIRS[1]: 3}, g)
        for left in ('ROR', 'ORO', 'RORU', 'UORO'):
            self.check(*trace(left, 'N'*len(left)))
        d, g = trace('ROR', 'NNN')
        with self.assertRaises(ValueError):
            self.check(dict(d, unavailable_mask=1), g)
        d, g = trace('RORU', 'NNNN')
        with self.assertRaises(ValueError):
            self.check(d, dict(g, incomplete_ticks=2))

    def test_incomplete_and_outside_bounds(self):
        for lane, impossible in (('RO', 2), ('OR', 1), ('ORO', 1), ('ORO', 3)):
            d, g = trace(lane, 'N'*len(lane))
            with self.assertRaises(ValueError):
                self.check(dict(d, first_incomplete=impossible), g)
        d, g = trace('RON', 'NOR')  # Only the middle tick is outside.
        with self.assertRaises(ValueError):
            self.check(dict(d, first_incomplete=2), g)
        d, g = trace('ORO', 'NNN')
        with self.assertRaises(ValueError):
            self.check(dict(d, outside_ticks=1), g)
        d, g = trace('RO', 'NN')
        for change in (dict(ticks=1), dict(excess_ticks=0), dict(incomplete_ticks=0),
                       dict(elapsed_ms=5002), dict(seq=2), dict(ticks=True)):
            with self.assertRaises(ValueError):
                self.check(d, g | change)
        detail = V2.summarize_rows([d], 95)
        V2.validate_governor(detail, gov.summarize_rows([], 95, unbound_s=[5]))
        with self.assertRaises(ValueError):
            idle.validate_governor(detail, gov.summarize_rows([g], 95))
        with self.assertRaises(ValueError):
            self.check({**d, PAIRS[0]: True}, g)

    def test_same_core_unavailable_consumes_its_own_incomplete_tick(self):
        for lane in ('ROU', 'RORU', 'NROU', 'NRORU'):
            d, g = trace(lane, 'N'*len(lane))
            self.check(d, g)
            with self.assertRaises(ValueError):
                self.check(dict(d, first_incomplete=d['first_incomplete']+1), g)
        # A different core can be unavailable on the same tick as O.
        self.check(*trace('NRO', 'NNU'))
        self.check(*trace('NROR', 'NNUU'))


if __name__ == '__main__':
    unittest.main()
