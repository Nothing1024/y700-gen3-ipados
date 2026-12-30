# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Parse one allowlisted API probe result. A valid path callback need not mean a usable route."""
import json

PATH_FLAGS = {'uses_wifi', 'ipv4', 'ipv6', 'dns'}
INTERFACE_FLAGS = {'en0_up', 'en0_running', 'en0_ipv4', 'en0_ipv6'}
FLAGS = {'ok', 'js_ok'} | PATH_FLAGS
NUMBERS = {'version', 't', 'cpu_mc', 'js_result', 'rgba_checked', 'rgba_errors',
           'png_bytes', 'png_checked', 'png_errors', 'callbacks'}
V1 = FLAGS | NUMBERS | {'platform', 'status', 'path'}
V2 = V1 | INTERFACE_FLAGS | {'en0', 'late'}
JPEG = {'jpeg_checked', 'jpeg_errors', 'jpeg_max_error'}
V3 = V2 | JPEG | {'var_status', 'var_total_mib', 'var_available_mib'}
V4 = V3 | {'media'}
V5 = V4 | {'suite'}
V6 = V5 | {'phases'}
V7 = V6 | {'mtu'}
V8 = V7 | {'text_steps'}
V9 = V8 | {'pcm'}
V10 = V9 | {'rate'}
V11 = V10 | {'text_timing'}
V12 = V11 | {'planar'}
V13 = V12 | {'resume'}
V14 = V8 | {'orientation'}
V16 = V14 | {'power_state'}
V17 = V16 | {'webp', 'heic'}
V19 = V16 | {'text_timing'}
V20 = V16 | {'webp', 'heic_rgb'}
V21 = V16 | {'jpeg420'}
V22 = V16 | {'apng', 'var_read_only'}
V23 = V22 | {'cpu_events'}
FIELDS = {1: V1, 2: V2, 3: V3, 4: V4, 5: V5, 6: V6, 7: V7, 8: V8, 9: V9, 10: V10,
          11: V11, 12: V12, 13: V13, 14: V14, 15: V14, 16: V16, 17: V17, 18: V17, 19: V19, 20: V20,
          21: V21, 22: V22, 23: V23}
MEDIA_ERRORS = ('socket_error', 'query_error', 'list_error')
MEDIA_COUNTS = ('invalid_count', 'empty', 'not_single', 'count_changed')
MEDIA_VALUES = ('unfilled', 'mismatch', 'other_type', 'ok')
JPEG_PIXELS = 32 * 16
JPEG_TOLERANCE = 3
OBSERVATION = PATH_FLAGS | INTERFACE_FLAGS | {'t', 'cpu_mc', 'callbacks', 'path', 'en0'}
NO_CALLBACK = ('skipped', 'timeout', 'unavailable')
CALLBACK = ('satisfied', 'unsatisfied', 'satisfiable', 'invalid')
SIZE = 64 * 32 * 4
REFERENCE = sum(((17 * x + 13 * y) % 256) * (1 + x % 5) for y in range(32) for x in range(64))


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('Duplicate app probe field')
    return row


def _observation(row, version):
    path = row['path']
    if (path not in NO_CALLBACK + CALLBACK or bool(row['callbacks']) != (path in CALLBACK)
            or (not row['callbacks'] and any(row[k] for k in PATH_FLAGS))):
        raise ValueError('Contradictory path observation')
    if version >= 2:
        if (row['en0'] not in ('skipped', 'present', 'absent', 'unavailable')
                or (row['en0'] == 'skipped') != (path == 'skipped')
                or any(type(row[k]) is not bool for k in INTERFACE_FLAGS)
                or (row['en0'] != 'present' and any(row[k] for k in INTERFACE_FLAGS))):
            raise ValueError('Invalid en0 observation')


def _additional_checks(row):
    skipped = row['status'] in ('thermal', 'snapshot')
    mode = row['var_status']
    total, available = row['var_total_mib'], row['var_available_mib']
    if mode == 'ok':
        if (skipped or type(total) is not int or type(available) is not int or
                not 1 <= total <= 1 << 44 or not 0 <= available <= total):
            raise ValueError('Invalid volume capacities')
    elif (mode != ('skipped' if skipped else 'unavailable') or
          total is not None or available is not None):
        raise ValueError('Contradictory volume observation')
    count, errors, peak = row['jpeg_checked'], row['jpeg_errors'], row['jpeg_max_error']
    if (any(type(row[k]) is not int for k in JPEG) or count not in (0, JPEG_PIXELS)
            or not 0 <= errors <= count or not 0 <= peak <= 255
            or bool(errors) != (peak > JPEG_TOLERANCE)
            or (not count and peak) or (skipped and count)):
        raise ValueError('Invalid JPEG pixel check')


def _media(row):
    media = row['media']
    if type(media) is not dict or set(media) != {'status', 'errno', 'type', 'flags'}:
        raise ValueError('Invalid media fields')
    status, error = media['status'], media['errno']
    kind, flags = media['type'], media['flags']
    allowed = (('skipped',) if row['en0'] == 'skipped' else
               ('unavailable',) if row['en0'] != 'present' else
               MEDIA_ERRORS + MEDIA_COUNTS + MEDIA_VALUES)
    if (status not in allowed or type(error) is not int or
            not (0 < error < 2**31 if status in MEDIA_ERRORS else error == 0)):
        raise ValueError('Invalid media observation')
    if status in MEDIA_VALUES:
        if (type(kind) is not int or kind not in range(0, 256, 32)
                or type(flags) is not int or not 0 <= flags <= 3
                or (status == 'ok' and kind != 128) or (status == 'other_type' and kind == 128)):
            raise ValueError('Invalid media type or flags')
    elif kind is not None or flags is not None:
        raise ValueError('Unexpected media values')


