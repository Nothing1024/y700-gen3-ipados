# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate one bounded draw result, including prefixes ending during Metal."""
import json

STAGES = ('load device library vertex fragment pipeline queue target command render '
          'bind draw blit ready commit status').split()
BASE = {'platform', 'version', 't', 'gpu_mc', 'command'}
STEP = BASE | {'stage', 'elapsed_us'}
TIMES = {'compile_us', 'pipeline_us', 'commit_us', 'init_us'}
RESULT = BASE | TIMES | {'status', 'ok', 'error_code', 'checked', 'mismatches',
                         'clear_errors', 'draw_errors'}
GATES = {None, 'device', 'fragment', 'ready'}
LIMIT = 9_000_000


def require(valid):
    if not valid:
        raise ValueError('Invalid draw probe stream')


def record(pairs):
    row = dict(pairs)
    require(len(row) == len(pairs))
    return row


def integer(value, lo, hi):
    require(type(value) is int and lo <= value <= hi)


def common(row):
    require(type(row) is dict and set(row) in (STEP, RESULT) and row['platform'] == 'ipados')
    integer(row['version'], 1, 3)
    integer(row['command'], -1, 5)
    integer(row['t'], 0, 180)
    require(row['t'] % 5 == 0)
    if row['t']:
        integer(row['gpu_mc'], -40000, 150000)
    else:
        require(row['gpu_mc'] is None)


def terminal(row, last, command, times):
    name = row['status']
    require(type(name) is str and row['ok'] is (name == 'ok') and row['command'] == command)
    for key in TIMES:
        integer(row[key], 0, LIMIT)
    integer(row['error_code'], -2**31, 2**31 - 1)
    integer(row['checked'], 0, 32768)
    integer(row['draw_errors'], 0, 8192)
    integer(row['clear_errors'], 0, 24576)
    integer(row['mismatches'], 0, 32768)
    require(row['mismatches'] == row['draw_errors'] + row['clear_errors'])
    init, commit = row['init_us'], row['commit_us']
    require(row['compile_us'] + row['pipeline_us'] <= init and init + commit <= LIMIT)
    require(not row['compile_us'] or 'library' in times)
    require(not row['pipeline_us'] or 'pipeline' in times)
    require(not commit or 'status' in times)
    if 'commit' in times:
        require(times['ready'] <= init <= min(5_500_000, times['commit']))
    else:
        require(init >= times.get(last, 0))
    if name in ('snapshot', 'thermal'):
        require(last in GATES and (row['t'] == 0) == (name == 'snapshot'))
        require(last is not None or init == 0)
    else:
        require(last is not None and row['t'] and row['gpu_mc'] < 80000)
    if name in ('ok', 'verify'):
        require(last == 'readback' and command == 4 and commit <= 2_500_000)
        require(row['checked'] == 32768 and row['ok'] == (row['mismatches'] == 0))
    else:
        require(row['checked'] == row['mismatches'] == 0)
        if name == 'timeout':
            require((last == 'ready' and init > 5_500_000) or
                    (last in ('status', 'observed') and commit > 2_500_000))
        elif name == 'driver':
            require(last in ('status', 'observed', 'error', 'readback'))
        elif name in ('framework', 'symbol'):
            require(last == 'load')
        elif name not in ('snapshot', 'thermal', 'exception'):
            require(name == last and name in ('device', 'library', 'vertex', 'fragment', 'pipeline',
                                               'queue', 'target', 'command', 'render', 'blit'))
    require(not row['error_code'] or name in ('library', 'pipeline') or
            (name == 'driver' and last == 'error'))
    return dict(row, stage=last or 'gate')


def parse_draw(data):
    """Return a verified result. A complete prefix never counts as success."""
    require(type(data) is bytes and len(data) <= 4096 and data.endswith(b'\n') and data.isascii())
    lines = data[:-1].split(b'\n')
    require(len(lines) <= len(STAGES) + 6)
    last, command, times = None, -1, {}
    previous = None
    for idx, line in enumerate(lines):
        require(0 < len(line) <= 640 and line.startswith(b'{') and line.endswith(b'}'))
        row = json.loads(line, object_pairs_hook=record)
        final = idx == len(lines) - 1
        if type(row) is dict and set(row) == {'fault', 'image'}:
            require(final and last is not None)
            require(row['fault'] in ('SIGABRT', 'SIGBUS', 'SIGFPE', 'SIGILL', 'SIGSEGV', 'SIGTRAP'))
            require(row['image'] in ('probe', 'metal', 'native', 'objc', 'dispatch', 'other'))
            return dict(previous, **row, ok=False, status='fault')
        common(row)
        require(previous is None or row['version'] == previous['version'])
        if previous and row.get('status') != 'snapshot':
            require(row['t'] >= previous['t'])
            if row['t'] == previous['t']:
                require(row['gpu_mc'] == previous['gpu_mc'])
            else:
                require(last in GATES)
        if 'status' in row:
            require(final)
            return terminal(row, last, command, times)
        require(row['t'] > 0 and row['gpu_mc'] < 80000)
        integer(row['elapsed_us'], times.get(last, 0), LIMIT)
        name = row['stage']
        if idx < len(STAGES):
            require(name == STAGES[idx] and row['command'] == -1)
        elif name == 'observed':
            require(last in ('status', 'observed') and command < 4)
            integer(row['command'], max(2, command + 1), 5)
            command = row['command']
        elif name == 'error':
            require(last == 'observed' and row['command'] == command and command >= 4)
        else:
            require(name == 'readback' and last == 'error' and row['command'] == command == 4)
        times[name] = row['elapsed_us']
        last, previous = name, row
    return dict(previous, status='interrupted', ok=False)
