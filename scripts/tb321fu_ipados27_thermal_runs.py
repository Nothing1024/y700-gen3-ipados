# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate TSENS publication counts and consecutive hot runs, not wall-clock durations."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER
import tb321fu_ipados27_thermal_peaks as thermal


TIMES = range(5, 91, 5)
ROW_BYTES = 68
HISTORY_BYTES = len(TIMES) * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)
CPU_HOT_MC = 95000
GPU_HOT_MC = 80000
GROUPS = ('cpu', 'gpu')
FIELDS = tuple(f'{g}_{k}' for g in GROUPS for k in ('valid', 'hot', 'starts', 'current', 'longest'))
COUNTERS = ('thermal_samples', *(k for k in FIELDS if k.endswith(('_valid', '_hot', '_starts'))))


def _possible(row, old, group):
    """Can this many publications extend the previous hot run? Constant work even for u32."""
    n = row['thermal_samples'] - old.get('thermal_samples', 0)
    valid, hot, starts = (row[k] - old.get(k, 0) for k in
                          (group + '_valid', group + '_hot', group + '_starts'))
    prior, peak = old.get(group + '_current', 0), old.get(group + '_longest', 0)
    current, longest = row[group + '_current'], row[group + '_longest']
    if not 0 <= starts <= hot <= valid <= n or longest < max(peak, current):
        return False
    # A cool or invalid publication breaks the run. Without a new start,
    # the only possible hot readings continue the incoming run at the front.
    if not starts:
        return ((not hot or prior > 0) and current == (prior + hot if n == hot else 0)
                and longest == max(peak, prior + hot))
    # Reserve separators between new runs, one after an incoming run, and
    # a trailing non-hot publication if the final run has already ended.
    if not longest or n - hot < starts - 1 + bool(prior) + (not current):
        return False
    # The suffix is fixed. Each other new run consumes 1..longest readings.
    # A continuation of the incoming run consumes 0..(longest-prior).
    free = starts - bool(current)
    room = longest - prior if prior else 0
    remaining = hot - current
    if not free <= remaining <= free * longest + room:
        return False
    if longest > peak and current < longest:
        # A new record must occur in the continuation or a completed run.
        if prior:
            return remaining >= free + room
        return free > 0 and remaining >= free - 1 + longest
    return True


def _validate(row):
    if (type(row) is not dict or 'thermal_samples' not in row or
            any(type(v) is not int or not 0 <= v <= 0xffffffff for v in row.values())):
        raise ValueError('Invalid THR1 counter')
    keys = {'t', 'elapsed_ms', 'thermal_samples'}
    if row['thermal_samples']:
        keys.update(FIELDS)
    if row.keys() != keys or row['t'] not in TIMES or not row['elapsed_ms']:
        raise ValueError('Invalid THR1 fields or timing')
    if row['thermal_samples'] and not all(_possible(row, {}, g) for g in GROUPS):
        raise ValueError('Impossible THR1 run totals')


def _check_order(rows):
    last = published = None
    repeated = []
    for row in rows:
        _validate(row)
        if last and (row['t'] <= last['t'] or row['elapsed_ms'] <= last['elapsed_ms']):
            raise ValueError('Invalid THR1 timing')
        last = row
        if not row['thermal_samples']:
            continue  # Failed read, not a new baseline or a break in a run.
        if published:
            if row['thermal_samples'] == published['thermal_samples']:
                if any(row[k] != published[k] for k in FIELDS):
                    raise ValueError('Inconsistent repeated THR1 generation')
                repeated.append(row['t'])
            elif not all(_possible(row, published, g) for g in GROUPS):
                raise ValueError('Impossible THR1 transition or counter regression')
        published = row
    return repeated


def _row(raw):
    if not isinstance(raw, bytes) or len(raw) != ROW_BYTES or raw[:8] != b'TBG2THR1':
        raise ValueError('Invalid THR1 size or magic')
    words = struct.unpack('<17I', raw)
    if words[16] != zlib.crc32(raw[:64]):
        raise ValueError('Invalid THR1 checksum')
    row = dict(t=words[2], elapsed_ms=words[3], thermal_samples=words[4])
    if words[4]:
        row.update(zip(FIELDS, words[5:15], strict=True))
    elif any(words[5:15]):
        raise ValueError('Counters on an unavailable THR1 read')
    _validate(row)
    return row


def decode(raw: bytes, snapshot: bytes) -> dict:
    row = _row(raw)
    if (not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'
            or raw[8:16] != snapshot[8:16] or raw[60:64] != snapshot[252:256]):
        raise ValueError('Unrelated THR1 snapshot')
    report = DECODER['decode_live'](snapshot)
    count = row['thermal_samples']
    if count:
        aux, current = report['auxiliaryTerminal'], report['compact']
        if aux['thermalStage'] != 2 or aux['thermalSamples'] != count:
            raise ValueError('Unrelated THR1 generation')
        # SUM4 reports the maximum of any available CPU groups. Only a
        # complete set of five contributes to a THR1 CPU run.
        if 'cpuMaxMC' in current:
            hot = current['cpuMaxMC'] >= CPU_HOT_MC
            if (row['cpu_current'] or row['cpu_valid'] == count) and bool(row['cpu_current']) != hot:
                raise ValueError('Inconsistent THR1 current CPU run')
        if 'gpuMC' in current:
            hot = current['gpuMC'] >= GPU_HOT_MC
            if (bool(row['gpu_current']) != hot or
                    not hot and row['gpu_valid'] == row['gpu_hot']):
                raise ValueError('Inconsistent THR1 current GPU run')
    return row


