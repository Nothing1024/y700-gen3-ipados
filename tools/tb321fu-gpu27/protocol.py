# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate an iPadOS Metal probe stream, including versions 1 through 4."""
import json

FIELDS = set('platform version ok status t gpu_mc init_us commit_us checked mismatches '
             'clear_errors blit_errors command'.split())
STATES = set('ok snapshot thermal device queue buffer render blit command verify timeout exception'.split())
STAGES = 'load device queue buffer command render blit handler commit wait readback'.split()
FAILURES = {
    'load': {'framework', 'symbol'},
    'handler': {'thermal', 'snapshot', 'timeout'},
    'commit': set(),
    'wait': {'timeout', 'command'},
    'readback': {'ok', 'verify'},
}
PLANE = 128 * 64 * 4
START = 'load device queue buffer command render blit ready commit'.split()
SIGNALS = ('SIGABRT', 'SIGBUS', 'SIGFPE', 'SIGILL', 'SIGSEGV', 'SIGTRAP')
IMAGES = ('probe', 'metal', 'native', 'objc', 'dispatch', 'other')
NO_WORKER = ('identity_error', 'setup_error', 'spawn_denied', 'spawn_unavailable',
             'spawn_failed', 'worker_rejected')
CHILD_SIGNALS = SIGNALS + ('SIGKILL', 'SIGALRM', 'SIGTERM', 'SIGPIPE', 'SIGSYS', 'signal_other')
TRANSITIONS = {
    'status': {'observed'},
    'observed': {'observed', 'error'},
    'error': {'readback'},
    'readback': set(),
}
V3_FAILURES = {
    'load': {'framework', 'symbol'},
    'ready': {'thermal', 'snapshot', 'timeout'},
    'commit': set(),
    'wait': {'timeout'},
    'status': {'command', 'timeout'},
    'observed': {'command', 'timeout'},
    'error': {'command'},
    'readback': {'command', 'verify', 'ok'},
}


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('Duplicate GPU field')
    return row


def _report(row, copy_only=False):
    if (type(row) is not dict or row.keys() != FIELDS or row['platform'] != 'ipados'
            or type(row['ok']) is not bool or type(row['status']) is not str
            or row['status'] not in STATES | {'framework', 'symbol'}):
        raise ValueError('Unknown GPU report')
    for key in FIELDS - {'status', 'platform', 'ok', 'gpu_mc'}:
        if type(row[key]) is not int:
            raise ValueError(f'Invalid GPU integer {key}')
    t, mc, state = row['t'], row['gpu_mc'], row['status']
    if (row['version'] not in (1, 2, 3, 4) or row['ok'] != (state == 'ok') or t < 0 or t > 180 or t % 5
            or not -1 <= row['command'] <= 5 or any(not 0 <= row[k] <= 80_000_000
                                                    for k in ('init_us', 'commit_us'))):
        raise ValueError('Invalid GPU result or timing')
    if state == 'snapshot':
        if mc is not None or t:
            raise ValueError('Invalid snapshot must not supply a reading')
    elif (not t or type(mc) is not int or not -40_000 <= mc <= 150_000
          or (state != 'thermal' and mc >= 80_000)):
        raise ValueError('Unqualified GPU temperature')
    if state in {'snapshot', 'thermal', 'framework', 'symbol', 'device', 'queue', 'buffer', 'render', 'blit'}:
        if row['command'] != -1 or row['commit_us']:
            raise ValueError('Unexpected GPU submission')
    errors = row['clear_errors'] + row['blit_errors']
    if (not all(0 <= row[k] <= PLANE for k in ('clear_errors', 'blit_errors'))
            or row['mismatches'] != errors or (copy_only and row['clear_errors'])):
        raise ValueError('Invalid GPU readback errors')
    if state in {'ok', 'verify'}:
        if (row['command'] != 4 or row['checked'] != (PLANE if copy_only else 2 * PLANE)
                or row['ok'] != (errors == 0) or not 0 < row['commit_us'] <= 3_000_000
                or row['init_us'] > 3_000_000):
            raise ValueError('Contradictory GPU verification')
    elif row['checked'] or errors:
        raise ValueError('Readback without successful command completion')
    return row