def _mtu(row):
    m, media = row['mtu'], row['media']
    keys = ('get', 'current', 'min', 'max')
    if type(m) is not dict or set(m) != {'status', 'errno', *keys}:
        raise ValueError('Invalid MTU fields')
    status, error = m['status'], m['errno']
    if type(error) is not int or type(status) is not str:
        raise ValueError('Invalid MTU status or errno')
    # The same descriptor must be available to both checks. A failed media
    # ioctl alone does not preclude successful MTU queries.
    if media['status'] in ('skipped', 'unavailable', 'socket_error'):
        if status != media['status'] or error != media['errno']:
            raise ValueError('Inconsistent MTU descriptor')
    elif status not in ('query_error', 'device_error', 'mismatch', 'ok'):
        raise ValueError('Missing MTU query')
    failed = status in ('socket_error', 'query_error', 'device_error')
    if not (0 < error < 2**31 if failed else error == 0):
        raise ValueError('Inconsistent MTU errno')
    count = 4 if status in ('ok', 'mismatch') else 1 if status == 'device_error' else 0
    for key in keys[:count]:
        if type(m[key]) is not int or not -(2**31) <= m[key] < 2**31:
            raise ValueError('Invalid MTU value')
    if any(m[key] is not None for key in keys[count:]):
        raise ValueError('Unexpected MTU value')
    if (status == 'ok') != all(m[key] == 1500 for key in keys):
        raise ValueError('Contradictory fixed MTU result')


def _suite(row):
    s = row['suite']
    if (type(s) is not dict or set(s) != {'ok', 'sqlite', 'text', 'pdf'} or type(s['ok']) is not bool):
        raise ValueError('Invalid app suite')
    skipped = row['status'] in ('thermal', 'snapshot')
    budget = False
    sql = ('sqlite', {'rows'}, ('open', 'schema', 'insert', 'transaction', 'verify', 'close'))
    text = ('text', {'glyphs', 'missing'}, ('font', 'line', 'runs', 'layout', 'missing'))
    pdf = ('pdf', {'checked', 'errors'}, ('create', 'parse', 'page', 'bitmap', 'pixels'))
    checks = (sql, pdf, text) if row['version'] >= 6 else (sql, text, pdf)
    for key, counts, stages in checks:
        item = s[key]
        fields = counts | {'status'} | ({'layout'} if key == 'text' else set())
        if (type(item) is not dict or set(item) != fields or
                any(type(item[c]) is not int or item[c] < 0 for c in counts)):
            raise ValueError('Invalid app suite fields')
        allowed = ('skipped',) if skipped else ('budget',) if budget else stages + ('budget', 'ok')
        if item['status'] not in allowed:
            raise ValueError('Invalid app suite stage')
        budget = item['status'] == 'budget'
    sql, text, pdf = s['sqlite'], s['text'], s['pdf']
    if (sql['rows'] > 2 or
            (sql['status'] != 'verify' and sql['rows'] != (2 if sql['status'] in ('ok', 'close') else 0))):
        raise ValueError('Invalid database readback')
    glyphs, missing, layout = text['glyphs'], text['missing'], text['layout']
    expected = 'missing' if missing else 'ok' if layout else 'layout'
    if (type(layout) is not bool or glyphs > 32 or missing > glyphs or (layout and glyphs != 6) or
            (text['status'] != expected if glyphs else text['status'] in ('ok', 'missing', 'layout'))):
        raise ValueError('Invalid mixed text layout')
    if (pdf['checked'] != (SIZE if pdf['status'] in ('ok', 'pixels') else 0) or
            pdf['errors'] > pdf['checked'] or bool(pdf['errors']) != (pdf['status'] == 'pixels')):
        raise ValueError('Invalid PDF readback')
    if s['ok'] != all(item['status'] == 'ok' for item in (sql, text, pdf)):
        raise ValueError('Contradictory app suite result')


def _phases(row):
    phases = row['phases']
    order = ('sqlite', 'pdf', 'text')
    if type(phases) is not dict or set(phases) != set(order):
        raise ValueError('Invalid app phases')
    stopped = False
    total = 0
    for key in order:
        phase = phases[key]
        if type(phase) is not dict or set(phase) != {'state', 'queue_us', 'call_us'}:
            raise ValueError('Invalid app phase fields')
        state, queue, call = phase['state'], phase['queue_us'], phase['call_us']
        stage = row['suite'][key]['status']
        allowed = (('skipped',) if stage == 'skipped' else ('not_started',) if stopped else
                   ('not_started', 'queue_timeout', 'call_timeout') if stage == 'budget' else ('done',))
        if state not in allowed:
            raise ValueError('Contradictory app phase result')
        stopped = state != 'done'
        for measured, value in ((state in ('queue_timeout', 'call_timeout', 'done'), queue),
                                (state in ('call_timeout', 'done'), call)):
            if measured and (type(value) is not int or value < 0):
                raise ValueError('Invalid app phase duration')
            if not measured and value is not None:
                raise ValueError('Unexpected app phase duration')
        elapsed = (queue or 0) + (call or 0)
        total += elapsed
        if (key == 'text' and elapsed > 1_500_000) or total > (
                750_000 if key != 'text' or row['t'] >= 75 else 2_250_000):
            raise ValueError('App phase outside deadline')


def _text_steps(row):
    state = row['phases']['text']['state']
    stage = row['suite']['text']['status']
    mask = row['text_steps']
    if state == 'done':
        allowed = (17,) if stage == 'font' else (19, 23) if stage == 'line' else (31,)
    elif state == 'call_timeout':
        # Only ordered prefixes, including cleanup after font/line failures.
        allowed = (0, 1, 3, 7, 15, 17, 19, 23, 31)
    else:
        allowed = (0,)
    if type(mask) is not int or mask not in allowed or 0 < row['t'] < 45:
        raise ValueError('Invalid CoreText phase observation')


def _text_timing(row):
    # _text_steps validated the ordered entry mask, including early cleanup.
    phase = row['phases']['text']
    completed = row['text_steps']
    if phase['state'] == 'call_timeout' and completed:
        # Only a subsequent entry proves the previous stage finished.
        completed ^= 1 << (completed.bit_length() - 1)
    timings = row['text_timing']
    if type(timings) is not list or len(timings) != 5:
        raise ValueError('Invalid CoreText timing slots')
    total = 0
    for bit, pair in enumerate(timings):
        if not (completed & (1 << bit)):
            if pair is not None:
                raise ValueError('Unexpected timing for incomplete CoreText stage')
            continue
        if type(pair) is not list or len(pair) != 2:
            raise ValueError('Missing CoreText stage timing')
        wall, cpu = pair
        if (type(wall) is not int or not 0 <= wall <= 1_500_000 or
                cpu is not None and (type(cpu) is not int or not 0 <= cpu <= 1_500_000)):
            raise ValueError('Invalid CoreText duration')
        total += wall
    if total > (phase['call_us'] or 0):
        raise ValueError('CoreText stages exceed call duration')


