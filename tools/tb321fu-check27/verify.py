#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build with public SDKs in a disposable directory. Never query devices or signing profiles."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent


def run(*args, capture=False, timeout=90):
    p = subprocess.run(['env', '-u', 'SDKROOT', *args], cwd=ROOT, check=True,
                       text=True, stdout=subprocess.PIPE if capture else None, timeout=timeout)
    if capture:
        return p.stdout.strip()


def verify_resources(folder, project, target, *, local):
    """Verify the app manifest in Copy Bundle Resources and return just the movie IDs."""
    objs = project['objects']
    group = objs[objs[project['rootObject']]['mainGroup']]
    phase, = (objs[k] for k in target['buildPhases'] if objs[k]['isa'] == 'PBXResourcesBuildPhase')
    if (group.get('path') or group['sourceTree'] != '<group>' or len(phase['files']) != (3 if local else 1) or
            str(phase['buildActionMask']) != '2147483647' or
            str(phase['runOnlyForDeploymentPostprocessing']) != '0'):
        raise ValueError('Unexpected Check27 resource phase')
    item = objs[phase['files'][-1]]
    ref = item['fileRef']
    path = folder / 'PrivacyInfo.xcprivacy'
    if (item != dict(isa='PBXBuildFile', fileRef=ref) or group['children'].count(ref) != 1 or
            objs[ref] != dict(isa='PBXFileReference', path=path.name, sourceTree='<group>', lastKnownFileType='text.xml')
            or path.is_symlink() or not path.is_file()):
        raise ValueError('Unexpected privacy manifest resource')
    reasons = [('SystemBootTime', '35F9.1')]
    if local:
        reasons.append(('FileTimestamp', 'C617.1'))
    expected = [dict(NSPrivacyAccessedAPIType='NSPrivacyAccessedAPICategory' + category,
                     NSPrivacyAccessedAPITypeReasons=[reason]) for category, reason in reasons]
    privacy = plistlib.loads(path.read_bytes())
    if (privacy != dict(NSPrivacyTracking=False, NSPrivacyCollectedDataTypes=[], NSPrivacyAccessedAPITypes=expected)
            or privacy['NSPrivacyTracking'] is not False):
        raise ValueError('Unexpected Check27 privacy declaration')
    return phase['files'][:-1]


def verify_movies(folder, project, files, *, motion=False, reorder=False):
    """Verify flat bundle resources, the paths Xcode resolves and the compiled byte tables."""
    if reorder and not motion:
        raise ValueError('Reorder requires motion preview')
    objs = project['objects']
    group = objs[objs[project['rootObject']]['mainGroup']]
    header = (folder / 'Support/MovieFixtures.h').read_text()
    if motion:
        build = runpy.run_path(str(ROOT / 'preview_build.py'))
        source = build['motion_source'](reorder=reorder)
        expected = build['fixture_header']
        pins = [row[:2] for row in source['INPUTS']]
        if (header != expected(motion=True, reorder=reorder, movie=True) or
                (folder / 'Support/Fixtures.h').read_text() != expected(motion=True, reorder=reorder) or
                (reorder and (folder / 'Support/PreviewVTFixtures.h').read_text() != expected(motion=True)) or
                (folder / 'Support/Preview720Checks.h').read_text() != build['preview_checks'](motion=True, reorder=reorder) or
                (folder / 'Info.plist').read_bytes() != (ROOT / 'Info.plist').read_bytes()):
            raise ValueError('Unexpected motion preview inputs')
    else:
        pins = runpy.run_path(str(ROOT.parents[1] / 'scripts/make-tb321fu-video-mp4.py'))['EXPECTED'][:2]
    names = [f'tb321fu-av27-{codec}-{digest[:16]}.mp4' for codec, (_, digest) in enumerate(pins, 264)]
    table = re.findall(r'static const char \*const filenames\[\] = \{([^}]+)\};', header)
    movies = re.findall(r'static const uint8_t mp4([01])\[\] = \{([^}]+)\};', header)
    if (len(table) != 1 or json.loads('[' + table[0] + ']') != names
            or [key for key, _ in movies] != ['0', '1']):
        raise ValueError('Unexpected preview movie table')
    for i, key in enumerate(files):
        item = objs[key]
        ref = objs[item['fileRef']]
        size, digest = pins[i]
        name = names[i]
        path = folder / name
        if (item != {'isa': 'PBXBuildFile', 'fileRef': item['fileRef']} or ref['isa'] != 'PBXFileReference' or
                ref['path'] != name or ref['sourceTree'] != '<group>' or group['children'].count(item['fileRef']) != 1
                or path.is_symlink() or not path.is_file() or path.stat().st_size != size):
            raise ValueError('Unexpected local preview resource path')
        data = path.read_bytes()
        if (hashlib.sha256(data).hexdigest() != digest or
                bytes(map(int, movies[i][1].replace(',', ' ').split())) != data):
            raise ValueError('Mismatched preview movie and reference')
    if sorted(path.name for path in folder.glob('*.mp4')) != names:
        raise ValueError('Extra local preview resource')


