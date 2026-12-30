# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind optional IDL1 or IDL2 observations to this capture's SUM4+AUX5+RAD1 anchors."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER
import tb321fu_ipados27_governor_stats as gov


TIMES = range(5, 91, 5)
ROW_BYTES = 64
HISTORY_BYTES = len(TIMES) * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)
FIELDS = ('unavailable_mask', 'regressed_mask', 'first_incomplete', 'max_regressed_us',
          'excess_mask', 'max_excess_us', 'outside_ticks', 'outside_mask', 'max_outside_us')
MASKS = ('unavailable_mask', 'regressed_mask', 'excess_mask', 'outside_mask')
_PAIRS = ('regress_then_outside_mask', 'outside_then_regress_mask',
          'regress_then_outside_bounded_mask', 'outside_then_regress_bounded_mask')


class _Idle:
    """Use the selected image's fixed layout, never infer a format from row contents."""
    TIMES, ROW_BYTES, HISTORY_BYTES, EMPTY = TIMES, ROW_BYTES, HISTORY_BYTES, EMPTY

    def __init__(self, name, *, adjacent=False):
        self.name = name
        self.magic = ('TBG2' + name).encode('ascii')
        self.adjacent = adjacent
        extra = _PAIRS if adjacent else ()
        self.FIELDS = FIELDS + extra
        self.MASKS = MASKS + extra

    def _validate(self, r, previous=None):
        if (type(r) is not dict or 'seq' not in r or
                any(type(v) is not int or not 0 <= v <= 0xffffffff for v in r.values())):
            raise ValueError(f'Invalid {self.name} counter')
        keys = {'t', 'elapsed_ms', 'seq'}
        if r['seq']:
            keys.update(self.FIELDS)
        if r.keys() != keys or r['t'] not in TIMES or not r['elapsed_ms']:
            raise ValueError(f'Invalid {self.name} fields or timing')
        if r['seq']:
            # A set bit witnesses at least one event. Positive durations round up.
            if (any(r[k] > 0xff for k in self.MASKS) or
                    bool(r['unavailable_mask'] | r['regressed_mask']) != bool(r['first_incomplete']) or
                    bool(r['regressed_mask']) != bool(r['max_regressed_us']) or
                    bool(r['excess_mask']) != bool(r['max_excess_us']) or
                    bool(r['outside_mask']) != bool(r['outside_ticks']) or
                    bool(r['outside_mask']) != bool(r['max_outside_us']) or
                    r['outside_mask'] & ~r['excess_mask'] or
                    r['max_outside_us'] > r['max_excess_us']):
                raise ValueError(f'Invalid {self.name} window')
            if self.adjacent:
                forward, reverse, bound_f, bound_r = (r[k] for k in _PAIRS)
                both = r['regressed_mask'] & r['outside_mask']
                if ((forward | reverse) & ~both or bound_f & ~forward or bound_r & ~reverse):
                    raise ValueError('Invalid IDL2 adjacent masks')
        if previous is not None:
            if (r['t'] <= previous['t'] or r['elapsed_ms'] <= previous['elapsed_ms'] or
                    r['seq'] < previous['seq']):
                raise ValueError(f'{self.name} time or sequence regressed')
            if r['seq'] and r['seq'] == previous['seq']:
                if any(r[k] != previous[k] for k in self.FIELDS):
                    raise ValueError(f'Inconsistent repeated {self.name} window')

    def _row(self, raw):
        if not isinstance(raw, bytes) or len(raw) != ROW_BYTES or raw[:8] != self.magic:
            raise ValueError(f'Invalid {self.name} size or magic')
        words = struct.unpack('<16I', raw)
        if words[15] != zlib.crc32(raw[:60]):
            raise ValueError(f'Invalid {self.name} checksum')
        r = dict(t=words[2], elapsed_ms=words[3], seq=words[4])
        if r['seq']:
            r.update(zip(FIELDS, words[5:14], strict=True))
            if self.adjacent:
                # Bits 16..31 stay in the shifted value until the byte bound
                # is checked. Never silently drop reserved bits.
                for base, pair in zip(MASKS, _PAIRS, strict=True):
                    r[pair] = r[base] >> 8
                    r[base] &= 0xff
        elif any(words[5:14]):
            raise ValueError(f'Counters on an unpublished {self.name} window')
        self._validate(r)
        return r

    def decode(self, raw: bytes, snapshot: bytes) -> dict:
        """Validate the full anchor. Do not retain any fields from the companions."""
        r = self._row(raw)
        if (not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'
                or raw[8:16] != snapshot[8:16] or raw[56:60] != snapshot[252:256]):
            raise ValueError(f'Unrelated {self.name} snapshot')
        DECODER['decode_live'](snapshot)
        return r

    def _slots(self, history):
        if not isinstance(history, bytes) or len(history) != HISTORY_BYTES:
            raise ValueError(f'Invalid {self.name} history size')
        previous = None
        slots = []
        for index, t in enumerate(TIMES):
            pos = index * ROW_BYTES
            raw = history[pos:pos + ROW_BYTES]
            if not any(raw):
                continue
            r = self._row(raw)
            if r['t'] != t:
                raise ValueError(f'Invalid {self.name} history slot')
            self._validate(r, previous)
            previous = r
            slots.append((pos, t, raw))
        return slots

    def merge(self, previous, history, through):
        """Accept immutable slots only up to the independently observed primary tick."""
        if type(through) is not int or through < 0:
            raise ValueError(f'Invalid {self.name} snapshot time')
        self._slots(previous)
        merged = bytearray(previous)
        for pos, t, raw in self._slots(history):
            if t > through:
                continue
            old = previous[pos:pos + ROW_BYTES]
            if any(old) and old != raw:
                raise ValueError(f'The {self.name} history changed within a boot')
            merged[pos:pos + ROW_BYTES] = raw
        result = bytes(merged)
        self._slots(result)  # Disjoint replies can conflict across their join.
        return result

    def checkpoint(self, folder, history):
        """Publish a single validated file. Keep the old checkpoint on failure."""
        self._slots(history)
        stream = tempfile.NamedTemporaryFile(dir=folder, prefix='.idle-detail-', suffix='.part', delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(history)
            temp.replace(Path(folder) / 'idle_detail_history.bin')
        finally:
            temp.unlink(missing_ok=True)

    def summarize_rows(self, rows, seconds, *, unbound_s=()):
        """Validate anonymous observations. Count only the first bound row per sequence."""
        if type(seconds) is not int or seconds <= 0 or type(rows) is not list:
            raise ValueError(f'Invalid {self.name} capture duration or observations')
        if (type(unbound_s) not in (list, tuple) or
                any(type(t) is not int or t not in TIMES for t in unbound_s) or
                list(unbound_s) != sorted(set(unbound_s))):
            raise ValueError(f'Invalid unbound {self.name} times')
        samples, unpublished, repeated, windows = [], [], [], []
        previous = None
        for r in rows:
            self._validate(r, previous)
            if r['t'] in unbound_s:
                raise ValueError(f'{self.name} slot cannot be both bound and unbound')
            samples.append(r['t'])
            if not r['seq']:
                unpublished.append(r['t'])
            elif previous is not None and r['seq'] == previous['seq']:
                repeated.append(r['t'])
            else:
                windows.append(dict(r))
            previous = r
        missing = sorted(set(TIMES).difference(samples, unbound_s))
        return dict(complete=seconds == 95 and samples == list(TIMES) and bool(windows),
                    samples_s=samples, observations=rows, windows=windows, window_count=len(windows),
                    missing_s=missing, unbound_s=list(unbound_s), unpublished_s=unpublished, repeated_s=repeated)

    def summarize(self, history, folder, seconds):
        rows, unbound = [], []
        for _, t, raw in self._slots(history):
            anchor = Path(folder) / f't{t:03}.bin'
            if not anchor.is_file():
                unbound.append(t)
                continue
            rows.append(self.decode(raw, anchor.read_bytes()))
        return self.summarize_rows(rows, seconds, unbound_s=unbound)

    def validate_governor(self, detail, governor):
        """Check only co-observed slots. Never fill gaps or replace either summary."""
        for summary, module in ((detail, self.summarize_rows), (governor, gov.summarize_rows)):
            if type(summary) is not dict or 'observations' not in summary:
                raise ValueError(f'Expected {self.name} and GOV1 observations')
            # Revalidate input rows independently of derived window lists. The
            # caller checks capture duration and completeness for each stream.
            module(summary['observations'], 95, unbound_s=summary.get('unbound_s', ()))
        by_time = {r['t']: r for r in governor['observations']}
        for d in detail['observations']:
            g = by_time.get(d['t'])
            if g is None:
                continue
            if d['elapsed_ms'] != g['elapsed_ms'] or d['seq'] != g['seq']:
                raise ValueError(f'Unrelated {self.name} and GOV1 observations')
            if not d['seq']:
                continue
            # Incomplete and excess count ticks, not CPUs. Both can occur on
            # one tick on different cores. Masks union events across all ticks.
            ticks, inc = g['ticks'], g['incomplete_ticks']
            unavailable, regressed = d['unavailable_mask'], d['regressed_mask']
            excess = d['excess_mask']
            if (bool(d['first_incomplete']) != bool(inc) or
                    d['first_incomplete'] > ticks - inc + 1 or
                    (inc == 1 and unavailable & regressed) or
                    (ticks == 1 and (unavailable | regressed) & excess) or
                    (ticks == 2 and unavailable & regressed & excess) or
                    bool(excess) != bool(g['excess_ticks']) or
                    d['outside_ticks'] > g['excess_ticks']):
                raise ValueError(f'Inconsistent {self.name} and GOV1 event counts')
            # For each excess x, x <= max(span) + max(max(0, x - span)).
            # GOV1 floors its paired lower bound, which cannot exceed x.
            if (d['max_excess_us'] > g['max_span_us'] + d['max_outside_us'] or
                    g['max_lower_us'] > d['max_excess_us']):
                raise ValueError(f'Inconsistent {self.name} and GOV1 durations')
            if self.adjacent:
                _check_adjacent_ticks(d, ticks, inc)


def _check_adjacent_ticks(d, ticks, inc):
    forward, reverse = d['regress_then_outside_mask'], d['outside_then_regress_mask']
    if not (forward or reverse):
        return
    first, outside = d['first_incomplete'], d['outside_ticks']
    # The regressing tick is incomplete. A forward pair must leave a
    # following tick, and a reverse pair must have a prior tick.
    if ticks < 2 or (forward and first >= ticks) or (reverse and inc == 1 and first == 1):
        raise ValueError('Impossible IDL2 adjacent timing')
    # All same-core U, R and the following O must fit at or after the
    # first incomplete tick. With one O and both orders this becomes
    # R-O-R plus U. Neither U nor R can occupy any other event's tick.
    unavailable_forward = forward & d['unavailable_mask']
    if ((unavailable_forward and first > ticks - 2) or
            (unavailable_forward & reverse and outside == 1 and first > ticks - 3)):
        raise ValueError('Insufficient IDL2 ticks after first incomplete')
    if forward and reverse:
        # A single incomplete tick needs an outside tick on each side.
        # Likewise a single outside tick must fit between two incomplete
        # ticks. Different cores may otherwise overlap on the same tick.
        if (inc == 1 and outside < 2) or (outside == 1 and first > ticks - 2):
            raise ValueError('Insufficient IDL2 adjacent ticks')
        # On one core both orders require at least R-O-R or O-R-O.
        # Unavailable is a separate state on that core.
        same = forward & reverse
        if same and (ticks < 3 or (same & d['unavailable_mask'] and
                                  (ticks < 4 or (outside == 1 and inc < 3)))):
            raise ValueError('Insufficient IDL2 same-core ticks')


# Existing callers stay strict IDL1 readers. IDL2 must be selected explicitly.
IDL1 = _Idle('IDL1')
IDL2 = _Idle('IDL2', adjacent=True)
_validate = IDL1._validate
_row = IDL1._row
decode = IDL1.decode
_slots = IDL1._slots
merge = IDL1.merge
checkpoint = IDL1.checkpoint
summarize_rows = IDL1.summarize_rows
summarize = IDL1.summarize
validate_governor = IDL1.validate_governor
