# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate CPU1/CPU2 counters bound to a SUM4 snapshot. All times start cumulative."""
from __future__ import annotations

import struct
import zlib

from tb321fu_ipados27_daily import DECODER


CORES = tuple(f'cpu{i}' for i in range(8))
SERVICES = ('launchd', 'backboardd', 'SpringBoard', 'lockdownd', 'wifid', 'bluetoothd')
COMBINED = ('active_us', 'idle_us', 'idle_count')
SPLIT = COMBINED + ('user_us', 'system_us')
ALL_CORES = (1 << len(CORES)) - 1
ALL_SERVICES = (1 << len(SERVICES)) - 1
MAX_WORD = (1 << 32) - 1


def decode(raw: bytes, snapshot: bytes, *, kernel_time=False) -> dict:
    """Accept the selected CPU record and its matching SUM4+AUX5+RAD1 triple."""
    magic = b'TBG2CPU2' if kernel_time else b'TBG2CPU1'
    if (type(kernel_time) is not bool or not isinstance(raw, bytes) or len(raw) != 192 or raw[:8] != magic
            or not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'):
        raise ValueError('Invalid CPU history or snapshot size or magic')
    words = struct.unpack('<48I', raw)
    t, elapsed, cores, precise, services, encoded = words[2:8]
    if (t not in range(5, 91, 5) or not elapsed or raw[8:16] != snapshot[8:16]
            or raw[184:188] != snapshot[252:256] or words[47] != zlib.crc32(raw[:188])
            or (encoded and not kernel_time) or cores & ~ALL_CORES or services & ~ALL_SERVICES or precise > 1):
        raise ValueError('Invalid or unrelated CPU record')
    # This includes checking the primary CRC itself and the two companions' CRCs
    # and primary anchors. Do not propagate any process information from RAD1.
    DECODER['decode_live'](snapshot)
    row = dict(t=t, elapsed_ms=elapsed, core_mask=cores, precise=bool(precise),
               service_mask=services, cores={}, services_us={})
    if kernel_time:
        row['kernel_task_us'] = encoded - 1 if encoded else None
    for i, name in enumerate(CORES):
        counters = (*words[8 + 3*i:11 + 3*i], words[32 + i])
        if cores & (1 << i):
            # XNU may account all active time in the user word. Do not expose
            # the wire split when CONFIG_SKIP_PRECISE_USER_KERNEL_TIME is set.
            user, system, idle, entries = counters
            core = dict(active_us=user + system, idle_us=idle, idle_count=entries)
            if precise:
                core.update(user_us=user, system_us=system)
            row['cores'][name] = core
        elif any(counters):
            raise ValueError('Counters on an unavailable CPU')
    for i, name in enumerate(SERVICES):
        total = words[40 + i]
        if services & (1 << i):
            row['services_us'][name] = total
        elif total:
            raise ValueError('Counters on an unavailable service')
    return row


def _word(value):
    return type(value) is int and 0 <= value <= MAX_WORD


def _validate(row, *, kernel_time=False):
    """Only allow the fixed, JSON-round-trippable decode schema in returned observations."""
    keys = {'t', 'elapsed_ms', 'core_mask', 'precise', 'service_mask', 'cores', 'services_us'}
    if kernel_time:
        keys.add('kernel_task_us')
    if (type(row) is not dict or row.keys() != keys
            or not _word(row['t']) or row['t'] not in range(5, 91, 5)
            or not _word(row['elapsed_ms']) or not row['elapsed_ms']
            or type(row['precise']) is not bool or type(row['cores']) is not dict
            or type(row['services_us']) is not dict):
        raise ValueError('Invalid CPU observation')
    if kernel_time and (us := row['kernel_task_us']) is not None and (not _word(us) or us >= MAX_WORD):
        raise ValueError('Invalid kernel task time')
    for names, values, mask in ((CORES, row['cores'], row['core_mask']),
                                (SERVICES, row['services_us'], row['service_mask'])):
        if (not _word(mask) or mask >> len(names)
                or values.keys() != {name for i, name in enumerate(names) if mask & (1 << i)}):
            raise ValueError('Invalid CPU1 observation mask')
    fields = SPLIT if row['precise'] else COMBINED
    for core in row['cores'].values():
        if (type(core) is not dict or core.keys() != set(fields)
                or not all(_word(core[k]) for k in fields if k != 'active_us')
                or type(core['active_us']) is not int or not 0 <= core['active_us'] <= 2 * MAX_WORD
                or (row['precise'] and core['active_us'] != core['user_us'] + core['system_us'])):
            raise ValueError('Invalid CPU counters')
    if not all(map(_word, row['services_us'].values())):
        raise ValueError('Invalid service counters')


def _metrics(delta, ms):
    total = delta['active_us'] + delta['idle_us']
    metrics = dict(delta, busy_pct=round(100 * delta['active_us'] / total, 3))
    if 'user_us' in delta:
        metrics['idle_entries_per_s'] = round(1000 * delta['idle_count'] / ms, 3)
    return metrics


def _interval(a, b):
    ms = b['elapsed_ms'] - a['elapsed_ms']
    issues = []
    item = dict(from_s=a['t'], to_s=b['t'], elapsed_ms=ms, comparable=False,
                precise=a['precise'] and b['precise'], issues=issues)
    if b['t'] != a['t'] + 5:
        issues.append('gap')
    elif abs(ms - 5000) > 1000:
        issues.append('elapsed_outlier')
    if a['precise'] != b['precise']:
        issues.append('precision_change')
    if a['core_mask'] != ALL_CORES or b['core_mask'] != ALL_CORES:
        issues.append('missing_core')
        item['missing_cores'] = [name for name in CORES if name not in a['cores'] or name not in b['cores']]
    if issues:
        return item

    # Offline quality checks only. Allow 20% skew both for the nominal cadence
    # above and for per-core accounting versus actual elapsed wall time. Keep
    # anomalies visible instead of clipping, inferring rollover or filling gaps.
    wall_us = ms * 1000
    fields = SPLIT if item['precise'] else COMBINED
    deltas = {}
    for name in CORES:
        old, new = a['cores'][name], b['cores'][name]
        delta = {k: new[k] - old[k] for k in fields}
        bad = []
        if any(v < 0 for v in delta.values()):
            bad.append('counter_regression')
        elif abs(delta['active_us'] + delta['idle_us'] - wall_us) * 5 > wall_us:
            bad.append('time_outlier')
        if delta['idle_count'] > wall_us:
            bad.append('idle_count_outlier')
        if bad:
            item.setdefault('core_issues', {})[name] = bad
            issues.extend(reason for reason in bad if reason not in issues)
        deltas[name] = delta
    if not issues:
        totals = {k: sum(core[k] for core in deltas.values()) for k in fields}
        item.update(comparable=True, cores={k: _metrics(v, ms) for k, v in deltas.items()},
                    total=_metrics(totals, ms))
        if 'kernel_task_us' in a:
            first, last = a['kernel_task_us'], b['kernel_task_us']
            active = totals['active_us']
            if first is None or last is None:
                item['kernel_task_issue'] = 'missing'
            elif last < first:
                item['kernel_task_issue'] = 'regression'
            elif last - first > active:
                item['kernel_task_issue'] = 'exceeds_active'
            else:
                item['kernel_task_us'] = last - first
                item['kernel_task_pct'] = round(100 * (last - first) / active, 3) if active else None
    return item


def summarize_load(rows: list, seconds: int) -> dict:
    """Describe coverage and consecutive intervals. Service CPU times remain snapshots only."""
    if not isinstance(rows, list) or type(seconds) is not int or seconds <= 0:
        raise ValueError('Invalid CPU1 history or capture duration')
    kernel_time = bool(rows and type(rows[0]) is dict and 'kernel_task_us' in rows[0])
    for row in rows:
        _validate(row, kernel_time=kernel_time)
    if any(a['t'] >= b['t'] or a['elapsed_ms'] >= b['elapsed_ms'] for a, b in zip(rows, rows[1:])):
        raise ValueError('CPU1 history is not strictly increasing')
    samples = [r['t'] for r in rows if r['core_mask'] == ALL_CORES]
    intervals = [_interval(a, b) for a, b in zip(rows, rows[1:])]
    complete = (len(samples) >= 2 and seconds - 10 <= samples[-1] <= seconds
                and any(i['comparable'] for i in intervals))
    if kernel_time:
        complete = (complete and seconds == 95 and samples == list(range(5, 95, 5))
                    and all('kernel_task_us' in i for i in intervals))
    return dict(complete=complete, samples_s=samples, observations=rows, intervals=intervals)