def verify_project(folder=ROOT, *, full_res=False, metal=False, local=False, motion=False, reorder=False, vt_pool=False, loop=False, renderer=False, ahead=False):
    if type(ahead) is not bool or (ahead and (local is not True or metal is not False or folder == ROOT)):
        raise ValueError("Lookahead requires the local full-size CPU preview")
    if type(renderer) is not bool or (renderer and folder == ROOT):
        raise ValueError('The sample renderer requires a preview project')
    if type(loop) is not bool or (loop and not (local is True and motion is True and reorder is True)):
        raise ValueError("A bounded loop requires the explicit local reordered preview")
    if type(vt_pool) is not bool or (vt_pool and folder == ROOT):
        raise ValueError("The optional video pool check requires a preview project")
    if reorder and not motion:
        raise ValueError('Reorder requires motion preview')
    if motion and (not local or folder == ROOT):
        raise ValueError('Motion requires an exported local preview')
    full_res = full_res or local
    project = folder / 'Check27.xcodeproj/project.pbxproj'
    run('plutil', '-lint', '-s', project, folder / 'Info.plist')
    p = json.loads(run('plutil', '-convert', 'json', '-o', '-', project, capture=True))
    objs = p['objects']
    target, = objs[p['rootObject']]['targets']
    movies = verify_resources(folder, p, objs[target], local=local)
    phase, = [objs[x] for x in objs[target]['buildPhases'] if objs[x]['isa'] == 'PBXSourcesBuildPhase']
    sources = [objs[objs[x]['fileRef']]['path'] for x in phase['files']]
    expected = ['Main.m', 'Checks.m', 'Video.m', 'Check27Text.m', 'Check27Present.m']
    # Keep the measurements comparable across all exported preview variants.
    for name in ('Main.m', 'Check27Touch.h', 'Check27Drag.h', 'Check27Resume.h',
                 'Check27Present.h', 'Check27Present.m'):
        copy = folder / name
        if (copy.is_symlink() or not copy.is_file() or
                (folder != ROOT and copy.read_bytes() != (ROOT / name).read_bytes())):
            if name in ('Check27Present.h', 'Check27Present.m'):
                raise ValueError('Missing or mismatched presentation source')
            if name == 'Check27Resume.h':
                raise ValueError('Missing or mismatched scene resume header')
            if name == 'Main.m':
                raise ValueError('Missing or mismatched Check27 main source')
            raise ValueError('Missing or mismatched Check27 interaction header')
    if folder != ROOT:
        expected.extend(['Preview.m', 'PreviewVT.m'])
        assert (folder / 'PreviewVT.h').is_file()
        if metal:
            expected.append('PreviewMetal.m')
            assert full_res and (folder / 'Support/TbFrameShader27.h').is_file()
        if local:
            expected.append('TbFrameLocal27.m')
            if not (folder / 'TbFrameLocal27.h').is_file():
                raise ValueError('Missing preview reader header')
            verify_movies(folder, p, movies, motion=motion, reorder=reorder)
        lookahead = folder / 'PreviewAhead107.h'
        if ahead:
            if (lookahead.is_symlink() or not lookahead.is_file() or
                    lookahead.read_bytes() != (ROOT / lookahead.name).read_bytes()):
                raise ValueError('Mismatched local preview handoff source')
        elif lookahead.exists() or lookahead.is_symlink():
            raise ValueError('Unexpected local preview handoff source')
        if renderer:
            expected.append('Check27Renderer.m')
            for name in ('Check27Renderer.h', 'Check27Renderer.m', 'PreviewVT.h', 'PreviewVT.m'):
                if not (folder / name).is_file() or (folder / name).read_bytes() != (ROOT / name).read_bytes():
                    raise ValueError('Mismatched renderer source')
        for key in objs[objs[target]['buildConfigurationList']]['buildConfigurations']:
            settings = objs[key]['buildSettings']
            for flag, active in (('CHECK27_PREVIEW', True), ('CHECK27_PREVIEW_FULL_RES', full_res),
                                 ('CHECK27_PREVIEW_METAL', metal),
                                 ('CHECK27_PREVIEW_LOCAL', local), ('TB_AV_LOCAL', local),
                                 ('CHECK27_PREVIEW_MOTION', motion), ('TB_FRAME_MOTION', motion),
                                 ('CHECK27_PREVIEW_REORDER', reorder), ('TB_FRAME_REORDER', reorder),
                                 ('CHECK27_PREVIEW_LOOP', loop),
                                 ('CHECK27_PREVIEW_AHEAD', ahead),
                                 ('CHECK27_PREVIEW_RENDERER', renderer),
                                 ('CHECK27_PREVIEW_VT_POOL', vt_pool), ('TB_FRAME_LOCAL_WAKE', False)):
                values = [s for s in settings['GCC_PREPROCESSOR_DEFINITIONS'] if s.partition('=')[0] == flag]
                if values != ([flag + '=1'] if active else []):
                    raise ValueError('Unexpected preview build flags')
            expected_ld = ['$(inherited)', '-lavcodec', '-lavutil', '-lz']
            if renderer:
                expected_ld.extend(['-framework', 'AVFoundation'])
            if settings['OTHER_LDFLAGS'] != expected_ld:
                raise ValueError('Unexpected preview link flags')
    assert sources == expected
    return sources


