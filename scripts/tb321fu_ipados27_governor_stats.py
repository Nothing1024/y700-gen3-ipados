# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind GOV1 or explicitly selected GOV2 observations to this capture's SUM4+AUX5+RAD1 anchors."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER


TIMES = range(5, 91, 5)
ROW_BYTES = 64
HISTORY_BYTES = len(TIMES) * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)
WINDOW_FIELDS = ('window_us', 'ticks', 'max_span_us', 'excess_ticks', 'paired_ticks',
                 'max_lower_us', 'max_lower_permille', 'incomplete_ticks')
FIELDS = ('age_us', *WINDOW_FIELDS)


def _validate(r, previous=None):
    if (type(r) is not dict or 'seq' not in r or
            any(type(v) is not int or not 0 <= v <= 0xffffffff for v in r.values())):
        raise ValueError('Invalid GOV1 counter')
    keys = {'t', 'elapsed_ms', 'seq'}
    if r['seq']:
        keys.update(FIELDS)
    if r.keys() != keys or r['t'] not in TIMES or not r['elapsed_ms']:
        raise ValueError('Invalid GOV1 fields or timing')
    if r['seq']:
        ticks, excess, paired = r['ticks'], r['excess_ticks'], r['paired_ticks']
        if (r['window_us'] < 5_000_000 or not ticks or excess > ticks or
                paired > min(excess, ticks - 1) or r['incomplete_ticks'] > ticks or
                r['max_lower_permille'] > 1000 or
                (not paired and (r['max_lower_us'] or r['max_lower_permille']))):
            raise ValueError('Invalid GOV1 window')
    if previous is not None:
        if (r['t'] <= previous['t'] or r['elapsed_ms'] <= previous['elapsed_ms'] or
                r['seq'] < previous['seq']):
            raise ValueError('GOV1 time or sequence regressed')
        if r['seq'] and r['seq'] == previous['seq']:
            if r['age_us'] < previous['age_us'] or any(r[k] != previous[k] for k in WINDOW_FIELDS):
                raise ValueError('Inconsistent repeated GOV1 window')


def summarize_rows(rows, seconds, *, unbound_s=()):
    """Validate anonymous observations. Count only the first bound row per sequence."""
    if type(seconds) is not int or seconds <= 0 or type(rows) is not list:
        raise ValueError('Invalid GOV1 capture duration or observations')
    if (type(unbound_s) not in (list, tuple) or
            any(type(t) is not int or t not in TIMES for t in unbound_s) or
            list(unbound_s) != sorted(set(unbound_s))):
        raise ValueError('Invalid unbound GOV1 times')
    samples, unpublished, repeated, windows = [], [], [], []
    previous = None
    for r in rows:
        _validate(r, previous)
        if r['t'] in unbound_s:
            raise ValueError('GOV1 slot cannot be both bound and unbound')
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


_DDR_FIELDS = ('ok', 'fail', 'busy', 'timeout')


def _check_votes(values):
    if (type(values) is not dict or values.keys() != set(_DDR_FIELDS) or
            any(type(v) is not int or not 0 <= v < 65535 for v in values.values()) or
            values['busy'] + values['timeout'] > values['fail']):
        raise ValueError('Invalid GOV2 vote counters')
    return tuple(values[k] for k in _DDR_FIELDS)


