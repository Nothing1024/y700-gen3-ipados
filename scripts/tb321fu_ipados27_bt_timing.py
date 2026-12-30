# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate anonymous Bluetooth landmarks relative to the SUM4 progress clock."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER
import tb321fu_ipados27_thermal_runs as thermal


TIMES = range(5, 91, 5)


class _Timing:
    """A fixed wire format chosen from the image, never inferred from received bytes."""
    TIMES = TIMES

    def __init__(self, name, fields):
        self.name = name
        self.magic = ('TBG2' + name).encode('ascii')
        self.FIELDS = fields
        self.valid_bits = (1 << len(fields)) - 1
        self.batch = 'first_ext_commit_us' in fields
        self.keys = {'t', 'elapsed_ms', *fields, 'pre_start_mask'}
        if self.batch:
            self.keys.add('commit_unknown')
        # Magic, nominal seconds, elapsed milliseconds, event words,
        # pre-start flags, primary snapshot checksum and row checksum.
        self.layout = struct.Struct(f'<{7 + len(fields)}I')
        self.ROW_BYTES = self.layout.size
        self.HISTORY_BYTES = len(TIMES) * self.ROW_BYTES
        self.EMPTY = bytes(self.HISTORY_BYTES)

    def _validate(self, row):
        if (type(row) is not dict or row.keys() != self.keys
                or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in row.values())):
            raise ValueError(f'Invalid {self.name} fields')
        if row['t'] not in TIMES or not row['elapsed_ms'] or row['pre_start_mask'] & ~self.valid_bits:
            raise ValueError(f'Invalid {self.name} timing or pre-start flags')
        # The writer bounds the event against the exact counter endpoint, but
        # SUM4 publishes that endpoint truncated to milliseconds. A first tick
        # at the origin or within its first microsecond is encoded as one.
        limit = row['elapsed_ms'] * 1000 + 999
        for i, name in enumerate(self.FIELDS):
            if row[name] > limit or row[name] and row['pre_start_mask'] & (1 << i):
                raise ValueError(f'Impossible {self.name} timestamp')

        if self.batch:
            # Only this pair is from the same command. It is published
            # together, with a separate state for unassignable batches.
            flags, unknown = row['pre_start_mask'], row['commit_unknown']
            accept, commit = row['first_ext_accept_us'], row['first_ext_commit_us']
            if (unknown > 1 or
                    int(bool(accept or (flags & 8))) != bool(commit) + bool(flags & 16) + unknown
                    or commit > accept):
                raise ValueError('Inconsistent BTT3 queue batch')

    def _check_order(self, rows):
        previous = None
        for row in rows:
            self._validate(row)
            if previous is not None:
                if row['t'] <= previous['t'] or row['elapsed_ms'] <= previous['elapsed_ms']:
                    raise ValueError(f'Invalid {self.name} sample order')
                # A publication may first become visible on a later poll. Lock
                # each slot independently, without pairing events across streams.
                if (previous['pre_start_mask'] & ~row['pre_start_mask'] or
                        (self.batch and previous['commit_unknown'] and not row['commit_unknown']) or
                        any(previous[k] and row[k] != previous[k] for k in self.FIELDS)):
                    raise ValueError(f'A {self.name} landmark changed or disappeared')
            previous = row

    def _row(self, raw):
        if not isinstance(raw, bytes) or len(raw) != self.ROW_BYTES or raw[:8] != self.magic:
            raise ValueError(f'Invalid {self.name} size or magic')
        words = self.layout.unpack(raw)
        if words[-1] != zlib.crc32(raw[:-4]):
            raise ValueError(f'Invalid {self.name} checksum')
        row = dict(t=words[2], elapsed_ms=words[3], pre_start_mask=words[-3])
        if self.batch:
            # Split only bit 5. Reserved bits must still reach validation.
            row['commit_unknown'] = (words[-3] >> 5) & 1
            row['pre_start_mask'] &= ~0x20
        row.update(zip(self.FIELDS, words[4:-3], strict=True))
        self._validate(row)
        return row

    def decode(self, raw: bytes, snapshot: bytes) -> dict:
        row = self._row(raw)
        if (not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'
                or raw[8:16] != snapshot[8:16] or raw[-8:-4] != snapshot[252:256]):
            raise ValueError(f'Unrelated {self.name} snapshot')
        DECODER['decode_live'](snapshot)
        return row

    def _slots(self, history):
        if not isinstance(history, bytes) or len(history) != self.HISTORY_BYTES:
            raise ValueError(f'Invalid {self.name} history size')
        slots, rows = [], []
        for index, t in enumerate(TIMES):
            pos = index * self.ROW_BYTES
            raw = history[pos:pos + self.ROW_BYTES]
            if not any(raw):
                continue
            row = self._row(raw)
            if row['t'] != t:
                raise ValueError(f'Invalid {self.name} history slot')
            rows.append(row)
            slots.append((pos, t, raw))
        self._check_order(rows)
        return slots

    def merge(self, previous, history, through):
        """Merge write-once slots up to the primary snapshot observed in this boot."""
        if type(through) is not int or through < 0:
            raise ValueError(f'Invalid {self.name} snapshot time')
        self._slots(previous)
        merged = bytearray(previous)
        for pos, t, raw in self._slots(history):
            if t > through:
                continue
            old = previous[pos:pos + self.ROW_BYTES]
            if any(old) and old != raw:
                raise ValueError(f'The {self.name} history changed within a boot')
            merged[pos:pos + self.ROW_BYTES] = raw
        result = bytes(merged)
        self._slots(result)
        return result

    def checkpoint(self, out, history):
        """Replace the complete fixed-size history only after validating all slots."""
        self._slots(history)
        stream = tempfile.NamedTemporaryFile(dir=out, prefix='.bt-timing-', suffix='.part', delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(history)
            temp.replace(Path(out) / 'bt_timing_history.bin')
        finally:
            temp.unlink(missing_ok=True)

    def summarize_rows(self, rows, seconds, *, unbound_s=()):
        """Separate coverage, observation time and the event's relative timestamp."""
        if type(seconds) is not int or seconds <= 0 or type(rows) is not list:
            raise ValueError(f'Invalid {self.name} duration or observations')
        if (type(unbound_s) not in (list, tuple) or
                any(type(t) is not int or t not in TIMES for t in unbound_s) or
                list(unbound_s) != sorted(set(unbound_s))):
            raise ValueError(f'Invalid unbound {self.name} times')
        self._check_order(rows)
        samples = [r['t'] for r in rows]
        if set(samples).intersection(unbound_s):
            raise ValueError(f'{self.name} slot cannot be both bound and unbound')
        missing = sorted(set(TIMES).difference(samples, unbound_s))
        first_seen, timestamps, intervals = {}, {}, []
        for row in rows:
            for i, key in enumerate(self.FIELDS):
                if row[key]:
                    timestamps[key] = row[key]
                if row[key] or row['pre_start_mask'] & (1 << i):
                    first_seen.setdefault(key, row['t'])
        for a, b in zip(rows, rows[1:]):
            issues = [] if b['t'] == a['t'] + 5 else ['gap']
            intervals.append(dict(from_s=a['t'], to_s=b['t'], elapsed_ms=b['elapsed_ms'] - a['elapsed_ms'],
                                  comparable=not issues, issues=issues))
        # A valid row with no events is informative. Never invent a timestamp
        # for a pre-start event or interpret two independent marks as latency.
        return dict(complete=seconds == 95 and samples == list(TIMES),
                    samples_s=samples, observations=rows, missing_s=missing, unbound_s=list(unbound_s),
                    intervals=intervals, first_seen_s=first_seen, timestamps_us=timestamps,
                    pre_start_mask=rows[-1]['pre_start_mask'] if rows else 0,
                    unobserved=[k for k in self.FIELDS if k not in first_seen],
                    **({'commit_unknown': rows[-1]['commit_unknown'] if rows else 0} if self.batch else {}))

    def summarize(self, history, folder, seconds):
        rows, unbound = [], []
        for _, t, raw in self._slots(history):
            anchor = Path(folder) / f't{t:03}.bin'
            if not anchor.is_file():
                unbound.append(t)
                continue
            rows.append(self.decode(raw, anchor.read_bytes()))
        return self.summarize_rows(rows, seconds, unbound_s=unbound)

    def validate_runs(self, timing, runs):
        """Check the shared progress endpoint on co-observed Bluetooth and THR1 rows."""
        for summary, validate in ((timing, self.summarize_rows), (runs, thermal.summarize_rows)):
            if type(summary) is not dict or 'observations' not in summary:
                raise ValueError(f'Expected {self.name} and THR1 observations')
            validate(summary['observations'], 95, unbound_s=summary.get('unbound_s', ()))
        clocks = {r['t']: r['elapsed_ms'] for r in runs['observations']}
        for row in timing['observations']:
            if row['t'] in clocks and row['elapsed_ms'] != clocks[row['t']]:
                raise ValueError(f'Unrelated {self.name} and THR1 observations')


# Module-level functions remain strict BTT1 readers for existing callers.
FIELDS = ('first_rx_us', 'first_ext_tx_us', 'first_ext_ok_us')
BTT1 = _Timing('BTT1', FIELDS)
BTT2 = _Timing('BTT2', (*FIELDS, 'first_ext_accept_us'))
BTT3 = _Timing('BTT3', (*BTT2.FIELDS, 'first_ext_commit_us'))
ROW_BYTES, HISTORY_BYTES, EMPTY = BTT1.ROW_BYTES, BTT1.HISTORY_BYTES, BTT1.EMPTY
decode = BTT1.decode
merge = BTT1.merge
checkpoint = BTT1.checkpoint
summarize_rows = BTT1.summarize_rows
summarize = BTT1.summarize
validate_runs = BTT1.validate_runs
_slots = BTT1._slots
