#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare two timed captures against their original RAM images, entirely offline.

Use --images DIR BASELINE_DIR CHANGED_DIR. Each capture directory has the
image tag as its basename. Requires the packer's local TianoCompress, mcopy
and codesign tools. Only private temporary files are written. Exit 0 means the
controls match. Inspect each capture_and_probes_ok before interpreting timings.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import plistlib
import re
import runpy
import statistics
import struct
import subprocess
import tempfile
import tomllib
import zlib

import tb321fu_ipados27_live as live
from tb321fu_ipados27_gate2 import (HD_ASSET_NAME, HD_ASSET_SHA, HD_HEVC_NAME, HD_HEVC_SHA,
                                    HEVC_MAIN_MARKER, MAIN720_NAME, MAIN720_SHA, MAIN720_BYTES,
                                    PLAIN377_NAME, PLAIN377_SHA, PLAIN377_BYTES,
                                    SILENT_KERNEL, VT_SYNC271_KERNEL, check_av_sync271_worker,
                                    check_av_format305_kernel,
                                    hd_asset, hevc_main_report)
from tb321fu_ipados27_results import summarize, pick

HERE = Path(__file__).resolve().parent
BOARD = HERE.parent
METAL = 'addons/NativeAdrenoMetal.bundle/'
DRIVER = METAL + 'NativeAdrenoMetal'
SW = 'wifi-bin/tb321fu-swdecode27'
APNG_SHA = 'cb6c68c8363cee31546372290aaa9e4a7276cb2218c475dcf57cb28ef38e1a20'
TIMING = {'tb-rr=1': 'repeat_retry', 'tb-ep=1': 'edge_phase', 'tb-vb=1': 'vb', 'tb-mc-cool=1': 'multicore_cooling',
          'tb-wc=1': 'cache_pacing', 'tb-rssi=1': 'rssi_bounds', 'tb321fu-cpufreq-cap=2700': 'cap2700'}
DIGESTS = ('kernel_sha256', 'fd_sha256', 'vroot_policies_sha256', 'data_seed_sha256',
           'owner_trust_sha256', 'addon_sha256')
METAL_FILES = {DRIVER, METAL + '_CodeSignature/CodeResources', METAL + 'gpu-build.json'}
# Map config keys to pack declarations introduced after the first perf jobs.
# Infer only inactive settings and only if the specific declaration is absent.
PERF_DEFAULTS = {
    'draw': 'draw_probe', 'draw_no_vsc': 'draw_no_vsc', 'draw_offline': 'draw_offline',
    'draw_triple': 'draw_triple', 'frame': 'frame_probe', 'av_local': 'av_local',
    'av_marker_stats': 'av_marker_stats', 'swdecode': 'swdecode_probe', 'swdecode_neon': 'swdecode_neon',
    'video_software': 'video_software', 'early': 'early_telemetry', 'repeat_retry': 'repeat_retry',
}
require = live.require


def same(a, b):
    # JSON equality must not equate booleans and integers.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def read(path):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), 'Duplicate JSON key')
        return obj
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def decoder_imports(program):
    """Read the arm64e imports independently of literal strings in the file."""
    with tempfile.TemporaryDirectory(prefix='tb-decoder-') as tmp:
        path = Path(tmp) / 'decoder'
        path.write_bytes(program)
        nm = subprocess.run(['nm', '-arch', 'arm64e', '-uj', path], capture_output=True, timeout=15)
    require(nm.returncode == 0, 'Cannot read decoder imports')
    return set(nm.stdout.splitlines())


def verify_reader329_imports(program, *, plain377=False, native389=False):
    require(type(native389) is bool and (not native389 or plain377 is True), 'Invalid native control selection')
    imports = decoder_imports(program)
    required = {b'_OBJC_CLASS_$_AVAssetReader', b'_OBJC_CLASS_$_AVAssetReaderTrackOutput',
                b'_CMSampleBufferGetImageBuffer', b'_CVPixelBufferLockBaseAddress',
                b'_CVPixelBufferUnlockBaseAddress', b'_CVPixelBufferGetBaseAddressOfPlane',
                b'_CVPixelBufferGetIOSurface', b'_sysctlbyname'}
    require(type(plain377) is bool, 'Invalid uncompressed control selection')
    if plain377:
        required |= {b'_CC_SHA256', b'_CC_SHA256_Init', b'_CC_SHA256_Update', b'_CC_SHA256_Final'}
        require(not any(k.startswith((b'_OBJC_CLASS_$_AVPlayer', b'_OBJC_CLASS_$_AVSampleBufferDisplayLayer'))
                        for k in imports), 'Unexpected player in the dual reader')
    transfer = set()
    if native389:
        transfer = {b'_VTPixelTransferSessionCreate', b'_VTPixelTransferSessionTransferImage',
                    b'_VTPixelTransferSessionInvalidate'}
        required |= {b'_CMBlockBufferGetDataLength', b'_CVPixelBufferCreate', b'_CVPixelBufferGetBaseAddress',
                     b'_CVPixelBufferGetBytesPerRow'}
    require(required <= imports and {k for k in imports if k.startswith((b'_VT', b'_kVT'))} == transfer and
            (b'_CMBlockBufferCopyDataBytes' in imports) is native389 and
            b'_kCVPixelBufferIOSurfacePropertiesKey' not in imports,
            'Unexpected decoded reader imports')


def verify_player349_imports(program):
    imports = decoder_imports(program)
    required = {b'_OBJC_CLASS_$_AVPlayer', b'_OBJC_CLASS_$_AVPlayerItem', b'_OBJC_CLASS_$_AVPlayerItemVideoOutput',
                b'_CVPixelBufferLockBaseAddress', b'_CVPixelBufferUnlockBaseAddress',
                b'_CVPixelBufferGetBaseAddressOfPlane', b'_CVPixelBufferGetBytesPerRowOfPlane',
                b'_CVPixelBufferGetWidthOfPlane', b'_CVPixelBufferGetHeightOfPlane',
                b'_CVPixelBufferGetPlaneCount', b'_sysctlbyname'}
    excluded = {b'_kCVPixelBufferIOSurfacePropertiesKey', b'_CVPixelBufferGetIOSurface',
                b'_CMBlockBufferCopyDataBytes', b'_CMSampleBufferGetImageBuffer',
                b'_OBJC_CLASS_$_AVPlayerLayer', b'_OBJC_CLASS_$_AVSampleBufferDisplayLayer'}
    require(required <= imports and not imports & excluded and
            not any(k.startswith((b'_VT', b'_kVT', b'_OBJC_CLASS_$_AVAssetReader')) for k in imports),
            'Unexpected paused player imports')


