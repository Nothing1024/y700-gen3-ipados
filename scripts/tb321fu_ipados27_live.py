#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One timed live RAM test, from quiet Android back to quiet Android. No flashing or retries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import plistlib
from queue import Empty, SimpleQueue
import re
import runpy
import shutil
import socket
import struct
import subprocess
import sys
import time
import zlib

import tb321fu_usb_type as usb
import tb321fu_ipados27_load_history as cpu_history
import tb321fu_ipados27_startup_stats as boot_stats
import tb321fu_ipados27_governor_stats as gov_stats
import tb321fu_ipados27_thermal_peaks as peak_stats
import tb321fu_ipados27_idle_detail as idle_stats
import tb321fu_ipados27_thermal_runs as run_stats
import tb321fu_ipados27_bt_timing as bt_stats
import tb321fu_ipados27_gpu_fences as fence_stats
from tb321fu_ipados27_gate2 import (HD_ASSET_NAME, HD_HEVC_NAME, MAIN720_NAME, PLAIN377_NAME, av_fixtures,
                                   av_decoded_output_mode, hevc_main_report, verify_live_image)
from tb321fu_ipados27_native_metal import VARIANTS as METAL_VARIANTS
from tb321fu_ipados27_quiet import IdleTransition, verify_idle
from tb321fu_ipados27_sensor_stats import decode as decode_sensor_counts, summaries as sensor_summaries
from tb321fu_ipados27_video import parse_video, evaluate
from tb321fu_ipados27_compat import describe
from tb321fu_ipados27_daily import DECODER, sampled_peaks

HERE = Path(__file__).resolve().parent
records = runpy.run_path(str(HERE / 'observe-tb321fu-usb.py'))['records']
PORTS = dict(snapshot=43271, video=43272, cpu=43273, gpu=43274, app=43275, cv=43276, av=43277,
             draw=43278, early=43279, swdecode=43280, frame=43281)
PROBES = ('cpu', 'gpu', 'app', 'cv', 'av', 'draw', 'swdecode', 'frame')
STREAMS = ('gpu', 'draw')


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def _frame_comparison_ok(options, *, full_size, excludes):
    requires = ('frame', 'frame_progress', 'frame_deferred', 'frame_compact', 'frame_all',
                'frame_profile', 'frame_pair', 'frame_poll', 'frame_notify', 'muted_adsp')
    full = ('frame_full_res', 'frame_stripes', 'frame_single')
    return (type(options.get('seconds')) is int and options['seconds'] == 95 and
            options.get('metal_lab') == 'small' and all(options.get(k) is True for k in requires) and
            all(options.get(k, False) is full_size for k in full) and
            all(options.get(k, False) is False for k in excludes))


def frame_neon_mode(options, *, rows=False):
    """Validate v14 or the single-pass, original-size v15 row comparison."""
    enabled = options.get('frame_row_pair' if rows else 'frame_neon_pair', False)
    excludes = ('frame_color_pair', 'frame_neon_pair' if rows else 'frame_row_pair')
    require(type(enabled) is bool and
            (not enabled or _frame_comparison_ok(options, full_size=rows, excludes=excludes)),
            'Invalid same-frame NEON comparison mode')
    return enabled


def frame_pack_mode(options):
    """The paired packer serves v13 and v16..25. The final pair uses delayed output."""
    packed = options.get('frame_paired_pack', False)
    yuv_gpu = options.get('frame_yuv_gpu', False)
    prefetch = options.get('frame_nv12_prefetch', False)
    excludes = ('frame_color_pair', 'frame_neon_pair', 'frame_row_pair')
    require(type(prefetch) is bool and (not prefetch or yuv_gpu is True), 'Invalid NV12 prefetch mode')
    require(type(packed) is bool and type(yuv_gpu) is bool and (not yuv_gpu or packed) and
            (not packed or _frame_comparison_ok(options, full_size=True, excludes=excludes)),
            'Invalid paired packing or GPU YUV mode')
    local = options.get('frame_local', False)
    require(type(local) is bool, 'Invalid local frame setting')
    paced = options.get('frame_paced', False)
    require(type(paced) is bool and (not paced or local), 'Paced frames require local MP4s')
    deadlines = options.get('frame_deadlines', False)
    require(type(deadlines) is bool and (not deadlines or paced), 'Frame deadlines require paced local frames')
    motion = options.get('frame_motion', False)
    require(type(motion) is bool and (not motion or deadlines), 'Motion fixtures require frame deadlines')
    rows180 = options.get('frame_rows180', False)
    require(type(rows180) is bool and (not rows180 or motion), 'Four 180-row bands require motion fixtures')
    lead = options.get('frame_lead', False)
    reader_wake = options.get('frame_reader_wake', False)
    reorder = options.get('frame_reorder', False)
    linear = options.get('frame_linear_target', False)
    upload = options.get('frame_linear_upload', False)
    three = options.get('frame_three_stripes', False)
    asset_parts = options.get('frame_asset_parts', False)
    verified_read = options.get('frame_verified_read', False)
    first_step = options.get('frame_first_step', False)
    early_asset = options.get('frame_early_asset', False)
    require(type(early_asset) is bool and (not early_asset or first_step is True),
            'Early AVURLAsset requires first frame steps')
    require(type(first_step) is bool and (not first_step or verified_read is True),
            'First frame steps require the verified MP4 reader')
    require(type(verified_read) is bool and (not verified_read or asset_parts is True),
            'Verified MP4 input requires the full v29 reader audit')
    require(type(asset_parts) is bool and (not asset_parts or three is True),
            'Asset timing requires the three-stripe reader')
    require(type(three) is bool and (not three or upload is True),
            'Three 240-row stripes require the shared input and target')
    require(type(upload) is bool and (not upload or linear is True),
            'Shared input requires the shared render target')
    require(type(linear) is bool and (not linear or reorder is True),
            'Linear target requires the reordered MP4s')
    require(type(reorder) is bool and (not reorder or reader_wake is True), 'B pictures require the measured reader')
    require(type(reader_wake) is bool and (not reader_wake or lead is True), 'Reader wake timing requires HEVC preroll')
    require(type(lead) is bool and (not lead or rows180), 'HEVC preroll requires four 180-row bands')
    if local:
        conflicts = ('frame_yuv_gpu', 'frame_nv12_prefetch', 'av_local', 'av_marker_stats',
                     'vt_fixture', 'vt_sequence', 'video', 'video_software', 'video_negotiation', 'video_colors', 'video_pool_order', 'video_raster', 'video_layout', 'video_attrs',
                     'async_video', 'perf', 'cpu', 'gpu', 'app', 'cv', 'av', 'draw', 'swdecode',
                     'video_probe', 'perf_probe', 'app_probe', 'cv_probe', 'av_probe', 'draw_probe', 'swdecode_probe')
        require(packed and all(options.get(k, False) is False for k in conflicts),
                'Local MP4 frames require only the single 720p CPU color conversion pass')
    return packed, yuv_gpu


def governor_mode(options):
    active = options.get('governor_stats', False)
    required = ('early', 'muted_adsp', 'sensor_stats', 'load_stats', 'kernel_time',
                'startup_stats', 'host_vm', 'host_sched', 'host_sched_on_tick')
    require(type(active) is bool and (not active or (
            type(options.get('seconds')) is int and options['seconds'] == 95 and
            all(options.get(k) is True for k in required))), 'Invalid governor statistics mode')
    return active


def selected_histories(options):
    governor = governor_mode(options)
    peaks = options.get('thermal_peaks', False)
    require(type(peaks) is bool and (not peaks or governor), 'Invalid thermal peaks mode')
    idle = options.get('idle_detail', False)
    require(type(idle) is bool and (not idle or peaks), 'Invalid idle detail mode')
    pairs = options.get('idle_pairs', False)
    require(type(pairs) is bool and (not pairs or idle), 'Invalid adjacent idle sampling mode')
    runs = options.get('thermal_runs', False)
    require(type(runs) is bool and (not runs or idle), 'Invalid thermal runs mode')
    timing = options.get('bt_timing', False)
    require(type(timing) is bool and (not timing or runs), 'Invalid Bluetooth timing mode')
    accept = options.get('bt_accept', False)
    require(type(accept) is bool and (not accept or timing), 'Invalid Bluetooth queue timing mode')
    commit = options.get('bt_commit', False)
    require(type(commit) is bool and (not commit or accept), 'Invalid Bluetooth batch timing mode')
    fences = options.get('gpu_fences', False)
    require(type(fences) is bool and (not fences or commit), 'Invalid GPU progress status mode')
    votes = options.get('ddr_votes', False)
    require(type(votes) is bool and (not votes or (fences and pairs)), 'Invalid DDR vote mode')
    histories = {'governor': gov_stats.DDR if votes else gov_stats} if governor else {}
    if peaks:
        histories['thermal_peaks'] = peak_stats
    if idle:
        histories['idle_detail'] = idle_stats.IDL2 if pairs else idle_stats
    if runs:
        histories['thermal_runs'] = run_stats
    if timing:
        histories['bt_timing'] = bt_stats.BTT3 if commit else bt_stats.BTT2 if accept else bt_stats
    if fences:
        histories['gpu_fences'] = fence_stats
    return histories


def _require_histories(options, result):
    for name in selected_histories(options):
        require(result[name]['complete'] and not result['read_diagnostics'].get(name + '_history_invalid'),
                f'Missing or inconsistent {name} history')
    if options.get('ddr_votes'):
        require(result['governor']['ddr']['complete'] is True, 'Missing DDR vote observations')


def video_comparison_modes(options):
    """Validate exclusive synchronous first-image comparisons."""
    colors = options.get('video_colors', False)
    require(type(colors) is bool, 'Invalid video color comparison')
    pool_order = options.get('video_pool_order', False)
    require(type(pool_order) is bool and not (colors and pool_order), 'Invalid video pool order comparison')
    raster = options.get('video_raster', False)
    require(type(raster) is bool and (not raster or pool_order is True), 'Invalid timed video copy counters')
    layout = options.get('video_layout', False)
    attrs = options.get('video_attrs', False)
    require(type(attrs) is bool and (not attrs or layout is True), 'Invalid video attribute observation')
    require(type(layout) is bool and not (layout and (colors or pool_order or raster)),
            'Invalid video pool layout comparison')
    if colors or pool_order or layout:
        conflicts = ('video_negotiation', 'async_video', 'video_software', 'vt_fixture', 'vt_sequence',
                     'frame_local', 'av_local', 'cpu', 'gpu', 'perf', 'app', 'frame', 'av', 'draw', 'cv', 'swdecode',
                     'perf_probe', 'app_probe', 'cv_probe', 'av_probe', 'draw_probe', 'swdecode_probe', 'frame_probe')
        require(options.get('video') is True and options.get('muted_adsp') is True and
                type(options.get('seconds')) is int and options['seconds'] == 95 and
                not enabled_probes(options) and all(options.get(k, False) is False for k in conflicts),
                'Invalid muted video pool workload' if pool_order or layout else 'Invalid muted video color workload')
    return colors, pool_order


def video_negotiation_mode(options):
    enabled = options.get('video_negotiation', False)
    require(type(enabled) is bool, 'Invalid video negotiation setting')
    if enabled:
        conflicts = ('async_video', 'video_software', 'vt_fixture', 'vt_sequence', 'video_colors', 'video_pool_order', 'video_layout')
        require(options.get('video') is True and options.get('muted_adsp') is True and
                type(options.get('seconds')) is int and options['seconds'] == 95 and
                not enabled_probes(options) and all(options.get(k, False) is False for k in conflicts),
                'Invalid muted video negotiation workload')
    return enabled


def app_image_modes(options):
    """Validate v21 JPEG, v22 APNG and the v23-v26 APNG counter extensions."""
    jpeg420 = options.get('app_jpeg420', False)
    apng = options.get('app_apng', False)
    require(type(jpeg420) is bool and type(apng) is bool and not (jpeg420 and apng),
            'Invalid JPEG 4:2:0 or APNG option')
    cpu_events = options.get('app_cpu_events', False)
    require(type(cpu_events) is bool and (not cpu_events or apng), 'CPU event samples require the APNG suite')
    joint = options.get('app_irq_observe157', False)
    require(type(joint) is bool and (not joint or cpu_events) and
            'joint_q12' not in options and 'app_irq157' not in options,
            'Joint CPU observations require v23 and cannot be supplied by the image')
    usage = options.get('app_usage291', False)
    require(type(usage) is bool and (not usage or joint) and 'usage291' not in options,
            'Self CPU time comparison requires v24 and cannot be supplied by the image')
    early_usage = options.get('app_usage320', False)
    require(type(early_usage) is bool and (not early_usage or usage) and
            'usage320' not in options and 'app_usage320_samples' not in options,
            'Early self CPU time requires v25 and cannot be supplied by the image')
    if jpeg420 or apng:
        required = ('muted_adsp', 'app_media', 'app_suite', 'app_phases', 'app_mtu', 'app_text_steps',
                    'app_orientation', 'app_early_repeat', 'app_power_state')
        conflicts = ('app_pcm', 'app_rate', 'app_text_timing', 'app_planar', 'app_resume',
                     'app_image_pair', 'app_image_eager', 'app_heic_rgb', 'app_text_profile')
        require(all(options.get(k) is True for k in required) and
                all(options.get(k, False) is False for k in conflicts),
                'The app image probe requires the unmodified v16 power-state suite')
    return jpeg420, apng


def app_jpeg420_mode(options):
    return app_image_modes(options)[0]