def _remaining_after_text(row):
    # Only call after validating the three serial phases as complete. Their
    # durations round down, so the remaining time here is an upper bound.
    used = sum(p['queue_us'] + p['call_us'] for p in row['phases'].values())
    return (750_000 if row['t'] >= 75 else 2_250_000) - used


def _pcm(row):
    pcm = row['pcm']
    numbers = {'code', 'float_checked', 'float_errors', 'int_checked', 'int_errors'}
    if (type(pcm) is not dict or set(pcm) != numbers | {'status'} or
            any(type(pcm[k]) is not int for k in numbers) or type(pcm['status']) is not str):
        raise ValueError('Invalid numeric PCM report')
    state, code = pcm['status'], pcm['code']
    forward = ('create_float', 'convert_float', 'size_float', 'dispose_float')
    reverse = ('create_int', 'convert_int', 'size_int', 'dispose_int')
    allowed = (forward + reverse + ('ok', 'budget', 'float_mismatch', 'int_mismatch')
               if row['phases']['text']['state'] == 'done' else ('skipped',))
    if (state not in allowed or not -(1 << 31) <= code < 1 << 31 or
            (code and not state.startswith(('create_', 'convert_', 'dispose_'))) or
            (not code and state.startswith(('convert_', 'dispose_')))):
        raise ValueError('Invalid PCM stage or system result')
    if state not in ('skipped', 'budget') and _remaining_after_text(row) <= 0:
        raise ValueError('No suite time left to start PCM')
    for key, checked in (('float', state in reverse + ('ok', 'float_mismatch', 'int_mismatch')),
                         ('int', state in ('ok', 'int_mismatch'))):
        errors = pcm[key + '_errors']
        if (pcm[key + '_checked'] != (16 if checked else 0) or
                not 0 <= errors <= 16 or bool(errors) != (state == key + '_mismatch')):
            raise ValueError('Contradictory PCM readback')


def _rate(row):
    rate = row['rate']
    numbers = {'code', 'passes', 'checked', 'errors'}
    if (type(rate) is not dict or set(rate) != numbers | {'status'} or
            any(type(rate[k]) is not int for k in numbers) or type(rate['status']) is not str):
        raise ValueError('Invalid numeric sample rate report')
    state, code = rate['status'], rate['code']
    allowed = ('budget', 'ok', 'create', 'convert', 'dispose', 'layout', 'guard', 'short',
               'extra', 'limit', 'input', 'channel', 'ramp', 'continuity')
    if ((state not in allowed if row['pcm']['status'] == 'ok' else state != 'skipped') or
            not -(1 << 31) <= code < 1 << 31 or
            (code and state not in ('create', 'convert', 'dispose')) or
            (not code and state in ('convert', 'dispose'))):
        raise ValueError('Invalid sample rate stage or system result')
    # A pass counts only after EOF, cleanup and arithmetic checks. The interior
    # ramp covers both channels with the first and last 64 frames excluded.
    passes = {'ok': (2,), 'skipped': (0,), 'budget': (0,), 'continuity': (1,)}.get(state, (0, 1))
    checked = {'ok': 960, 'channel': 960, 'ramp': 704, 'continuity': 960}.get(state, 0)
    if (rate['passes'] not in passes or rate['checked'] != checked or
            not 0 <= rate['errors'] <= checked or
            bool(rate['errors']) != (state in ('channel', 'ramp', 'continuity'))):
        raise ValueError('Contradictory sample rate readback')


def _planar(row):
    item = row['planar']
    keys = {'code', 'passes', 'blocks', 'checked', 'errors'}
    if (type(item) is not dict or set(item) != keys | {'status'} or type(item['status']) is not str or
            any(type(item[k]) is not int for k in keys)):
        raise ValueError('Invalid planar PCM fields')
    state, code, passes = item['status'], item['code'], item['passes']
    allowed = ('ok', 'budget', 'create', 'convert', 'dispose', 'guard', 'input', 'layout', 'mismatch')
    if ((state not in allowed if row['rate']['status'] == 'ok' else state != 'skipped') or
            not -(1 << 31) <= code < 1 << 31 or
            (code and state not in ('create', 'convert', 'dispose')) or
            (not code and state in ('convert', 'dispose'))):
        raise ValueError('Invalid planar PCM stage or system result')
    if state in ('ok', 'budget', 'skipped'):
        want = (2, 12, 256, 0) if state == 'ok' else (0, 0, 0, 0)
        if (passes, item['blocks'], item['checked'], item['errors']) != want:
            raise ValueError('Contradictory planar PCM result')
        return
    ends = (0, 1, 18, 21, 52, 57, 64)
    block = item['blocks'] - 6 * passes
    permitted = {'create': (0,), 'dispose': (6,)}.get(state, range(6))
    if passes not in (0, 1) or block not in permitted:
        raise ValueError('Invalid planar PCM block')
    # The first differing block is checked in full but does not count as passed.
    mismatch = state == 'mismatch'
    expected = 128 * passes + 2 * ends[block + mismatch]
    errors = expected - 128 * passes - 2 * ends[block]
    if item['checked'] != expected or not int(mismatch) <= item['errors'] <= errors:
        raise ValueError('Invalid planar PCM count')


def _resume(row):
    item = row['resume']
    keys = {'code', 'passes', 'checked', 'errors', 'partial'}
    if (type(item) is not dict or set(item) != keys | {'status'} or type(item['status']) is not str or
            any(type(item[k]) is not int for k in keys)):
        raise ValueError('Invalid PCM resume fields')
    state, code = item['status'], item['code']
    allowed = ('ok', 'budget', 'create', 'convert', 'dispose', 'guard', 'layout', 'gap', 'short',
               'extra', 'input', 'channel', 'ramp', 'continuity')
    if ((state not in allowed if row['planar']['status'] == 'ok' else state != 'skipped') or
            not -(1 << 31) <= code < 1 << 31 or
            (code and state not in ('create', 'convert', 'dispose')) or
            (not code and state in ('convert', 'dispose')) or
            (state == 'convert' and code == 0x67617021)):
        raise ValueError('Invalid PCM resume stage or system result')
    passes = {'ok': (2,), 'budget': (0,), 'skipped': (0,), 'continuity': (1,)}.get(state, (0, 1))
    checked = {'ok': 882, 'channel': 882, 'ramp': 626, 'continuity': 882}.get(state, 0)
    # The first gap has no input. Only the two remaining gaps can carry frames.
    if (item['passes'] not in passes or item['checked'] != checked or
            not 0 <= item['partial'] <= (2 * 83 if state == 'ok' else 0) or
            not 0 <= item['errors'] <= checked or bool(item['errors']) != (checked > 0 and state != 'ok')):
        raise ValueError('Contradictory PCM resume readback')


