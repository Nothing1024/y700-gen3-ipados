# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the optional 256-byte count record bound to one SUM4 interval."""
from __future__ import annotations

import struct
import zlib

SOURCES = ('als', 'accel', 'gyro', 'mag', 'hall')
TOTALS = ('link_downs', 'tx_failures', 'response_errors', 'rx_drops', 'retries')


def _magic(host_vm, host_sched):
    if type(host_vm) is not bool or type(host_sched) is not bool or host_sched and not host_vm:
        raise ValueError('Invalid sensor extension mode')
    return b'TBG2SNS3' if host_sched else b'TBG2SNS2' if host_vm else b'TBG2SNS1'


def decode(raw: bytes, snapshot: bytes, *, host_vm=False, host_sched=False) -> dict:
    expected = _magic(host_vm, host_sched)
    if (not isinstance(raw, bytes) or len(raw) != 256 or raw[:8] != expected
            or not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'):
        raise ValueError('Invalid sensor record size or type')
    words = struct.unpack('<64I', raw)
    t, ms, error = words[2:5]
    if (not 5 <= t <= 95 or t % 5 or not ms or raw[8:16] != snapshot[8:16]
            or raw[248:252] != snapshot[252:256] or words[62] != zlib.crc32(snapshot[:252])
            or words[63] != zlib.crc32(raw[:252]) or (not host_vm and any(words[17:62]))
            or error > 0x7fffffff or (error and any(words[5:17]))):
        raise ValueError('Corrupt or mismatched sensor record')
    row = dict(t=t, read_errno=error)
    if host_sched:
        import tb321fu_ipados27_host_sched
        row['host_sched'] = tb321fu_ipados27_host_sched.decode(words)
    if host_vm:
        import tb321fu_ipados27_host_vm
        row['host_vm'] = tb321fu_ipados27_host_vm.decode(words, host_sched=host_sched)
    if not error:
        detected, queued = words[10:12]
        if detected > 31 or queued & ~detected:
            raise ValueError('Invalid sensor masks')
        row.update(counts=dict(zip(SOURCES, words[5:10])), detected=detected, queued=queued,
                   **dict(zip(TOTALS, words[12:17])))
    return row


def summarize_counts(rows, seconds):
    """Count coverage only. Sensor operation must be interpreted per sensor type."""
    if any(a['t'] >= b['t'] for a, b in zip(rows, rows[1:])):
        raise ValueError('Sensor history is not strictly increasing')
    good = [r for r in rows if not r['read_errno']]
    valid = len(good) >= 2 and seconds - 10 <= good[-1]['t'] <= seconds
    result = dict(complete=valid, samples_s=[r['t'] for r in good],
                  missed_s=[r['t'] for r in rows if r['read_errno']], observations=rows)
    if not good:
        return result
    first, last = good[0], good[-1]
    for earlier, later in zip(good, good[1:]):
        if (any(earlier['counts'][k] > later['counts'][k] for k in SOURCES)
                or any(earlier[k] > later[k] for k in TOTALS)):
            result['complete'] = False
            result['counter_reset_s'] = later['t']
            return result
    result.update(delta={k: last['counts'][k] - first['counts'][k] for k in SOURCES},
                  detected=[k for bit, k in enumerate(SOURCES) if last['detected'] & (1 << bit)],
                  queued=[k for bit, k in enumerate(SOURCES) if last['queued'] & (1 << bit)],
                  totals={k: last[k] for k in TOTALS})
    return result


def summaries(rows, seconds, *, host_vm=False, host_sched=False):
    """Retain SNS1 compatibility, including independent sensor read failures."""
    _magic(host_vm, host_sched)
    if (type(rows) not in (list, tuple) or any(type(row) is not dict or
            ('host_vm' in row) != host_vm or ('host_sched' in row) != host_sched for row in rows)):
        raise ValueError('Mixed SNS1/SNS2/SNS3 framing')
    result = {}
    if host_sched:
        import tb321fu_ipados27_host_sched
        result['host_sched'] = tb321fu_ipados27_host_sched.summarize(rows, seconds)
    readings = [{k:v for k,v in row.items() if k not in ('host_vm', 'host_sched')} for row in rows]
    result['sensors'] = summarize_counts(readings, seconds)
    if host_vm:
        import tb321fu_ipados27_host_vm
        result['host_vm'] = tb321fu_ipados27_host_vm.summarize(rows, seconds)
    return result