def swdecode_pixels_mode(options):
    """Full-frame checks use plain parts (v8) or the pinned AVC precheck (v9–14)."""
    pixels = options.get('swdecode_pixels', False)
    asset_pixels = options.get('swdecode_asset_pixels', False)
    require(type(pixels) is bool and type(asset_pixels) is bool and not (pixels and asset_pixels),
            'Invalid per-frame RGB option')
    pixel_qos = options.get('swdecode_pixel_qos', False)
    pixel_user = options.get('swdecode_pixel_user', False)
    pixel_map = options.get('swdecode_pixel_map', False)
    pixel_hevc = options.get('swdecode_pixel_hevc', False)
    pixel_prep = options.get('swdecode_pixel_prep', False)
    require(type(pixel_qos) is bool and (not pixel_qos or asset_pixels),
            'Pixel QoS observations require the asset RGB check')
    require(type(pixel_user) is bool and (not pixel_user or pixel_qos),
            'User-initiated pixel check requires QoS observations')
    require(type(pixel_map) is bool and (not pixel_map or pixel_qos),
            'Per-frame CPU samples require pixel QoS observations')
    # v12 reverses only the two jobs. It keeps the v11 AVC allocation probe.
    require(type(pixel_hevc) is bool and (not pixel_hevc or (pixel_map and pixel_user)),
            'HEVC-first pixel checks require the user-initiated per-frame CPU mode')
    require(type(pixel_prep) is bool and (not pixel_prep or pixel_hevc),
            'Pixel preparation timings require HEVC-first pixel checks')
    # Disabled builds omit this extension entirely, including in archived options.
    if 'swdecode_sample420' in options:
        require(options['swdecode_sample420'] is True and pixel_prep,
                '420v sample verification requires the complete pixel preparation mode')
    if pixels or asset_pixels:
        required = ('neon', 'hd', 'progress', 'alloc', 'footprint', 'parts')
        conflicts = ('base_dispatch', 'hevc_first', 'local_url', 'cost', 'cores', 'color', 'spans')
        require(options.get('swdecode_early_asset', False) is asset_pixels
                and all(options.get('swdecode_' + k) is True for k in required)
                and all(options.get('swdecode_' + k, False) is False for k in conflicts)
                and all(options.get(k, False) is False for k in ('av_local', 'frame_local', 'vt_sequence', 'vt_fixture')),
                'Per-frame RGB mode does not match 1080p parts and asset selection')
    return pixels or asset_pixels


def av_eligibility_mode(options):
    """Keep AV v15-v22 options bound to v14. Decoded outputs do not submit directly."""
    if av_decoded_output_mode(options):
        return False
    if 'av_format305' in options:
        require(options['av_format305'] is True and options.get('av_sync271') is True,
                'AV format counters require synchronization counts')
    if 'av_sync271' in options:
        require(options['av_sync271'] is True and options.get('av_record227') is True and
                options.get('av_hevc_main_lab') is True,
                'AV direct-sync observation requires the callback record and HEVC Main lab')
    if 'av_record227' in options:
        require(options['av_record227'] is True and options.get('av_port227') is True,
                'AV callback record requires the callback port')
    if 'av_port227' in options:
        require(options['av_port227'] is True and options.get('av_async215') is True,
                'AV callback port requires asynchronous submission')
    if 'av_async215' in options:
        require(options['av_async215'] is True and options.get('av_wait215') is True,
                'AV asynchronous submission requires the explicit wait')
    if 'av_wait215' in options:
        require(options['av_wait215'] is True and options.get('av_surface185') is True,
                'AV wait requires the surface request')
    if 'av_surface185' in options:
        require(options['av_surface185'] is True and options.get('av_main720') is True,
                'AV surface observation requires Main 720p')
    if 'av_main720' in options:
        require(options['av_main720'] is True and options.get('av_eligibility') is True,
                'HEVC Main 720p requires the eligibility observation')
    if 'av_hevc_main_lab' in options:
        require(options['av_hevc_main_lab'] is True and options.get('av_eligibility') is True,
                'HEVC Main lab requires the v14 eligibility observation')
    if 'av_eligibility' not in options:
        return False
    require(options['av_eligibility'] is True and options.get('av_shared') is True,
            'HEVC playback eligibility requires the shared pool observation')
    return True


def unique_capture_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Repeated field in capture metadata')
    return result


