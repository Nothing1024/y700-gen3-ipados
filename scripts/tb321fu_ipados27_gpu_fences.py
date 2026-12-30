# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One immutable GPU progress status per SUM4. FNS1 has one header per read."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER
import tb321fu_ipados27_load_history as cpu_history

TIMES = range(5, 91, 5)
HISTORY_BYTES = 28
EMPTY = bytes(HISTORY_BYTES)
# Skipped, publisher unavailable, lock busy, unknown, valid, reversed, inconsistent.
CODES = '-SPLUVRX'


def _prefix(raw):
    if not isinstance(raw, bytes) or len(raw) != HISTORY_BYTES:
        raise ValueError('Bad FNS1 length')
    if raw == EMPTY:
        return (), None
    identity, lo, hi, tail, anchor, crc = struct.unpack('<8s5I', raw)
    n = (tail >> 8) & 31
    if (identity != b'TBG2FNS1' or tail >> 13 or n not in range(1, 19)
            or crc != zlib.crc32(raw[:-4])):
        raise ValueError('Bad FNS1 header')
    packed = lo | (hi << 32) | ((tail & 255) << 64)
    slots = tuple((packed >> (4 * i)) & 15 for i in range(n))
    if not slots[-1] or max(slots) >= len(CODES) or packed >> (4 * n):
        raise ValueError('Bad FNS1 slots')
    return slots, anchor


def _pair(raw, cpu, *, exact):
    slots, anchor = _prefix(raw)
    # CPU2 and FNS1 share a single acquired high-water mark. A saved CPU2
    # prefix may already be newer than the last atomic FNS1 checkpoint.
    if type(cpu) is not bytes:
        raise ValueError('Missing CPU2 archive')
    rows = {t: row for _, t, row in cpu_history._slots(cpu, True)}
    end = len(slots) * 5
    if exact and max(rows, default=0) != end:
        raise ValueError('FNS1 and CPU2 high-water marks differ')
    if any(bool(s) != (t in rows) for t, s in zip(TIMES, slots)):
        raise ValueError('FNS1 and CPU2 slots differ')
    if end and struct.unpack_from('<I', rows[end], 184)[0] != anchor:
        raise ValueError('FNS1 last SUM4 anchor mismatch')
    elapsed = 0
    for t, row in rows.items():
        now = struct.unpack_from('<I', row, 12)[0]
        if now <= elapsed:
            raise ValueError('Non-increasing CPU2 elapsed time')
        elapsed = now
    return slots, rows


def _observation(code, cpu, primary):
    if (type(primary) is not bytes or len(primary) != 768 or primary[:8] != b'TBG2SUM4'
            or cpu[8:16] != primary[8:16] or cpu[184:188] != primary[252:256]):
        raise ValueError('Unrelated FNS1/CPU2 primary')
    snap = DECODER['decode_live'](primary)['compact']
    row = dict(t=snap['t'], elapsed_ms=snap['elapsedMs'], status=CODES[code],
               submitted=snap['submitted'], retired=snap['retired'])
    _validate(row)
    return row


def _uint(v):
    return type(v) is int and 0 <= v <= 0xffffffff


def _validate(row):
    if (type(row) is not dict or row.keys() != {'t', 'elapsed_ms', 'status', 'submitted', 'retired'}
            or any(not _uint(row[k]) for k in ('t', 'elapsed_ms', 'submitted', 'retired'))
            or row['t'] not in TIMES or not row['elapsed_ms'] or type(row['status']) is not str
            or len(row['status']) != 1 or row['status'] not in CODES[1:]):
        raise ValueError('Invalid FNS1 observation')
    s, a, b = row['status'], row['submitted'], row['retired']
    if ((s in 'SPL' and (a or b)) or (s == 'V' and b > a) or (s == 'R' and b <= a)):
        raise ValueError('Inconsistent FNS1 status and counters')


