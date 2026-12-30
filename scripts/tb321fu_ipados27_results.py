#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Recheck raw USB records and summarize each timed boot in isolation. No device access."""
import argparse
import json
from pathlib import Path
import runpy

from tb321fu_ipados27_compat import describe as services
from tb321fu_ipados27_daily import DECODER, describe, FAULTS
from tb321fu_ipados27_live import (app_image_modes, audio_silent, check_probe_mode, complete_stream, complete_sequence,
                                  enabled_probes, complete_fixture, av_hd_mode, av_hd_matches,
                                  cv_transfer_matches, swdecode_hd_matches, swdecode_pixels_mode,
                                  complete_swdecode_stream, frame_neon_mode, frame_pack_mode, parse_probe, startup_records,
                                  selected_histories, unique_capture_fields, video_comparison_modes, video_for_image)
from tb321fu_ipados27_video import evaluate
from tb321fu_ipados27_sensor_stats import decode as decode_sensor_counts, summaries as sensor_summaries
import tb321fu_ipados27_load_history as cpu_history
import tb321fu_ipados27_startup_stats as boot_stats


def pick(row, keys):
    return {k: row[k] for k in keys.split() if k in row}


def usage320_samples(app, rows):
    """Keep only the integer fields needed to check the v26 gate again offline."""
    if app is None or app.get('usage320') is None:
        return []
    fields = {'compact': ('version', 't', 'sampleCount', 'elapsedMs', 'powerValid',
                          'cpuMaxMC', 'gpuMC', 'batteryMC'),
              'auxiliaryTerminal': ('thermalStage', 'thermalSamples', 'thermalOverCrit',
                                    'thermalCritActive', 'speedLimitPct')}
    values = []
    for row in rows:
        if 40 <= row['compact']['t'] <= 85:
            item = {group: {k: row[group][k] for k in keys if k in row[group]} for group, keys in fields.items()}
            if any(type(v) is not int for fields_at_t in item.values() for v in fields_at_t.values()):
                raise ValueError('Unexpected self CPU time sample type')
            values.append(item)
    return values