def config(image):
    digest = verify_live_image(image)
    report = json.loads(image.with_name(image.name[:-9] + '_report.json').read_bytes(),
                        object_pairs_hook=unique_capture_fields)
    args = report['variants']['live']['kernel_args'].split()
    require(set(report['variants']) == {'live'} and {'tb-g2=2', 'tb-live=1', 'tb-fb=3'} <= set(args),
            'Require timed live-only telemetry image')
    require('wifi-bin/tb321fu-telemetry27' in report['addon_files'], 'No telemetry reader')
    early = report.get('early_telemetry', False)
    require(type(early) is bool, 'Invalid startup telemetry setting')
    require(report['audio_workers_disabled'] is True and 'audio=1' not in args,
            'Unattended captures require --muted or --quiet')
    require(not any(k.startswith(('audio-', 'tb-ws=1', 'data-reset=', 'tb321fu-gate1-hold')) for k in args),
            'Unexpected override')
    reset = next((i.split('=')[1] for i in args if i.startswith('autoreset=')), None)
    require(reset is not None, 'Missing autoreset duration')
    seconds = int(reset)
    sensors = report.get('sensor_stats', False)
    require(sensors is ('tb-sn=1' in args) and (not sensors or
            (seconds == 95 and report.get('muted_adsp') is True and
             {'audio=0', 'adsp=2', 'battery=1'} <= set(args))), 'Invalid sensor counts mode')
    load = report.get('load_stats', False)
    require(load is ('tb-ld=1' in args) and (not load or (sensors and early)),
            'Invalid CPU history mode')
    kernel_time = report.get('kernel_time', False)
    require(type(kernel_time) is bool and (not kernel_time or load) and
            [k for k in args if k.partition('=')[0] == 'tb-kt'] == (['tb-kt=1'] if kernel_time else []),
            'Invalid kernel task mode')
    startup = report.get('startup_stats', False)
    require(type(startup) is bool and (not startup or kernel_time) and
            [k for k in args if k.partition('=')[0] == 'tb-su'] == (['tb-su=1'] if startup else []),
            'Invalid startup counters mode')
    host_vm = report.get('host_vm', False)
    require(type(host_vm) is bool and (not host_vm or startup),
            'Invalid user-space Mach host statistics mode')
    host_sched = report.get('host_sched', False)
    require(type(host_sched) is bool and (not host_sched or host_vm),
            'Invalid processor-set statistics mode')
    on_tick = report.get('host_sched_on_tick', False)
    require(type(on_tick) is bool and (not on_tick or host_sched),
            'Invalid processor-set sampling mode')
    histories = selected_histories(dict(report, early=early, seconds=seconds))
    if 'gpu_fences' in histories:
        required = ('autoreset=95', 'tb-live=1', 'tb-g2=2', 'tb-fb=3', 'audio=0', 'adsp=2',
                    'battery=1', 'tb-sn=1', 'tb-ld=1', 'tb-kt=1', 'tb-su=1')
        keys = {k.partition('=')[0] for k in required}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'GPU progress status requires the exact muted 95s CPU2 configuration')
    for key, name in (('tb-go', 'governor'), ('tb-tp', 'thermal_peaks'), ('tb-gi', 'idle_detail'),
                      ('tb-th', 'thermal_runs'), ('tb-bm', 'bt_timing'), ('tb-fn', 'gpu_fences')):
        value = '1'
        if name == 'governor' and report.get('ddr_votes'):
            value = '2'
        elif name == 'idle_detail' and report.get('idle_pairs'):
            value = '2'
        elif name == 'bt_timing' and report.get('bt_accept'):
            value = '3' if report.get('bt_commit') else '2'
        require([k for k in args if k.partition('=')[0] == key] == ([key+'='+value] if name in histories else []),
                f'Invalid {name} argument')
    cpu, gpu, app, cv, av, draw, swdecode, frame, video = (
        f'wifi-bin/tb321fu-{k}27' in report['addon_files'] for k in (*PROBES, 'video'))
    require(cpu == gpu and sum((video, cpu, app or cv, av, draw, swdecode, frame)) <= 1
            and (seconds >= 90 or not (cpu or app or cv)), 'Invalid timed probe job set')
    cv_surface = report.get('cv_surface', False)
    transfer = report.get('cv_transfer', False)
    require(type(transfer) is bool and (not transfer or (
            cv and not app and cv_surface is False and seconds == 95 and report.get('muted_adsp') is True and
            {'audio=0', 'adsp=2', 'battery=1'} <= set(args))), 'Invalid CV pixel transfer mode')
    require(cv_surface is ('tb-sf=1' in args) and (not cv_surface or
            (cv and not app and seconds == 95 and report.get('muted_adsp') is True and
             {'audio=0', 'adsp=2', 'battery=1'} <= set(args))), 'Invalid CV self-observation mode')
    require(report.get('swdecode_probe', False) is swdecode and (not swdecode or seconds == 95),
            'Invalid standalone software decoder')
    require(report.get('frame_probe', False) is frame and
            (not frame or seconds == 95 and report.get('metal_lab') == 'small'),
            'Invalid software decoding and Metal combination')
    progress = report.get('frame_progress', False)
    require(type(progress) is bool and (not progress or frame), 'Invalid frame progress mode')
    deferred = report.get('frame_deferred', False)
    require(type(deferred) is bool and (not deferred or progress), 'Invalid deferred rendering mode')
    compact = report.get('frame_compact', False)
    require(type(compact) is bool and (not compact or deferred), 'Invalid row conversion mode')
    all_frames = report.get('frame_all', False)
    require(type(all_frames) is bool and (not all_frames or compact), 'Invalid full sequence rendering mode')
    frame_profile = report.get('frame_profile', False)
    require(type(frame_profile) is bool and (not frame_profile or
            (all_frames and report.get('muted_adsp') is True and 'audio=0' in args)),
            'Invalid frame timing comparison')
    frame_pair = report.get('frame_pair', False)
    require(type(frame_pair) is bool and (not frame_pair or frame_profile), 'Invalid paired rendering mode')
    frame_poll = report.get('frame_poll', False)
    require(type(frame_poll) is bool and (not frame_poll or frame_pair), 'Invalid status polling comparison')
    frame_notify = report.get('frame_notify', False)
    require(type(frame_notify) is bool and (not frame_notify or frame_poll), 'Invalid Metal notification mode')
    color_pair = report.get('frame_color_pair', False)
    require(type(color_pair) is bool and (not color_pair or frame_notify), 'Invalid color comparison mode')
    full_res = report.get('frame_full_res', False)
    require(type(full_res) is bool and (not full_res or (frame_notify and not color_pair)),
            'Invalid original-size frame mode')
    stripes = report.get('frame_stripes', False)
    require(type(stripes) is bool and (not stripes or full_res), 'Invalid striped frame mode')
    single = report.get('frame_single', False)
    require(type(single) is bool and (not single or stripes), 'Invalid single-pass frame mode')
    comparison = dict(report, frame=frame, seconds=seconds)
    neon_pair = frame_neon_mode(comparison)
    row_pair = frame_neon_mode(comparison, rows=True)
    paired_pack, yuv_gpu = frame_pack_mode(comparison)
    frame_local = comparison.get('frame_local', False)
    frame_motion = comparison.get('frame_motion', False)
    if frame_local:
        required = ('autoreset=95', 'audio=0', 'adsp=2', 'battery=1')
        keys = {k.partition('=')[0] for k in required}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'Local MP4 frames require the muted 95s configuration')
    media = report.get('app_media', False)
    require(type(media) is bool and (not media or app), 'Invalid app media-list request')
    suite = report.get('app_suite', False)
    require(type(suite) is bool and (not suite or (app and media and not cv and seconds == 95
            and report.get('muted_adsp') is True and 'audio=0' in args)), 'Invalid app suite mode')
    phases = report.get('app_phases', False)
    require(type(phases) is bool and (not phases or suite), 'Invalid app phase timing mode')
    mtu = report.get('app_mtu', False)
    require(type(mtu) is bool and (not mtu or phases), 'Invalid MTU readback mode')
    text_steps = report.get('app_text_steps', False)
    require(type(text_steps) is bool and (not text_steps or mtu), 'Invalid CoreText step mode')
    pcm = report.get('app_pcm', False)
    require(type(pcm) is bool and (not pcm or text_steps), 'Invalid in-memory PCM mode')
    rate = report.get('app_rate', False)
    require(type(rate) is bool and (not rate or pcm), 'Invalid in-memory sample rate mode')
    text_timing = report.get('app_text_timing', False)
    require(type(text_timing) is bool and (not text_timing or rate), 'Invalid CoreText timing mode')
    planar = report.get('app_planar', False)
    require(type(planar) is bool and (not planar or text_timing), 'Invalid in-memory planar PCM mode')
    resume = report.get('app_resume', False)
    require(type(resume) is bool and (not resume or planar), 'Invalid PCM resumption mode')
    orientation = report.get('app_orientation', False)
    early_repeat = report.get('app_early_repeat', False)
    power_state = report.get('app_power_state', False)
    image_pair = report.get('app_image_pair', False)
    image_eager = report.get('app_image_eager', False)
    text_profile = report.get('app_text_profile', False)
    jpeg420, apng = app_image_modes(report)
    if jpeg420 or apng:
        required = ('autoreset=95', 'audio=0', 'adsp=2', 'battery=1')
        keys = {k.partition('=')[0] for k in required}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'The app image probe requires the muted 95s configuration')
    heic_rgb = report.get('app_heic_rgb', False)
    require(type(heic_rgb) is bool and (not heic_rgb or
            (image_pair is True and image_eager is False and text_profile is False)),
            'RGB HEIC requires the image pair without eager creation or text profiling')
    require(type(text_profile) is bool and (not text_profile or
            (power_state is True and image_pair is False and image_eager is False)),
            'Text profiling requires the unmodified v16 power-state suite')
    require(type(image_eager) is bool and (not image_eager or image_pair is True),
            'Immediate HEIC mode requires the image pair')
    require(type(image_pair) is bool and (not image_pair or power_state is True),
            'Image pair requires the power state suite')
    require(type(power_state) is bool and (not power_state or early_repeat is True),
            'System power state requires the early path observation')
    require(type(early_repeat) is bool and (not early_repeat or orientation is True),
            'Early path observation requires the thumbnail suite')
    require(type(orientation) is bool and (not orientation or (text_steps and not pcm)),
            'Invalid ImageIO thumbnail orientation mode')
    hd = report.get('swdecode_hd', False)
    sw_progress = report.get('swdecode_progress', False)
    sw_alloc = report.get('swdecode_alloc', False)
    sw_footprint = report.get('swdecode_footprint', False)
    sw_base_dispatch = report.get('swdecode_base_dispatch', False)
    sw_hevc_first = report.get('swdecode_hevc_first', False)
    sw_parts = report.get('swdecode_parts', False)
    sw_asset = report.get('swdecode_early_asset', False)
    sw_url = report.get('swdecode_local_url', False)
    sw_cost = report.get('swdecode_cost', False)
    sw_cores = report.get('swdecode_cores', False)
    sw_color = report.get('swdecode_color', False)
    sw_spans = report.get('swdecode_spans', False)
    sw_pixels = swdecode_pixels_mode(report)
    require(type(sw_spans) is bool and (not sw_spans or sw_color is True),
            'Invalid decoder color timing option')
    require(type(sw_color) is bool and (not sw_color or sw_cores is True),
            'Invalid decoder color verification option')
    if sw_color or sw_pixels:
        required = ('autoreset=95', 'audio=0', 'adsp=2', 'battery=1')
        keys = {k.partition('=')[0] for k in required}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'Software RGBA checks require the muted 95s configuration')
    require(type(sw_cores) is bool and (not sw_cores or sw_cost is True),
            'Invalid decoder CPU sampling option')
    require(type(sw_cost) is bool and (not sw_cost or sw_asset is True),
            'Invalid decoder cost selection')
    require(type(sw_url) is bool and (not sw_url or (sw_parts is True and sw_asset is False)),
            'Invalid local AVC URL selection')
    require(type(sw_asset) is bool and (not sw_asset or sw_parts is True),
            'Invalid 1080p AVC early asset selection')
    require(type(sw_parts) is bool and (not sw_parts or
            (sw_footprint is True and sw_base_dispatch is False and sw_hevc_first is False)),
            'Invalid first AVC packet phase mode')
    require(type(sw_hevc_first) is bool and (not sw_hevc_first or
            sw_footprint is True and sw_base_dispatch is False), 'Invalid HEVC order control')
    require(type(sw_base_dispatch) is bool and (not sw_base_dispatch or sw_footprint is True),
            'Base dispatch requires self memory observations')
    require(type(sw_footprint) is bool and (not sw_footprint or sw_alloc is True),
            'Footprint requires first buffer observation')
    require(type(sw_alloc) is bool and (not sw_alloc or sw_progress is True),
            'Buffer observation requires software decoder progress')
    require(type(sw_progress) is bool and (not sw_progress or hd is True),
            'Software decoder progress requires the 1080p job')
    require(type(hd) is bool and (not hd or (
            swdecode and report.get('swdecode_neon') is True and seconds == 95 and
            report.get('muted_adsp') is True and {'audio=0', 'adsp=2', 'battery=1'} <= set(args))),
            'Invalid 1080p software decoder mode')
    neon = report.get('swdecode_neon', False)
    require(type(neon) is bool and (not neon or swdecode), 'Invalid ARM NEON decoder selection')
    draw_no_vsc = report.get('draw_no_vsc', False)
    draw_offline = report.get('draw_offline', False)
    triple = report.get('draw_triple', False)
    require(type(triple) is bool and (not triple or (draw_offline and not draw_no_vsc)),
            'Invalid triple draw mode')
    require(report.get('draw_probe', False) is draw and (not draw or seconds == 95)
            and all(type(f) is bool and (draw or not f) for f in (draw_no_vsc, draw_offline)),
            'Invalid Metal draw probe')
    require(report.get('av_probe', False) is av and
            (not av or (seconds == 95 and 'tb321fu-iris33=1' in args)), 'Invalid AVFoundation probe')
    av_hd = report.get('av_hd', False)
    av_hd_hevc = report.get('av_hd_hevc', False)
    av_delivery = report.get('av_delivery', False)
    av_idr = report.get('av_idr', False)
    av_handoff = report.get('av_handoff', False)
    av_shared = report.get('av_shared', False)
    av_eligibility = av_eligibility_mode(report)
    av_main720 = report.get('av_main720', False)
    av_surface185 = report.get('av_surface185', False)
    av_wait215 = report.get('av_wait215', False)
    av_async215 = report.get('av_async215', False)
    av_port227 = report.get('av_port227', False)
    av_record227 = report.get('av_record227', False)
    av_sync271 = report.get('av_sync271', False)
    av_format305 = report.get('av_format305', False)
    av_reader329 = report.get('av_reader329', False)
    av_plain377 = report.get('av_plain377', False)
    av_native389 = report.get('av_native389', False)
    av_error399 = report.get('av_error399', False)
    av_player349 = report.get('av_player349', False)
    av_hevc_main_lab = hevc_main_report(report)
    require(type(av_shared) is bool and (not av_shared or av_handoff is True),
            'Invalid HEVC shared pool mode')
    require(type(av_handoff) is bool and (not av_handoff or av_idr is True),
            'Invalid HEVC IDR handoff mode')
    if av_handoff:
        required = ('autoreset=95', 'audio=0', 'adsp=2', 'battery=1', 'tb321fu-iris33=1')
        keys = {k.partition('=')[0] for k in required}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'HEVC IDR handoff requires the muted 95s Iris configuration')
    require(type(av_idr) is bool and (not av_idr or (av_hd_hevc is True and av_delivery is False)),
            'Invalid HEVC IDR mode')
    require(type(av_delivery) is bool and (not av_delivery or av_hd_hevc is True),
            'Invalid HEVC delivery mode')
    require(type(av_hd_hevc) is bool and (not av_hd_hevc or av_hd is True),
            'Invalid HEVC reader mode')
    av_local = report.get('av_local', False)
    av_marker_stats = report.get('av_marker_stats', False)
    sequence = report.get('vt_sequence', False)
    require(sequence is ('tb-vf=2' in args) and (not sequence or
            (av and av_local and av_marker_stats and seconds == 95 and
             {'vt-direct=2', 'tb321fu-iris33=1', 'audio=0'} <= set(args))),
            'Invalid Iris sequence request')
    require(type(av_marker_stats) is bool and (not av_marker_stats or av_local), 'Invalid AV marker stats')
    require(type(av_hd) is bool and (not av_hd or
            (av and av_local is True and av_marker_stats is False and sequence is False and
             not (sw_asset or sw_url or frame_local or frame_motion or video or cpu or app or cv or draw or swdecode or frame)
             and report.get('muted_adsp') is True and {'audio=0', 'adsp=2', 'battery=1'} <= set(args)
             and not any(a.partition('=')[0] in ('tb-vf', 'vt-direct') for a in args))),
            'Invalid HD AVFoundation reader mode')
    staged_clips = sorted(name for name in report['addon_files']
                          if name.startswith('wifi-bin/tb321fu-av27-') or
                          ((av_hd or sw_asset or sw_url or sw_pixels) and name.lower().endswith('.mp4')) or
                          (frame_local and (frame_motion or name.startswith('wifi-bin/')) and
                           name.lower().endswith('.mp4')))
    if av_hd:
        clip = MAIN720_NAME if av_main720 or av_reader329 or av_player349 else HD_HEVC_NAME if av_hd_hevc else HD_ASSET_NAME
        expected_clips = ['wifi-bin/' + clip]
        if av_plain377:
            expected_clips.append('wifi-bin/' + PLAIN377_NAME)
    elif sw_asset or sw_url:
        require(not (av_local or frame_local), 'Conflicting AVC asset modes')
        expected_clips = ['wifi-bin/' + HD_ASSET_NAME]
    elif frame_motion:
        source = 'reorder.py' if comparison.get('frame_reorder') else 'motion.py'
        pins = runpy.run_path(str(HERE.parent / 'tools/tb321fu-frame27' / source))['INPUTS']
        expected_clips = [f'wifi-bin/tb321fu-av27-{codec}-{digest[:16]}.mp4'
                          for codec, (_, digest, *_) in enumerate(pins, 264)]
        require(len(expected_clips) == 2, 'Invalid motion fixture count')
    else:
        expected_clips = sorted('wifi-bin/' + k for k in av_fixtures()) if av_local or frame_local else []
    require(type(av_local) is bool and (av or not av_local) and staged_clips == expected_clips,
            'Invalid local AV media')
    async_video = report.get('async_video', False)
    require(type(async_video) is bool and (video or not async_video), 'Invalid video submission mode')
    video_software = report.get('video_software', False)
    vt_fixture = report.get('vt_fixture', False)
    require(vt_fixture is ('tb-vf=1' in args) and (not vt_fixture or
            (video and seconds == 95 and not async_video and not video_software and
             {'vt-direct=2', 'tb321fu-iris33=1', 'audio=0'} <= set(args))),
            'Invalid Iris fixture request')
    require(type(video_software) is bool and (not video_software or
            (video and seconds == 95 and not async_video and 'tb321fu-iris33=1' in args)),
            'Invalid software video comparison')
    video_options = dict(report, video=video, seconds=seconds)
    colors, pool_order = video_comparison_modes(video_options)
    negotiation = video_negotiation_mode(video_options)
    if negotiation or colors or pool_order or report.get('video_layout'):
        required = ('autoreset=95', 'audio=0', 'adsp=2', 'battery=1', 'tb321fu-iris33=1')
        keys = {k.partition('=')[0] for k in required} | {'vt-direct', 'tb-vf'}
        require(sorted(k for k in args if k.partition('=')[0] in keys) == sorted(required),
                'Video negotiation requires the original muted 95s Iris configuration')
    cpu_qos = report.get('cpu_qos', False)
    require(type(cpu_qos) is bool and (cpu or not cpu_qos), 'Invalid CPU comparison mode')
    gpu_callback = report.get('gpu_callback')
    require(gpu_callback is None or (type(gpu_callback) is bool and (gpu or not gpu_callback)),
            'Invalid GPU completion mode')
    gpu_copy = report.get('gpu_copy', False)
    supervise = report.get('gpu_supervise', False)
    gpu_submit = report.get('gpu_submit', 'default')
    gpu_no_ubwc = report.get('gpu_no_ubwc', False)
    gpu_no_vsc = report.get('gpu_no_vsc', False)
    require(type(gpu_no_vsc) is bool and (not gpu_no_vsc or (gpu and not gpu_callback
            and not gpu_copy and not supervise and not gpu_no_ubwc and gpu_submit == 'default')),
            'Invalid GPU visibility mode')
    require(type(gpu_no_ubwc) is bool and (not gpu_no_ubwc or (gpu and not gpu_callback
            and not gpu_copy and not supervise and gpu_submit == 'default')), 'Invalid GPU texture mode')
    require(type(supervise) is bool and (not supervise or
            (gpu and not gpu_copy and not gpu_callback and gpu_submit == 'default')),
            'Invalid GPU supervision mode')
    require(type(gpu_copy) is bool and (not gpu_copy or (gpu and not gpu_callback)) and
            (gpu_submit == 'default' or (gpu and gpu_submit in ('inline', 'gcd'))),
            'Invalid GPU workload or submission mode')
    metal_lab = report.get('metal_lab')
    require(metal_lab is None or (metal_lab in METAL_VARIANTS and seconds == 95
            and not any((gpu_copy, supervise, gpu_no_ubwc, gpu_no_vsc, gpu_callback, cpu_qos, draw_no_vsc))
            and gpu_submit == 'default' and re.fullmatch('[0-9a-f]{64}', report.get('metal_executable_sha256', ''))),
            'Invalid timed driver comparison')
    return dict(image_sha256=digest, kernel_sha256=report['kernel_sha256'], seconds=seconds,
                **({'cv_surface': True} if cv_surface else {}),
                **({'swdecode_hd': True} if hd else {}),
                **({'swdecode_progress': True} if sw_progress else {}),
                **({'swdecode_alloc': True} if sw_alloc else {}),
                **({'swdecode_footprint': True} if sw_footprint else {}),
                **({'swdecode_base_dispatch': True} if sw_base_dispatch else {}),
                **({'swdecode_hevc_first': True} if sw_hevc_first else {}),
                **({'swdecode_local_url': True} if sw_url else {}),
                **({'swdecode_early_asset': True} if sw_asset else {}),
                **({'swdecode_cost': True} if sw_cost else {}),
                **({'swdecode_cores': True} if sw_cores else {}),
                **({'swdecode_color': True} if sw_color else {}),
                **({'swdecode_spans': True} if sw_spans else {}),
                **({'swdecode_pixels': True} if sw_pixels and not sw_asset else {}),
                **({'swdecode_asset_pixels': True} if sw_pixels and sw_asset else {}),
                **({'swdecode_pixel_qos': True} if report.get('swdecode_pixel_qos') else {}),
                **({'swdecode_pixel_user': True} if report.get('swdecode_pixel_user') else {}),
                **({'swdecode_pixel_map': True} if report.get('swdecode_pixel_map') else {}),
                **({'swdecode_pixel_hevc': True} if report.get('swdecode_pixel_hevc') else {}),
                **({'swdecode_pixel_prep': True} if report.get('swdecode_pixel_prep') else {}),
                **({'swdecode_sample420': True} if report.get('swdecode_sample420') else {}),
                **({'swdecode_parts': True} if sw_parts else {}),
                **({'cv_transfer': True} if transfer else {}),
                **({'vt_fixture': True} if vt_fixture else {}),
                **({'video_negotiation': True} if negotiation else {}),
                **({'video_colors': True} if colors else {}),
                **({'video_layout': True} if report.get('video_layout') else {}),
                **({'video_attrs': True} if report.get('video_attrs') else {}),
                **({'video_pool_order': True} if pool_order else {}),
                **({'video_raster': True} if report.get('video_raster') else {}),
                **({'vt_sequence': True} if sequence else {}),
                **({'frame_progress': True} if progress else {}),
                **({'frame_deferred': True} if deferred else {}),
                **({'frame_compact': True} if compact else {}),
                **({'frame_all': True} if all_frames else {}),
                **({'frame_profile': True} if frame_profile else {}),
                **({'frame_pair': True} if frame_pair else {}),
                **({'frame_poll': True} if frame_poll else {}),
                **({'frame_notify': True} if frame_notify else {}),
                **({'frame_color_pair': True} if color_pair else {}),
                **({'frame_neon_pair': True} if neon_pair else {}),
                **({'frame_row_pair': True} if row_pair else {}),
                **({'frame_paired_pack': True} if paired_pack else {}),
                **({'frame_yuv_gpu': True} if yuv_gpu else {}),
                **({'frame_nv12_prefetch': True} if comparison.get('frame_nv12_prefetch') else {}),
                **({'frame_full_res': True} if full_res else {}),
                **({'frame_stripes': True} if stripes else {}),
                **({'frame_single': True} if single else {}),
                **({'frame_local': True} if frame_local else {}),
                **({'frame_paced': True} if comparison.get('frame_paced') else {}),
                **({'frame_deadlines': True} if comparison.get('frame_deadlines') else {}),
                **({'frame_motion': True} if frame_motion else {}),
                **({'frame_rows180': True} if comparison.get('frame_rows180') else {}),
                **({'frame_lead': True} if comparison.get('frame_lead') else {}),
                **({'frame_reader_wake': True} if comparison.get('frame_reader_wake') else {}),
                **({'frame_reorder': True} if comparison.get('frame_reorder') else {}),
                **({'frame_three_stripes': True} if comparison.get('frame_three_stripes') else {}),
                **({'frame_early_asset': True} if comparison.get('frame_early_asset') else {}),
                **({'frame_first_step': True} if comparison.get('frame_first_step') else {}),
                **({'frame_verified_read': True} if comparison.get('frame_verified_read') else {}),
                **({'frame_asset_parts': True} if comparison.get('frame_asset_parts') else {}),
                **({'frame_linear_upload': True} if comparison.get('frame_linear_upload') else {}),
                **({'frame_linear_target': True} if comparison.get('frame_linear_target') else {}),
                **({'edge_phase': True} if 'tb-ep=1' in args else {}),
                **({'app_media': True} if media else {}),
                **({'app_suite': True} if suite else {}),
                **({'sensor_stats': True} if sensors else {}),
                **({'app_phases': True} if phases else {}),
                **({'app_mtu': True} if mtu else {}),
                **({'app_text_steps': True} if text_steps else {}),
                **({'app_pcm': True} if pcm else {}),
                **({'app_rate': True} if rate else {}),
                **({'app_text_timing': True} if text_timing else {}),
                **({'app_planar': True} if planar else {}),
                **({'app_resume': True} if resume else {}),
                **({'app_orientation': True} if orientation else {}),
                **({'app_early_repeat': True} if early_repeat else {}),
                **({'app_power_state': True} if power_state else {}),
                **({'app_image_pair': True} if image_pair else {}),
                **({'app_jpeg420': True} if jpeg420 else {}),
                **({'app_apng': True} if apng else {}),
                **({'app_cpu_events': True} if report.get('app_cpu_events') else {}),
                **({'app_irq_observe157': True} if report.get('app_irq_observe157') else {}),
                **({'app_usage291': True} if report.get('app_usage291') else {}),
                **({'app_usage320': True} if report.get('app_usage320') else {}),
                **({'app_heic_rgb': True} if heic_rgb else {}),
                **({'app_image_eager': True} if image_eager else {}),
                **({'app_text_profile': True} if text_profile else {}),
                **({'load_stats': True} if load else {}),
                **({'kernel_time': True} if kernel_time else {}),
                **({'startup_stats': True} if startup else {}),
                **({'host_vm': True} if host_vm else {}),
                **({'host_sched': True} if host_sched else {}),
                **({'host_sched_on_tick': True} if on_tick else {}),
                **({'governor_stats': True} if 'governor' in histories else {}),
                **({'ddr_votes': True} if report.get('ddr_votes') else {}),
                **({'thermal_peaks': True} if 'thermal_peaks' in histories else {}),
                **({'idle_detail': True} if 'idle_detail' in histories else {}),
                **({'idle_pairs': True} if report.get('idle_pairs') else {}),
                **({'thermal_runs': True} if 'thermal_runs' in histories else {}),
                **({'bt_timing': True} if 'bt_timing' in histories else {}),
                **({'bt_accept': True} if report.get('bt_accept') else {}),
                **({'bt_commit': True} if report.get('bt_commit') else {}),
                **({'gpu_fences': True} if 'gpu_fences' in histories else {}),
                video=video, perf=cpu, app=app, cv=cv, av=av, frame=frame, async_video=async_video,
                video_software=video_software, swdecode=swdecode, swdecode_neon=neon, av_local=av_local,
                av_marker_stats=av_marker_stats, **({'av_hd': True} if av_hd else {}),
                **({'av_hd_hevc': True} if av_hd_hevc else {}),
                **({'av_delivery': True} if av_delivery else {}),
                **({'av_idr': True} if av_idr else {}),
                **({'av_handoff': True} if av_handoff else {}),
                **({'av_shared': True} if av_shared else {}),
                **({'av_eligibility': True} if av_eligibility else {}),
                **({'av_main720': True} if av_main720 else {}),
                **({'av_surface185': True} if av_surface185 else {}),
                **({'av_wait215': True} if av_wait215 else {}),
                **({'av_async215': True} if av_async215 else {}),
                **({'av_port227': True} if av_port227 else {}),
                **({'av_record227': True} if av_record227 else {}),
                **({'av_sync271': True} if av_sync271 else {}),
                **({'av_format305': True} if av_format305 else {}),
                **({'av_reader329': True} if av_reader329 else {}),
                **({'av_plain377': True} if av_plain377 else {}),
                **({'av_native389': True} if av_native389 else {}),
                **({'av_error399': True} if av_error399 else {}),
                **({'av_player349': True} if av_player349 else {}),
                **({'av_hevc_main_lab': True} if av_hevc_main_lab else {}),
                draw=draw, draw_no_vsc=draw_no_vsc if draw else None, early=early,
                draw_offline=draw_offline if draw else None, draw_triple=triple if draw else None,
                cpu_qos=cpu_qos if cpu else None,
                gpu_callback=gpu_callback if gpu else None,
                gpu_copy=gpu_copy if gpu else None, gpu_submit=gpu_submit if gpu else None,
                gpu_supervise=supervise if gpu else None,
                gpu_no_ubwc=gpu_no_ubwc if gpu else None,
                gpu_no_vsc=gpu_no_vsc if gpu else None,
                metal_lab=metal_lab, metal_sha256=report.get('metal_executable_sha256'),
                cap2700='tb321fu-cpufreq-cap=2700' in args,
                **({'cap2500': True} if 'tb321fu-cpufreq-cap=2500' in args else {}),
                muted_adsp=report.get('muted_adsp', False), vb='tb-vb=1' in args,
                multicore_cooling='tb-mc-cool=1' in args, rssi_bounds='tb-rssi=1' in args,
                cache_pacing='tb-wc=1' in args, repeat_retry='tb-rr=1' in args)