def _orientation(row):
    item = row['orientation']
    keys = {'mask', 'checked', 'errors', 'max_error'}
    if (type(item) is not dict or set(item) != keys | {'status'} or type(item['status']) is not str or
            any(type(item[k]) is not int for k in keys)):
        raise ValueError('Invalid orientation fields')
    state, mask, checked = item['status'], item['mask'], item['checked']
    allowed = ('ok', 'budget', 'source', 'metadata', 'thumbnail', 'geometry', 'bitmap', 'pixels')
    if (state not in allowed if row['phases']['text']['state'] == 'done' else state != 'skipped'):
        raise ValueError('Invalid orientation stage')
    if state in ('budget', 'skipped'):
        if any(item[k] for k in keys):
            raise ValueError('Unexpected orientation results')
        return
    if _remaining_after_text(row) <= 0:
        raise ValueError('No suite time left to start orientation')
    # Stop on the first failure. A pixel mismatch includes the whole failing
    # thumbnail in the checked count but never sets its success bit.
    mismatch = state == 'pixels'
    if (not 0 <= mask <= 255 or mask & (mask + 1) or (mask == 255) != (state == 'ok') or
            checked != 128 * (mask.bit_count() + mismatch) or
            not int(mismatch) <= item['errors'] <= (128 if mismatch else 0) or
            not 0 <= item['max_error'] <= (255 if checked else 0) or
            (item['max_error'] > JPEG_TOLERANCE) != mismatch):
        raise ValueError('Inconsistent orientation results')


# The eight reference tiles each contain 512 pixels of each initial value.
# If k RGB triples still equal their initial values, at least one must have
# a peak channel error as large as the k-th smallest such error.
FILL_PEAKS = (23, 24, 47, 50, 54, 61, 70, 75, 82, 90, 92, 122, 125, 145, 150, 157)