def reference():
    """Independently decode the two embedded IDRs using ffmpeg's software decoders."""
    header = (ROOT / 'FirstFrames.h').read_text()
    colors = [(48, 104, 160), (96, 160, 96), (144, 128, 80), (208, 96, 144)]
    for codec, fmt in ((264, 'h264'), (265, 'hevc')):
        arrays = re.findall(r'tb_video_%d_\d\[\] = \{([^}]+)\};' % codec, header)
        units = [bytes(int(x, 16) for x in re.findall('0x([0-9a-f]{2})', part)) for part in arrays]
        assert len(units) == (3 if codec == 264 else 4)
        assert int.from_bytes(units[-1][:4], 'big') == len(units[-1]) - 4
        units[-1] = units[-1][4:]
        stream = b''.join(b'\0\0\0\1' + unit for unit in units)
        raw = subprocess.run(['env', '-u', 'SDKROOT', 'ffmpeg', '-v', 'error', '-nostdin',
                               '-hwaccel', 'none', '-threads', '1', '-f', fmt, '-i', 'pipe:0',
                               '-an', '-pix_fmt', 'yuv420p', '-f', 'rawvideo', 'pipe:1'],
                              input=stream, stdout=subprocess.PIPE, check=True, timeout=10).stdout
        expected = bytearray()
        for c in range(3):
            w, h = (80, 48) if c else (160, 96)
            for left, right in ((0, 1), (2, 3)):
                expected.extend((bytes([colors[left][c]]) * w + bytes([colors[right][c]]) * w) * h)
        if codec == 265:
            expected[30593] = expected[30657] = 97
        if raw != expected:
            raise ValueError(f'{fmt} reference mismatch')
        print(f'{fmt} reference {len(raw)} bytes verified', flush=True)