class FrameProgress:
    """Render validated milestones on the host, independently of the final result."""
    def __init__(self, options, kind='frame'):
        require(kind in ('frame', 'swdecode'), 'Unknown progress kind')
        self.kind = kind
        self.options = options
        self.queue = SimpleQueue()
        self.prefix = bytearray()
        self.closed = False
        protocol = HERE.parent / f'tools/tb321fu-{kind}27/protocol.py'
        self.parse = runpy.run_path(str(protocol))['parse_' + kind + '_stream']

    def flush(self):
        # Only the observer thread parses or prints. The reader enqueues at
        # most 4096 bytes in disjoint chunks made up of whole lines.
        while not self.closed:
            try:
                chunk = self.queue.get_nowait()
            except Empty:
                return
            for line in chunk.splitlines(keepends=True):
                self.prefix.extend(line)
                try:
                    mark = self.parse(bytes(self.prefix))
                    check_probe_mode(self.kind, mark, self.options)
                except (TypeError, ValueError, KeyError):
                    self.closed = True
                    return
                if mark['status'] != 'interrupted':
                    # The authoritative path will validate the whole stream,
                    # including its termination, before reporting success.
                    self.closed = True
                    return
                if self.kind == 'swdecode':
                    m = mark['progress'][-1]
                    usage = ''
                    if 'kib' in m:
                        used, left = [v if v > 0 else 'unknown' for v in m['kib']]
                        usage = f" self_kib={used} remaining_kib={left}"
                    if 'prep' in m:
                        asset, dispatch, file_us, init, cleanup, cpu = m['prep']
                        usage += (f" asset_us={asset} dispatch_us={dispatch} file_us={file_us} init_us={init}"
                                  f" cleanup_us={cleanup} init_cpu_us={cpu if cpu is not None else 'unknown'}")
                    print('Software progress', m['step'], f"codec={m['codec']} frames={m['n']}",
                          f"t={m['t']} us={m['us']}{usage}", flush=True)
                else:
                    print('Frame progress', f"v{mark['version']}", mark['stage'],
                          f"t={mark['t']} us={mark['elapsed_us']}", flush=True)


def get_payload(route, kind, receipt=None, monitor=None):
    # Only connect to a board test job on the same physical port.
    snapshots = ('snapshot_sensors', 'snapshot_load', 'snapshot_startup', 'snapshot_governor',
                 'snapshot_thermal_peaks', 'snapshot_idle_detail', 'snapshot_thermal_runs', 'snapshot_bt_timing')
    # BTT2 and BTT3 replace just the final BTT1 archive. All earlier offsets and
    # the single exact receive on the snapshot connection stay unchanged.
    fences = kind == 'snapshot_gpu_fences'
    if fences:
        kind = 'snapshot_bt_commit'
    bt_reader = {'snapshot_bt_accept': bt_stats.BTT2, 'snapshot_bt_commit': bt_stats.BTT3}.get(kind)
    if bt_reader:
        kind = 'snapshot_bt_timing'
    port = PORTS['snapshot' if kind in snapshots else kind]
    with usb.mux_socket() as s:
        ident = route.match(usb.call(s, {'MessageType': 'ListDevices'}).get('DeviceList'))
    require(ident is not None, 'No unique USB route')
    with usb.mux_socket() as s:
        r = usb.call(s, {'MessageType': 'Connect', 'DeviceID': ident,
                         'PortNumber': socket.htons(port)})
        if r.get('MessageType') != 'Result' or r.get('Number') != 0:
            return None
        # The device sends first. No requests go to the board jobs.
        if kind == 'snapshot':
            return usb.exact(s, 768)
        if kind == 'snapshot_sensors':
            return usb.exact(s, 1024)
        if kind == 'snapshot_load':
            return usb.exact(s, 1024 + cpu_history.HISTORY_BYTES)
        if kind in ('snapshot_startup', 'snapshot_governor', 'snapshot_thermal_peaks',
                    'snapshot_idle_detail', 'snapshot_thermal_runs', 'snapshot_bt_timing'):
            size = 1024 + cpu_history.HISTORY_BYTES + boot_stats.HISTORY_BYTES
            if kind != 'snapshot_startup':
                size += gov_stats.HISTORY_BYTES
            if kind in ('snapshot_thermal_peaks', 'snapshot_idle_detail', 'snapshot_thermal_runs', 'snapshot_bt_timing'):
                size += peak_stats.HISTORY_BYTES
            if kind in ('snapshot_idle_detail', 'snapshot_thermal_runs', 'snapshot_bt_timing'):
                size += idle_stats.HISTORY_BYTES
            if kind in ('snapshot_thermal_runs', 'snapshot_bt_timing'):
                size += run_stats.HISTORY_BYTES
            if kind == 'snapshot_bt_timing':
                size += (bt_reader or bt_stats).HISTORY_BYTES
                if fences:
                    size += fence_stats.HISTORY_BYTES
            return usb.exact(s, size)
        return read_probe(s, kind, receipt, monitor)