def _slots(history):
    if not isinstance(history, bytes) or len(history) != HISTORY_BYTES:
        raise ValueError('Invalid THR1 history size')
    slots, rows = [], []
    for i, t in enumerate(TIMES):
        pos = i * ROW_BYTES
        raw = history[pos:pos + ROW_BYTES]
        if not any(raw):
            continue
        row = _row(raw)
        if row['t'] != t:
            raise ValueError('Invalid THR1 history slot')
        rows.append(row)
        slots.append((pos, t, raw))
    _check_order(rows)
    return slots


def merge(previous, history, through):
    """Merge immutable slots through the independently observed primary tick."""
    if type(through) is not int or through < 0:
        raise ValueError('Invalid THR1 snapshot time')
    _slots(previous)
    merged = bytearray(previous)
    for pos, t, raw in _slots(history):
        if t > through:
            continue
        old = previous[pos:pos + ROW_BYTES]
        if any(old) and old != raw:
            raise ValueError('The THR1 history changed within a boot')
        merged[pos:pos + ROW_BYTES] = raw
    result = bytes(merged)
    _slots(result)
    return result


def checkpoint(out, history):
    """Atomically publish a complete fixed-size buffer, including empty slots."""
    _slots(history)
    stream = tempfile.NamedTemporaryFile(dir=out, prefix='.thermal-runs-', suffix='.part', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(history)
        temp.replace(Path(out) / 'thermal_runs_history.bin')
    finally:
        temp.unlink(missing_ok=True)


def _interval(a, b):
    # Only adjacent, distinct, published samples have attributable deltas.
    # current can fall and longest may span either side of the boundary.
    issues = []
    if b['t'] != a['t'] + 5:
        issues.append('gap')
    if not a['thermal_samples'] or not b['thermal_samples']:
        issues.append('unpublished')
    elif a['thermal_samples'] == b['thermal_samples']:
        issues.append('repeated')
    delta = {} if issues else {k: b[k] - a[k] for k in COUNTERS}
    return dict(from_s=a['t'], to_s=b['t'], elapsed_ms=b['elapsed_ms'] - a['elapsed_ms'],
                comparable=not issues, issues=issues, delta=delta)


def summarize_rows(rows, seconds, *, unbound_s=()):
    """Summarize bound observations without inferring unobserved intervals."""
    if type(seconds) is not int or seconds <= 0 or type(rows) is not list:
        raise ValueError('Invalid THR1 duration or observations')
    if (type(unbound_s) not in (list, tuple) or
            any(type(t) is not int or t not in TIMES for t in unbound_s) or
            list(unbound_s) != sorted(set(unbound_s))):
        raise ValueError('Invalid unbound THR1 times')
    repeated = _check_order(rows)
    samples = [r['t'] for r in rows]
    if set(samples).intersection(unbound_s):
        raise ValueError('THR1 slot cannot be both bound and unbound')
    missing = sorted(set(TIMES).difference(samples, unbound_s))
    valid = all(any(r.get(g + '_valid') for r in rows) for g in GROUPS)
    return dict(complete=seconds == 95 and samples == list(TIMES) and valid,
                samples_s=samples, observations=rows, missing_s=missing, unbound_s=list(unbound_s),
                unpublished_s=[r['t'] for r in rows if not r['thermal_samples']], repeated_s=repeated,
                intervals=[_interval(a, b) for a, b in zip(rows, rows[1:])])


def summarize(history, folder, seconds):
    rows, unbound = [], []
    for _, t, raw in _slots(history):
        anchor = Path(folder) / f't{t:03}.bin'
        if not anchor.is_file():
            unbound.append(t)
            continue
        rows.append(decode(raw, anchor.read_bytes()))
    return summarize_rows(rows, seconds, unbound_s=unbound)


def validate_peaks(runs, peaks):
    """Cross-check co-observed generations only. A peak gives no run duration."""
    for summary, validate in ((runs, summarize_rows), (peaks, thermal.summarize_rows)):
        if type(summary) is not dict or 'observations' not in summary:
            raise ValueError('Expected THR1 and TMP1 observations')
        validate(summary['observations'], 95, unbound_s=summary.get('unbound_s', ()))
    by_time = {r['t']: r for r in peaks['observations']}
    for row in runs['observations']:
        matched = by_time.get(row['t'])
        if matched is None:
            continue
        n = row['thermal_samples']
        if row['elapsed_ms'] != matched['elapsed_ms'] or n != matched['thermal_samples']:
            raise ValueError('Unrelated THR1 and TMP1 observations')
        if not n:
            continue
        values = matched['peaks_mc']
        # CPU domain peaks need not be contemporaneous. A partial CPU
        # publication can set a high-water mark without a valid CPU run.
        all_cpu = all(k in values for k in thermal.FIELDS[:5])
        cpu_hot = any(values.get(k, -40000) >= CPU_HOT_MC for k in thermal.FIELDS[:5])
        if (row['cpu_valid'] and not all_cpu or n == 1 and all_cpu and not row['cpu_valid'] or
                row['cpu_hot'] and not cpu_hot or row['cpu_valid'] == n and cpu_hot and not row['cpu_hot']):
            raise ValueError('Inconsistent THR1 and TMP1 CPU observations')
        if (bool(row['gpu_valid']) != ('gpu' in values) or
                bool(row['gpu_hot']) != (values.get('gpu', -40000) >= GPU_HOT_MC)):
            raise ValueError('Inconsistent THR1 and TMP1 GPU observations')
