# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Public Mach host counters carried in the optional SNS2 user-space sample."""
from __future__ import annotations

PAGES = ('free', 'speculative', 'active', 'inactive', 'wired', 'internal',
         'external', 'compressor', 'purgeable')
COUNTERS = ('zero_fill', 'faults', 'reactivations', 'purges', 'pageins',
            'pageouts', 'compressions', 'decompressions')


def decode(words, *, host_sched=False):
    """Read only the extension. The caller checks outer length, CRC and SUM4 binding."""
    ms, us, size, status, expired = words[17:22]
    # SNS3 validates its own extension before decoding this shared region.
    if (type(host_sched) is not bool or (not host_sched and any(words[49:62])) or
            (host_sched and tuple(words[:2]) != (0x32474254, 0x33534e53))):
        raise ValueError('Unexpected SNS2 extension')
    if (status and (size or any(words[22:47]))) or (
            expired and any(words[47:49])):
        raise ValueError('Unexpected SNS2 data for absent fields')
    if not status and size not in (4096, 16384):
        raise ValueError('Invalid reported Mach page size')

    def pair(i):
        return words[i] | (words[i+1] << 32)

    result = dict(start_ms=ms, duration_us=us, vm_status=status, expired_status=expired)
    if not status:
        result.update(page_bytes=size, pages=dict(zip(PAGES, words[22:31])),
                      counters={key: pair(31+2*i) for i,key in enumerate(COUNTERS)})
    if not expired:
        result['expired_cpu_us'] = pair(47)
    return result


def summarize(rows, seconds):
    """Use app sampling times. Never align a Mach read to a kernel tick by assumption."""
    if seconds != 95:
        raise ValueError('SNS2 requires the 95-second diagnostic')
    times = [r['t'] for r in rows]
    if any(t % 5 or not 5 <= t <= seconds for t in times) or times != sorted(set(times)):
        raise ValueError('Unordered or malformed SNS2 observations')
    sample = [dict(t=r['t'], **r['host_vm']) for r in rows]
    # The early archive only has SUM4 data. USB can start after t=25.
    absent = sorted(set(range(30, seconds, 5)).difference(times))
    failed = [r['t'] for r in sample if r['vm_status'] or r['expired_status']]
    intervals = []
    for a, b in zip(sample, sample[1:]):
        issues = []
        elapsed = (b['start_ms'] - a['start_ms']) & 0xffffffff
        row = dict(from_s=a['t'], to_s=b['t'], elapsed_ms=elapsed, issues=issues)
        if b['t'] - a['t'] != 5:
            issues.append('missing_tick')
        # Elapsed is modular. A backwards jump does not become a long, valid interval.
        if not elapsed or elapsed > seconds*1000 or a['duration_us'] > elapsed*1000 or (
                b['duration_us'] > seconds*1000000):
            issues.append('clock')
        ordered = not issues
        if a['vm_status'] or b['vm_status']:
            issues.append('vm_unavailable')
        elif a['page_bytes'] != b['page_bytes']:
            issues.append('page_size_changed')
        elif any(b['counters'][k] < a['counters'][k] for k in COUNTERS):
            issues.append('vm_counter_decreased')
        elif ordered:
            row['delta'] = {k:b['counters'][k]-a['counters'][k] for k in COUNTERS}
            row['change_pages'] = {k:b['pages'][k]-a['pages'][k] for k in PAGES}
        if a['expired_status'] or b['expired_status']:
            issues.append('expired_unavailable')
        elif b['expired_cpu_us'] < a['expired_cpu_us']:
            issues.append('expired_counter_decreased')
        elif ordered:
            # All lifetime CPU of tasks accounted for at exit. It can include time
            # from earlier intervals and must never be subtracted from CPU2.
            row['expired_cpu_us'] = b['expired_cpu_us'] - a['expired_cpu_us']
        row['comparable'] = not issues
        intervals.append(row)
    return dict(complete=bool(intervals) and not absent and not failed
                and all(i['comparable'] for i in intervals),
                samples_s=times, missing_s=absent, failed_s=failed,
                observations=sample, intervals=intervals)