def read_probe(s, kind, receipt=None, monitor=None):
    buf = bytearray()
    queued = 0
    start = time.monotonic()
    # Progress streams open before the thermal wait. The older
    # one-line report is read synchronously and keeps the 2 s deadline.
    progress = kind in ('frame', 'swdecode') and receipt is not None
    deadline = start + (42 if progress else 10 if kind in STREAMS else 2)
    first = last = None
    end = 'eof'
    try:
        while len(buf) <= 4096:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Probe report timeout')
            s.settimeout(remaining)
            chunk = s.recv(4097 - len(buf))
            if not chunk:
                if progress and kind == 'swdecode' and b'\n' in buf and not buf.endswith(b'\n'):
                    end = 'truncated'
                    del buf[buf.rindex(b'\n')+1:]
                break
            if b'\n' in chunk:
                last = round((time.monotonic() - start) * 1_000_000)
                if first is None:
                    first = last
            buf.extend(chunk)
            if progress and monitor is not None and b'\n' in chunk and len(buf) <= 4096:
                through = buf.rindex(b'\n')+1
                monitor.queue.put(bytes(buf[queued:through]))
                queued = through
    except (TimeoutError, ConnectionResetError) as exc:
        end = 'timeout' if isinstance(exc, TimeoutError) else 'reset'
        # A GPU client that exits in Metal may still have reported prior
        # stages. Only hand complete lines to the strict protocol validator.
        if (not progress and kind not in STREAMS) or b'\n' not in buf or len(buf) > 4096:
            raise
        del buf[buf.rindex(b'\n') + 1:]
    finally:
        if receipt is not None and first is not None:
            receipt.update(end=end, first_line_us=first, last_line_us=last,
                           elapsed_us=round((time.monotonic() - start) * 1_000_000))
    if len(buf) > 4096:
        raise ValueError('Oversized probe report')
    return bytes(buf)


def dump(path, data):
    with path.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')


def enabled_probes(options):
    return [k for k in PROBES if options.get('perf' if k in ('cpu', 'gpu') else k)]


def parse_probe(kind, data, options=None):
    require(kind in PROBES, 'Unknown probe')
    parser = HERE.parent / f'tools/tb321fu-{kind}27/protocol.py'
    if kind == 'swdecode' and options and options.get('swdecode_progress'):
        return runpy.run_path(str(parser))['parse_swdecode_stream'](data)
    if kind == 'frame' and options and options.get('frame_progress'):
        return runpy.run_path(str(parser))['parse_frame_stream'](data)
    if kind == 'app' and options:
        app_image_modes(options)
        if options.get('app_usage320'):
            return runpy.run_path(str(parser))['parse_usage320'](data)
        if options.get('app_usage291'):
            return runpy.run_path(str(parser))['parse_usage291'](data)
        if options.get('app_irq_observe157'):
            return runpy.run_path(str(parser))['parse_irq157'](data)
    return runpy.run_path(str(parser))['parse_' + kind](data)


def app_events_match(app, snapshots, *, irq_observe157=False, usage291=False, usage320=False):
    """Bind a protocol-verified v23-v26 terminal to all five CRC-checked power observations."""
    if (type(irq_observe157) is not bool or type(usage291) is not bool or (usage291 and not irq_observe157) or
            type(usage320) is not bool or (usage320 and not usage291) or
            not app or app.get('ok') is not True or ('usage291' in app) is not (usage291 and not usage320) or
            ('usage320' in app) is not usage320 or
            app.get('version') != (26 if usage320 else 25 if usage291 else 24 if irq_observe157 else 23) or
            ('joint_q12' in app) is not irq_observe157):
        return False
    records_by_t = {row['compact']['t']: row for row in snapshots}
    parser = runpy.run_path(str(HERE.parent / 'tools/tb321fu-app27/protocol.py'))
    if irq_observe157:
        try:
            parse = parser['parse_usage320' if usage320 else 'parse_usage291' if usage291 else 'parse_irq157']
            parse(json.dumps(app, separators=(',', ':'), allow_nan=False).encode('ascii') + b'\n')
        except (ValueError, TypeError, OverflowError, RecursionError):
            return False
    if len(records_by_t) != len(snapshots):
        return False
    if usage320:
        return parser['usage320_matches'](app, records_by_t)
    return parser['bind_power_state'](app, records_by_t)['complete']


def cv_transfer_matches(observation, snapshots):
    """Bind a v5 starting clock and gate to CRC-verified snapshots. No out-of-window inference."""
    untouched = (observation['t'] == 55 and observation['status'] == 'thermal' and not observation['elapsed_us']
                 and all(row is None for row in observation['rows']))
    return _pixel_window(observation, snapshots, observation['gpu_mc'], untouched)


def av_hd_mode(options):
    """Validate the optional v8-v27 modes even if no report arrived."""
    av_eligibility_mode(options)
    hd = options.get('av_hd', False)
    hevc = options.get('av_hd_hevc', False)
    delivery = options.get('av_delivery', False)
    idr = options.get('av_idr', False)
    handoff = options.get('av_handoff', False)
    shared = options.get('av_shared', False)
    require(type(shared) is bool and (not shared or handoff is True), 'Invalid shared pool capture')
    require(type(handoff) is bool and (not handoff or idr is True), 'Invalid HEVC IDR handoff capture')
    require(type(idr) is bool and (not idr or (hevc is True and delivery is False)), 'Invalid HEVC IDR capture')
    require(type(delivery) is bool and (not delivery or hevc is True), 'Invalid HEVC delivery capture')
    require(type(hevc) is bool and (not hevc or hd is True), 'Invalid HEVC capture')
    require(type(hd) is bool and (not hd or (
            options.get('av') is True and options.get('av_local') is True and
            all(options.get(key, False) is False for key in
                ('vt_sequence', 'av_marker_stats', 'vt_fixture', 'video', 'perf', 'app',
                 'cv', 'draw', 'swdecode', 'frame', 'frame_local', 'swdecode_local_url',
                 'swdecode_early_asset')) and options.get('muted_adsp') is True and
            type(options.get('seconds')) is int and options['seconds'] == 95)),
            'Invalid HD AVFoundation capture')
    return hd


def av_hd_matches(observation, snapshots):
    """Recheck both start samples, including GPU, battery, freshness and speed."""
    return _pixel_window(observation, snapshots, None, observation['status'] == 'thermal')


def swdecode_hd_matches(observation, snapshots):
    """HD reports record CPU temperature. Recompute the GPU gate from the two primary samples."""
    untouched = (observation['status'] == 'thermal' and
                 all(c['stage'] == 'skipped' for c in observation['clips']))
    return _pixel_window(observation, snapshots, None, untouched)


def _pixel_window(observation, snapshots, observed_gpu, thermal_skip):
    t = observation['t']
    if not t:
        return False
    selected = [s for s in snapshots if s['compact']['t'] in (t-5, t)]
    if [s['compact']['t'] for s in selected] != [t-5, t]:
        return False
    window = {s['compact']['t']: s for s in selected}
    for second in (t-5, t):
        p = window[second]['compact']
        a = window[second].get('auxiliaryTerminal', {})
        if (p.get('version') != 4 or p.get('sampleCount') != second // 5 or
                not p.get('elapsedMs') or not (p.get('powerValid', 0) & 2) or
                not -40000 <= p.get('gpuMC', -40001) <= 150000 or
                a.get('thermalStage') != 2 or not a.get('thermalSamples') or
                a.get('irisObserved') not in (0, 1)):
            return False
    older = window[t-5]
    if (not 0 < p['elapsedMs'] - older['compact']['elapsedMs'] <= 7000 or
            a['thermalSamples'] <= older['auxiliaryTerminal']['thermalSamples']):
        return False
    cpu = p.get('cpuMaxMC', 0)
    if not p['powerValid'] & 1 or not 0 <= cpu <= 150000:
        cpu = 0
    if cpu != observation['cpu_mc'] or (observed_gpu is not None and p['gpuMC'] != observed_gpu):
        return False
    cool = (0 < cpu < 80000 and 0 < p['gpuMC'] < 80000 and
            (not (p['powerValid'] & 4) or 0 < p.get('batteryMC', 0) < 43000) and
            a.get('thermalOverCrit') == a.get('thermalCritActive') == 0 and
            a.get('speedLimitPct') == 100)
    if t == 55 and thermal_skip:
        return not cool
    return cool


def video_for_image(data, options):
    clips = parse_video(data)
    negotiation = video_negotiation_mode(options)
    colors, pool_order = video_comparison_modes(options)
    layout = options.get('video_layout', False)
    expected = ('layout' if layout else 'pool_order' if pool_order else 'colors' if colors else 'negotiation' if negotiation
                else 'software' if options.get('video_software') else None)
    require(clips and all(clip.get('probe') == expected for clip in clips),
            'Video workload does not match the image')
    if layout:
        expected_version = 2 if options.get('video_attrs') else 1
        require(len(clips) == 1 and clips[0]['version'] == expected_version,
                'Video layout attribute mode does not match the image')
    if pool_order:
        expected_version = 2 if options.get('video_raster') else 1
        require(all(clip['version'] == expected_version for clip in clips),
                'Video copy counter mode does not match the image')
    require(not (negotiation or colors or pool_order or layout) or not any('fixture' in clip for clip in clips),
            'Unexpected video negotiation fixture counters')
    require(('fixture' in clips[-1]) == options.get('vt_fixture', False),
            'Missing or unexpected first-frame fixture counters')
    return clips