def verify_sample420_imports(program):
    imports = decoder_imports(program)
    required = {b'_CVPixelBufferCreateWithPlanarBytes', b'_CVPixelBufferLockBaseAddress',
                b'_CMVideoFormatDescriptionCreateForImageBuffer', b'_CMVideoFormatDescriptionMatchesImageBuffer',
                b'_CMSampleBufferCreateReadyWithImageBuffer', b'_CMSampleBufferGetImageBuffer',
                b'_CMSampleBufferGetPresentationTimeStamp', b'_CMSampleBufferGetDuration'}
    require(required <= imports and b'_CGImageCreate' not in imports,
            'Invalid 420v sample imports')


def verify_clips(program, neon, *, hd=False, progress=False, alloc=False, footprint=False, base_dispatch=False,
                 hevc_first=False, parts=False, early_asset=False, local_url=False, cost=False, cores=False,
                 color=False, spans=False, pixels=False, asset_pixels=False, pixel_qos=False, pixel_user=False,
                 pixel_map=False, pixel_hevc=False, pixel_prep=False, sample420=False):
    require(type(pixels) is bool and (not pixels or
            (parts is True and early_asset is False and local_url is False)), 'Invalid per-frame RGB mode')
    require(type(asset_pixels) is bool and (not asset_pixels or
            (early_asset is True and pixels is False and cost is False)), 'Invalid asset RGB mode')
    full_frame = pixels or asset_pixels
    require(type(pixel_qos) is bool and (not pixel_qos or asset_pixels) and
            type(pixel_user) is bool and (not pixel_user or pixel_qos), 'Invalid pixel QoS mode')
    require(type(pixel_map) is bool and (not pixel_map or pixel_qos), 'Invalid pixel CPU sampling mode')
    require(type(pixel_hevc) is bool and (not pixel_hevc or (pixel_map and pixel_user and hevc_first is False)),
            'Invalid HEVC-first pixel mode')
    require(program.count(b'TB321FU_SW_PIXEL_HEVC_118\x00') == int(pixel_hevc),
            'Unexpected HEVC-first pixel binary')
    require(type(pixel_prep) is bool and (not pixel_prep or pixel_hevc),
            'Invalid HEVC pixel preparation mode')
    require(program.count(b'TB321FU_SW_PIXEL_PREP_121\x00') == int(pixel_prep) and
            program.count(b'"prep":') == int(pixel_prep) and
            program.count(b',"prep":[%u,%u,%u,%u,%u,%s]}\n\x00') == int(pixel_prep),
            'Unexpected HEVC pixel preparation binary')
    require(type(sample420) is bool and (not sample420 or pixel_prep),
            'Invalid 420v sample mode')
    for token in (b'TB321FU_SW_SAMPLE420_133\x00', b'"buf36"', b'"buf_crc32"'):
        require(program.count(token) == int(sample420), 'Unexpected 420v sample binary')
    if sample420:
        require(program.count(b'"platform":"ipados","version":14,"engine":"ffmpeg-9.0.2-neon"') == 1 and
                program.count(b',"ends36":"%s","buf36":"%s","buf_crc32":%u\x00') == 1 and
                b'"rgb36"' not in program and b'"rgb_crc32"' not in program,
                'Unexpected 420v sample format')
        verify_sample420_imports(program)
    for step, selected in ((b'pxasset', asset_pixels and not pixel_qos),
                           (b'pxkeep', pixel_qos and not pixel_map and not pixel_user),
                           (b'pxuser', pixel_user and not pixel_map),
                           (b'pxstay', pixel_map and not pixel_user),
                           (b'pxmove', pixel_map and pixel_user and not pixel_hevc),
                           (b'pxhevc', pixel_hevc and not pixel_prep), (b'pxprep', pixel_prep and not sample420),
                           (b'px420v', sample420), (b'sbuf', sample420)):
        marker = b'\x00' + step + b'\x00'
        require((marker in program) is selected and program.find(marker) == program.rfind(marker),
                'Unexpected decoder asset step')
    require(program.count(b'TB321FU_SW_PIXEL_QOS_112\x00') == int(pixel_qos) and
            program.count(b'TB321FU_SW_PIXEL_USER_112\x00') == int(pixel_user) and
            program.count(b',"qos":[') == int(pixel_qos) and
            program.count(b'qos_error\x00') == int(pixel_qos), 'Unexpected pixel QoS binary')
    require(program.count(b'TB321FU_SW_PIXEL_MAP_113\x00') == int(pixel_map) and
            program.count(b'"core":') == int(pixel_map) and
            program.count(b',"core":"%s"') == int(pixel_map), 'Unexpected per-frame CPU sampling binary')
    if pixel_qos:
        require(b'_pthread_get_qos_class_np' in program and
                (b'_pthread_set_qos_class_self_np' in program) is pixel_user, 'Wrong decoder thread QoS calls')
    rgba = full_frame and not sample420
    require(program.count(b'TB321FU_SW_ASSET_PIXELS_111\x00') == int(asset_pixels) and
            program.count(b'TB321FU_SW_PIXELS_110\x00') == int(full_frame) and
            program.count(b'"rgb36":"') == int(rgba) and program.count(b'"rgb_crc32":') == int(rgba) and
            (not full_frame or (b'parts\x00' not in program and
                              program.count(b'\x00pixels\x00') == int(pixels) and
                              (not asset_pixels or b'\x00asset\x00' not in program))), 'Unexpected per-frame RGB binary')
    require(type(spans) is bool and (not spans or color is True), 'Invalid color timing mode')
    require(program.count(b'TB321FU_SW_SPANS_106\x00') == int(spans) and
            (b'"ends36":"' in program) is (spans or full_frame) and
            (b'"frame_end_hex":"' in program) is (color and not spans) and
            (not spans or b'\x00color\x00' not in program), 'Unexpected color timing binary')
    require(type(color) is bool and (not color or cores is True), 'Invalid first-frame color mode')
    for token in (b'TB321FU_SW_COLOR_104\x00', b'"rgba":'):
        require((token in program) is color, 'Unexpected first-frame color binary')
    require(type(cores) is bool and (not cores or cost is True), 'Invalid logical CPU mode')
    require((b'\x00cores\x00' in program) is (cores and not color), 'Unexpected CPU checkpoint start')
    require((b'"cores":"%s"' in program) is cores and
            (b'_pthread_cpu_number_np' in program) is (cores or pixel_qos), 'Unexpected CPU checkpoint binary')
    require(type(cost) is bool and (not cost or early_asset is True), 'Invalid software timing mode')
    for token in (b'"prep_us"', b'"cost_us"', b'"prefix16_us"'):
        require((token in program) is cost, 'Unexpected software decoder timing fields')
    require(type(local_url) is bool and (not local_url or (parts is True and early_asset is False)),
            'Invalid local AVC URL mode')
    require((b'url_error\x00' in program) is local_url, 'Unexpected local AVC URL marker')
    require(type(early_asset) is bool and (not early_asset or parts is True), 'Invalid early asset mode')
    require((b'asset_error\x00' in program) is early_asset, 'Unexpected early asset marker')
    if early_asset or local_url:
        require(b'parts\x00' not in program and program.count(hd_asset()) == 1,
                'Invalid embedded 1080p AVC asset')
    require(type(parts) is bool and (not parts or
            (footprint is True and base_dispatch is False and hevc_first is False)),
            'Invalid first-packet phase mode')
    require((b'"kib":[%d,%d],"retry":%u' in program) is parts, 'First-packet retry field mismatch')
    if parts:
        first = (b'px420v\x00' if sample420 else b'pxprep\x00' if pixel_prep else b'pxhevc\x00' if pixel_hevc else
                 b'pxmove\x00' if pixel_map and pixel_user else b'pxstay\x00' if pixel_map else
                 b'pxuser\x00' if pixel_user else b'pxkeep\x00' if pixel_qos else
                 b'pxasset\x00' if asset_pixels else b'pixels\x00' if pixels else
                 b'spans\x00' if spans else b'color\x00' if color else
                 b'cores\x00' if cores else b'cost\x00' if cost else b'url\x00' if local_url else
                 b'asset\x00' if early_asset else b'parts\x00')
        require((b'\x00cost\x00' in program) is (cost and not cores), 'Unexpected software timing start')
        require(all(m in program for m in (first, b'slice\x00', b'mark\x00')),
                'First-packet phase markers missing')
    require(type(hevc_first) is bool and (not hevc_first or footprint is True and base_dispatch is False),
            'Invalid HEVC order control')
    require((b"hevc1\x00" in program) is hevc_first, 'HEVC order marker mismatch')
    require(type(base_dispatch) is bool and (not base_dispatch or footprint is True), 'Invalid FFmpeg dispatch mode')
    require((b"base8\x00" in program) is base_dispatch, 'FFmpeg dispatch marker mismatch')
    require(type(footprint) is bool and (not footprint or alloc is True), 'Invalid AVC memory mode')
    require((b'"kib":[%d,%d]' in program) is footprint, 'Self memory marker mismatch')
    require(type(alloc) is bool and (not alloc or progress is True), 'Invalid AVC allocation mode')
    markers = (b'\0ready\0', b'\0denied\0', b'\0reject\0', b'\0sent\0')
    require(all(marker in program for marker in markers) is alloc, 'First AVC buffer marker mismatch')
    require(type(progress) is bool and (not progress or hd is True), 'Invalid software progress mode')
    require((b'"step":"%s"' in program) is progress, 'Software progress marker mismatch')
    folder = BOARD / 'tools/tb321fu-swdecode27'
    tool = runpy.run_path(str(folder / 'build.py'))
    require(type(hd) is bool, 'Invalid software decoder resolution')
    versions = re.findall(rb'"version":([0-9]+)', program)
    if hd:
        major = (14 if sample420 else 13 if pixel_prep else 12 if pixel_hevc else 11 if pixel_map else
                 10 if pixel_qos else 9 if asset_pixels else
                 8 if pixels else 7 if spans else 6 if color else 5 if cores else 4 if cost else 3)
        require(neon is True and versions == [str(major).encode('ascii')] and
                program.count(b'"frame_end_us"') == (0 if color or full_frame else 1),
                'Missing 1080p software decoder metadata')
        for clip in runpy.run_path(str(folder / 'hd.py'))['clips']():
            require(program.count(clip['data']) == 1, '1080p compressed clip mismatch')
    else:
        require(not {b'10', b'11', b'12', b'13', b'14'}.intersection(versions) and b'"frame_end_us"' not in program,
                'Unexpected 1080p software decoder metadata')
        fixture = (BOARD / 'patches/video/Tb321fuVideoClips.json').read_bytes()
        require(sha(fixture) == tool['FIXTURE_SHA'], 'Unexpected software decoder fixtures')
        for movie in json.loads(fixture)[:2]:
            stream = b''.join(b'\0\0\0\1' + base64.b64decode(u, validate=True) for u in movie['units'])
            require(sha(stream) == movie['annex_b_sha256'] and stream in program, 'Compressed clip mismatch')
    for mode, engine in enumerate(('software', 'neon')):
        marker = (tool['RELEASE'] + '-' + engine).encode()
        require((marker in program) == (mode == int(neon)), 'Software decoder engine mismatch')


