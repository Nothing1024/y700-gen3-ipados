# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Public aggregate processor-set and expired-task counters carried by SNS3."""
from __future__ import annotations

PSET = ('task_count', 'thread_count', 'load_average', 'mach_factor')
LOAD_SCALE = 1000
WAKEUPS = ('task_interrupt_wakeups', 'task_platform_idle_wakeups',
           'task_timer_wakeups_bin_1', 'task_timer_wakeups_bin_2')
SHARED = ('start_ms', 'duration_us', 'expired_status')
HEADER = (*SHARED, 'pset_status')


def _uint(value, bits=32):
    return type(value) is int and 0 <= value < 1 << bits


def _validate(point):
    if type(point) is not dict or not all(_uint(point.get(k)) for k in HEADER):
        raise ValueError('Invalid SNS3 sampling clocks or return codes')
    expected = set(HEADER)
    if not point['pset_status']:
        expected.update(PSET)
        if (not all(_uint(point.get(k), 31) for k in PSET) or
                not point['task_count'] or not point['thread_count']):
            raise ValueError('Invalid processor-set counts or load')
    if not point['expired_status']:
        expected.add('wakeups')
        counts = point.get('wakeups')
        if (type(counts) is not dict or set(counts) != set(WAKEUPS) or
                not all(_uint(v, 64) for v in counts.values())):
            raise ValueError('Invalid expired-task wakeups')
    if set(point) != expected:
        raise ValueError('Missing or unexpected SNS3 fields')


def decode(words):
    """The outer reader verifies magic, CRC, length and the primary anchor."""
    if (type(words) not in (list, tuple) or len(words) != 64 or not all(_uint(w) for w in words)
            or tuple(words[:2]) != (0x32474254, 0x33534e53)):
        raise ValueError('Invalid SNS3 words')
    point = dict(start_ms=words[17], duration_us=words[18], pset_status=words[49], expired_status=words[21])
    if point['pset_status']:
        if any(words[50:54]):
            raise ValueError('Processor-set data after failed query')
    else:
        point.update(zip(PSET, words[50:54], strict=True))
    if point['expired_status']:
        if any(words[47:49]) or any(words[54:62]):
            raise ValueError('Expired-task data after failed query')
    else:
        point['wakeups'] = {name: words[i] | words[i+1] << 32
                            for name, i in zip(WAKEUPS, range(54, 62, 2), strict=True)}
    _validate(point)
    return point


def _interval(a, b, seconds):
    # Same app clock as SNS2. A modular wrap is valid; an implausible gap is not.
    ms = (b['start_ms'] - a['start_ms']) & 0xffffffff
    issues = []
    item = dict(from_s=a['t'], to_s=b['t'], elapsed_ms=ms, issues=issues)
    if b['t'] - a['t'] != 5:
        issues.append('missing_tick')
    if (not ms or ms > seconds*1000 or a['duration_us'] > ms*1000 or
            b['duration_us'] > seconds*1000000):
        issues.append('clock')
    ordered = not issues
    if a['pset_status'] or b['pset_status']:
        issues.append('pset_unavailable')
    elif ordered:
        # Gauges can decrease. Preserve the two scaled loads in SDK units.
        item['change'] = {k:b[k]-a[k] for k in PSET}
    if a['expired_status'] or b['expired_status']:
        issues.append('expired_unavailable')
    elif any(b['wakeups'][k] < a['wakeups'][k] for k in WAKEUPS):
        issues.append('wakeups_decreased')
    elif ordered:
        # These are lifetime counters booked at exit, not live wakeup rates.
        item['delta'] = {k:b['wakeups'][k]-a['wakeups'][k] for k in WAKEUPS}
    item['comparable'] = not issues
    return item


def summarize(rows, seconds):
    if type(seconds) is not int or seconds != 95 or type(rows) not in (tuple, list):
        raise ValueError('SNS3 requires the 95-second diagnostic')
    times, samples = [], []
    for row in rows:
        if (type(row) is not dict or type(row.get('t')) is not int or
                row['t'] not in range(5, seconds+1, 5) or times and row['t'] <= times[-1]):
            raise ValueError('Unordered or malformed SNS3 observations')
        point, vm = row.get('host_sched'), row.get('host_vm')
        _validate(point)
        if (type(vm) is not dict or any(not _uint(vm.get(k)) or vm[k] != point[k] for k in SHARED) or
                ('expired_cpu_us' in vm) != (point['expired_status'] == 0) or
                'expired_cpu_us' in vm and not _uint(vm['expired_cpu_us'], 64)):
            raise ValueError('SNS3 clocks or expired-task status differ from host VM')
        times.append(row['t'])
        samples.append(dict(t=row['t'], **point))
    missing = sorted(set(range(30, seconds, 5)).difference(times))
    failed = [p['t'] for p in samples if p['pset_status'] or p['expired_status']]
    intervals = [_interval(a, b, seconds) for a, b in zip(samples, samples[1:])]
    return dict(complete=bool(intervals) and not missing and not failed and
                all(i['comparable'] for i in intervals),
                samples_s=times, missing_s=missing, failed_s=failed,
                observations=samples, intervals=intervals)