def _summarize_ddr(rows, seconds, *, unbound_s=(), ddr_rows=...):
    """Keep the GOV1 rows intact for IDL validation. Recheck both lists on replay."""
    if ddr_rows is ...:
        # Decoded rows carry a per-slot value until their anchors are checked.
        if type(rows) is not list or any(type(r) is not dict or 'ddr' not in r for r in rows):
            raise ValueError('Expected GOV2 decoder rows')
        main, ddr_rows = [], []
        for row in rows:
            r = dict(row)
            votes = r.pop('ddr')
            main.append(r)
            if votes is not None:
                _check_votes(votes)
                ddr_rows.append(dict(t=r.get('t'), seq=r.get('seq'), **votes))
        rows = main

    summary = summarize_rows(rows, seconds, unbound_s=unbound_s)
    if type(ddr_rows) is not list:
        raise ValueError('Expected GOV2 vote observations')
    by_time = {}
    previous_t = 0
    for v in ddr_rows:
        if (type(v) is not dict or v.keys() != {'t', 'seq', *_DDR_FIELDS} or
                type(v['t']) is not int or v['t'] <= previous_t or type(v['seq']) is not int):
            raise ValueError('Invalid GOV2 vote observation')
        previous_t = v['t']
        by_time[v['t']] = v
    missing = []
    prior_seq = previous = last_valid = None
    for r in rows:
        if not r['seq']:
            continue
        v = by_time.pop(r['t'], None)
        if v is None:
            missing.append(r['t'])
            current = None
        else:
            if v['seq'] != r['seq'] or r['ticks'] > 65535:
                raise ValueError('Unrelated GOV2 vote observation')
            counts = _check_votes({k:v[k] for k in _DDR_FIELDS})
            # Busy and timeout are disjoint failures. All four totals and the
            # residual failure count must stay monotone even across gaps.
            current = (*counts, v['fail'] - v['busy'] - v['timeout'])
            if last_valid is not None and any(a < b for a, b in zip(current, last_valid)):
                raise ValueError('GOV2 vote counters regressed')
            last_valid = current
        if r['seq'] == prior_seq and current != previous:
            raise ValueError('Inconsistent repeated GOV2 vote observation')
        prior_seq, previous = r['seq'], current
    if by_time:
        raise ValueError('GOV2 votes without a bound, published window')
    summary['ddr'] = dict(complete=summary['complete'] and not missing,
                          observations=ddr_rows, missing_s=missing)
    return summary


class _Governor:
    TIMES, ROW_BYTES, HISTORY_BYTES, EMPTY = TIMES, ROW_BYTES, HISTORY_BYTES, EMPTY
    WINDOW_FIELDS, FIELDS = WINDOW_FIELDS, FIELDS

    def __init__(self, *, votes=False):
        self.votes = votes
        self.summarize_rows = _summarize_ddr if votes else summarize_rows
        self.name = 'GOV2' if votes else 'GOV1'
        self.magic = ('TBG2' + self.name).encode('ascii')

    def _row(self, raw):
        if not isinstance(raw, bytes) or len(raw) != ROW_BYTES:
            raise ValueError(f'Invalid {self.name} size')
        words = list(struct.unpack('<16I', raw))
        # Only a window too wide for the low half of the ticks field may
        # retain its full GOV1 encoding under the explicit GOV2 option.
        wide = self.votes and raw[:8] == b'TBG2GOV1' and words[7] > 65535
        if raw[:8] != self.magic and not wide:
            raise ValueError(f'Invalid {self.name} magic')
        if words[15] != zlib.crc32(raw[:60]):
            raise ValueError(f'Invalid {self.name} checksum')
        r = dict(t=words[2], elapsed_ms=words[3], seq=words[4])
        votes = None
        if r['seq']:
            if self.votes and not wide:
                indexes = (7, 9, 10, 13)
                high = tuple(words[i] >> 16 for i in indexes)
                if high != (65535,) * 4:
                    votes = dict(zip(_DDR_FIELDS, high, strict=True))
                    _check_votes(votes)
                for i in indexes:
                    words[i] &= 65535
            r.update(zip(FIELDS, words[5:14], strict=True))
        elif any(words[5:14]):
            raise ValueError(f'Counters on an unpublished {self.name} window')
        _validate(r)
        if self.votes:
            r['ddr'] = votes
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
        rows, slots = [], []
        for index, t in enumerate(TIMES):
            pos = index * ROW_BYTES
            raw = history[pos:pos + ROW_BYTES]
            if not any(raw):
                continue
            r = self._row(raw)
            if r['t'] != t:
                raise ValueError(f'Invalid {self.name} history slot')
            rows.append(r)
            slots.append((pos, t, raw))
        self.summarize_rows(rows, 95)  # Check even the not-yet-bound rows together.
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
        stream = tempfile.NamedTemporaryFile(dir=folder, prefix='.governor-', suffix='.part', delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(history)
            temp.replace(Path(folder) / 'governor_history.bin')
        finally:
            temp.unlink(missing_ok=True)

    def summarize(self, history, folder, seconds):
        rows, unbound = [], []
        for _, t, raw in self._slots(history):
            anchor = Path(folder) / f't{t:03}.bin'
            if not anchor.is_file():
                unbound.append(t)
                continue
            rows.append(self.decode(raw, anchor.read_bytes()))
        return self.summarize_rows(rows, seconds, unbound_s=unbound)


# Legacy entry points remain GOV1-only. Select DDR from capture configuration.
GOV1 = _Governor()
DDR = _Governor(votes=True)
_row = GOV1._row
decode = GOV1.decode
_slots = GOV1._slots
merge = GOV1.merge
checkpoint = GOV1.checkpoint
summarize = GOV1.summarize