def code_hash(work, body, detached=None):
    path = work / 'code'
    path.write_bytes(body)
    cmd = ['codesign', '--display', '--verbose=4']
    if detached is not None:
        sig = work / 'signature'
        sig.write_bytes(detached)
        cmd += ['--detached', sig]
    info = subprocess.run([*cmd, path], check=True, capture_output=True, timeout=15).stderr
    matches = re.findall(rb'^CDHash=([0-9a-f]{40})$', info, re.M)
    require(len(matches) == 1, 'Missing or ambiguous code digest')
    return matches[0].decode()


def perf_jobs(plist, report, hashes):
    jobs = plistlib.loads(plist)['LaunchDaemons']
    expected = {}
    for kind in ('cpu', 'gpu', 'telemetry'):
        label = 'org.unixnu.tb321fu.' + kind + '27'
        binary = 'tb321fu-' + kind + '27'
        require('wifi-bin/' + binary in hashes, 'Missing performance executable')
        args = ['/usr/libexec/' + binary] + ([] if kind == 'telemetry' else ['--timed-probe'])
        expected['/System/Library/LaunchDaemons/' + label + '.plist'] = dict(
            Label=label, ProgramArguments=args, KeepAlive=False, RunAtLoad=True, UserName='mobile',
            ProcessType='Background')
    actual = {k: v for k, v in jobs.items() if re.fullmatch(r'org\.unixnu\.tb321fu\.\w+27', v.get('Label', ''))}
    require(len(jobs) == report['timed_tools']['original_jobs'] + len(expected) and same(actual, expected),
            'Unexpected performance job, argument or override')


