# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind cumulative SYS1 counters to one boot's original SUM4+AUX5+RAD1 records."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER


TIMES = range(5, 91, 5)
ROW_BYTES = 128
HISTORY_BYTES = len(TIMES) * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)
# Validity bit in tuple order, then first word and cumulative counter names.
GROUPS = (
    ('launchd', 5, ('faults', 'pageins', 'cow_faults', 'messages_sent', 'messages_received',
                    'syscalls_mach', 'syscalls_unix', 'csw')),
    ('root', 13, ('root_reads', 'root_read_us')),
    ('data', 15, ('data_reads', 'data_read_us', 'data_writes', 'data_write_us',
                  'data_syncs', 'data_sync_us')),
    ('ufs', 21, ('ufs_irqs', 'ufs_irq_sleeps')),
    ('vm', 23, ('vm_faults', 'vm_pageins', 'vm_pageouts', 'vm_cow_faults',
                'vm_zero_fill', 'vm_compressions', 'vm_decompressions')),
)
ALL_GROUPS = (1 << len(GROUPS)) - 1


def _words(raw):
    if not isinstance(raw, bytes) or len(raw) != ROW_BYTES or raw[:8] != b'TBG2SYS1':
        raise ValueError('Invalid SYS1 size or magic')
    words = struct.unpack('<32I', raw)
    if (words[2] not in TIMES or not words[3] or words[4] & ~ALL_GROUPS
            or words[31] != zlib.crc32(raw[:124])):
        raise ValueError('Invalid SYS1 row')
    for bit, (_, start, keys) in enumerate(GROUPS):
        values = words[start:start + len(keys)]
        if not words[4] & (1 << bit) and any(values):
            raise ValueError('Counters on an unavailable SYS1 group')
        if bit == 0 and any(v >= 0x7fffffff for v in values):
            raise ValueError('Invalid or saturated task event counter')
    return words


def decode(raw: bytes, snapshot: bytes) -> dict:
    """Verify both companions and the primary anchor. Retain only anonymous counters."""
    words = _words(raw)
    if (not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'
            or raw[8:16] != snapshot[8:16] or raw[120:124] != snapshot[252:256]):
        raise ValueError('Unrelated SYS1 snapshot')
    report = DECODER['decode_live'](snapshot)
    if words[4] & 1 and report['radio_samples'][0]['launchd'] != 1:
        raise ValueError('Unrelated SYS1 task events')
    counters = {}
    for bit, (_, start, keys) in enumerate(GROUPS):
        if words[4] & (1 << bit):
            counters.update(zip(keys, words[start:start + len(keys)], strict=True))
    return dict(t=words[2], elapsed_ms=words[3], group_mask=words[4], counters=counters)


def _slots(history):
    if not isinstance(history, bytes) or len(history) != HISTORY_BYTES:
        raise ValueError('Invalid SYS1 history size')
    for index, t in enumerate(TIMES):
        pos = index * ROW_BYTES
        row = history[pos:pos + ROW_BYTES]
        if not any(row):
            continue
        if _words(row)[2] != t:
            raise ValueError('Invalid SYS1 history slot')
        yield pos, t, row


def merge(previous, history, through):
    """Accept immutable rows only through the separate live snapshot's time."""
    if type(through) is not int or through < 0:
        raise ValueError('Invalid SYS1 snapshot time')
    for _ in _slots(previous):
        pass
    merged = bytearray(previous)
    for pos, t, row in _slots(history):
        if t > through:
            continue
        old = previous[pos:pos + ROW_BYTES]
        if any(old) and old != row:
            raise ValueError('The SYS1 history changed within a boot')
        merged[pos:pos + ROW_BYTES] = row
    return bytes(merged)


def checkpoint(folder, history):
    """Publish one consistent prefix. Preserve the previous file if interrupted."""
    for _ in _slots(history):
        pass
    stream = tempfile.NamedTemporaryFile(dir=folder, prefix='.startup-', suffix='.part', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(history)
        temp.replace(folder / 'startup_history.bin')
    finally:
        temp.unlink(missing_ok=True)


def _interval(a, b):
    # Concurrent storage requests can accumulate more wall time than the
    # interval length. Never sum these timers into CPU time or utilization.
    ms = b['elapsed_ms'] - a['elapsed_ms']
    issues, group_issues, delta = [], {}, {}
    if b['t'] != a['t'] + 5:
        issues.append('gap')
    elif not 4000 <= ms <= 6000:
        issues.append('elapsed_outlier')
    timing_ok = not issues
    old, new = a['counters'], b['counters']
    for bit, (name, _, keys) in enumerate(GROUPS):
        if not a['group_mask'] & b['group_mask'] & (1 << bit):
            reason = 'missing_group'
        elif any(new[key] < old[key] for key in keys):
            reason = 'counter_regression'
        else:
            if timing_ok:
                delta.update((key, new[key] - old[key]) for key in keys)
            continue
        group_issues[name] = reason
        if reason not in issues:
            issues.append(reason)
    return dict(from_s=a['t'], to_s=b['t'], elapsed_ms=ms, comparable=not issues,
                issues=issues, group_issues=group_issues, delta=delta)


def summarize(history, folder, seconds):
    """Only a full, continuously bound 95 s run qualifies as complete."""
    if type(seconds) is not int or seconds <= 0:
        raise ValueError('Invalid SYS1 capture duration')
    rows, unbound = [], []
    for _, t, row in _slots(history):
        anchor = folder / f't{t:03}.bin'
        if not anchor.is_file():
            unbound.append(t)
            continue
        rows.append(decode(row, anchor.read_bytes()))
    samples = [r['t'] for r in rows if r['group_mask'] == ALL_GROUPS]
    intervals = [_interval(a, b) for a, b in zip(rows, rows[1:])]
    complete = seconds == 95 and samples == list(TIMES) and all(i['comparable'] for i in intervals)
    return dict(complete=complete, samples_s=samples, observations=rows, intervals=intervals,
                unbound_s=unbound)
