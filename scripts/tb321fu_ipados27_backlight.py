#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read one numeric --backlight-only projection from stdin, after archive verification.

Write counts include wake restores and fades. The cached level survives a
power-off. Neither panel flags nor ALS event counts measure emitted light.
"""
import json
import sys

U32 = 2**32 - 1
LIMITS = {'t': (5, 180), 'sampleCount': (1, 36), 'elapsedMs': (1, U32), 'maxGapMs': (0, 65535),
          'bl': (-128, 127), 'brightness': (0, 65535), 'blWrites': (0, 65535),
          'panelOff': (0, 1), 'asleep': (0, 1), 'pairClipped': (0, 1),
          'touchFrames': (0, U32), 'fp16Latch': (0, U32), 'panel_mHz': (0, 240000),
          'alsReadError': (0, 2**31-1), 'alsEvents': (0, U32), 'alsQueued': (0, 1)}


def check(condition):
    if not condition:
        raise ValueError('Invalid projection')


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def validate(p):
    check(type(p) is dict and p.keys() == set(LIMITS) | {'timing_valid'})
    for name, (low, high) in LIMITS.items():
        v = p[name]
        if v is None and name.startswith('als'):
            continue
        check(type(v) is int and low <= v <= high)
    check((p['alsReadError'] == 0) == (p['alsEvents'] is not None) == (p['alsQueued'] is not None))
    check(p['t'] == p['sampleCount'] * 5)
    valid = (p['t'] * 990 <= p['elapsedMs'] <= p['sampleCount'] * p['maxGapMs'] and p['maxGapMs'] >= 4950)
    check(p['timing_valid'] is valid)
    flags = []
    if p['bl'] not in (3, 4):
        flags.append('worker_not_active')
    if not 1 <= p['brightness'] <= 2047:
        flags.append('level_unconfirmed')
    if p['pairClipped']:
        flags.append('packed_field_clipped')
    if p['blWrites'] == 65535:
        flags.append('write_counter_at_limit')
    # The maximum gap is cumulative from zero and stored in 16 bits.
    if (not valid or p['maxGapMs'] == 65535 or p['maxGapMs'] > p['elapsedMs'] or
            (p['sampleCount'] == 1 and p['maxGapMs'] != p['elapsedMs'])):
        flags.append('timing_unknown')
    if p['panel_mHz'] and (p['panelOff'] or p['asleep']):
        flags.append('panel_signal_conflict')
    return flags


def validate_projection(obj):
    check(type(obj) is dict and obj.keys() == {'schema', 'capture_and_probes_ok', 'observations'})
    check(type(obj['schema']) is int and obj['schema'] == 1 and type(obj['capture_and_probes_ok']) is bool)
    points = obj['observations']
    check(type(points) is list and 1 <= len(points) <= 36)
    flags = [validate(p) for p in points]
    for a, b in zip(points, points[1:]):
        check(a['t'] < b['t'] and a['elapsedMs'] < b['elapsedMs'])
    return flags


def describe(obj):
    flags = validate_projection(obj)
    points = obj['observations']
    intervals = []
    for i, (a, b) in enumerate(zip(points, points[1:])):
        ms = b['elapsedMs'] - a['elapsedMs']
        reasons = sorted(set(flags[i] + flags[i+1]))
        if not obj['capture_and_probes_ok']:
            reasons.append('trial_not_accepted')
        if b['t'] - a['t'] != 5:
            reasons.append('missing_primary')
        elif ms < 4950 or b['maxGapMs'] != max(ms, a['maxGapMs']):
            reasons.append('clock_gap')
        if a['bl'] != b['bl']:
            reasons.append('driver_stage_changed')
        writes = b['blWrites'] - a['blWrites']
        if any(a[k] is not None and b[k] is not None and b[k] < a[k]
               for k in ('blWrites', 'fp16Latch', 'touchFrames', 'alsEvents')):
            reasons.append('counter_decreased')
        # The two counters are read separately. Do not invent a write when
        # a change of level straddles the driver's non-atomic publication.
        if not writes and a['brightness'] != b['brightness']:
            reasons.append('level_changed_without_observed_write')
        intervals.append(dict(start_s=a['t'], end_s=b['t'], write_delta=None if reasons else writes,
            panel_flag_changed=a['panelOff'] != b['panelOff'], sleep_flag_changed=a['asleep'] != b['asleep'],
            exclusions=reasons))
    # Keep gaps unknown. A successful capture has no mode or optical verdict.
    return dict(**obj, observation_flags=flags, intervals=intervals,
                unmeasured=['backlight_enabled', 'emitted_light', 'manual_adjustment', 'automatic_adjustment'])


def main():
    try:
        b = sys.stdin.buffer.read(65537)
        check(len(b) <= 65536)
        trace = describe(json.loads(b, object_pairs_hook=unique))
    except (ValueError, TypeError, RecursionError):
        print('Expected one numeric backlight projection', file=sys.stderr)
        return 2
    print(json.dumps(trace, indent=2))
    return 0 if trace['capture_and_probes_ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