def verify_apng(body, mode, enabled):
    markers = (b'TB321FU_APP_APNG_114\x00', b',"apng":{', b'"var_read_only":', b'"copy_errors":', b'"over_errors":')
    require(all(body.count(k) == int(enabled) for k in markers), 'Unexpected APNG reader binary')
    # A normal app binary can also carry unrelated PNGs. Bind only the fixed 530-byte fixture.
    images = re.finditer(b'\x89PNG\r\n\x1a\n', body)
    require(sum(sha(body[m.start():m.start()+530]) == APNG_SHA for m in images) == int(enabled),
            'Unexpected APNG fixture')
    if enabled:
        conflicts = (b'jpeg420\x00', b'"jpeg420":', b'webp\x00', b'heic\x00', b'"heic_rgb":',
                     b'"text_timing":', b'"pcm":', b'"rate":', b'"planar":', b'"resume":')
        require(mode == 0o755 and not any(k in body for k in conflicts), 'Mixed APNG reader binary')


def addon(data, report, work):
    """Compare content and modes without creating any paths named by the archive."""
    hd_reader = report.get('av_hd', False)
    hevc = report.get('av_hd_hevc', False)
    jpeg420, apng = live.app_image_modes(report)
    cpu_events = report.get('app_cpu_events', False)
    joint = report.get('app_irq_observe157', False)
    usage = report.get('app_usage291', False)
    early_usage = report.get('app_usage320', False)
    full_frame = live.swdecode_pixels_mode(report)
    asset_pixels = report.get('swdecode_asset_pixels', False)
    heic_rgb = report.get('app_heic_rgb', False)
    require(type(heic_rgb) is bool and (not heic_rgb or (
            report.get('app_media') is True and report.get('app_image_pair') is True and
            report.get('app_image_eager', False) is False and report.get('app_text_profile', False) is False)),
            'Unexpected HEIC RGB mode')
    require(type(hd_reader) is bool and type(hevc) is bool and (not hevc or hd_reader),
            'Unexpected HD reader mode')
    delivery = report.get('av_delivery', False)
    idr = report.get('av_idr', False)
    handoff = report.get('av_handoff', False)
    shared = report.get('av_shared', False)
    eligibility = live.av_eligibility_mode(report)
    main720 = report.get('av_main720', False)
    reader329 = report.get('av_reader329', False)
    plain377 = report.get('av_plain377', False)
    native389 = report.get('av_native389', False)
    error399 = report.get('av_error399', False)
    player349 = report.get('av_player349', False)
    clip720 = main720 or reader329 or player349
    surface185 = report.get('av_surface185', False)
    wait215 = report.get('av_wait215', False)
    async215 = report.get('av_async215', False)
    port227 = report.get('av_port227', False)
    record227 = report.get('av_record227', False)
    hevc_main_report(report)
    require(type(shared) is bool and (not shared or handoff is True), 'Unexpected HEVC shared pool mode')
    require(type(handoff) is bool and (not handoff or idr is True), 'Unexpected HEVC handoff mode')
    require(type(idr) is bool and (not idr or (
            hevc and delivery is False and report.get('av_probe') is True and report.get('av_local') is True and
            report.get('av_marker_stats', False) is False and report.get('muted_adsp') is True and
            report.get('vt_sequence', False) is False and report.get('vt_fixture', False) is False)),
            'Unexpected HEVC IDR mode')
    require(type(delivery) is bool and (not delivery or (
            hevc and report.get('av_probe') is True and report.get('av_local') is True and
            report.get('av_marker_stats', False) is False and report.get('muted_adsp') is True)),
            'Unexpected AV delivery mode')
    hd_name, hd_sha = ((MAIN720_NAME, MAIN720_SHA) if clip720 else
                       (HD_HEVC_NAME, HD_HEVC_SHA) if hevc else (HD_ASSET_NAME, HD_ASSET_SHA))
    magic, count, reserved, size = struct.unpack_from('<8sIIQ', data)
    require(magic == b'NGPUADD2' and not reserved and size == len(data) == report['addon_bytes']
            and 0 < count <= 4096, 'Invalid addon header')
    entries, hashes, cache = {}, {}, {}
    at = 24
    for _ in range(count):
        n, mode, raw, packed = struct.unpack_from('<IIQQ', data, at)
        at += 24
        require(1 < n <= 160 and data[at+n-1] == 0 and 0 <= raw <= 128 << 20, 'Invalid addon entry')
        name = data[at:at+n-1].decode()
        require(name not in entries and '\0' not in name, 'Repeated addon entry')
        at += (n + 7) & ~7
        inflater = zlib.decompressobj()
        body = inflater.decompress(data[at:at+packed], raw + 1)
        require(inflater.eof and not inflater.unused_data and len(body) == raw, 'Invalid compressed member')
        at += (packed + 7) & ~7
        if plain377 and name == 'wifi-bin/' + PLAIN377_NAME:
            require(len(body) == PLAIN377_BYTES, 'Wrong uncompressed control length')
        if clip720 and name == 'wifi-bin/' + MAIN720_NAME:
            require(len(body) == MAIN720_BYTES, 'Wrong HEVC Main 720p length')
        entries[name] = (mode, sha(body))
        if name in ('xpc/launchd.plist', 'xpc/launchd.plist.sig'):
            cache[name] = body
        if body[:4] in (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe'):
            hashes[name] = code_hash(work, body)
        if name == SW:
            verify_clips(body, report['swdecode_neon'], hd=report.get('swdecode_hd', False),
                         progress=report.get('swdecode_progress', False),
                         alloc=report.get('swdecode_alloc', False),
                         footprint=report.get('swdecode_footprint', False),
                         base_dispatch=report.get('swdecode_base_dispatch', False),
                         hevc_first=report.get('swdecode_hevc_first', False),
                         parts=report.get('swdecode_parts', False),
                         local_url=report.get('swdecode_local_url', False),
                         early_asset=report.get('swdecode_early_asset', False),
                         cost=report.get('swdecode_cost', False),
                         **({'cores': report['swdecode_cores']} if 'swdecode_cores' in report else {}),
                         **({'color': True} if report.get('swdecode_color') is True else {}),
                         **({'spans': True} if report.get('swdecode_spans') is True else {}),
                         **({'pixels': True} if full_frame and not asset_pixels else {}),
                         **({'asset_pixels': True} if asset_pixels else {}),
                         **({'pixel_qos': True} if report.get('swdecode_pixel_qos') else {}),
                         **({'pixel_user': True} if report.get('swdecode_pixel_user') else {}),
                         **({'pixel_map': True} if report.get('swdecode_pixel_map') else {}),
                         **({'pixel_hevc': True} if report.get('swdecode_pixel_hevc') else {}),
                         **({'pixel_prep': True} if report.get('swdecode_pixel_prep') else {}),
                         **({'sample420': True} if report.get('swdecode_sample420') else {}))
        if name == 'wifi-bin/tb321fu-app27':
            verify_apng(body, mode, apng)
            require(body.count(b'TB321FU_APP_CPU_EVENTS_115\x00') == int(cpu_events) and
                    body.count(b',"cpu_events":[') == int(cpu_events) and
                    body.count(b'"cpu_events":') == int(cpu_events), 'Unexpected app CPU event binary')
            require(body.count(b'TB321FU_APP_IRQ_OBSERVE_157\x00') == int(joint) and
                    body.count(b'TB321FU_APP_IRQ_OBSERVE_157') == int(joint) and
                    body.count(b',"joint_q12":[') == int(joint) and body.count(b'joint_q12') == int(joint),
                    'Unexpected joint CPU observation binary')
            for enabled, tokens in (
                    (usage, (b'TB321FU_APP_USAGE_291\x00', b'TB321FU_APP_USAGE_291')),
                    (usage and not early_usage, (b',"usage291":', b'usage291')),
                    (early_usage, (b'TB321FU_APP_USAGE_320\x00', b'TB321FU_APP_USAGE_320', b',"usage320":', b'usage320'))):
                require(all(body.count(token) == int(enabled) for token in tokens),
                        'Unexpected self CPU time observation binary')
            if usage:
                expected = {b'_task_info', b'_mach_task_self_', b'_getrusage', b'_mach_timebase_info'}
                require(expected <= decoder_imports(body), 'Missing self CPU time imports')
            require((b'TB321FU_APP_JPEG420_102\x00' in body) is jpeg420 and (not jpeg420 or mode == 0o755),
                    'Unexpected JPEG 4:2:0 reader binary')
            require((b'heic_rgb\x00' in body) is heic_rgb, 'Unexpected HEIC RGB reader binary')
            if heic_rgb:
                require(mode == 0o755 and b'rgbOK\x00' in body and b'rgbPixels\x00' in body and
                        b'CGDataProviderCopyData\x00' in body and b'fill_rgba' not in body,
                        'Unexpected HEIC RGB reader implementation')
        if name == 'wifi-bin/tb321fu-av27':
            check_av_sync271_worker(body, report.get('av_sync271', False),
                                    report.get('av_format305', False), reader329, player349, plain377,
                                    native389, error399)
            for token in (b'TB321FU_AV_SURFACE_185', b'surface_requested', b'has_surface'):
                # The decoded reader observes the returned surface but does not request one.
                expected = surface185 or (reader329 and token == b'has_surface')
                require(body.count(token + b'\x00') == int(expected) and
                        (b'\x00' + token + b'\x00' in body) is expected,
                        'Unexpected AV surface observation marker')
            for token, enabled in ((b'TB321FU_AV_WAIT_215', wait215), (b'TB321FU_AV_ASYNC_215', async215),
                                   (b'TB321FU_AV_PORT_227', port227), (b'TB321FU_AV_RECORD_227', record227)):
                require(body.count(token) == int(enabled) and
                        (b'\x00' + token + b'\x00' in body) is enabled,
                        'Unexpected AV submission mode marker')
            if eligibility or reader329 or player349:
                for ident in (MAIN720_NAME, MAIN720_SHA):
                    token = ident.encode() + b'\x00'
                    require(body.count(token) == int(clip720) and
                            (b'\x00' + token in body) is clip720, 'Unexpected HEVC Main 720p binary')
                if clip720:
                    require(not any(k.encode() + b'\x00' in body for k in (HD_HEVC_NAME, HD_HEVC_SHA)),
                            'Mixed HEVC IDR references')
            for token in (b'eligibility\x00', b'decodable\x00'):
                require(body.count(token) == int(eligibility) and
                        (b'\x00' + token in body) is eligibility, 'Unexpected HEVC eligibility binary')
            block_api = b'_VTDecompressionSessionDecodeFrameWithOutputHandler'
            record_api = b'_VTDecompressionSessionDecodeFrame'
            submit_api = record_api if record227 else block_api
            support = b'_VTIsHardwareDecodeSupported'
            imports = decoder_imports(body) if eligibility else set()
            require((support + b'\x00' in body) is eligibility and
                    (not eligibility or support in imports), 'Unexpected HEVC hardware query')
            if main720:
                surface_api = {b'_CVPixelBufferGetIOSurface', b'_kCVPixelBufferIOSurfacePropertiesKey'}
                require(imports & surface_api == (surface_api if surface185 else set()),
                        'Unexpected HEVC surface imports')
                require((b'_VTDecompressionSessionWaitForAsynchronousFrames' in imports) is wait215 and
                        (not wait215 or imports & {block_api, record_api} == {submit_api}),
                        'Unexpected HEVC wait or submission imports')
            for token in (b'shared_status', b'_kVTDecompressionPropertyKey_PixelBufferPoolIsShared'):
                require((token + b'\x00' in body) is shared, 'Unexpected HEVC shared pool binary')
            if idr:
                required = (b'AVAssetReaderTrackOutput', submit_api,
                            b'reader_us', b'vt_us', b'pixel_status', b'hardware_status')
                excluded = (b'luma_verified', b'marker_info', b'delivery')
                for token in (b'handoff', b'counters', b'kern.tb321fu.vtdelivery27', b'kern.tb321fu.vtraster27'):
                    require((token + b'\x00' in body) is handoff, 'Unexpected HEVC handoff binary')
                require(mode == 0o755 and all(k + b'\x00' in body for k in required) and
                        not any(k + b'\x00' in body for k in excluded), 'Unexpected HEVC IDR reader binary')
            elif reader329 or player349:
                require(mode == 0o755, 'Unexpected decoded output mode')
                if player349:
                    verify_player349_imports(body)
                else:
                    verify_reader329_imports(body, plain377=plain377, native389=native389)
            else:
                require(mode == 0o755 and (b'luma_verified\x00' in body) is hd_reader and
                        (b'marker_info\x00' in body) is hevc and
                        (b'kern.tb321fu.vtdelivery27\x00' in body) is delivery and
                        (not hd_reader or (b'delivery\x00' in body) is delivery),
                        'Unexpected AVFoundation reader binary')
            if hd_reader:
                output = b'AVPlayerItemVideoOutput' if player349 else b'AVAssetReaderTrackOutput'
                require(hd_name.encode() + b'\x00' in body and hd_sha.encode() + b'\x00' in body
                        and output in body, 'Unexpected AVFoundation input manifest')
        if name == 'wifi-bin/tb321fu-gpu27':
            require(b'"version":4' in body, 'Unexpected GPU probe binary')
    require(at == size and list(entries) == report['addon_files'], 'Addon file list mismatch')
    require(not (jpeg420 or apng) or 'wifi-bin/tb321fu-app27' in entries, 'Missing app image reader')
    require(not heic_rgb or 'wifi-bin/tb321fu-app27' in entries, 'Missing HEIC RGB reader')
    if full_frame:
        allowed = 'wifi-bin/' + HD_ASSET_NAME if asset_pixels else None
        require(SW in entries and entries[SW][0] == 0o755 and report.get('muted_adsp') is True and
                not any(k != allowed and (k.lower().endswith('.mp4') or k.startswith('wifi-bin/tb321fu-av27-'))
                        for k in entries),
                'Unexpected per-frame RGB software decoder payload')
    if 'swdecode_spans' in report:
        spans = report['swdecode_spans']
        require(type(spans) is bool and (not spans or report.get('swdecode_color') is True),
                'Missing color timing decoder')
    if 'swdecode_color' in report:
        color = report['swdecode_color']
        require(type(color) is bool and (not color or
                (SW in entries and entries[SW][0] == 0o755 and report.get('swdecode_cores') is True)),
                'Missing color-checking software decoder')
    if 'swdecode_cores' in report:
        cores = report['swdecode_cores']
        require(type(cores) is bool and (not cores or
                (SW in entries and report.get('swdecode_cost') is True)),
                'Missing observed software decoder')
    if 'swdecode_cost' in report:
        cost = report['swdecode_cost']
        require(type(cost) is bool and (not cost or
                (SW in entries and report.get('swdecode_early_asset') is True and
                 report.get('muted_adsp') is True)), 'Missing timed software decoder')
    if hd_reader:
        clip = 'wifi-bin/' + hd_name
        if plain377:
            require(entries.get('wifi-bin/' + PLAIN377_NAME) == (0o644, PLAIN377_SHA),
                    'Wrong uncompressed control payload')
        require('wifi-bin/tb321fu-av27' in entries and SW not in entries and
                entries.get(clip) == (0o644, hd_sha) and
                [k for k in entries if k.lower().endswith('.mp4')] == [clip], 'Wrong AVFoundation HD payload')
    if report.get('swdecode_early_asset') or report.get('swdecode_local_url'):
        clip = 'wifi-bin/' + HD_ASSET_NAME
        require(SW in entries and entries.get(clip) == (0o644, HD_ASSET_SHA) and
                [k for k in entries if k.lower().endswith('.mp4')] == [clip], 'Wrong AVC asset payload')
    if 'metal_executable_sha256' in report:
        require(entries[DRIVER][1] == report['metal_executable_sha256'], 'Metal executable mismatch')
    plist = 'xpc/launchd.plist'
    require(entries[plist][1] == report['timed_tools']['output_sha256'], 'Launch job digest mismatch')
    if 'wifi-bin/tb321fu-gpu27' in entries:
        perf_jobs(cache[plist], report, hashes)
    hashes[plist] = code_hash(work, cache[plist], cache[plist + '.sig'])
    require(sorted(set(hashes.values())) == report['addon_cdhashes'], 'Addon signature digest mismatch')
    return entries, hashes


def payload(path, report):
    """Read back the same payload files that the packer checked before compression."""
    variant = report['variants']['live']
    core = (BOARD.parent / 'refs/UniXNU/scripts/unixnu/ramdisk.py' if (BOARD.parent / 'refs/UniXNU/scripts/unixnu/ramdisk.py').is_file() else BOARD.parent / 'refs-ipados27/UniXNU/scripts/unixnu/ramdisk.py')
    decode = runpy.run_path(str(core))['decode']
    with tempfile.TemporaryDirectory(prefix='tb-compare-') as tmp:
        work = Path(tmp)
        fat, packed = work / 'image.fat', work / 'payload'
        with path.open('rb') as stream:
            require(stream.read(8) == b'ANDROID!', 'Unexpected image header')
            stream.seek(0x10c0)
            require(sha(stream.read(0x300000)) == report['fd_sha256'], 'Firmware mismatch')
            stream.seek(0x302000)
            length = variant['unxnfat1_bytes']
            require(0 < length <= variant['image_bytes'], 'Payload size mismatch')
            blob = stream.read(length)
            require(len(blob) == length and blob.startswith(b'UNXNFAT1') and not any(stream.read()),
                    'Invalid embedded payload')
            packed.write_bytes(blob)
            del blob
        decode(packed, fat, BOARD.parent / 'mu-silicium/Mu_Basecore')
        require(fat.stat().st_size == variant['logical_fat_bytes'], 'FAT size mismatch')

        def member(name):
            return subprocess.run(['mcopy', '-i', fat, '::/EFI/UniXNU/' + name, '-'],
                                  check=True, capture_output=True, timeout=30).stdout

        menu = tomllib.loads(member('unixnu.toml').decode())
        entries = [e for e in menu['entry'] if e.get('type') != 'action']
        require(menu['boot']['default'] == 'xnu' and not menu.get('driver') and len(entries) == 1
                and entries[0]['id'] == entries[0]['type'] == 'xnu'
                and entries[0]['path'] == 'Payloads/kernel.macho'
                and entries[0]['initrd'] == 'Payloads/scratch-data.img'
                and entries[0]['args'] == variant['kernel_args'], 'Boot menu or argument mismatch')
        del entries[0]['args']  # Compared separately, preserving argument order.
        for name, key in (('kernel.macho', 'kernel_sha256'), ('kernel.macho.trustcache', 'owner_trust_sha256'),
                          ('kernel.macho.vroot', 'vroot_policies_sha256'), ('scratch-data.img', 'data_seed_sha256'),
                          ('kernel.macho.adt', 'adt_sha256'), ('kernel.macho.gpuaddon', 'addon_sha256')):
            body = member('Payloads/' + name)
            require(sha(body) == (variant if key == 'adt_sha256' else report)[key], 'Embedded digest mismatch')
            if key == 'kernel_sha256':
                require(SILENT_KERNEL in body, 'Missing silent kernel marker')
                require((HEVC_MAIN_MARKER in body) is hevc_main_report(report),
                        'HEVC Main lab declaration and embedded kernel differ')
                output = report.get('av_reader329', False) or report.get('av_player349', False)
                require(body.count(VT_SYNC271_KERNEL) == int(output or report.get('av_sync271', False)),
                        'AV direct-sync declaration and embedded kernel differ')
                require(check_av_format305_kernel(body, output or report.get('av_format305', False)),
                        'AV format counter declaration and embedded kernel differ')
                require((b'early27\0' in body) is report.get('early_telemetry', False),
                        'Startup telemetry does not match kernel')
            if key == 'owner_trust_sha256':
                trust = report['trust_info']
                count = struct.unpack_from('<I', body)[0]
                require(1 < count <= 64 and count == trust['final_modules'] == trust['base_modules'] + 1,
                        'Invalid trust module count')
                offset = struct.unpack_from('<I', body, count * 4)[0]
                base = sha(body[:offset])
                version, _, n = struct.unpack_from('<I16sI', body, offset)
                step = {0: 20, 1: 22, 2: 24}[version]
                require(offset + 24 + n * step == len(body), 'Invalid local signature list')
                added = [body[i:i+20].hex() for i in range(offset + 24, len(body), step)]
                require(added == trust['appended_cdhashes'] == sorted(set(added))
                        and set(added) <= set(report['addon_cdhashes']), 'Signature list mismatch')
            if key == 'addon_sha256':
                files, hashes = addon(body, report, work)
        return dict(menu=menu, base=base, files=files, hashes=hashes)


def record(folder, images):
    require(re.fullmatch('[a-zA-Z0-9_-]+', folder.name), 'Invalid capture tag')
    prefix = 'tb321fu_ipados27_' + folder.name
    path = images / (prefix + '_live.img')
    report = read(images / (prefix + '_report.json'))
    cfg = live.config(path)
    require(not cfg.get('swdecode_hd'), '1080p sequences cannot be used for a 720p NEON comparison')
    actual = read(folder / 'image.json')
    # Early telemetry-only runs predate the optional probes. Never infer
    # enabled options or tolerate a disagreement with any recorded value.
    if not live.enabled_probes(cfg) and not cfg['video']:
        required = {'image_sha256', 'kernel_sha256', 'seconds', 'vb', 'muted_adsp', 'video'}
        for key in cfg.keys() - required - actual.keys():
            if cfg[key] is None or cfg[key] is False:
                actual[key] = cfg[key]
    # A missing setting must be both absent in that era's pack report and
    # disabled in the actual image. Payload readback checks the executable
    # list, performance job arguments, kernel history support and boot flags.
    optional = PERF_DEFAULTS if cfg['perf'] else ('draw_triple', 'av_marker_stats', 'swdecode_neon',
                                                  'repeat_retry', 'frame')
    for key in optional:
        if (key not in actual and PERF_DEFAULTS[key] not in report
                and (cfg[key] is False or cfg[key] is None)):
            actual[key] = cfg[key]
    require(same(actual, cfg), 'Recorded modes or image digest differ from the pack')
    require(report['audio_workers_disabled'] is True and 75 <= cfg['seconds'] <= 95,
            'Require a silent timed live image')
    result = summarize(folder)
    require(result['fresh'] and result['metadata_ok'] and result['silent'], 'Stale, unsafe or non-silent capture')
    capture = read(folder / 'live.json')
    expected = set(live.enabled_probes(cfg))
    require(not cfg['video'] and expected in (set(), {'draw'}, {'swdecode'}, {'cpu', 'gpu'})
            and set(capture.get('probes', {})) == expected
            and {p.stem for p in folder.glob('*.jsonl')} == expected, 'Missing or unexpected probes')
    jobs = report['timed_tools']
    require(jobs['original_entries_preserved'] is True and
            sorted(jobs['added_jobs']) == sorted('/System/Library/LaunchDaemons/org.unixnu.tb321fu.' + k + '27.plist'
                                                 for k in expected | {'telemetry'}), 'Unexpected jobs')
    for kind in expected:
        row = result['perf'][kind] if cfg['perf'] else result[kind]
        require(row and row['temperature_matches'], 'Missing probe or unmatched thermal sample')
        live.check_probe_mode(kind, row, cfg)
        if kind == 'gpu':
            require(row['version'] == 4 and row['mode'] == 'poll' and row['work'] == 'full'
                    and (not row['ok'] or row['checked'] == 65536), 'Expected a full v4 Metal readback')
        if kind in ('draw', 'gpu'):
            end = capture['transport'][kind]['end']
            require(end in ('reset', 'timeout', 'eof') and (not row['ok'] or end == 'eof'),
                    'Inconsistent Metal transport')
    before, after = (read(folder / name) for name in ('before.json', 'after.json'))
    require(all(m['ok'] is True and m['sda17_header_matches_backup'] is True for m in (before, after)),
            'Invalid volume verification')
    identity = pick(before['data'], 'pages generation seed_identity_sha256')
    require(same(identity, pick(after['data'], 'pages generation seed_identity_sha256')),
            'Data identity changed')
    require(re.fullmatch('[0-9a-f]{64}', identity['seed_identity_sha256']), 'Invalid Data identity')
    seconds = result['samples_s']
    require(all(t in range(5, cfg['seconds'], 5) for t in seconds) and
            (not cfg['early'] or result['early_s']), 'Invalid sample grid or missing history')
    return dict(path=path, report=report, cfg=cfg, identity=identity, result=result, rows=capture['snapshots'])


def controls(left, right):
    a, b = left['cfg'], right['cfg']
    x, y = left['report'], right['report']
    require(a['image_sha256'] != b['image_sha256'] and same(left['identity'], right['identity']),
            'Identical images or different Data identities')
    args, other = [r['variants']['live']['kernel_args'].split() for r in (x, y)]
    varying = {'image_sha256'}
    changed_files = set()
    if a['swdecode'] and b['swdecode']:
        require(a['swdecode_neon'] is False and b['swdecode_neon'] is True, 'Expected software followed by NEON')
        mode, changed_files = 'swdecode_neon', {SW}
        varying.add(mode)
    elif (a['draw'] and b['draw']) or (a['perf'] and b['perf']):
        variant = 'nodraw' if a['perf'] else 'small'
        require(a['metal_lab'] == 'reference' and b['metal_lab'] == variant,
                'Unmatched Metal variant for this workload')
        mode, changed_files = 'metal_' + variant, METAL_FILES
        varying.update(('metal_lab', 'metal_sha256'))
        check = runpy.run_path(str(HERE / 'check-tb321fu-ipados27-metal-pair.py'))['check']
        check((left['path'], right['path']))
    else:
        added = [s for s in other if s not in args]
        require(not live.enabled_probes(a) and len(added) == 1 and added[0] in TIMING,
                'Expected one supported timing flag')
        mode = added[0]
        other.remove(mode)
        varying.add(TIMING[mode])
    require(args == other, 'Ordered kernel arguments differ')
    require(same({k: v for k, v in a.items() if k not in varying},
                 {k: v for k, v in b.items() if k not in varying}), 'Unmatched probe or mode')
    for key in (*DIGESTS[:4], 'features', 'addon_files', 'timed_tools', 'build_id', 'os', 'partition'):
        require(same(x[key], y[key]), 'Unmatched pack controls')
    p, q = (payload(t['path'], t['report']) for t in (left, right))
    require(p['base'] == q['base'] and same(p['menu'], q['menu']), 'Unmatched trust base or boot menu')
    delta = {k for k in p['files'] if p['files'][k] != q['files'][k]}
    require(delta == changed_files and all(p['files'][k][0] == q['files'][k][0] for k in delta),
            'Unexpected addon content or mode change')
    signatures = set(x['addon_cdhashes']) ^ set(y['addon_cdhashes'])
    target = DRIVER if mode.startswith('metal_') else SW
    if changed_files:
        require(len(signatures) == 2 and signatures == {p['hashes'][target], q['hashes'][target]}
                and signatures == set(x['trust_info']['appended_cdhashes']) ^ set(y['trust_info']['appended_cdhashes'])
                and all(x[k] != y[k] for k in DIGESTS[4:]), 'Unexpected signature change')
    else:
        require(not signatures and same(x['trust_info'], y['trust_info'])
                and all(x[k] == y[k] for k in DIGESTS[4:]), 'Timing controls changed signed content')
    return mode


def measurements(run, common):
    result = run['result']
    history = {}
    for s in run['rows']:
        p, aux, radio = s['compact'], s['auxiliaryTerminal'], s['radio_samples'][0]
        if p['t'] not in common:
            continue
        history[p['t']] = {
            **pick(p, 'cpuMaxMC gpuMC batteryMC fp16Latch fp16Submit latchAvgUs latchMaxUs submitted retired'),
            **pick(aux, 'speedLimitPct repeatCount latchCallbacks latchCoarse latchFine dpuHits'),
            **pick(radio['display'], 'coarseOvershoots irqRelocks fenceWaitUs repeatIrqChecks repeatFrameWaits '
                                    'repeatIrqWaits repeatRetryOk shortRetries'),
            'wifi': pick(radio['wifi'], 'req reqErr scans done end bss wifid'),
            'bt': pick(radio['bt'], 'leConn extConn inquiry'),
        }
    temperatures = [s['cpuMaxMC'] for s in history.values()]
    return dict(image_sha256=run['cfg']['image_sha256'], capture_and_probes_ok=result['capture_and_probes_ok'],
                silent=result['silent'], metadata_ok=result['metadata_ok'], faults=result['faults'],
                missing_from_25_s=result['missing_from_25_s'], missing_early_s=result['missing_early_s'],
                cpu_peak_mc=max(temperatures), cpu_median_mc=statistics.median(temperatures),
                cpu_at_least_95_samples=sum(v >= 95000 for v in temperatures),
                speed_min_pct=min(s['speedLimitPct'] for s in history.values()), samples=history,
                draw=result['draw'], draw_end=(result['transport']['draw']['end'] if result['draw'] else None),
                perf=result['perf'], gpu_end=(result['transport']['gpu']['end'] if result['perf'] else None),
                swdecode=result['swdecode'])


def compare(baseline, changed, images):
    left, right = (record(Path(p), Path(images)) for p in (baseline, changed))
    mode = controls(left, right)
    common = sorted(set(left['result']['samples_s']) & set(right['result']['samples_s']))
    require(len(common) >= 2 and common[-1] >= left['cfg']['seconds'] - 10, 'Insufficient common samples')
    return dict(mode=mode, common_samples_s=common, controls_match=True,
                baseline=measurements(left, common), changed=measurements(right, common),
                scope='Local consistency of two timed boots. Counters are cumulative and radio reports may repeat. '
                      'Probe failures and interruptions remain failures. No general speed or power conclusion.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--images', type=Path, required=True)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('changed', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.baseline, args.changed, args.images), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, struct.error, zlib.error,
            plistlib.InvalidFileException, subprocess.SubprocessError) as exc:
        # Never echo user paths, serials or the raw boot line on a failed comparison.
        reason = str(exc) if type(exc) is ValueError and str(exc) in ERRORS else type(exc).__name__
        parser.error('Comparison rejected (' + reason + ')')


ERRORS = {'Recorded modes or image digest differ from the pack', 'Stale, unsafe or non-silent capture',
          'Ordered kernel arguments differ', 'Unmatched pack controls', 'Unexpected signature change',
          'Unexpected addon content or mode change', 'Insufficient common samples'}


if __name__ == '__main__':
    main()