def check_probe_mode(kind, parsed, options):
    """Match a protocol-validated report to this particular RAM image."""
    if kind == 'cv':
        require((parsed.get('version') == 4) is options.get('cv_surface', False),
                'CV self-observation mode does not match the image')
        require((parsed.get('version') == 5) is options.get('cv_transfer', False),
                'CV transfer mode does not match the image')
    if kind != 'cv' or parsed.get('version') == 5:  # v1-v4 have no sample clock.
        require(0 <= parsed['t'] <= options['seconds'], 'Probe outside boot window')
    if kind == 'app' and parsed.get('late'):
        require(parsed['t'] < parsed['late']['t'] <= options['seconds'], 'Late app sample outside boot window')
    if kind == 'app':
        # v14..26 branch from v8. Only v19 measures text timing without PCM.
        version = parsed.get('version')
        joint = options.get('app_irq_observe157', False)
        usage = options.get('app_usage291', False)
        early_usage = options.get('app_usage320', False)
        require((version == 26) is early_usage and ('usage320' in parsed) is early_usage and
                (version in (25, 26)) is usage and ('usage291' in parsed) is (usage and not early_usage) and
                (not usage or joint), 'Self CPU time observation mode does not match the image')
        require((version in (24, 25, 26)) is joint and ('joint_q12' in parsed) is joint,
                'Joint CPU observation mode does not match the image')
        require((version in (23, 24, 25, 26)) is options.get('app_cpu_events', False),
                'CPU event mode does not match the image')
        require((version in (22, 23, 24, 25, 26)) is options.get('app_apng', False),
                'APNG mode does not match the image')
        require((version == 21) is options.get('app_jpeg420', False),
                'JPEG 4:2:0 mode does not match the image')
        require((version == 20) is options.get('app_heic_rgb', False),
                'RGB HEIC mode does not match the image')
        require((version == 19) is options.get('app_text_profile', False),
                'Text profiling mode does not match the image')
        require((version == 18) is options.get('app_image_eager', False),
                'Immediate HEIC mode does not match the image')
        require((version in (17, 18, 20)) is options.get('app_image_pair', False),
                'Image pair mode does not match the image')
        require((version in (16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26)) is options.get('app_power_state', False),
                'System power state mode does not match the image')
        require((version in (15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26)) is options.get('app_early_repeat', False),
                'Early path observation mode does not match the image')
        require((version in (14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26)) is options.get('app_orientation', False),
                'Thumbnail orientation mode does not match the image')
        base_version = 8 if version in (14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26) else version
        modes = ('app_media', 'app_suite', 'app_phases', 'app_mtu', 'app_text_steps', 'app_pcm', 'app_rate',
                 'app_text_timing', 'app_planar', 'app_resume')
        require(all((base_version in range(first, 4 + len(modes))) is options.get(key, False)
                    for first, key in enumerate(modes, 4)),
                'App media mode does not match the image')
    if kind == 'cpu':
        require((parsed.get('v') == 2) == bool(options.get('cpu_qos')), 'CPU workload does not match the image')
    if kind == 'frame':
        _, yuv_gpu = frame_pack_mode(options)
        version = (32 if options.get('frame_early_asset') else
                   31 if options.get('frame_first_step') else
                   30 if options.get('frame_verified_read') else
                   29 if options.get('frame_asset_parts') else
                   28 if options.get('frame_three_stripes') else 27 if options.get('frame_linear_upload') else
                   26 if options.get('frame_linear_target') else 25 if options.get('frame_reorder')
                   else 24 if options.get('frame_reader_wake')
                   else 23 if options.get('frame_lead')
                   else 22 if options.get('frame_rows180')
                   else 21 if options.get('frame_motion') else 20 if options.get('frame_deadlines')
                   else 19 if options.get('frame_paced') else 18 if options.get('frame_local')
                   else 17 if options.get('frame_nv12_prefetch') else 16 if yuv_gpu
                   else 15 if frame_neon_mode(options, rows=True)
                   else 14 if frame_neon_mode(options)
                   else 13 if options.get('frame_single')
                   else 12 if options.get('frame_stripes')
                   else 11 if options.get('frame_full_res')
                   else 10 if options.get('frame_color_pair') else 9 if options.get('frame_notify')
                   else 8 if options.get('frame_poll')
                   else 7 if options.get('frame_pair')
                   else 6 if options.get('frame_profile')
                   else 5 if options.get('frame_all')
                   else 4 if options.get('frame_compact')
                   else 3 if options.get('frame_deferred') else 2 if options.get('frame_progress') else 1)
        require(parsed['version'] == version, 'Frame progress mode does not match the image')
    if kind == 'draw':
        require(parsed['version'] == (3 if options.get('draw_triple') else 2 if options.get('draw_offline') else 1),
                'Metal library mode does not match the image')
    if kind == 'av':
        if av_hd_mode(options):
            expected = (27 if options.get('av_error399')
                        else 26 if options.get('av_native389') else 25 if options.get('av_plain377')
                        else 24 if options.get('av_player349') else 23 if options.get('av_reader329')
                        else 22 if options.get('av_format305') else 21 if options.get('av_sync271')
                        else 20 if options.get('av_record227') else 19 if options.get('av_port227')
                        else 18 if options.get('av_async215') else 17 if options.get('av_wait215')
                        else 16 if options.get('av_surface185')
                        else 15 if options.get('av_main720') else 14 if options.get('av_eligibility')
                        else 13 if options.get('av_shared')
                        else 12 if options.get('av_handoff')
                        else 11 if options.get('av_idr')
                        else 10 if options.get('av_delivery') else 9 if options.get('av_hd_hevc') else 8,)
        else:
            expected = ((5, 7) if options.get('vt_sequence') else (4, 6) if options.get('av_marker_stats')
                        else (3,) if options.get('av_local') else (1, 2))
        require(type(parsed['version']) is int and parsed['version'] in expected,
                'AV media mode does not match the image')
    if kind == 'swdecode':
        hd = options.get('swdecode_hd', False)
        progress = options.get('swdecode_progress', False)
        require(type(progress) is bool and progress is ('progress' in parsed) and (not progress or hd is True),
                'Software decoder progress does not match image')
        alloc = options.get('swdecode_alloc', False)
        footprint = options.get('swdecode_footprint', False)
        base_dispatch = options.get('swdecode_base_dispatch', False)
        require(type(base_dispatch) is bool and (not base_dispatch or footprint is True),
                'Invalid software decoder dispatch selection')
        require(type(footprint) is bool and (not footprint or alloc is True),
                'Invalid software decoder memory selection')
        hevc_first = options.get('swdecode_hevc_first', False)
        require(type(hevc_first) is bool and (not hevc_first or
                footprint is True and base_dispatch is False), 'Invalid HEVC order selection')
        parts = options.get('swdecode_parts', False)
        early_asset = options.get('swdecode_early_asset', False)
        local_url = options.get('swdecode_local_url', False)
        cost = options.get('swdecode_cost', False)
        cores = options.get('swdecode_cores', False)
        color = options.get('swdecode_color', False)
        spans = options.get('swdecode_spans', False)
        pixels = swdecode_pixels_mode(options)
        pixel_qos = options.get('swdecode_pixel_qos', False)
        pixel_user = options.get('swdecode_pixel_user', False)
        pixel_map = options.get('swdecode_pixel_map', False)
        pixel_hevc = options.get('swdecode_pixel_hevc', False)
        pixel_prep = options.get('swdecode_pixel_prep', False)
        sample420 = options.get('swdecode_sample420', False)
        require(type(spans) is bool and (not spans or color is True),
                'Invalid software decoder color timing option')
        require(type(color) is bool and (not color or cores is True),
                'Invalid software decoder color verification option')
        require(type(cores) is bool and (not cores or cost is True),
                'Invalid software decoder CPU sampling option')
        require(type(cost) is bool and (not cost or early_asset is True),
                'Invalid software decoder cost configuration')
        require(type(local_url) is bool and (not local_url or (parts is True and early_asset is False)),
                'Invalid software decoder file URL configuration')
        require(type(early_asset) is bool and (not early_asset or parts is True),
                'Invalid software decoder asset configuration')
        require(type(parts) is bool and (not parts or
                (footprint is True and base_dispatch is False and hevc_first is False)),
                'Inconsistent first AVC packet phase configuration')
        first_step = ('px420v' if sample420 else 'pxprep' if pixel_prep else 'pxhevc' if pixel_hevc else
                      'pxmove' if pixel_map and pixel_user else 'pxstay' if pixel_map else
                      'pxuser' if pixel_user else 'pxkeep' if pixel_qos else
                      'pxasset' if pixels and early_asset else 'pixels' if pixels else
                      'spans' if spans else 'color' if color else 'cores' if cores else
                      'cost' if cost else 'url' if local_url else
                      'asset' if early_asset else 'parts' if parts else
                      'hevc1' if hevc_first else
                      'base8' if base_dispatch else
                      'memory' if footprint else 'init' if alloc else 'start')
        marks = parsed.get('progress')
        require(type(alloc) is bool and (not alloc or progress is True) and
                (not progress or (type(marks) is list and marks and type(marks[0]) is dict and
                                 marks[0].get('step') == first_step)),
                'Software decoder buffer observation does not match image')
        require(type(hd) is bool and (not hd or options.get('swdecode_neon') is True),
                'Unexpected software decoder selection')
        neon_version = (14 if sample420 else 13 if pixel_prep else 12 if pixel_hevc else 11 if pixel_map else
                        10 if pixel_qos else
                        9 if pixels and early_asset else 8 if pixels else 7 if spans else
                        6 if color else 5 if cores else 4 if cost else 3 if hd else 2)
        expected = ((neon_version, 'ffmpeg-9.0.2-neon') if options.get('swdecode_neon')
                    else (1, 'ffmpeg-9.0.2-software'))
        require((parsed['version'], parsed['engine']) == expected, 'CPU decoder does not match the image')
    if kind == 'gpu':
        require((parsed.get('work') == 'copy') == bool(options.get('gpu_copy')),
                'GPU workload does not match the image')
        if 'mode' in parsed:
            require((parsed['mode'] == 'callback') == bool(options.get('gpu_callback')),
                    'GPU completion mode does not match the image')
        # The parent can decline to start the worker and report a v4 skip.
        if parsed.get('status') not in ('thermal', 'snapshot') or parsed['ok']:
            require((parsed.get('version') == 5) == bool(options.get('gpu_supervise')),
                    'GPU supervision does not match the image')
        if options.get('gpu_supervise') and parsed['ok']:
            require(parsed.get('child') == 'exit_ok', 'Unconfirmed GPU worker exit')


def complete_stream(live, kind):
    return live.get('transport', {}).get(kind, {}).get('end') == 'eof'


def complete_swdecode_stream(live):
    channels = live.get('transport')
    meta = channels.get('swdecode') if type(channels) is dict else None
    fields = ('first_line_us', 'last_line_us', 'elapsed_us')
    return (type(meta) is dict and set(meta) == {'end', *fields} and meta['end'] == 'eof' and
            all(type(meta[k]) is int for k in fields) and
            0 <= meta['first_line_us'] <= meta['last_line_us'] <= meta['elapsed_us'] <= 42000000)


def complete_sequence(av):
    """Each counter describes a known bitstream or matching in-device picture."""
    counts = av.get('sequence')
    return (type(counts) is list and all(type(n) is int for n in counts)
            and counts == [30, 30, 0, 0] * 2)


def complete_fixture(video):
    """Only compare a parsed fixture, independent of the application's callback."""
    counts = video.get('fixture') or {}
    return all(counts.get(codec + key) == value for codec in ('avc', 'hevc')
               for key, value in zip(('Matched', 'Passed', 'Mismatch', 'Invalid'), (1, 1, 0, 0)))


def audio_silent(snapshots):
    return bool(snapshots) and all(not any(s['radio_samples'][0]['audio'].values()) for s in snapshots)


def snapshot_line(report):
    """Aggregate-only progress for the USB console. Missing sensors are not zeroes."""
    current = report['compact']
    aux = report['auxiliaryTerminal']
    radio = report['radio_samples'][0]
    wifi, bt, audio = radio['wifi'], radio['bt'], radio['audio']
    display = radio['display']
    registered = radio.get('touch', {}).get('registered')
    hid = '-' if registered is None else int(registered)
    return (f"t={current['t']} fp16={current['fp16Latch']} cpu_mC={current.get('cpuMaxMC', '-')} "
            f"bss={wifi['bss']} wifid_rows={wifi['wifid']} LE={bt['leConn'] + bt['extConn']} "
            f"inquiry={bt['inquiry']} audio={audio['sent']}/{audio['done']} VT={aux.get('decodePayload', '-')} "
            f"hid={hid} sent={aux['hidSubmitted']} up={aux['hidReleases']} failed={aux['hidFailed']} "
            f"settings_seen={int(bool(radio['Preferences']))} rx_reclaimed={bt.get('rxSlotsReclaimed', '-')} "
            f"gpu_mC={current.get('gpuMC', '-')} speed_limit={aux['speedLimitPct']} "
            f"power={current.get('online', '-')} batt_mC={current.get('batteryMC', '-')} "
            f"relocks={display['irqRelocks']} retry_ok={display.get('repeatRetryOk', '-')}")


def startup_records(data, out, rows):
    """Match immutable slots to this boot's live samples before adding any."""
    require(len(data) == 5 * 768, 'Invalid startup history length')
    current = {row['compact']['t']: row['compact'] for row in rows}
    require(any(t >= 30 for t in current), 'Startup history predates first live anchor')
    found = {}
    for i in range(5):
        raw = data[768*i:768*(i+1)]
        if not any(raw):
            continue
        report = DECODER['decode_live'](raw)
        t = report['compact']['t']
        require(t == (i + 1) * 5, 'Misplaced startup record')
        if t in current:
            require((out / f't{t:03}.bin').read_bytes() == raw, 'Conflicting live and startup samples')
        current[t] = report['compact']
        found[t] = (raw, report)
    require(found, 'No usable startup history')
    elapsed = [current[t]['elapsedMs'] for t in sorted(current)]
    require(all(a < b for a, b in zip(elapsed, elapsed[1:])), 'Inconsistent startup sample times')
    return found


def probe_receipts(options, video, probes):
    """Names and receipt states only. The separate VT test is optional."""
    states = {}
    if options.get('video'):
        states['video'] = 'received' if video else 'missing'
    for kind in enabled_probes(options):
        item = probes.get(kind)
        states[kind] = ('missing' if item is None else
                        item.get('status', 'received') if isinstance(item, dict) else 'received')
    return states


def observe(route, options, out):
    # A bounded GPU operation can take longer than the five-second snapshot
    # period. Keep the same USB session open while continuing other reads.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return observe_once(route, options, out, pool)


class _CaptureHistory:
    """One optional archive, with its own anchors, error count and checkpoint."""

    def __init__(self, name, codec, errors):
        self.name = name
        self.codec = codec
        self.errors = errors
        self.history = codec.EMPTY
        self.saved = None
        self.anchors = {}

    def invalid(self):
        key = self.name + '_history_invalid'
        self.errors[key] = self.errors.get(key, 0) + 1

    def bind(self):
        # A primary can arrive separately through early27. Validate each pair
        # once and keep unbound slots until their own anchor becomes available.
        size = self.codec.ROW_BYTES
        changed = False
        for index, t in enumerate(self.codec.TIMES):
            start = index * size
            slot = self.history[start:start + size]
            if t in self.anchors and any(slot):
                try:
                    self.codec.decode(slot, self.anchors[t])
                except ValueError:
                    self.history = self.history[:start] + bytes(size) + self.history[start + size:]
                    changed = True
                else:
                    del self.anchors[t]
        if changed:
            self.invalid()

    def merge(self, raw, t):
        try:
            self.history = self.codec.merge(self.history, raw, t)
        except ValueError:
            self.invalid()
        self.bind()

    def checkpoint(self, out):
        if self.history != self.saved:
            self.codec.checkpoint(out, self.history)
            self.saved = self.history


class _FenceCapture(_CaptureHistory):
    """FNS1 is one checksummed block, paired to the CPU2 rows in this read."""

    def __init__(self, name, codec, errors):
        super().__init__(name, codec, errors)
        self.stream = codec.Stream()

    def bind(self):
        try:
            self.stream.bind(self.anchors)
        except ValueError:
            # Do not rewrite a failing aggregate to hide the offending slot.
            self.history = self.codec.EMPTY
            self.invalid()

    def merge_packet(self, raw, counters, cpu, t):
        self.bind()
        try:
            accepted = self.stream.merge(raw, counters, cpu, self.anchors, t)
        except ValueError:
            self.invalid()
        else:
            if accepted is not None:
                self.history = accepted


def _snapshot_stage(stage, data):
    """Localize a rejected record without retaining its contents or exception text."""
    if stage != 'decode' or not isinstance(data, (bytes, bytearray)):
        return stage
    if len(data) != 768:
        return 'size'
    for offset, label in ((0, 'primary_crc'), (256, 'aux_crc'), (512, 'radio_crc')):
        part = data[offset:offset + 256]
        if zlib.crc32(part[:252]) != int.from_bytes(part[252:], 'little'):
            return label
    if any(data[i+8:i+16] != data[8:16] or data[i+248:i+252] != data[252:256] for i in (256, 512)):
        return 'binding'
    return 'decode'