def _parse_legacy(rows):
    if len(rows) > len(STAGES) + 1:
        raise ValueError('Oversized legacy GPU report')
    last = None
    for i, row in enumerate(rows):
        if row.get('version') not in (1, 2):
            raise ValueError('Mixed GPU protocol versions')
        if 'stage' not in row:
            if i != len(rows) - 1:
                raise ValueError('Data after GPU report')
            _report(row)
            state = row['status']
            if row['version'] == 1:
                if last or state not in STATES:
                    raise ValueError('Mixed GPU protocol versions')
                return row
            if not last:
                if state not in {'snapshot', 'thermal'}:
                    raise ValueError('Missing GPU stages')
                return row
            stage = last['stage']
            if state != 'exception' and state not in FAILURES.get(stage, {stage}):
                raise ValueError('Unexpected GPU result for stage')
            if stage == 'handler' and state in {'snapshot', 'thermal'}:
                if state == 'thermal' and row['t'] < last['t']:
                    raise ValueError('Backwards GPU temperature sample')
            elif any(last[k] != row[k] for k in ('t', 'gpu_mc')):
                raise ValueError('GPU result changed the qualified sample')
            if stage not in {'wait', 'readback'} and (row['command'] != -1 or row['commit_us']):
                raise ValueError('Premature GPU submission')
            row['stage'] = stage
            return row
        if (set(row) != {'platform', 'version', 'stage', 't', 'gpu_mc'} or row['platform'] != 'ipados'
                or type(row['version']) is not int or row['version'] != 2
                or i >= len(STAGES) or row['stage'] != STAGES[i]
                or type(row['t']) is not int or not 0 < row['t'] <= 180 or row['t'] % 5
                or type(row['gpu_mc']) is not int or not -40_000 <= row['gpu_mc'] < 80_000):
            raise ValueError('Invalid GPU stage or unqualified temperature')
        if last and (row['t'] < last['t'] or (row['stage'] != 'commit' and row['t'] != last['t'])
                     or (row['t'] == last['t'] and row['gpu_mc'] != last['gpu_mc'])):
            raise ValueError('Inconsistent GPU stage sample')
        last = row
    # An EOF or reader timeout can establish the last operation entered, never
    # whether the command actually completed or how many bytes were correct.
    return dict(last, status='interrupted', ok=False)


def _parse_stream(rows):
    version = rows[0]['version']
    mode = rows[0].get('mode')
    work = rows[0].get('work')
    if mode not in ('poll', 'callback'):
        raise ValueError('Invalid GPU wait mode')
    extra = {'work'} if version == 4 else set()
    if version == 4 and (work not in ('full', 'copy') or (work == 'copy' and mode != 'poll')):
        raise ValueError('Invalid GPU workload')
    prefix = [s for s in START if s != 'render' or work != 'copy']
    prefix += (['wait'] if mode == 'callback' else []) + ['status']
    stage = None
    last = None
    cmd = -1
    for i, row in enumerate(rows):
        if version == 4 and 'fault' in row:
            if (not last or i != len(rows) - 1 or set(row) != {'fault', 'image'}
                    or row['fault'] not in SIGNALS or row['image'] not in IMAGES
                    or (row['fault'] == 'SIGABRT' and row['image'] != 'other')):
                raise ValueError('Invalid GPU fault record')
            return dict(last, **row, status='fault', ok=False)
        if (row.get('platform') != 'ipados' or row.get('mode') != mode
                or type(row.get('version')) is not int or row['version'] != version
                or row.get('work') != work):
            raise ValueError('Mixed GPU protocol or wait mode')
        if 'stage' not in row:
            if i != len(rows) - 1 or set(row) != FIELDS | {'mode', 'error_code'} | extra:
                raise ValueError('Unexpected GPU terminal report')
            _report({k: row[k] for k in FIELDS}, copy_only=work == 'copy')
            code, state = row['error_code'], row['status']
            if (type(code) is not int or not -(1 << 63) <= code < 1 << 63
                    or (code and (stage != 'error' or state != 'command'))
                    or row['command'] != cmd):
                raise ValueError('Inconsistent GPU terminal state')
            if not last:
                if state not in ('snapshot', 'thermal') or row['init_us']:
                    raise ValueError('Missing GPU stages')
                return row
            if state != 'exception' and state not in V3_FAILURES.get(stage, {stage}):
                raise ValueError('Unexpected GPU outcome for stage')
            if stage == 'ready' and state in {'snapshot', 'thermal'}:
                if state == 'thermal' and row['t'] < last['t']:
                    raise ValueError('Backwards GPU temperature sample')
            elif any(last[k] != row[k] for k in ('t', 'gpu_mc')):
                raise ValueError('GPU result changed the qualified sample')
            if stage in START and row['commit_us']:
                raise ValueError('Premature GPU submission')
            row['stage'] = stage
            return row
        if (set(row) != {'platform', 'version', 'mode', 'stage', 't', 'gpu_mc', 'command'} | extra
                or type(row['stage']) is not str or type(row['command']) is not int
                or type(row['t']) is not int or not 0 < row['t'] <= 180 or row['t'] % 5
                or type(row['gpu_mc']) is not int or not -40_000 <= row['gpu_mc'] < 80_000):
            raise ValueError('Invalid GPU stage')
        current = row['stage']
        if i < len(prefix):
            if current != prefix[i]:
                raise ValueError('Unexpected GPU setup order')
        elif current not in TRANSITIONS[stage]:
            raise ValueError('Unexpected GPU completion order')
        if last and (row['t'] < last['t'] or (current != 'commit' and row['t'] != last['t'])
                     or (row['t'] == last['t'] and row['gpu_mc'] != last['gpu_mc'])):
            raise ValueError('Inconsistent GPU stage sample')
        if current == 'observed':
            if (cmd >= 4 or not 2 <= row['command'] <= 5 or row['command'] <= cmd
                    or (mode == 'callback' and cmd != -1)):
                raise ValueError('Invalid GPU status transition')
            cmd = row['command']
        elif (row['command'] != cmd or (current == 'error' and cmd not in (4, 5))
              or (current == 'readback' and cmd != 4)):
            raise ValueError('Unconfirmed GPU completion')
        last, stage = row, current
    return dict(last, status='interrupted', ok=False)