def summarize(folder, *, backlight_only=False):
    if type(backlight_only) is not bool:
        raise ValueError('Invalid projection option')

    def read(name):
        return json.loads((folder / (name + '.json')).read_bytes(),
                          object_pairs_hook=unique_capture_fields if name in ('image', 'live') else None)

    image, live, before, after = map(read, ('image', 'live', 'before', 'after'))
    histories = selected_histories(image)
    av_hd = av_hd_mode(image)
    swdecode_pixels_mode(image)
    hd = image.get('swdecode_hd', False)
    sw_progress = image.get('swdecode_progress', False)
    sw_alloc = image.get('swdecode_alloc', False)
    sw_footprint = image.get('swdecode_footprint', False)
    sw_base_dispatch = image.get('swdecode_base_dispatch', False)
    sw_hevc_first = image.get('swdecode_hevc_first', False)
    sw_parts = image.get('swdecode_parts', False)
    sw_asset = image.get('swdecode_early_asset', False)
    sw_url = image.get('swdecode_local_url', False)
    sw_cost = image.get('swdecode_cost', False)
    sw_cores = image.get('swdecode_cores', False)
    sw_color = image.get('swdecode_color', False)
    sw_spans = image.get('swdecode_spans', False)
    if type(sw_spans) is not bool or (sw_spans and sw_color is not True):
        raise ValueError('Unexpected software decoder color timing capture')
    if type(sw_color) is not bool or (sw_color and sw_cores is not True):
        raise ValueError('Unexpected software decoder color verification capture')
    if type(sw_cores) is not bool or (sw_cores and sw_cost is not True):
        raise ValueError('Unexpected software decoder CPU observations')
    if type(sw_cost) is not bool or (sw_cost and sw_asset is not True):
        raise ValueError('Unexpected software decoder cost capture')
    if type(sw_url) is not bool or (sw_url and (sw_parts is not True or sw_asset is not False)):
        raise ValueError('Unexpected AVC file URL check mode')
    if type(sw_asset) is not bool or (sw_asset and sw_parts is not True):
        raise ValueError('Unexpected early asset decoder mode')
    if type(sw_parts) is not bool or (sw_parts and
            (sw_footprint is not True or sw_base_dispatch is not False or sw_hevc_first is not False)):
        raise ValueError('Unexpected first AVC packet phase selection')
    if type(sw_hevc_first) is not bool or (sw_hevc_first and
            (sw_footprint is not True or sw_base_dispatch is not False)):
        raise ValueError('Invalid software decoder order selection')
    if type(sw_base_dispatch) is not bool or (sw_base_dispatch and sw_footprint is not True):
        raise ValueError('Invalid software decoder dispatch selection')
    if type(sw_footprint) is not bool or (sw_footprint and sw_alloc is not True):
        raise ValueError('Invalid software decoder footprint selection')
    if type(sw_alloc) is not bool or (sw_alloc and sw_progress is not True):
        raise ValueError('Invalid AVC buffer observation')
    if type(sw_progress) is not bool or (sw_progress and hd is not True):
        raise ValueError('Invalid decoder progress selection')
    if type(hd) is not bool or (hd and (
            enabled_probes(image) != ['swdecode'] or image.get('video', False) is not False or
            image.get('swdecode') is not True or image.get('swdecode_neon') is not True or
            type(image.get('seconds')) is not int or image['seconds'] != 95 or
            image.get('muted_adsp') is not True)):
        raise ValueError('Unexpected 1080p decoder capture')
    transfer = image.get('cv_transfer', False)
    if type(transfer) is not bool or (transfer and (
            enabled_probes(image) != ['cv'] or image.get('video', False) is not False or
            image.get('cv') is not True or image.get('cv_surface', False) is not False or
            type(image.get('seconds')) is not int or image['seconds'] != 95 or
            image.get('muted_adsp') is not True)):
        raise ValueError('Unexpected CV transfer capture')
    video_comparison_modes(image)
    neon_pair = frame_neon_mode(image)
    row_pair = frame_neon_mode(image, rows=True)
    paired_pack, _ = frame_pack_mode(image)
    if (neon_pair or row_pair or paired_pack) and (enabled_probes(image) != ['frame'] or image.get('video')):
        raise ValueError('Unexpected probe in a frame comparison capture')
    rate = image.get('app_rate', False)
    if type(rate) is not bool or (rate and (
            enabled_probes(image) != ['app'] or image.get('video') or
            type(image.get('seconds')) is not int or image['seconds'] != 95 or
            not all(image.get(key) is True for key in ('muted_adsp', 'app', 'app_media', 'app_suite',
                                                       'app_phases', 'app_mtu', 'app_text_steps', 'app_pcm')))):
        raise ValueError('Unexpected in-memory sample rate capture')
    text_timing = image.get('app_text_timing', False)
    if type(text_timing) is not bool or (text_timing and not rate):
        raise ValueError('Unexpected CoreText timing capture')
    planar = image.get('app_planar', False)
    if type(planar) is not bool or (planar and not text_timing):
        raise ValueError('Unexpected in-memory planar PCM capture')
    resume = image.get('app_resume', False)
    if type(resume) is not bool or (resume and not planar):
        raise ValueError('Unexpected PCM resumption capture')
    orientation = image.get('app_orientation', False)
    early_repeat = image.get('app_early_repeat', False)
    power_state = image.get('app_power_state', False)
    image_pair = image.get('app_image_pair', False)
    image_eager = image.get('app_image_eager', False)
    text_profile = image.get('app_text_profile', False)
    app_image_modes(image)
    if any(type(src) is dict and field in src for src in
           (live, live['read_diagnostics'], live.get('probes'), live.get('transport'))
           for field in ('joint_q12', 'app_irq157', 'app_irq_observe157', 'usage291', 'app_usage291',
                         'usage320', 'app_usage320', 'app_usage320_samples')):
        raise ValueError('Unexpected joint CPU observation outside the app terminal')
    heic_rgb = image.get('app_heic_rgb', False)
    if type(heic_rgb) is not bool or (heic_rgb and
            (image_pair is not True or image_eager is not False or text_profile is not False)):
        raise ValueError('Unexpected RGB HEIC capture')
    if type(text_profile) is not bool or (text_profile and
            (power_state is not True or image_pair is not False or image_eager is not False)):
        raise ValueError('Unexpected v19 text timing configuration')
    if type(image_eager) is not bool or (image_eager and image_pair is not True):
        raise ValueError('Unexpected immediate HEIC option')
    if type(image_pair) is not bool or (image_pair and power_state is not True):
        raise ValueError('Unexpected WebP and HEIC option')
    if type(power_state) is not bool or (power_state and early_repeat is not True):
        raise ValueError('Unexpected system power observation')
    if type(early_repeat) is not bool or (early_repeat and orientation is not True):
        raise ValueError('Unexpected 55-second app follow-up')
    if type(orientation) is not bool or (orientation and (
            enabled_probes(image) != ['app'] or image.get('video', False) is not False or
            type(image.get('seconds')) is not int or image['seconds'] != 95 or
            not all(image.get(key) is True for key in ('muted_adsp', 'app', 'app_media', 'app_suite',
                                                       'app_phases', 'app_mtu', 'app_text_steps')) or
            image.get('app_pcm', False) is not False or rate)):
        raise ValueError('Unexpected ImageIO thumbnail orientation capture')
    frame_memory_kib = {}

    def check_probe(kind, path):
        raw = path.read_bytes()
        parsed = parse_probe(kind, raw, image)
        observed = live.get('probes', {}).get(kind)
        # Preserve the wire types. Python treats True, 1 and 1.0 as equal.
        if json.dumps(parsed, sort_keys=True) != json.dumps(observed, sort_keys=True):
            raise ValueError(f'Raw {kind} report differs from live.json')
        check_probe_mode(kind, parsed, image)
        if kind == 'frame' and image.get('frame_compact'):
            parser = Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27/protocol.py'
            frame_memory_kib.update(runpy.run_path(str(parser))['parse_frame_memory'](raw))
        return parsed

    for name in live.get('probes', {}):
        if name not in enabled_probes(image) or not (folder / (name + '.jsonl')).is_file():
            raise ValueError('Missing or unexpected probe record')
    metadata_ok = all(m['ok'] and m['sda17_header_matches_backup'] and m['build'] == '24A446'
                      for m in (before, after)) and all(
        before['data'][k] == after['data'][k] for k in ('generation', 'seed_identity_sha256', 'pages'))
    rows = []
    for f in sorted(folder.glob('t*.bin')):
        if f.name in ('thermal_peaks_history.bin', 'thermal_runs_history.bin'):
            continue  # These archives are required and verified when enabled separately below.
        row = DECODER['decode_live'](f.read_bytes())
        if f.name != f"t{row['compact']['t']:03}.bin":
            raise ValueError('Incorrect snapshot name')
        rows.append(row)
    normalized_rows = json.loads(json.dumps(rows))
    if not rows or normalized_rows != live['snapshots']:
        raise ValueError('Raw records differ from live.json')
    if (image.get('app_irq_observe157') and
            json.dumps(normalized_rows, sort_keys=True) != json.dumps(live['snapshots'], sort_keys=True)):
        raise ValueError('Joint CPU observation anchor types differ from live.json')
    del normalized_rows
    host_vm = image.get('host_vm', False)
    if type(host_vm) is not bool or (host_vm and not (
            image.get('sensor_stats') is True and image.get('startup_stats') is True
            and image.get('load_stats') is True and image.get('kernel_time') is True)):
        raise ValueError('Unexpected user-space Mach host statistics')
    host_sched = image.get('host_sched', False)
    if type(host_sched) is not bool or (host_sched and not host_vm):
        raise ValueError('Unexpected processor-set statistics')
    changes = live['read_diagnostics'].get('host_sched_changed', 0)
    if (type(changes) is not int or changes < 0 or
            not host_sched and 'host_sched_changed' in live['read_diagnostics']):
        raise ValueError('Invalid processor-set repeat count')
    sensor_rows = []
    for path in sorted(folder.glob('sns*.bin')):
        if not image.get('sensor_stats') or len(path.name) != 10 or not path.name[3:6].isascii() or not path.name[3:6].isdigit():
            raise ValueError('Unexpected sensor record')
        primary_path = folder / ('t' + path.name[3:])
        if not primary_path.is_file():
            raise ValueError('Sensor record missing primary sample')
        sensor_rows.append(decode_sensor_counts(path.read_bytes(), primary_path.read_bytes(),
                                                host_vm=host_vm, host_sched=host_sched))
    fields = sensor_summaries(sensor_rows, image['seconds'], host_vm=host_vm,
                              host_sched=host_sched) if image.get('sensor_stats') else {}
    sensors = fields.get('sensors')
    if ('host_vm' in live) != host_vm or fields.get('host_vm') != live.get('host_vm'):
        raise ValueError('User-space Mach host statistics differ from live.json')
    if sensors != live.get('sensors'):
        raise ValueError('Sensor records differ from live.json')
    # Preserve integer types when comparing SNS3 aggregates, including shared
    # clocks and return codes. Python considers True == 1 and 0.0 == 0.
    if ('host_sched' in live) != host_sched or (host_sched and any(
            json.dumps(fields[k], sort_keys=True) != json.dumps(live.get(k), sort_keys=True)
            for k in ('host_sched', 'host_vm', 'sensors'))):
        raise ValueError('SNS3 records differ from live.json')
    load_path = folder / 'load_history.bin'
    if load_path.is_file() != image.get('load_stats', False):
        raise ValueError('Missing or unexpected CPU history')
    kernel_time = image.get('kernel_time', False)
    if type(kernel_time) is not bool or (kernel_time and not image.get('load_stats')):
        raise ValueError('Unexpected kernel task capture')
    load = cpu_history.summarize(load_path.read_bytes(), folder, image['seconds'],
                                 kernel_time=kernel_time) if load_path.is_file() else None
    if load != live.get('load'):
        raise ValueError('CPU records differ from live.json')
    boot_path = folder / 'startup_history.bin'
    if boot_path.is_file() is not image.get('startup_stats', False) or (boot_path.is_file() and not kernel_time):
        raise ValueError('Missing or unexpected startup counters')
    startup = boot_stats.summarize(boot_path.read_bytes(), folder, image['seconds']) if boot_path.is_file() else None
    if startup != live.get('startup'):
        raise ValueError('Startup counters differ from live.json')
    archive_results = {}
    archives_ok = True
    for name in ('governor', 'thermal_peaks', 'idle_detail', 'thermal_runs', 'bt_timing', 'gpu_fences'):
        enabled = name in histories
        key = name + '_history_invalid'
        errors = live['read_diagnostics'].get(key, 0)
        if type(errors) is not int or errors < 0 or (not enabled and key in live['read_diagnostics']):
            raise ValueError(f'Invalid {name} history error count')
        path = folder / (name + '_history.bin')
        if path.is_file() != enabled or (name in live) != enabled:
            raise ValueError(f'Missing or unexpected {name} history')
        if enabled:
            result = histories[name].summarize(path.read_bytes(), folder, image['seconds'])
            if json.dumps(result, sort_keys=True) != json.dumps(live[name], sort_keys=True):
                raise ValueError(f'{name} history differs from live.json')
            archive_results[name] = result
            archives_ok = archives_ok and result['complete'] and not errors
    if image.get('ddr_votes'):
        archives_ok = archives_ok and archive_results['governor']['ddr']['complete'] is True
    if 'idle_detail' in histories:
        try:
            histories['idle_detail'].validate_governor(archive_results['idle_detail'], archive_results['governor'])
        except ValueError:
            if not live['read_diagnostics'].get('idle_detail_history_invalid'):
                raise
            archives_ok = False
    if 'thermal_runs' in histories:
        try:
            histories['thermal_runs'].validate_peaks(archive_results['thermal_runs'],
                                                    archive_results['thermal_peaks'])
        except ValueError:
            if not live['read_diagnostics'].get('thermal_runs_history_invalid'):
                raise
            archives_ok = False
    if 'bt_timing' in histories:
        try:
            histories['bt_timing'].validate_runs(archive_results['bt_timing'],
                                                 archive_results['thermal_runs'])
        except ValueError:
            if not live['read_diagnostics'].get('bt_timing_history_invalid'):
                raise
            archives_ok = False
    early = []
    if (folder / 'early.bin').is_file():
        early = sorted(startup_records((folder / 'early.bin').read_bytes(), folder, rows))
        if not image.get('early') or not set(early) <= {s['compact']['t'] for s in rows}:
            raise ValueError('Unexpected or missing startup samples')
    if early != (live.get('early') or []):
        raise ValueError('Missing or mismatched startup history')
    primary = [s['compact'] for s in rows]
    radio = [s['radio_samples'][0] for s in rows]
    aux = [s['auxiliaryTerminal'] for s in rows]
    daily = describe(dict(dailyTimeline=primary, compact=primary[-1]))
    terminal, p, a, r = daily['terminal'], primary[-1], aux[-1], radio[-1]
    fresh = len(rows) >= 2 and image['seconds'] - 10 <= p['t'] <= image['seconds']
    missing = sorted(set(range(25, image['seconds'], 5)) - {row['t'] for row in primary})
    history = services(b'', {'radio_samples': radio})['rad1']
    # The display initializes the transfer status to -1 before its first call.
    # Keep every observed nonzero status thereafter, including signed errors.
    alarms = {}
    for s in primary:
        for k in FAULTS:
            if s[k] and not (k == 'transferStatus' and s['transfer'] == 0 and s[k] == -1):
                alarms.setdefault(k, {})[s['t']] = s[k]
    if any(s['thermalCritActive'] or s['thermalOverCrit'] for s in aux):
        alarms['thermal'] = True
    # The device can reset per-session media counters before the last
    # snapshot. Retain signed errors even on boots without a video probe.
    # Unobserved Iris fields are omitted by the decoder.
    for s in aux:
        for k in ('irisError', 'irisFirmware', 'irisSmmuFault', 'vtHostErrors', 'mediaDrops',
                  'mediaFailedSessions', 'vtDrops', 'decodeError', 'encodeError'):
            if s.get(k):
                alarms.setdefault('aux.' + k, {})[s['t']] = s[k]
    for group, keys in [('wifi', ('reqErr', 'doneErr', 'failed', 'short', 'zeroTs', 'late')),
                        ('bt', ('errors', 'malformed', 'droppedBytes'))]:
        for key in keys:
            value = max(s[group][key] for s in radio)
            if value:
                alarms[group + '.' + key] = value
    if any(s['hidFailed'] for s in aux):
        alarms['hidFailed'] = max(s['hidFailed'] for s in aux)
    for key in ('beaconErrors', 'beaconClipped', 'filterClipped'):
        value = max(s['wifi'].get(key, 0) for s in radio)
        if value:
            alarms['wifi.' + key] = value
    for record in radio:
        if record['bt'].get('receiptsClipped'):
            alarms['bt.receiptsClipped'] = True
        h = record.get('touch')
        if h:
            if h['clipped']:
                alarms['touch.clipped'] = True
            if h['irqStage'] not in (0, 1):
                alarms['touch.irqStage'] = h['irqStage']
            if h['badIrqs']:
                alarms['touch.badIrqs'] = max(alarms.get('touch.badIrqs', 0), h['badIrqs'])
        d = record['display']
        if 'repeatIrqChecks' not in d:
            continue
        if d['repeatClipped']:
            alarms['display.repeatClipped'] = True
        if image.get('edge_phase') and (image.get('vb') or image.get('repeat_retry')
                                        or d['irqRelocks'] > d['repeatRetryOk']):
            alarms['display.phaseInconsistent'] = True
        if (not d['repeatRetryOk'] <= d['repeatIrqWaits'] <= min(d['repeatIrqChecks'], d['repeatFrameWaits'])
                or d.get('shortRetries', 0) > d['repeatIrqWaits']
                or d.get('shortRetries', 0) and not image.get('repeat_retry')):
            alarms['display.repeatInconsistent'] = True
    silent = audio_silent(rows)
    wifi, bt = r['wifi'], r['bt']
    video, perf = None, {}
    if image.get('video') and (folder / 'video.jsonl').is_file():
        clips = video_for_image((folder / 'video.jsonl').read_bytes(), image)
        video = evaluate(clips, a)
        prior = live.get('video') or {}
        # Older recordings may lack optional observations, but must never
        # hide a black-buffer check or thermal skip present in the raw data.
        optional = {'delivery', 'traces'} | {k for k in ('black', 'skipped') if not video.get(k)}
        # A recorded JSON true must never substitute for a count of one.
        if (type(prior) is not dict or set(video) - prior.keys() - optional or
                any(key not in video or json.dumps(video[key], sort_keys=True) != json.dumps(value, sort_keys=True)
                    for key, value in prior.items())):
            raise ValueError('Video evaluation differs from live.json')
        video['clips'] = [pick(c, 'mode height codec hardware frames expected stage status decode_and_check_us skip')
                          for c in clips]
    if image.get('perf'):
        for k in ('cpu', 'gpu'):
            path = folder / (k + '.jsonl')
            if not path.is_file():
                continue
            probe = check_probe(k, path)
            sample = next((s for s in primary if s['t'] == probe['t']), {})
            key = 'cpuMaxMC' if k == 'cpu' else 'gpuMC'
            perf[k] = dict(probe, temperature_matches=key in sample and sample[key] == probe[k + '_mc'])
            if k == 'cpu' and probe.get('v') == 2:
                parser = Path(__file__).resolve().parents[1] / 'tools/tb321fu-cpu27/protocol.py'
                perf[k]['paired'] = runpy.run_path(str(parser))['compare_pair'](probe)
    present = [s for s in primary if 'batteryMA' in s]
    app = None
    if early_repeat:
        parser = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27/protocol.py'
        app_protocol = runpy.run_path(str(parser))
        records = {row['compact']['t']: row for row in rows}
    if image.get('app') and (folder / 'app.jsonl').is_file():
        app = check_probe('app', folder / 'app.jsonl')
        sample = next((s for s in primary if s['t'] == app['t']), {})
        app['temperature_matches'] = sample.get('cpuMaxMC') == app['cpu_mc']
        if app.get('late'):
            late = app['late']
            app['temperature_matches'] &= any(s['t'] == late['t'] and
                                              s.get('cpuMaxMC') == late['cpu_mc'] for s in primary)
        if early_repeat and app['status'] not in ('thermal', 'snapshot'):
            matches = app_protocol['window_matches']
            app['temperature_matches'] &= matches(records, app['t'])
            if app.get('late'):
                app['temperature_matches'] &= matches(records, app['late']['t'], follow_up=True)
    if power_state:
        coverage = app_protocol['bind_power_state'](app, records)
    early_usage = image.get('app_usage320', False)
    usage_bound = (early_usage and len(records) == len(rows) and app_protocol['usage320_matches'](app, records))
    cv = None
    if image.get('cv') and (folder / 'cv.jsonl').is_file():
        cv = check_probe('cv', folder / 'cv.jsonl')
        if transfer:
            cv['temperature_matches'] = cv_transfer_matches(cv, rows)
    av = None
    if image.get('av') and (folder / 'av.jsonl').is_file():
        av = check_probe('av', folder / 'av.jsonl')
        av['temperature_matches'] = any(s['t'] == av['t'] and
                                        s.get('cpuMaxMC') == av['cpu_mc'] for s in primary)
        if av_hd:
            av['temperature_matches'] = av_hd_matches(av, rows)
    draw = None
    if image.get('draw') and (folder / 'draw.jsonl').is_file():
        draw = check_probe('draw', folder / 'draw.jsonl')
        draw['temperature_matches'] = any(s['t'] == draw['t'] and
                                          s.get('gpuMC') == draw['gpu_mc'] for s in primary)
    swdecode = None
    if image.get('swdecode') and (folder / 'swdecode.jsonl').is_file():
        swdecode = check_probe('swdecode', folder / 'swdecode.jsonl')
        swdecode['temperature_matches'] = any(s['t'] == swdecode['t'] and
                                              s.get('cpuMaxMC') == swdecode['cpu_mc'] for s in primary)
        if hd:
            swdecode['temperature_matches'] = swdecode_hd_matches(swdecode, rows)
    frame = None
    if image.get('frame') and (folder / 'frame.jsonl').is_file():
        frame = check_probe('frame', folder / 'frame.jsonl')
        frame['temperature_matches'] = any(s['t'] == frame['t'] and s.get('gpuMC') == frame['gpu_mc']
                                           and s.get('cpuMaxMC') == frame['cpu_mc'] for s in primary)
    good = (fresh and silent and metadata_ok and not alarms and (not image.get('early') or bool(early))
            and (sensors is None or sensors['complete'])
            and (not host_vm or fields['host_vm']['complete'] and not live['read_diagnostics'].get('host_vm_changed'))
            and (not host_sched or fields['host_sched']['complete'] and not changes)
            and (load is None or load['complete'] and not live['read_diagnostics'].get('cpu_history_invalid'))
            and (startup is None or startup['complete'] and not live['read_diagnostics'].get('startup_history_invalid'))
            and archives_ok
            and (not image.get('frame') or frame is not None and frame['ok'] and frame['temperature_matches']
                 and (not image.get('frame_progress') or complete_stream(live, 'frame')))
            and (not image.get('swdecode') or swdecode is not None and swdecode['ok']
                 and swdecode['temperature_matches'] and (not sw_progress or complete_swdecode_stream(live)))
            and (not image.get('draw') or draw is not None and draw['ok'] and
                 draw['temperature_matches'] and complete_stream(live, 'draw'))
            and (not image.get('av') or av is not None and av['ok'] and av['temperature_matches']
                 and (not image.get('vt_sequence') or complete_sequence(av)))
            and (not image.get('cv') or cv is not None and cv['ok'] and
                 (not transfer or cv['temperature_matches']))
            and (not image.get('app') or app is not None and app['ok'] and app['temperature_matches']
                 and (not image.get('app_media') or app['media']['status'] == 'ok')
                 and (not image.get('app_cpu_events') or coverage['complete'])
                 and (not early_usage or usage_bound))
            and (not image.get('video') or video is not None and video['ok']
                 and (not image.get('vt_fixture') or complete_fixture(video)))
            and (not image.get('perf') or len(perf) == 2 and complete_stream(live, 'gpu') and all(
                v['ok'] and v['temperature_matches'] for v in perf.values())))
    irq_app = app
    if image.get('app_usage291') and app is not None:
        # Reuse the exact v24 classification after validating the complete v25/v26 record.
        irq_app = dict(app, version=24)
        del irq_app['usage320' if early_usage else 'usage291']
    full = dict(trial=folder.name, image=image, capture_and_probes_ok=good, fresh=fresh,
                samples_s=[s['t'] for s in primary], missing_from_25_s=missing, metadata_ok=metadata_ok,
                early_s=early, missing_early_s=sorted(set(range(5, 30, 5)) - set(early)) if image.get('early') else None,
                present_pages=[m['data']['present_pages'] for m in (before, after)],
                faults=alarms, silent=silent, sampled_peaks=daily['sampled_peaks'],
                transport=live.get('transport', {}),
                **fields,
                **({'load': load} if load is not None else {}),
                **({'startup': startup} if startup is not None else {}),
                **archive_results,
                speed_min_pct=min(s['speedLimitPct'] for s in aux),
                cpu_at_least_95_s=[s['t'] for s in primary if s.get('cpuMaxMC', 0) >= 95000],
                power=pick(p, 'adsp batteryMC batteryMV batteryMA batteryMW online batteryPercent fwStatus'),
                current_range_ma=[min(s['batteryMA'] for s in present), max(s['batteryMA'] for s in present)]
                                 if present else None,
                wifi=wifi, bt=bt, audio=r['audio'], gpu=terminal['gpu'],
                display={**r['display'], **pick(p, 'fp16Latch fp16Submit latchAvgUs best32DeciHz'),
                         **pick(a, 'latchCallbacks dpuIrqs dpuHits vsyncSent panel_mHz')},
                touch={**pick(p, 'hidReady touchFrames'), **pick(a, 'hidSubmitted hidFailed hidReleases hidMulti'),
                       **r.get('touch', {})},
                services_unseen=[k for k, v in history.items() if v['first_seen_s'] is None],
                services_changed={k: v for k, v in history.items() if v['absent_after_seen_s'] or v['changed_s']},
                **({'app_power_state': coverage} if power_state else {}),
                **({'app_irq157': app_protocol['irq157_summary'](
                    irq_app, bound=bool(good and coverage['complete']))} if image.get('app_irq_observe157') else {}),
                **({'app_usage320': app_protocol['usage320_summary'](app, bound=bool(good and usage_bound)),
                    'app_usage320_samples': usage320_samples(app, rows)} if early_usage else
                   {'app_usage291': app_protocol['usage291_summary'](
                    app, bound=bool(good and coverage['complete']))} if image.get('app_usage291') else {}),
                video=video, perf=perf, app=app, cv=cv, av=av, draw=draw, swdecode=swdecode, frame=frame,
                **({'frame_memory_kib': frame_memory_kib} if frame_memory_kib else {}),
                diagnostics=live['read_diagnostics'])
    if not backlight_only:
        return full

    # Retain only counters from this verified boot. AUX5 and optional SNS
    # were bound to the corresponding SUM4 sample before aggregation.
    by_time = {s['t']: s for s in (sensors or {}).get('observations', [])}
    observations = []
    for point, companion, checked in zip(primary, aux, daily['text_samples'], strict=True):
        sensor = by_time.get(point['t'], {})
        observations.append(dict(
            **pick(point, 't sampleCount elapsedMs maxGapMs bl brightness blWrites panelOff asleep '
                          'pairClipped touchFrames fp16Latch'),
            timing_valid=checked['timing_valid'], panel_mHz=companion['panel_mHz'],
            alsReadError=sensor.get('read_errno'), alsEvents=sensor.get('counts', {}).get('als'),
            alsQueued=(sensor['queued'] & 1) if 'queued' in sensor else None))
    from tb321fu_ipados27_backlight import validate_projection
    projection = dict(schema=1, capture_and_probes_ok=full['capture_and_probes_ok'], observations=observations)
    validate_projection(projection)
    return projection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backlight-only', action='store_true',
                        help='Project the verified numeric backlight fields from one boot')
    parser.add_argument('trials', type=Path, nargs='+')
    args = parser.parse_args()
    if args.backlight_only:
        if len(args.trials) != 1:
            parser.error('Expected one boot for the backlight projection')
        try:
            result = summarize(args.trials[0], backlight_only=True)
        except (ValueError, OSError, LookupError, TypeError, AttributeError, OverflowError, RecursionError):
            parser.error('Unable to validate the backlight projection')
        print(json.dumps(result, indent=2))
        return int(not result['capture_and_probes_ok'])
    try:
        results = [summarize(t) for t in args.trials]
    except (ValueError, OSError, KeyError, TypeError) as e:
        parser.error(str(e))
    print(json.dumps(dict(trials=results, limits=(
        'Short timed boots. Missing observations are unknown. Radio counts include repeats. '
        'No claim about UI, pairing, sustained FPS, wall power or app stability.')), indent=2))
    return int(any(not r['capture_and_probes_ok'] for r in results))


if __name__ == '__main__':
    raise SystemExit(main())