def summarize_rows(rows, seconds, unbound=()):
    if (type(seconds) is not int or seconds != 95 or type(rows) is not list
            or type(unbound) not in (tuple, list) or any(type(t) is not int or t not in TIMES for t in unbound)
            or list(unbound) != sorted(set(unbound))):
        raise ValueError('Invalid FNS1 time range')
    samples, valid, decreases, intervals = [], [], [], []
    previous = None
    elapsed = 0
    for row in rows:
        _validate(row)
        t = row['t']
        if t in unbound or (samples and samples[-1] >= t) or row['elapsed_ms'] <= elapsed:
            raise ValueError('Invalid FNS1 observation order')
        samples.append(t)
        elapsed = row['elapsed_ms']
        if row['status'] != 'V':
            continue
        if previous is not None and any(row[k] < previous[k] for k in ('submitted', 'retired')):
            # A decrease is an observation. Do not infer wraparound, reset,
            # zero work, or invent either adjacent delta.
            decreases.append(t)
        else:
            if previous is not None and previous['t'] == t - 5 and t - 5 in valid:
                ms = elapsed - previous['elapsed_ms']
                if 4000 <= ms <= 6000:
                    intervals.append(dict(from_s=t - 5, to_s=t, elapsed_ms=ms,
                                          submitted=row['submitted'] - previous['submitted'],
                                          retired=row['retired'] - previous['retired']))
            valid.append(t)
        previous = row
    complete = (samples == list(TIMES) and not unbound and not decreases
                and all(r['status'] not in 'RX' for r in rows))
    return dict(format='FNS1', samples_s=samples, unbound_s=list(unbound),
                observations=rows, valid_s=valid, decreases_s=decreases,
                intervals=intervals, complete=complete)


def summarize_bytes(history, cpu, primary, seconds):
    slots, cpus = _pair(history, cpu, exact=False)
    rows, unbound = [], []
    for t, code in zip(TIMES, slots):
        if not code:
            continue
        if t not in primary:
            unbound.append(t)
        else:
            rows.append(_observation(code, cpus[t], primary[t]))
    return summarize_rows(rows, seconds, unbound)


def summarize(history, folder, seconds):
    cpu = (folder / 'load_history.bin').read_bytes()
    primary = {t: path.read_bytes() for t in TIMES if (path := folder / f't{t:03}.bin').is_file()}
    return summarize_bytes(history, cpu, primary, seconds)


def checkpoint(folder, history):
    _prefix(history)
    stream = tempfile.NamedTemporaryFile(dir=folder, prefix='.fns-', suffix='.part', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(history)
        temp.replace(folder / 'gpu_fences_history.bin')
    finally:
        temp.unlink(missing_ok=True)


class Stream:
    """Validate each full read, even if the primary read straddled a tick."""

    def __init__(self):
        self.slots = ()
        self.cpus = {}
        self.checked = set()

    def bind(self, primary):
        for t in primary.keys() & self.cpus.keys() - self.checked:
            _observation(self.slots[t // 5 - 1], self.cpus[t], primary[t])
            self.checked.add(t)

    def merge(self, raw, cpu, saved_cpu, primary, through):
        slots, cpus = _pair(raw, cpu, exact=True)
        if slots[:len(self.slots)] != self.slots or any(cpus.get(t) != v for t, v in self.cpus.items()):
            raise ValueError('FNS1 published prefix changed')
        # CPU2 merging excludes observations newer than this primary.
        # Never synthesize a shorter FNS1 header or rewrite its checksum.
        if any(t <= through and saved_cpu[i * cpu_history.ROW_BYTES:(i + 1) * cpu_history.ROW_BYTES] != cpus[t]
               for i, t in enumerate(TIMES) if t in cpus):
            raise ValueError('CPU2 checkpoint differs from FNS1 prefix')
        for t in primary.keys() & cpus.keys() - self.checked:
            _observation(slots[t // 5 - 1], cpus[t], primary[t])
        self.slots, self.cpus = slots, cpus
        self.checked.update(primary.keys() & cpus.keys())
        if 5 * len(slots) <= through:
            return raw
        return None