def observe_once(route, options, out, pool):
    start = time.monotonic()
    rows, video, prev, errors = [], None, 0, {}
    # A late optional checkpoint can fail after the main row was accepted.
    # Keep only stage totals and the first/last preceding accepted second.
    snapshot_errors = {}
    codecs = selected_histories(options)
    histories = [(_FenceCapture if codec is fence_stats else _CaptureHistory)(name, codec, errors)
                 for name, codec in codecs.items()]
    gpu_read = None
    monitor = None
    gpu_receipt = {}
    transport = {}
    probes = {}
    sensors = {}
    history = cpu_history.EMPTY
    saved_history = None
    kernel_time = options.get('kernel_time', False)
    startup = options.get('startup_stats', False)
    boot_history, saved_boot = boot_stats.EMPTY, None
    snapshot_kind = 'snapshot'
    if histories:
        snapshot_kind = ('snapshot_gpu_fences' if 'gpu_fences' in codecs else
                         'snapshot_bt_commit' if options.get('bt_commit') else
                         'snapshot_bt_accept' if options.get('bt_accept') else 'snapshot_' + histories[-1].name)
    elif options.get('sensor_stats'):
        snapshot_kind = ('snapshot_startup' if startup else
                         'snapshot_load' if options.get('load_stats') else 'snapshot_sensors')
    early = None
    kinds = ['snapshot', 'early'] if options.get('early') else ['snapshot']
    if options['video']:
        kinds.append('video')
    kinds.extend(enabled_probes(options))
    next_read = 0
    while time.monotonic() - start < options['seconds'] + 28:
        elapsed = round(time.monotonic() - start, 2)
        entries = [n for n in records() if n.get('locationID') == route.port]
        if len(entries) > 1:
            break
        node = entries[0] if entries else None
        old = route.phase
        route.seen(node)
        if route.phase < 0:
            break
        if old != 2 and route.phase == 2:
            print('Apple USB at', elapsed, flush=True)
        if route.phase == 2 and elapsed >= next_read:
            pending = (not video and options['video']) or len(probes) < len(enabled_probes(options))
            next_read = elapsed + (1 if pending or ('early' in kinds and early is None and prev <= 55) else 2)
            for kind in kinds:
                if kind in probes or (kind == 'video' and video is not None):
                    continue
                if kind == 'early' and (early is not None or not 30 <= prev <= 55):
                    continue
                frame_stream = kind == 'frame' and options.get('frame_progress')
                sw_stream = kind == 'swdecode' and options.get('swdecode_progress')
                if kind not in ('snapshot', 'early') and not (frame_stream or sw_stream) and elapsed < 35:
                    continue
                stage, before_t, data = 'transport', prev, None
                try:
                    if kind in STREAMS or frame_stream or sw_stream:
                        if gpu_read is None:
                            gpu_receipt = {}
                            monitor = (FrameProgress(options) if frame_stream else
                                       FrameProgress(options, 'swdecode') if sw_stream else None)
                            gpu_read = (pool.submit(get_payload, route, kind, gpu_receipt, monitor) if monitor
                                        else pool.submit(get_payload, route, kind, gpu_receipt))
                        complete = gpu_read.done()
                        if monitor:
                            monitor.flush()
                        if not complete:
                            continue
                        completed, gpu_read = gpu_read, None
                        data = completed.result()
                        if gpu_receipt:
                            transport[kind] = dict(gpu_receipt)
                    else:
                        data = get_payload(route, snapshot_kind if kind == 'snapshot' else kind)
                    if data is None:
                        errors[kind + '_wait'] = errors.get(kind + '_wait', 0) + 1
                        continue
                    if kind == 'early':
                        records_by_t = startup_records(data, out, rows)
                        (out / 'early.bin').write_bytes(data)
                        for t, (raw, report) in records_by_t.items():
                            slot = out / f't{t:03}.bin'
                            if not slot.exists():
                                slot.write_bytes(raw)
                                rows.append(report)
                        rows.sort(key=lambda row: row['compact']['t'])
                        early = sorted(records_by_t)
                        for archive in histories:
                            archive.anchors.update((t, pair[0]) for t, pair in records_by_t.items())
                            archive.bind()
                        print('Startup records', early, flush=True)
                        continue
                    if kind in PROBES:
                        parsed = parse_probe(kind, data, options)
                        check_probe_mode(kind, parsed, options)
                        (out / (kind + '.jsonl')).write_bytes(data)
                        probes[kind] = parsed
                        if kind == 'app' and options.get('app_irq_observe157'):
                            print(kind, 'v26' if options.get('app_usage320') else
                                  'v25' if options.get('app_usage291') else 'v24',
                                  'terminal saved, joint values await offline checks', flush=True)
                        else:
                            print(kind, probes[kind], flush=True)
                        continue
                    if kind == 'video':
                        video = video_for_image(data, options)
                        (out / 'video.jsonl').write_bytes(data)
                        print('video', [(v['codec'], v['height'], v['frames'], v['ok']) for v in video], flush=True)
                        continue
                    stage = 'split'
                    status = None
                    if options.get('load_stats'):
                        data, counters = data[:1024], data[1024:]
                        if startup:
                            tail = counters[cpu_history.HISTORY_BYTES:]
                            counters = counters[:cpu_history.HISTORY_BYTES]
                            if histories:
                                tail, suffix = tail[:boot_stats.HISTORY_BYTES], tail[boot_stats.HISTORY_BYTES:]
                    if options.get('sensor_stats'):
                        data, extra = data[:768], data[768:]
                        stage = 'sensors'
                        status = decode_sensor_counts(extra, data, host_vm=options.get('host_vm', False),
                                                      host_sched=options.get('host_sched', False))
                        stage = 'host_retry'
                        prior = sensors.get(status['t'])
                        changed = [k for k in ('host_vm', 'host_sched') if prior is not None
                                   and options.get(k) and prior[k] != status[k]]
                        if changed:
                            for name in changed:
                                key = name + '_changed'
                                errors[key] = errors.get(key, 0) + 1
                            raise ValueError('Host statistics changed for the same sample')
                    stage = 'decode'
                    report = DECODER['decode_live'](data)
                    current = report['compact']
                    t = current['t']
                    stage = 'order'
                    if t < prev or t > options['seconds']:
                        raise ValueError('Non-monotonic or late sample')
                    if options.get('load_stats'):
                        stage = 'repeat'
                        if t == prev and data != (out / f't{t:03}.bin').read_bytes():
                            raise ValueError('CPU retry changed primary sample')
                        try:
                            stage = 'cpu_history'
                            history = cpu_history.merge(history, counters, t, kernel_time=kernel_time)
                        except ValueError:
                            # A separate CPU read must never discard the base snapshot.
                            errors['cpu_history_invalid'] = errors.get('cpu_history_invalid', 0) + 1
                        if startup:
                            try:
                                stage = 'startup_history'
                                boot_history = boot_stats.merge(boot_history, tail, t)
                            except ValueError:
                                errors['startup_history_invalid'] = errors.get('startup_history_invalid', 0) + 1
                    if status is not None and (t not in sensors or
                            (sensors[t]['read_errno'] and not status['read_errno'])):
                        stage = 'repeat'
                        if t == prev and data != (out / f't{t:03}.bin').read_bytes():
                            raise ValueError('Sensor retry changed primary sample')
                        stage = 'sensor_write'
                        (out / f'sns{t:03}.bin').write_bytes(extra)
                        sensors[t] = status
                    if t != prev:
                        stage = 'primary_write'
                        (out / f't{t:03}.bin').write_bytes(data)
                        for archive in histories:
                            archive.anchors[t] = data
                        prev = t
                        rows.append(report)
                        stage = 'log'
                        print(snapshot_line(report), flush=True)
                    # A retry at the same t can supply an earlier missing CPU slot.
                    if options.get('load_stats') and history != saved_history:
                        stage = 'cpu_save'
                        cpu_history.checkpoint(out, history, kernel_time=kernel_time)
                        saved_history = history
                    if startup and boot_history != saved_boot:
                        stage = 'startup_save'
                        boot_stats.checkpoint(out, boot_history)
                        saved_boot = boot_history
                    for archive in histories:
                        stage = 'archive'
                        # Include any unexpected trailing bytes in the last size check.
                        size = len(suffix) if archive is histories[-1] else archive.codec.HISTORY_BYTES
                        if isinstance(archive, _FenceCapture):
                            archive.merge_packet(suffix[:size], counters, history, t)
                        else:
                            archive.merge(suffix[:size], t)
                        suffix = suffix[size:]
                        stage = 'archive_save'
                        archive.checkpoint(out)
                except (OSError, ValueError, TypeError, struct.error, plistlib.InvalidFileException) as exc:
                    name = kind + '_' + type(exc).__name__
                    errors[name] = errors.get(name, 0) + 1
                    if kind == 'snapshot':
                        key = _snapshot_stage(stage, data)
                        record = snapshot_errors.setdefault(key, dict(count=0, first_after_s=before_t))
                        record['count'] += 1
                        record['last_after_s'] = before_t
        time.sleep(0.75)
    summary = dict(snapshots=rows, read_diagnostics=errors, probes=probes, transport=transport, early=early,
                   fresh=len(rows) >= 2 and prev >= options['seconds'] - 10,
                   sampled_peaks=sampled_peaks([r['compact'] for r in rows]),
                   services=describe(b'', {'radio_samples': [r['radio_samples'][0] for r in rows]}),
                   video=evaluate(video, rows[-1]['auxiliaryTerminal'] if rows else None) if video else None)
    if snapshot_errors:
        summary['snapshot_errors'] = snapshot_errors
    if options.get('sensor_stats'):
        summary.update(sensor_summaries(list(sensors.values()), options['seconds'],
                                        host_vm=options.get('host_vm', False),
                                        host_sched=options.get('host_sched', False)))
    if options.get('load_stats'):
        if history != saved_history:
            cpu_history.checkpoint(out, history, kernel_time=kernel_time)
        summary['load'] = cpu_history.summarize(history, out, options['seconds'], kernel_time=kernel_time)
    if startup:
        if boot_history != saved_boot:
            boot_stats.checkpoint(out, boot_history)
        summary['startup'] = boot_stats.summarize(boot_history, out, options['seconds'])
    for archive in histories:
        archive.checkpoint(out)
        summary[archive.name] = archive.codec.summarize(archive.history, out, options['seconds'])
    if 'idle_detail' in summary:
        try:
            codecs['idle_detail'].validate_governor(summary['idle_detail'], summary['governor'])
        except ValueError:
            # Preserve both bound archives for review, but veto acceptance.
            key = 'idle_detail_history_invalid'
            errors[key] = errors.get(key, 0) + 1
    if 'thermal_runs' in summary:
        try:
            run_stats.validate_peaks(summary['thermal_runs'], summary['thermal_peaks'])
        except ValueError:
            # Keep both independent archives for diagnosis.
            key = 'thermal_runs_history_invalid'
            errors[key] = errors.get(key, 0) + 1
    if 'bt_timing' in summary:
        try:
            codecs['bt_timing'].validate_runs(summary['bt_timing'], summary['thermal_runs'])
        except ValueError:
            key = 'bt_timing_history_invalid'
            errors[key] = errors.get(key, 0) + 1
    dump(out / 'live.json', summary)
    print('Live summary', len(rows), 'samples, probes', probe_receipts(options, video, probes),
          'read diagnostics', errors, flush=True)
    return summary


def command(*args, timeout=30, check=True):
    return subprocess.run(args, capture_output=True, timeout=timeout, check=check)


def check_data(serial, out, name, *, before=None):
    result = json.loads(command(sys.executable, HERE / 'check-tb321fu-ipados27-data.py',
                                '--serial', serial, timeout=100).stdout)
    require(result.get('ok') and result.get('sda17_header_matches_backup'), 'Volume check failed')
    started_ns = time.monotonic_ns()

    def read_idle(index):
        try:
            return verify_idle(serial, '_b')
        except ValueError as err:
            if name == 'after.json' and hasattr(err, 'idle_wake'):
                elapsed = (time.monotonic_ns() - started_ns) // 1_000_000
                print(f'Android return idle read={index} wake={err.idle_wake} '
                      f'changing={err.idle_changing} elapsed_ms={elapsed}', flush=True)
            raise

    try:
        result['battery_percent_deciC'] = read_idle(1)
    except ValueError as e:
        # Android may finish its first display transition after BOOT_COMPLETED.
        # Allow only the return check to settle. Never send more input, start a
        # second boot, or defer a failed check on volume, slot or power.
        if name != 'after.json' or str(e) != 'Android not idle':
            raise
        print('Waiting for Android to settle before one read-only recheck', flush=True)
        time.sleep(12)
        try:
            result['battery_percent_deciC'] = read_idle(2)
        except IdleTransition:
            # A generic "not idle" can mean Awake. Both observations must
            # explicitly target idle, with all non-display checks intact.
            if not isinstance(e, IdleTransition) or before is None or serial != usb.SERIAL:
                raise
            _validate_data_pair(before, result)
            header = before.get('sda18_header_sha256')
            fields = ('generation', 'seed_identity_sha256', 'first_block_in_sda18', 'pages')
            require(type(header) is str and re.fullmatch('[0-9a-f]{64}', header)
                    and result.get('sda18_header_sha256') == header
                    and all(before['data'][k] == result['data'][k] for k in fields),
                    'Data identity changed')
            print('Android still entering idle on both reads, waiting 10 s for one final read-only check', flush=True)
            time.sleep(10)
            result['battery_percent_deciC'] = read_idle(3)
            result['idle_transition_extra_s'] = 10
        result['idle_rechecked'] = True
    dump(out / name, result)
    print(name, result['data']['present_pages'], result['battery_percent_deciC'], flush=True)
    return result


def wait_android(route, serial):
    """Wait for the original Android device, then send one sleep event."""
    require(serial == usb.SERIAL, 'Incorrect Android return target')

    def connection():
        matches = route_matches(route, serial)
        if not matches:
            return None
        require(len(matches) == 1 and matches[0].get('locationID') == route.port,
                'Ambiguous or moved Android return target')
        node = matches[0]
        if node.get('idVendor') != 0x17ef:
            # A normal reboot or lost boot acknowledgement can leave the
            # verified bootloader or iPad visible while we wait for Android.
            route.seen(node)
            require(route.phase in (1, 2), 'Unexpected USB device during Android return')
            return None
        product, address, session = node.get('idProduct'), node.get('USB Address'), node.get('sessionID')
        require(usb.serial(node) == serial and type(product) is int and 0 < product <= 0xffff
                and type(address) is int and 1 <= address < 128
                and (session is None or type(session) is int and session > 0),
                'Unconfirmed Android USB identity')
        return route.port, serial, product, address, session

    deadline = time.monotonic() + 142
    while time.monotonic() < deadline:
        try:
            target = connection()
            remaining = deadline - time.monotonic()
            if target and remaining > 0:
                p = command('adb', '-s', serial, 'shell',
                            'getprop ro.serialno; getprop ro.product.model; '
                            'getprop ro.boot.slot_suffix; getprop sys.boot_completed',
                            timeout=min(12, remaining), check=False)
                if p.returncode == 0:
                    props = p.stdout.splitlines()
                    require(props[:3] == [serial.encode(), b'TB321FU', b'_b'],
                            'Unexpected Android device or slot')
                    if props[3:] == [b'1']:
                        require(connection() == target, 'Android USB connection changed before sleep')
                        break
        except subprocess.TimeoutExpired:
            # Only read-only queries may be retried. Revalidate the route
            # from scratch before issuing another query.
            pass
        time.sleep(max(0, min(2, deadline - time.monotonic())))
    if time.monotonic() >= deadline:
        raise TimeoutError('Timed out waiting for original Android _b')
    command('adb', '-s', serial, 'shell', 'input keyevent KEYCODE_SLEEP')
    time.sleep(3)