def build(temp, mac, preview=None, *, path_watch=False, full_res=False, metal=False, local=False, motion=False, reorder=False, vt_pool=False, loop=False, renderer=False, ahead=False):
    if type(path_watch) is not bool or (path_watch and any((
            mac, preview is not None, full_res, metal, local, motion, reorder, vt_pool, loop, renderer, ahead))):
        raise ValueError('The passive path watch requires ordinary Check27 for iPhoneOS')
    if type(ahead) is not bool or (ahead and (local is not True or metal is not False or not preview or mac)):
        raise ValueError("Lookahead requires the local full-size CPU preview")
    if type(renderer) is not bool or (renderer and (not preview or mac)):
        raise ValueError('The sample renderer requires an iPhoneOS preview project')
    if type(loop) is not bool or (loop and not (local is True and motion is True and reorder is True)):
        raise ValueError("A bounded loop requires the explicit local reordered preview")
    if type(vt_pool) is not bool or (vt_pool and not preview):
        raise ValueError("The optional video pool check requires a preview project")
    if reorder and not motion:
        raise ValueError('Reorder requires motion preview')
    if motion and (not local or not preview):
        raise ValueError('Motion requires a local preview project')
    full_res = full_res or local
    sdk, name = ('macosx', 'HostCheck') if mac else ('iphoneos', 'Check27')
    sdk_path = run('xcrun', '--sdk', sdk, '--show-sdk-path', capture=True)
    flags = [] if mac else ['-target', 'arm64-apple-ios27.0', '-Wl,-no_adhoc_codesign']
    if path_watch:
        header = ROOT / 'CheckPath183.h'
        if header.is_symlink() or not header.is_file():
            raise ValueError('Missing path observation source')
        name = 'Check27Path'
        flags.append('-DCHECK27_PATH183=1')
    sources = ['HostCheck.m' if mac else 'Main.m', 'Checks.m', 'Video.m', 'Check27Text.m']
    if not mac:
        sources.append('Check27Present.m')
    extra = []
    if preview:
        sources = [preview / src for src in verify_project(preview, full_res=full_res, metal=metal,
                                                          local=local, motion=motion, reorder=reorder, vt_pool=vt_pool, loop=loop,
                                                          renderer=renderer, ahead=ahead)]
        name = 'Check27Preview'
        flags.extend(['-DCHECK27_PREVIEW=1', '-I', preview / 'Support'])
        if ahead:
            flags.append('-DCHECK27_PREVIEW_AHEAD=1')
        if loop:
            flags.append('-DCHECK27_PREVIEW_LOOP=1')
        if vt_pool:
            flags.append('-DCHECK27_PREVIEW_VT_POOL=1')
        if full_res:
            flags.append('-DCHECK27_PREVIEW_FULL_RES=1')
        if metal:
            flags.append('-DCHECK27_PREVIEW_METAL=1')
        if local:
            flags.extend(['-DCHECK27_PREVIEW_LOCAL=1', '-DTB_AV_LOCAL=1'])
        if motion:
            flags.extend(['-DCHECK27_PREVIEW_MOTION=1', '-DTB_FRAME_MOTION=1'])
        if reorder:
            flags.extend(['-DCHECK27_PREVIEW_REORDER=1', '-DTB_FRAME_REORDER=1'])
        extra = ['-L', preview / 'Support', '-lavcodec', '-lavutil', '-lz']
        if renderer:
            flags.append('-DCHECK27_PREVIEW_RENDERER=1')
            extra.extend(['-framework', 'AVFoundation'])
    run('xcrun', '--sdk', sdk, 'clang', '-isysroot', sdk_path, *flags,
        '-fobjc-arc', '-fmodules', '-fmodules-cache-path=' + str(temp / 'Modules'),
        '-Wall', '-Wextra', '-Werror', '-O2', *sources, *extra, '-o', temp / name)
    if mac:
        run(temp / name, timeout=10)
    else:
        if (run('xcrun', 'lipo', '-archs', temp / name, capture=True) != 'arm64'
                or 'LC_CODE_SIGNATURE' in run('xcrun', 'otool', '-l', temp / name, capture=True)):
            raise ValueError('Expected an unsigned arm64 executable')
        imports = run('xcrun', 'nm', '-u', temp / name, capture=True)
        if '_kCVPixelBufferMetalCompatibilityKey' not in imports:
            raise ValueError('Missing Core Video Metal compatibility control')
        symbols = run('xcrun', 'nm', '-gU', temp / name, capture=True)
        if '_OBJC_CLASS_$_Check27Present' not in symbols or '_OBJC_CLASS_$_CAMetalLayer' not in imports:
            raise ValueError('Missing Metal presentation check')
        if '_OBJC_CLASS_$_Check27ResumeRun' not in symbols:
            raise ValueError('Missing manual scene resume check')
        if ('_OBJC_CLASS_$_PreviewRound107' in symbols) != ahead:
            raise ValueError('Unexpected preview lookahead linkage')
        if bool(re.search(r'\bT _RunPreviewVT$', symbols, re.M)) != bool(preview):
            raise ValueError('Unexpected preview VideoToolbox target')
        if (('_OBJC_CLASS_$_AVSampleBufferDisplayLayer' in imports) != renderer or
                ('_OBJC_CLASS_$_Check27Renderer' in symbols) != renderer or
                ('_Check27CopyRendererIDR' in symbols) != renderer):
            raise ValueError('Unexpected foreground renderer linkage')
        if bool(re.search(r'\bT _tb_frame_local$', symbols, re.M)) != local:
            raise ValueError('Unexpected local preview reader linkage')
        if local and ('_OBJC_CLASS_$_AVAssetReader' not in imports or b'/usr/libexec' in (temp / name).read_bytes()):
            raise ValueError('Expected an app-bundle AVAssetReader')
        if preview and not all(key in imports for key in (
                '_VTDecompressionSessionDecodeFrameWithOutputHandler', '_VTSessionCopyProperty',
                '_kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder',
                '_CMTimeCompare', '_CVPixelBufferGetBaseAddressOfPlane')):
            raise ValueError('Missing system decode verification imports')
        for symbol in ('_VTDecompressionSessionCopyBlackPixelBuffer', '_CVPixelBufferPoolCreatePixelBuffer',
                       '_kVTDecompressionPropertyKey_PixelBufferPoolIsShared'):
            if (symbol in imports) != vt_pool:
                raise ValueError('Unexpected video pool diagnostic imports')
        paths = {line.strip().split()[-1] for line in imports.splitlines() if '_nw_' in line}
        expected = {'_nw_path_' + key for key in (
            'monitor_create', 'monitor_cancel', 'monitor_set_cancel_handler', 'monitor_set_queue',
            'monitor_set_update_handler', 'monitor_start', 'get_status', 'uses_interface_type',
            'has_ipv4', 'has_ipv6', 'has_dns')}
        if path_watch:
            expected.add('_nw_path_monitor_create_with_type')
        if ('_OBJC_CLASS_$_TBPathWatch183' in symbols) != path_watch:
            raise ValueError('Unexpected manual path watch linkage')
        if paths != expected:
            raise ValueError('Unexpected Network.framework imports for passive status')
        if re.search(r'AudioToolbox|AVAudio|AVCapture|AVPlayer|NSURLSession|_socket$|_connect$|'
                     r'_sysctl(byname)?$|_IOSurfaceGetID$', imports, re.M):
            raise ValueError('Unexpected media, connection or private probe imports')
        if metal:
            data = (temp / name).read_bytes()
            header = (preview / 'Support/TbFrameShader27.h').read_text()
            array = header.split('frameShader[] = {', 1)[1].split('}', 1)[0]
            shader = bytes(map(int, array.replace(',', ' ').split()))
            if (not shader.startswith(b'MTLB') or data.count(shader) != 1
                    or b'tb_video_fragment\0' not in shader or b'tb_video_vertex\0' not in shader
                    or b'newLibraryWithData:error:' not in data or b'addCompletedHandler:' not in data
                    or re.search(r'_(dlopen|dlsym|task_for_pid|tb_frame_\w+)$', imports, re.M)):
                raise ValueError('Unexpected Metal preview linkage')
        print(f'{name} linked for iPhoneOS arm64 without signing', flush=True)