def _eager_heic(item):
    rgb, alpha, both = (item[k] for k in ('fill_rgb', 'fill_alpha', 'fill_rgba'))
    creation = item['create_us']
    entered = item['stage'] not in ('skipped', 'budget', 'source', 'type', 'count')
    if ((not 1 <= creation <= item['elapsed_us'] if entered else creation != 0) or
            not 0 <= both <= min(rgb, alpha) or alpha > item['alpha_errors'] or
            rgb + alpha - both > item['errors'] or
            (rgb and item['peak_rgb'] < FILL_PEAKS[(rgb-1)//512]) or
            (rgb == 8192 and item['peak_rgb'] != FILL_PEAKS[-1])):
        raise ValueError('Inconsistent immediate HEIC image measurements')


def _image(item, enabled, pixels, tolerance, max_us, *, eager=False):
    """Check one bounded ImageIO job. A timeout has no usable partial pixels."""
    counts = {'checked', 'changed', 'errors', 'peak_rgb', 'alpha_errors', 'elapsed_us'}
    if eager:
        counts |= {'create_us', 'fill_rgb', 'fill_alpha', 'fill_rgba'}
    if (type(item) is not dict or set(item) != counts | {'stage', 'late'} or
            type(item['late']) is not bool or type(item['stage']) is not str or
            any(type(item[k]) is not int for k in counts)):
        raise ValueError('Invalid image fields')
    stage = item['stage']
    if ((stage == 'skipped') == enabled or item['late'] != (stage == 'budget') or
            stage not in ('skipped', 'budget', 'source', 'type', 'count', 'decode',
                          'layout', 'memory', 'context', 'render', 'guard', 'pixels', 'ok')):
        raise ValueError('Invalid image stage')
    if stage in ('skipped', 'budget'):
        if any(item[k] for k in counts):
            raise ValueError('Unexpected image measurements')
        return
    checked, changed, errors = item['checked'], item['changed'], item['errors']
    alpha, peak = item['alpha_errors'], item['peak_rgb']
    if (not 1 <= item['elapsed_us'] <= max_us or checked not in (0, pixels) or
            (stage != 'guard' and bool(checked) != (stage in ('ok', 'pixels'))) or
            not 0 <= alpha <= errors <= changed <= checked or not 0 <= peak <= 255 or
            (peak == 0 and changed != alpha) or (peak > 0 and not changed) or
            (peak <= tolerance and errors != alpha) or (peak > tolerance and not errors) or
            (not tolerance and changed != errors) or
            (stage != 'guard' and bool(errors) != (stage == 'pixels'))):
        raise ValueError('Inconsistent image measurements')
    if eager:
        _eager_heic(item)


def _heic_rgb(item, enabled):
    """Check the RGB-only provider readback and its independently rounded times."""
    numbers = {'checked', 'changed', 'errors', 'peak_rgb', 'create_us', 'copy_us', 'elapsed_us'}
    if (type(item) is not dict or set(item) != numbers | {'stage'} or type(item['stage']) is not str or
            any(type(item[k]) is not int for k in numbers)):
        raise ValueError('Invalid HEIC RGB fields')
    stage = item['stage']
    empty = ('skipped', 'budget', 'stopped', 'exception')
    before_create = ('calibration', 'source', 'container')
    before_copy = ('decode', 'rgbLayout', 'provider')
    pixels = ('rgbOK', 'rgbPixels')
    if ((stage == 'skipped') == enabled or
            stage not in empty + before_create + before_copy + ('copy', 'length') + pixels):
        raise ValueError('Invalid HEIC RGB stage')
    if stage in empty:
        if any(item[k] for k in numbers):
            raise ValueError('Unexpected HEIC RGB measurements')
        return
    create, copy, elapsed = item['create_us'], item['copy_us'], item['elapsed_us']
    # Both disjoint calls round up independently, so their sum can exceed
    # the rounded time from enqueue through cleanup by one microsecond.
    if (not 1 <= elapsed <= 250000 or
            (create != 0 if stage in before_create else not 1 <= create <= elapsed) or
            (copy != 0 if stage in before_create + before_copy else not 1 <= copy <= elapsed) or
            create + copy > elapsed + 1):
        raise ValueError('Invalid HEIC RGB timing')
    checked, changed, errors = item['checked'], item['changed'], item['errors']
    peak = item['peak_rgb']
    # The fixed reference swatches range from 8 through 240 across RGB.
    if (checked != (8192 if stage in pixels else 0) or not 0 <= errors <= changed <= checked or
            not 0 <= peak <= 247 or bool(changed) != (peak > 0) or
            bool(errors) != (peak > 1) or bool(errors) != (stage == 'rgbPixels')):
        raise ValueError('Inconsistent HEIC RGB measurements')


def _jpeg420(row):
    """The 128x64 JFIF job publishes only complete pixel counts, never a late result."""
    item, enabled = row['jpeg420'], row['orientation']['status'] == 'ok'
    counts = {'checked', 'errors', 'peak_rgb', 'alpha_errors', 'elapsed_us'}
    if (type(item) is not dict or set(item) != counts | {'stage'} or type(item['stage']) is not str or
            any(type(item[k]) is not int for k in counts)):
        raise ValueError('Invalid JPEG 4:2:0 fields')
    stage = item['stage']
    empty = ('skipped', 'budget', 'stopped', 'exception')
    prep = ('source', 'type', 'count', 'decode', 'layout', 'memory', 'context', 'render', 'guard')
    if (stage == 'skipped') == enabled or stage not in empty + prep + ('ok', 'pixels'):
        raise ValueError('Invalid JPEG 4:2:0 stage')
    if stage in empty:
        if any(item[k] for k in counts):
            raise ValueError('Unexpected JPEG 4:2:0 measurements')
        return
    # Reaching this job requires three completed, serial phases. Their
    # queue/call times round down and JPEG rounds up, so their sum cannot
    # exceed the shared integer cap, even without an orientation duration.
    if item['elapsed_us'] > _remaining_after_text(row):
        raise ValueError('JPEG 4:2:0 exceeds the shared phase budget')
    checked, errors = item['checked'], item['errors']
    alpha, peak = item['alpha_errors'], item['peak_rgb']
    # Fixed sRGB reference channels span 7..235. Count a pixel with both
    # alpha and RGB errors once, even if every channel is outside tolerance.
    if (not 1 <= item['elapsed_us'] <= 100000 or checked != (0 if stage in prep else 8192) or
            not 0 <= alpha <= errors <= checked or not 0 <= peak <= (248 if checked else 0) or
            (peak <= JPEG_TOLERANCE and errors != alpha) or (peak > JPEG_TOLERANCE and not errors) or
            bool(errors) != (stage == 'pixels')):
        raise ValueError('Inconsistent JPEG 4:2:0 measurements')


def _apng(row):
    """Only completed, released RGBA frames contribute delays and pixel counts."""
    readonly = row['var_read_only']
    if (row['var_status'] == 'ok' and type(readonly) is not bool or
            row['var_status'] != 'ok' and readonly is not None):
        raise ValueError('Invalid volume read-only observation')
    item = row['apng']
    counts = {'frames', 'copy_errors', 'over_errors', 'elapsed_us'}
    if (type(item) is not dict or set(item) != counts | {'stage', 'delay_us'} or
            type(item['stage']) is not str or any(type(item[k]) is not int for k in counts)):
        raise ValueError('Invalid APNG fields')
    stage, frames, delays = item['stage'], item['frames'], item['delay_us']
    empty = ('skipped', 'budget', 'stopped', 'guard', 'exception')
    prep = ('source', 'type', 'count', 'memory', 'color')
    partial = ('decode', 'layout', 'context', 'render')
    enabled = row['orientation']['status'] == 'ok'
    if ((stage == 'skipped') == enabled or
            not 0 <= frames <= 3 or type(delays) is not list or len(delays) != 3 or
            any(v is not None and (type(v) is not int or not 0 <= v <= 10000000) for v in delays) or
            any(v is not None for v in delays[frames:]) or
            any(not 0 <= item[k] <= 512 * frames for k in ('copy_errors', 'over_errors'))):
        raise ValueError('Invalid APNG measurements')
    if stage in empty:
        if frames or item['elapsed_us']:
            raise ValueError('Unexpected APNG results')
        return
    # The same serial phase budget covers the job from enqueue to cleanup.
    if not 1 <= item['elapsed_us'] <= min(100000, _remaining_after_text(row)):
        raise ValueError('APNG outside phase budget')
    if (stage in prep and frames == 0) or (stage in partial and frames < 3):
        return
    expected = ('pixels' if item['copy_errors'] or item['over_errors'] else
                'timing_missing' if None in delays else
                'timing' if any(abs(v-target) > 500 for v, target in zip(delays, (80000, 130000, 210000))) else
                'ok')
    if frames != 3 or stage != expected:
        raise ValueError('Contradictory APNG stage')


POWER_SECONDS = (60, 65, 70, 75, 80)


def _power_state(row):
    """Passive observations follow a successful repeat, even if v23 events stop."""
    enabled = row['ok'] or (row['version'] == 23 and row['status'] == 'events')
    points = row['power_state']
    if type(points) is not list or len(points) != len(POWER_SECONDS):
        raise ValueError('Invalid app power slots')
    for t, point in zip(POWER_SECONDS, points):
        if point is None:
            continue
        if (not enabled or type(point) is not list or len(point) != 8 or
                any(type(v) is not int for v in point)):
            raise ValueError('Invalid app power fields')
        second, elapsed, cpu, gpu, speed, thermal, low, duration = point
        if (second != t or not t*1000 <= elapsed <= (t+2)*1000 or
                not 1 <= cpu <= 150000 or not 1 <= gpu <= 150000 or
                not 1 <= speed <= 100 or not 0 <= thermal <= 3 or
                low not in (0, 1) or not 1 <= duration <= 250000):
            raise ValueError('Out-of-range app power observation')


def _cpu_events(row):
    """Validate a contiguous prefix of observations after their power readings."""
    events = row['cpu_events']
    if type(events) is not list or len(events) != len(POWER_SECONDS):
        raise ValueError('Invalid app CPU event slots')
    stopped = False
    for i, (point, power) in enumerate(zip(events, row['power_state'])):
        if point is None:
            stopped = True
            continue
        if (stopped or power is None or type(point) is not list or len(point) != 7 or
                type(point[0]) is not str or any(type(v) is not int for v in point[1:])):
            raise ValueError('Invalid app CPU event prefix')
        stage, duration, span, irq, ipi, timer, peak = point
        if duration < 1 or duration + power[7] > 250000:
            raise ValueError('App CPU events outside power deadline')
        if stage == 'ok':
            limit = 0xffffffff
            if (i == 0 or not 1 <= span <= 10000000 or not 1 <= peak <= limit or
                    not peak <= irq <= 8 * peak or not 0 <= ipi <= 8 * limit or not 0 <= timer <= 8 * limit):
                raise ValueError('Invalid app CPU event deltas')
        elif any(point[2:]):
            raise ValueError('Unexpected app CPU event deltas')
        elif stage == 'base' and i == 0:
            continue
        elif stage in ('host', 'query', 'shape', 'release', 'clock') or (i and stage in ('counter', 'inactive')):
            stopped = True
        else:
            raise ValueError('Invalid app CPU event stage')
    return not stopped


def bind_power_state(app, records):
    """Classify each optional observation without changing the work or temperature gates.

    records contains CRC-verified main samples. The app alone reports pressure,
    Low Power Mode and query time. These are not readings of power in watts.
    """
    valid, missing, mismatch = [], [], []
    points = app['power_state'] if app else [None] * len(POWER_SECONDS)
    anchor = records.get(55, {}).get('auxiliaryTerminal', {}).get('thermalSamples', 0)
    for t, point in zip(POWER_SECONDS, points):
        if point is None:
            missing.append(t)
            continue
        r = records.get(t, {})
        p, a = r.get('compact', {}), r.get('auxiliaryTerminal', {})
        actual = [p.get('t'), p.get('elapsedMs'), p.get('cpuMaxMC'), p.get('gpuMC'), a.get('speedLimitPct')]
        if (p.get('version') != 4 or p.get('sampleCount') != t // 5 or
                (p.get('powerValid', 0) & 3) != 3 or a.get('thermalStage') != 2 or
                not anchor or a.get('thermalSamples', 0) <= anchor or actual != point[:5]):
            mismatch.append(t)
            continue
        anchor = a['thermalSamples']
        valid.append(t)
    return dict(valid_s=valid, missing_s=missing, mismatch_s=mismatch,
                complete=len(valid) == len(POWER_SECONDS))


def window_matches(records, second, *, follow_up=False):
    """Recheck a v15 observation against two decoded, CRC-verified live samples."""
    if second not in ((55,) if follow_up else (45, 50, 55, 75, 80, 85)):
        return False
    previous = None
    for t in (second - 5, second):
        record = records.get(t)
        if not record:
            return False
        p, aux = record['compact'], record.get('auxiliaryTerminal', {})
        if (p.get('version') != 4 or p.get('t') != t or p.get('sampleCount') != t // 5 or
                not p.get('elapsedMs') or not -40000 <= p.get('gpuMC', -40001) <= 150000 or
                aux.get('thermalStage') != 2 or not aux.get('thermalSamples')):
            return False
        if previous is not None:
            elapsed, count = previous
            return (0 < p['elapsedMs'] - elapsed <= 7000 and aux['thermalSamples'] > count and
                    (not follow_up or p['elapsedMs'] <= 57000) and
                    0 < p.get('cpuMaxMC', 0) < 80000 and 0 < p['gpuMC'] < 80000 and
                    (not (p['powerValid'] & 4) or 0 < p.get('batteryMC', 0) < 43000) and
                    aux.get('thermalOverCrit') == aux.get('thermalCritActive') == 0 and
                    aux.get('speedLimitPct') == 100)
        previous = p['elapsedMs'], aux['thermalSamples']
    return False


def parse_app(data: bytes) -> dict:
    if (not isinstance(data, bytes) or len(data) > 4096 or not data.endswith(b'\n') or
            data.count(b'\n') != 1 or b'\r' in data):
        raise ValueError('Expected a single terminated app probe line')
    try:
        row = json.loads(data.decode('ascii'), object_pairs_hook=_unique)
    except RecursionError:
        raise ValueError('Invalid app probe nesting') from None
    if (type(row) is not dict or type(row.get('version')) is not int or
            set(row) != FIELDS.get(row['version']) or row['platform'] != 'ipados' or
            (row['version'] < 5 and len(data) > 2048) or (row['version'] in (22, 23) and len(data) >= 4096) or
            any(type(row[k]) is not bool for k in FLAGS) or
            any(type(row[k]) is not int or not 0 <= row[k] <= 0xffffffff for k in NUMBERS)):
        raise ValueError('Invalid app probe fields')
    status, path = row['status'], row['path']
    if row['ok'] != (status == 'ok') or row['js_ok'] != (row['js_result'] == REFERENCE):
        raise ValueError('Contradictory app probe flags')
    _observation(row, row['version'])
    if row['version'] >= 3:
        _additional_checks(row)
    if row['version'] >= 4:
        _media(row)
    if row['version'] >= 5:
        _suite(row)
    if row['version'] >= 6:
        _phases(row)
    if row['version'] >= 7:
        _mtu(row)
    if row['version'] >= 8:
        _text_steps(row)
    if 'pcm' in row:
        _pcm(row)
    if 'rate' in row:
        _rate(row)
    if 'text_timing' in row:
        _text_timing(row)
    if 'planar' in row:
        _planar(row)
    if 'resume' in row:
        _resume(row)
    if 'orientation' in row:
        _orientation(row)
    if 'jpeg420' in row:
        _jpeg420(row)
    if 'apng' in row:
        _apng(row)
    if 'power_state' in row:
        _power_state(row)
    events_complete = 'cpu_events' not in row or _cpu_events(row)
    if 'webp' in row:
        _image(row['webp'], row['orientation']['status'] == 'ok', 512, 0, 100000)
        if 'heic_rgb' in row:
            _heic_rgb(row['heic_rgb'], row['webp']['stage'] == 'ok')
        else:
            _image(row['heic'], row['webp']['stage'] == 'ok', 8192, 1, 250000, eager=row['version'] == 18)
    early = row['version'] in (15, 16, 17, 18, 19, 20, 21, 22, 23)
    late = row.get('late')
    if late is not None:
        if (status not in ('ok', 'suite', 'mtu', 'pcm', 'rate', 'planar', 'resume', 'orientation',
                           'webp', 'heic', 'heic_rgb', 'jpeg420', 'apng', 'storage', 'repeat', 'events')
                or (early and row['t'] not in (45, 50)) or row['t'] > 55 or type(late) is not dict
                or set(late) != OBSERVATION
                or any(type(late[k]) is not bool for k in PATH_FLAGS)
                or any(type(late[k]) is not int for k in ('t', 'cpu_mc', 'callbacks'))
                or late['t'] not in ((55,) if early else (75, 80)) or not 0 < late['cpu_mc'] < 80000
                or not 0 <= late['callbacks'] <= 0xffffffff or late['path'] == 'skipped'):
            raise ValueError('Invalid late observation')
        _observation(late, 2)
    if status in ('snapshot', 'thermal'):
        if (path != 'skipped' or any(row[k] for k in NUMBERS - {'t', 'cpu_mc', 'version'}) or
                row['cpu_mc'] > 150000 or (status == 'snapshot' and (row['t'] or row['cpu_mc'])) or
                (status == 'thermal' and row['t'] != 85)):
            raise ValueError('Unexpected work on a skipped probe')
        return row
    if early and row['t'] < 45:
        raise ValueError('Early repeat requires the full text-step window')
    if (row['t'] not in (35, 40, 45, 50, 55, 75, 80, 85) or not 0 < row['cpu_mc'] < 80000 or
            path == 'skipped' or (row['png_bytes'] and not 8 <= row['png_bytes'] <= 1048576) or
            (row['png_bytes'] and not row['rgba_checked']) or
            (row['png_checked'] and not row['png_bytes'])):
        raise ValueError('Invalid app probe timing or PNG')
    for name in ('rgba', 'png'):
        checked = row[name + '_checked']
        if checked not in (0, SIZE) or row[name + '_errors'] > checked:
            raise ValueError('Invalid graphics readback')
    expected = ('js' if not row['js_ok'] else
                'rgba' if not row['rgba_checked'] or row['rgba_errors'] else
                'png' if not row['png_checked'] or row['png_errors'] else
                'jpeg' if row['version'] >= 3 and (not row['jpeg_checked'] or row['jpeg_errors']) else
                'path' if not row['callbacks'] or path == 'invalid' else
                'interface' if row.get('en0') == 'unavailable' else
                'suite' if row['version'] >= 5 and not row['suite']['ok'] else
                'mtu' if row['version'] >= 7 and row['mtu']['status'] != 'ok' else
                'pcm' if 'pcm' in row and row['pcm']['status'] != 'ok' else
                'rate' if 'rate' in row and row['rate']['status'] != 'ok' else
                'planar' if 'planar' in row and row['planar']['status'] != 'ok' else
                'resume' if 'resume' in row and row['resume']['status'] != 'ok' else
                'orientation' if 'orientation' in row and row['orientation']['status'] != 'ok' else
                'apng' if 'apng' in row and row['apng']['stage'] != 'ok' else
                'storage' if 'apng' in row and row['var_read_only'] is not False else
                'jpeg420' if 'jpeg420' in row and row['jpeg420']['stage'] != 'ok' else
                'webp' if 'webp' in row and row['webp']['stage'] != 'ok' else
                'heic' if 'heic' in row and row['heic']['stage'] != 'ok' else
                'heic_rgb' if 'heic_rgb' in row and row['heic_rgb']['stage'] != 'rgbOK' else
                'repeat' if early and (not late or not late['callbacks'] or late['path'] == 'invalid'
                                      or late['en0'] == 'unavailable') else
                'events' if not events_complete else 'ok')
    if status != expected:
        raise ValueError('Inconsistent app probe result')
    return row


def parse_irq157(data: bytes) -> dict:
    """Opt-in v24 only. The ordinary archive parser remains unchanged."""
    if (type(data) is not bytes or len(data) >= 4096 or not data.endswith(b'\n') or
            data.count(b'\n') != 1 or b'\r' in data):
        raise ValueError('Expected one bounded joint-observation line')
    try:
        row = json.loads(data.decode('ascii'), object_pairs_hook=_unique)
    except RecursionError:
        raise ValueError('Invalid nesting') from None
    if (type(row) is not dict or set(row) != V23 | {'joint_q12'} or
            type(row['version']) is not int or row['version'] != 24):
        raise ValueError('Unexpected joint-observation envelope')
    # Run every legacy v23 check on its exact field set. This projection is
    # transient. Return the unmodified, separately versioned v24 record.
    old = {k: v for k, v in row.items() if k != 'joint_q12'}
    old['version'] = 23
    parse_app(json.dumps(old, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n')
    points = row['joint_q12']
    if type(points) is not list or len(points) != 4:
        raise ValueError('Invalid joint observation count')
    for q, event in zip(points, row['cpu_events'][1:]):
        if event is None or event[0] != 'ok' or not all(event[3:6]):
            if q is not None:
                raise ValueError('Joint observation without all counters')
            continue
        irq, ipi, timer, peak = event[3:]
        top = min(4096, 4096 * peak // irq, 4096 * 0xffffffff // ipi,
                  4096 * 0xffffffff // timer)
        if type(q) is not int or not 512 <= q <= top:
            raise ValueError('Joint observation out of range')
        # The union of slots with nonzero increments has at most sum(counts) members.
        # An optimal subset has k <= 4096/q members. One category attains the minimum,
        # so at least one category must admit this integer floor for an integer numerator.
        counts = (irq, ipi, timer)
        if q < 4096 // min(8, sum(counts)) or not any(
                4096 * ((q * k * n + 4095) // 4096) // (k * n) == q
                for k in range(1, 4096 // q + 1) for n in counts):
            raise ValueError('Joint observation incompatible with discrete totals')
    return row


def irq157_summary(row, *, bound):
    """Derive only from a parsed v24 terminal and independently checked capture/anchor status."""
    ends = (65, 70, 75, 80)
    if row is None:
        return dict(state='missing', intervals=[], missing_end_s=list(ends))
    if (row.get('version') != 24 or 'joint_q12' not in row or type(bound) is not bool):
        raise ValueError('Expected a validated v24 terminal and explicit binding status')
    if not bound or row.get('ok') is not True or row.get('temperature_matches', True) is not True:
        return dict(state='unbound', intervals=[], missing_end_s=list(ends))
    pairs = list(zip(ends, row['joint_q12'], strict=True))
    missing = [t for t, q in pairs if q is None]
    return dict(state='unavailable' if len(missing) == 4 else 'partial' if missing else 'complete',
                intervals=[dict(from_s=t-5, to_s=t, q12=q) for t, q in pairs if q is not None],
                missing_end_s=missing)


def parse_usage291(data: bytes) -> dict:
    """Opt-in v25 only. Keep v24's exact workload and terminal verdict."""
    return _parse_usage(data, 25, 'usage291', 4, 'ok')


def parse_usage320(data: bytes) -> dict:
    """Opt-in v26 only. The single read precedes the t60 CPU baseline."""
    return _parse_usage(data, 26, 'usage320', 0, 'base')


def _parse_usage(data, version, field, slot, stage):
    if (type(data) is not bytes or len(data) >= 4096 or not data.endswith(b'\n') or
            data.count(b'\n') != 1 or b'\r' in data):
        raise ValueError('Expected one bounded self-usage line')
    try:
        row = json.loads(data.decode('ascii'), object_pairs_hook=_unique)
    except RecursionError:
        raise ValueError('Invalid nesting') from None
    if (type(row) is not dict or set(row) != V23 | {'joint_q12', field} or
            type(row['version']) is not int or row['version'] != version):
        raise ValueError('Unexpected self-usage envelope')
    old = {k: v for k, v in row.items() if k != field}
    old['version'] = 24
    parse_irq157(json.dumps(old, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n')
    value = row[field]
    if value is not None:
        # Preserve nonnegative raw timeval slots, including a legacy invalid
        # microsecond field. Such a field never qualifies as a corrected value.
        widths = (32, 32, 64, 64, 63, 31, 63, 31, 64, 64, 32)
        if (type(value) is not list or len(value) != len(widths) or
                any(type(v) is not int or not 0 <= v < (1 << bits)
                    for v, bits in zip(value, widths)) or
                not value[0] or not value[1] or not value[-1]):
            raise ValueError('Invalid self-usage fields')
        power, event = row['power_state'][slot], row['cpu_events'][slot]
        if (not row['ok'] or not power or power[0] != POWER_SECONDS[slot] or power[2] >= 80000 or
                power[3] >= 80000 or power[4] != 100 or power[5] > 1 or
                not event or event[0] != stage or power[7] + event[1] + value[-1] > 250000):
            raise ValueError('Self usage outside confirmed event or budget')
    return row


def usage320_matches(app, records):
    """Bind a parsed v26 row to unique, CRC-verified main snapshots keyed by t."""
    if (not app or app.get('version') != 26 or 'usage320' not in app or app.get('ok') is not True
            or not app.get('late') or app['late']['t'] != 55 or
            not bind_power_state(app, records)['complete']):
        return False
    for point, follow in ((app, False), (app['late'], True)):
        t = point['t']
        if (not window_matches(records, t, follow_up=follow) or
                records[t]['compact'].get('cpuMaxMC') != point['cpu_mc']):
            return False
    if app['usage320'] is None:
        return True  # The passive series can still be complete at a hot t60.
    p, aux = records[60]['compact'], records[60]['auxiliaryTerminal']
    return (0 < p['elapsedMs'] - records[55]['compact']['elapsedMs'] <= 7000 and
            aux.get('thermalOverCrit') == aux.get('thermalCritActive') == 0 and
            (not (p['powerValid'] & 4) or 0 < p.get('batteryMC', 0) < 43000))


def _usage_fits291(lo, hi, sec, us, fixed):
    # Intersect the inverse image with BOTH this CPU second and the raw bracket.
    # Python integers keep even UINT64_MAX end points and signed LP64 seconds exact.
    if fixed:
        left = (us * 96 + 4) // 5
        end = ((us + 1) * 96 + 4) // 5
    else:
        left = us * 19
        end = left + 19
    base = sec * 19200000
    return max(lo, base + left) < min(hi + 1, base + end, base + 19200000)


def usage291_summary(row, *, bound):
    """Only after parsing v25 and independently binding its capture and thermal anchors."""
    return _usage_summary(row, bound, 25, 'usage291')


def usage320_summary(row, *, bound):
    """Only after parsing v26 and checking capture success and usage320_matches."""
    return _usage_summary(row, bound, 26, 'usage320')


def _usage_summary(row, bound, version, field):
    if type(bound) is not bool:
        raise ValueError('Expected independent binding status')
    if row is None:
        return 'missing'
    if type(row) is not dict or row.get('version') != version or field not in row:
        raise ValueError(f'Expected a validated v{version} terminal')
    if row[field] is None:
        return 'missing'
    if not bound or row.get('ok') is not True or row.get('temperature_matches', True) is not True:
        return 'unbound'
    n, d, u0, s0, us, uu, ss, su, u1, s1, _ = row[field]
    if (n, d) != (625, 12):
        return 'unsupported-timebase'
    if u1 < u0 or s1 < s0:
        return 'regression'
    slots = ((u0, u1, us, uu), (s0, s1, ss, su))
    old = all(_usage_fits291(*slot, False) for slot in slots)
    if uu >= 1000000 or su >= 1000000:
        return 'invalid-timeval-old-compatible' if old else 'invalid-timeval'
    fixed = all(_usage_fits291(*slot, True) for slot in slots)
    if old:
        return 'both' if fixed else 'old-only'
    if all(_usage_fits291(lo, hi, sec, usec, False) or
           (sec and _usage_fits291(lo, hi, sec - 1, usec + 1000000, False))
           for lo, hi, sec, usec in slots):
        return 'possible-legacy-carry'
    return 'corrected-only' if fixed else 'neither'