def pmsg(serial):
    data = command('adb', '-s', serial, 'exec-out',
                   "/debug_ramdisk/su -c 'cat /sys/fs/pstore/pmsg-ramoops-0 2>/dev/null'", check=False).stdout
    return data if len(data) == DECODER['FRAME'] * DECODER['COPIES'] else b''


def route_matches(route, serial):
    # A duplicate serial on another port is also ambiguous for -s selection.
    return [n for n in records() if n.get('locationID') == route.port or
            serial in (n.get('USB Serial Number'), n.get('kUSBSerialNumberString'))]


def bootloader_identity(route, serial):
    """Bind the serial to the original physical port and this USB enumeration."""
    if route.phase != 1 or serial != usb.SERIAL:
        return None
    matches = route_matches(route, serial)
    if len(matches) != 1:
        return None
    node = matches[0]
    address = node.get('USB Address')
    if (node.get('locationID') != route.port or usb.serial(node) != serial
            or usb.identity(node) != usb.BOOTLOADER or type(address) is not int or not 1 <= address < 128):
        return None
    return route.port, serial, address, node.get('sessionID')


SAFE_VARS = {'is-userspace': 'no', 'unlocked': 'yes', 'slot-successful:b': 'yes',
             'slot-unbootable:b': 'no', 'current-slot': 'b'}


def return_if_safe(route, serial, expected):
    """One normal reboot only if the same bootloader still proves a safe slot."""
    try:
        if expected is None or bootloader_identity(route, serial) != expected:
            return False
        target = ('fastboot', '-s', serial)
        for key, value in SAFE_VARS.items():
            result = command(*target, 'getvar', key, timeout=5)
            # Refuse missing, ambiguous or contradictory replies. Do not rely on
            # the preflight script's default slot when current-slot is absent.
            lines = [s.strip() for s in (result.stdout + b'\n' + result.stderr).splitlines()
                     if s.strip() and not re.fullmatch(rb'Finished\. Total time: [0-9]+\.[0-9]+s', s.strip())]
            expected_line = re.escape(key.encode()) + rb':\s*' + value.encode()
            if result.returncode or len(lines) != 1 or not re.fullmatch(expected_line, lines[0]):
                return False
        if bootloader_identity(route, serial) != expected:
            return False
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, plistlib.InvalidFileException):
        return False

    print('Verified original bootloader and slot b. Requesting one return to Android.', flush=True)
    try:
        command(*target, 'reboot', timeout=10)
    except (OSError, subprocess.SubprocessError):
        # A lost acknowledgement is not evidence that the command failed.
        # Check for Android as usual. Never send another reboot.
        print('Return command unconfirmed. Checking for Android.', flush=True)
    return True


def _enumeration_fields(node):
    """Categories from this rejected observation only. Never infer eventual readiness."""
    def field(key):
        if key not in node:
            return 'absent'
        value = node[key]
        if value is None:
            return 'null'
        if not isinstance(value, str):
            return 'type'
        if not value:
            return 'empty'
        if len(value) > 96:
            return 'long'
        return 'present' if value.strip() else 'blank'

    a, b = 'USB Serial Number', 'kUSBSerialNumberString'
    left, right = field(a), field(b)
    pair = 'unknown'
    if left == right == 'present':
        pair = 'same' if node[a] == node[b] else 'conflict'
    config = node.get('bConfigurationValue')
    state = ('absent' if 'bConfigurationValue' not in node else
             'invalid' if type(config) is not int or not 0 <= config <= 255 else
             'zero' if config == 0 else 'set')
    return f'fields={left}/{right} pair={pair} config={state}'


def enter_bootloader(route, serial):
    # Data checks can take a while. Reconfirm the Android connection directly
    # before the switch, before any bootloader failure recovery is possible.
    current = route_matches(route, serial)
    require(len(current) == 1 and route.phase == 0 and serial == usb.SERIAL and
            current[0].get('locationID') == route.port and current[0].get('idVendor') == 0x17ef and
            usb.serial(current[0]) == serial, 'Android target changed during preflight')
    # A transport timeout may occur after the device has already switched.
    try:
        switched = command('adb', '-s', serial, 'reboot', 'bootloader', check=False).returncode == 0
    except subprocess.TimeoutExpired:
        switched = False
    started = time.monotonic()
    deadline = started + (50 if switched else 5)
    polls = empty = 0
    while (polled := time.monotonic()) < deadline:
        polls += 1
        targets = route_matches(route, serial)
        if not targets:
            empty += 1
        require(len(targets) <= 1, 'Ambiguous port')
        node = targets[0] if targets else None
        route.seen(node)
        if route.phase < 0 and node is not None:
            # Log only categories. A partially enumerated device, a port
            # change and a conflicting serial are all terminal for this boot.
            same_port = node.get('locationID') == route.port
            kind = ('bootloader' if usb.identity(node) == usb.BOOTLOADER else
                    'android' if node.get('idVendor') == 0x17ef else 'other')
            compared = ('missing' if not usb.serial(node) else
                        'match' if usb.serial(node) == serial else 'different')
            print(f'Enumeration stopped: same_port={same_port} kind={kind} serial={compared}', flush=True)
            # Time at the start of this poll. A zero configuration value is
            # only a hint. A partial observation still terminates this boot.
            print(f'Enumeration detail: {_enumeration_fields(node)} polls={polls} '
                  f'empty_polls={empty} poll_start_ms={int((polled - started) * 1000)}', flush=True)
        require(route.phase >= 0, 'Unexpected USB target')
        if route.phase == 1:
            identity = bootloader_identity(route, serial)
            require(identity is not None, 'Missing unique bootloader identity')
            return identity, switched
        time.sleep(0.5)
    raise ValueError('Bootloader did not appear')


def _validate_data_pair(previous, current):
    for meta in (previous, current):
        require(type(meta) is dict and meta.get('ok') is True and meta.get('sda17_header_matches_backup') is True
                and type(meta.get('data')) is dict and meta.get('build') == '24A446', 'Invalid prior Data check')
        data = meta['data']
        require(all(type(data.get(k)) is int and data[k] >= 0
                    for k in ('generation', 'pages', 'present_pages', 'first_block_in_sda18'))
                and 0 < data['present_pages'] <= data['pages']
                and all(type(data.get(k)) is str and re.fullmatch('[0-9a-f]{64}', data[k])
                        for k in ('seed_identity_sha256', 'bitmap_sha256')), 'Invalid Data continuity record')


def check_continuity(previous, current):
    """Verify the previous return and current Android preflight before leaving Android."""
    _validate_data_pair(previous, current)
    fields = ('generation', 'seed_identity_sha256', 'first_block_in_sda18', 'pages',
              'present_pages', 'bitmap_sha256')
    require(all(previous['data'][k] == current['data'][k] for k in fields),
            'Data state changed between trials, staying in Android')


def trial(serial, image, out, boot=False, previous=None):
    options = config(image)
    print(json.dumps(options), flush=True)
    if not boot:
        return
    require(shutil.which('adb') and shutil.which('fastboot'), 'Missing platform tools')
    require(serial == usb.SERIAL, 'Incorrect target serial')
    nodes = [n for n in records() if usb.serial(n) == serial]
    require(len(nodes) == 1, 'Target not unique')
    route = usb.Route(nodes[0], serial)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    dump(out / 'image.json', options)
    before = check_data(serial, out, 'before.json')
    if previous is not None:
        check_continuity(json.loads(previous.read_bytes()), before)
        print('Data unchanged from previous return', flush=True)
    old = pmsg(serial)
    identity, switched = enter_bootloader(route, serial)
    recovery_target, check_return = identity, False
    try:
        require(switched, 'Bootloader switch not acknowledged')
        time.sleep(1)
        probe = command(sys.executable, HERE / 'check-tb321fu-prereqs.py', '--json',
                        '--serial', serial, '--image', image, timeout=60, check=False)
        # Never override a contradictory or malformed bootloader report with
        # a later observation. Image-only failures can still return safely.
        recovery_target = None
        report = json.loads(probe.stdout)
        fb = report['fastboot']
        require(fb['ok'] is True and fb['serial'] == serial and fb['slot'] == 'b'
                and all(fb['vars'][k] == v for k, v in SAFE_VARS.items()), 'Unsafe bootloader or slot')
        require(bootloader_identity(route, serial) == identity, 'Bootloader changed during preflight')
        recovery_target = identity
        require(not probe.returncode and report['ok'] is True
                and report['image']['sha256'] == options['image_sha256'], 'Bootloader or image check failed')
        require(config(image) == options, 'Image changed')
        print('Starting one timed RAM boot', flush=True)
        check_return = True
        command('bash', HERE / 'boot-tb321fu-macos.sh', '--serial', serial, '--image', image, timeout=65)
        recovery_target = None
        result = observe(route, options, out)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError):
        if recovery_target is not None:
            requested = return_if_safe(route, serial, recovery_target)
            check_return = requested or check_return
            if not requested:
                print('Original bootloader or safe slot unconfirmed. No recovery reboot sent.', flush=True)
        raise
    finally:
        if check_return:
            wait_android(route, serial)
            after = check_data(serial, out, 'after.json', before=before)
            require(before['data']['seed_identity_sha256'] == after['data']['seed_identity_sha256']
                    and before['data']['generation'] == after['data']['generation'], 'Data identity changed')
            data = pmsg(serial)
            if data and data != old:
                (out / 'pmsg.bin').write_bytes(data)
                print('New pmsg', hashlib.sha256(data).hexdigest(), flush=True)
    require(result['fresh'], 'Missing or incomplete live snapshots, check pmsg')
    require(audio_silent(result['snapshots']), 'Audio activity during muted trial')
    if options.get('sensor_stats'):
        require(result['sensors']['complete'], 'Missing or inconsistent live sensor counts')
    if options.get('host_vm'):
        require(result['host_vm']['complete'] and not result['read_diagnostics'].get('host_vm_changed'),
                'Missing or inconsistent user-space Mach host statistics')
    if options.get('host_sched'):
        require(result['host_sched']['complete'] and not result['read_diagnostics'].get('host_sched_changed'),
                'Missing or inconsistent processor-set or wakeup statistics')
    if options.get('load_stats'):
        require(result['load']['complete'] and not result['read_diagnostics'].get('cpu_history_invalid'),
                'Missing or inconsistent CPU history')
    if options.get('startup_stats'):
        require(result['startup']['complete'] and not result['read_diagnostics'].get('startup_history_invalid'),
                'Missing or inconsistent startup counters')
    _require_histories(options, result)
    if options.get('early'):
        require(result.get('early'), 'Missing startup history')
    expected = set(enabled_probes(options))
    if expected:
        require(set(result['probes']) == expected, 'Missing probe report')
        require(all(row['ok'] for row in result['probes'].values()), 'Check skipped or failed probes')
        for kind in expected.intersection(STREAMS):
            require(complete_stream(result, kind), f'{kind} stream did not close cleanly')
        if options.get('frame_progress'):
            require(complete_stream(result, 'frame'), 'Frame progress stream did not close cleanly')
        if options.get('swdecode_progress'):
            require(complete_swdecode_stream(result), 'Software decoder stream not confirmed complete')
        if options.get('av_hd'):
            narrow = options.get('av_main720') or options.get('av_reader329') or options.get('av_player349')
            resolution = '720p' if narrow else '1080p'
            require(av_hd_matches(result['probes']['av'], result['snapshots']),
                    f'{resolution} AVFoundation reader window not verified')
        if options.get('swdecode_hd'):
            require(swdecode_hd_matches(result['probes']['swdecode'], result['snapshots']),
                    '1080p software decoder window not verified')
        if options.get('cv_transfer'):
            require(cv_transfer_matches(result['probes']['cv'], result['snapshots']),
                    'CV transfer window not verified')
        if options.get('app_media'):
            require(result['probes']['app']['media']['status'] == 'ok', 'Interface media list not verified')
        if options.get('app_cpu_events'):
            require(app_events_match(result['probes']['app'], result['snapshots'],
                                     irq_observe157=options.get('app_irq_observe157', False),
                                     usage291=options.get('app_usage291', False),
                                     usage320=options.get('app_usage320', False)),
                    'CPU events require five matched power observations')
        if options.get('vt_sequence'):
            require(complete_sequence(result['probes']['av']), 'Iris sequence not verified')
    if options['video']:
        require(result['video'] is not None, 'No video results')
        require(result['video']['ok'], 'Video results received, inspect failed clips and AUX5')
        if options.get('vt_fixture'):
            require(complete_fixture(result['video']), 'Iris first picture not verified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', '-s', required=True)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True, help='New private directory for one trial')
    parser.add_argument('--previous', type=Path, help='Require exact Data continuity with a previous after.json')
    parser.add_argument('--boot', action='store_true', help='Reboot from Android and RAM boot once. Default is offline validation.')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        trial(args.serial, args.image.resolve(), args.out, args.boot, args.previous)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)


if __name__ == '__main__':
    main()