def parse_options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--path-watch', action='store_true', help='Only link the manual passive dual-path Check27 variant')
    parser.add_argument('--host-test', action='store_true', help='Run the checks on this Mac only')
    parser.add_argument('--reference', action='store_true', help='Check both reference frames with local ffmpeg')
    parser.add_argument('--preview', action='store_true', help='Also verify the optional FFmpeg preview build')
    parser.add_argument('--preview-neon', action='store_true',
                        help='Enable the optional preview with baseline arm64 NEON software decoding')
    parser.add_argument('--preview-full-res', action='store_true',
                        help='Enable the optional preview at 1280x720 instead of 640x360')
    parser.add_argument('--preview-local', action='store_true',
                        help='Read two pinned silent MP4s from the app bundle in the 1280x720 preview')
    parser.add_argument('--preview-motion', action='store_true',
                        help='Select the two fixed moving-pattern MP4s with --preview-local')
    parser.add_argument('--preview-ahead', action='store_true',
                        help='Prepare at most one additional CPU-decoded image during local playback')
    parser.add_argument('--preview-loop', action='store_true',
                        help='Run five consecutive foreground rounds per tap with --preview-reorder')
    parser.add_argument('--preview-reorder', action='store_true',
                        help='Select the two pinned one-B motion MP4s with --preview-motion and --preview-local')
    parser.add_argument('--preview-metal', action='store_true',
                        help='Use Metal for color conversion with --preview-full-res or --preview-local')
    parser.add_argument('--preview-vt-pool', action='store_true',
                        help='Check the same VT session pool only after a failed first image in the preview project')
    parser.add_argument('--preview-renderer', action='store_true',
                        help='Add a manual, paused, single-image display-layer check in the foreground')
    parser.add_argument('--preview-project', type=Path, metavar='NEW_DIR',
                        help='Also export the private preview project outside the repository')
    args = parser.parse_args(argv)
    if args.path_watch and any(value for key, value in vars(args).items() if key != 'path_watch'):
        parser.error('--path-watch requires ordinary Check27 alone')
    if args.preview_vt_pool or args.preview_renderer:
        args.preview = True
    if args.preview_ahead and (not args.preview_local or args.preview_metal):
        parser.error('--preview-ahead requires --preview-local without --preview-metal')
    if args.preview_loop and not args.preview_reorder:
        parser.error('--preview-loop requires --preview-reorder')
    if args.preview_reorder and not args.preview_motion:
        parser.error('--preview-reorder requires --preview-motion')
    if args.preview_motion and not args.preview_local:
        parser.error('--preview-motion requires --preview-local')
    if args.preview_local:
        args.preview_full_res = True
    if args.preview_metal and not args.preview_full_res:
        parser.error('--preview-metal requires --preview-full-res or --preview-local')
    return args