def _parse_supervised(rows):
    start = rows[0]
    if (set(start) != {'platform', 'version', 'stage', 't', 'gpu_mc'}
            or start['platform'] != 'ipados' or type(start['version']) is not int
            or start['version'] != 5 or start['stage'] != 'spawn'
            or type(start['t']) is not int or not 0 < start['t'] <= 180 or start['t'] % 5
            or type(start['gpu_mc']) is not int or not -40_000 <= start['gpu_mc'] < 80_000):
        raise ValueError('Invalid GPU supervisor preamble')
    payload = rows[1:]
    child = None
    if payload and 'child' in payload[-1]:
        child = payload[-1]['child']
        if (set(payload[-1]) != {'child'} or
                child not in NO_WORKER + CHILD_SIGNALS + ('exit_ok', 'exit_nonzero', 'wait_error')):
            raise ValueError('Invalid GPU child exit category')
        payload = payload[:-1]
    if payload:
        first = payload[0]
        if (child in NO_WORKER or len(payload) > 16 or first.get('version') != 4
                or first.get('mode') != 'poll' or first.get('work') != 'full'):
            raise ValueError('Invalid GPU worker or workload')
        result = _parse_stream(payload)
        if first.get('status') != 'snapshot' and (first['t'] < start['t'] or
                (first['t'] == start['t'] and first['gpu_mc'] != start['gpu_mc'])):
            raise ValueError('Inconsistent GPU worker temperature')
        result['version'] = 5
    else:
        result = dict(start, ok=False, status='interrupted', mode='poll', work='full', command=-1)
    if child == 'exit_ok':
        if not result['ok']:
            raise ValueError('Successful GPU worker exit without successful readback')
    elif child == 'exit_nonzero':
        if result['ok']:
            raise ValueError('GPU worker result contradicts exit')
        if result['status'] == 'interrupted':
            result['status'] = 'child_exit'
    else:
        if payload:
            result['probe_status'] = result['status']
        result['ok'] = False
        result['status'] = 'child_signal' if child in CHILD_SIGNALS else child or 'interrupted'
    if child:
        result['child'] = child
    return result


def parse_gpu(data):
    if (not isinstance(data, bytes) or len(data) > 4096 or not data.endswith(b'\n')
            or data.count(b'\n') > 18 or b'\r' in data):
        raise ValueError('Expected a bounded stream of terminated GPU JSON lines')
    rows = []
    for line in data[:-1].split(b'\n'):
        if not line or len(line) >= 1024:
            raise ValueError('Invalid GPU line size')
        row = json.loads(line.decode('ascii'), object_pairs_hook=_unique)
        if type(row) is not dict:
            raise ValueError('Expected GPU record')
        rows.append(row)
    if rows[0].get('version') == 5:
        return _parse_supervised(rows)
    if len(rows) > 16:
        raise ValueError('Oversized GPU record sequence')
    return _parse_stream(rows) if rows[0].get('version') in (3, 4) else _parse_legacy(rows)