if __name__ == '__main__':
    args = parse_options()
    verify_project()
    if args.reference:
        reference()
    with tempfile.TemporaryDirectory(prefix='check27-') as work:
        build(Path(work), False, path_watch=args.path_watch)
        if args.host_test:
            build(Path(work), True)
        if args.preview or args.preview_project or args.preview_full_res or args.preview_neon:
            import preview_build
            temp = Path(work)
            options = dict(full_res=args.preview_full_res, metal=args.preview_metal, local=args.preview_local,
                           motion=args.preview_motion, reorder=args.preview_reorder)
            if args.preview_ahead:
                options['ahead'] = True
            if args.host_test:
                preview_build.host_test(temp, args.reference, neon=args.preview_neon, **options)
            if args.preview_loop:
                options['loop'] = True
            if args.preview_vt_pool:
                options['vt_pool'] = True
            if args.preview_renderer:
                options['renderer'] = True
            dest = args.preview_project.resolve() if args.preview_project else None
            if dest and (dest.exists() or dest.is_relative_to(preview_build.BOARD)
                         or dest.is_relative_to(preview_build.LAB.resolve())):
                raise SystemExit('Choose a new private directory outside the repository and FFmpeg lab')
            libraries = preview_build.device_libraries(temp / 'arm64', neon=args.preview_neon)
            project = preview_build.private_project(temp / 'Preview', libraries, **options)
            build(temp, False, project, **options)
            if args.preview_neon:
                preview_build.audit_arm64(temp / 'Check27Preview', host=False)
            if dest:
                shutil.copytree(project, dest)
                if args.preview_local or args.preview_renderer:
                    verify_project(dest, **options)
                print('Private Check27 preview project exported', flush=True)
