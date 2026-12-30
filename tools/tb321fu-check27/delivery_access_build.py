#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export one manual, silent, standalone HEVC first-access comparison. No signing."""
import argparse
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'delivery_build.py'))
SYSTEM = BASE['SYSTEM']
TEMPLATE = BASE['TEMPLATE']
NAME = 'Check27Access'
PBX = NAME + '.xcodeproj/project.pbxproj'
SOURCES = BASE['SOURCES']
HEADERS = (*BASE['HEADERS'], 'HD168Plan.h', 'HD168Port.h', 'HD168Input.h', 'HD168Receive.h')
PROFILES = {
    'record': 1,
    'wait': 3,
    'async': 7,
    'surface': 15,
    'rewrap': 527,
    'empty': 1551,
    'both': 3599,
    'early': 7695,
    'nodts': 7951,
    'block': 16143,
    'format': 32527,
    'inline': 65295,
    'plain': 130831,
    'times': 261903,
    'support': 524047,
    'original': 48911,
}


def mode(profile):
    if type(profile) is not str or profile not in PROFILES:
        raise ValueError("Select an explicit first-access profile")
    return PROFILES[profile]


def flags(profile):
    return (*BASE['flags'](False, True), '-DCHECK27_DELIVERY_ACCESS168=' + str(mode(profile)))


def sources(profile):
    defines = flags(profile)
    files = BASE['sources'](main720=True)
    del files[BASE['PBX']]
    for header in HEADERS[2:]:
        files[header] = SYSTEM['read'](HERE / header)
    ids = re.findall(rb'^#(?:if|elif) CHECK27_DELIVERY_ACCESS168 == (\d+)$', files['HD168Plan.h'], re.M)
    if tuple(map(int, ids)) != tuple(PROFILES.values()):
        raise ValueError("Inconsistent delivery profile definitions")
    movie, = (k for k in files if k.endswith('.mp4'))
    info = plistlib.loads(files['Info.plist'])
    info['CFBundleDisplayName'] = '首包 ' + str(mode(profile))
    files['Info.plist'] = plistlib.dumps(info)
    project = SYSTEM['video_project'](
        TEMPLATE['sources']()[TEMPLATE['PBX']], NAME, 'Access', SOURCES, HEADERS, (movie,),
        BASE['LINK'], strict_objc=True)
    tree = plistlib.loads(project)
    objects = tree['objects']
    target, = (objects[k] for k in objects[tree['rootObject']]['targets'])
    for k in objects[target['buildConfigurationList']]['buildConfigurations']:
        objects[k]['buildSettings']['OTHER_CFLAGS'].extend(defines)
    files[PBX] = plistlib.dumps(tree)
    return files


def verify(folder, profile):
    SYSTEM['verify_files'](folder, PBX, sources(profile))


def export(dest, profile):
    mode(profile)
    SYSTEM['export_files'](dest, PBX, lambda: sources(profile),
                            lambda folder: verify(folder, profile))


def required_imports(profile):
    value = mode(profile)
    required = BASE['delivery_imports']()
    required.remove('_VTDecompressionSessionDecodeFrameWithOutputHandler')
    required.update(('_VTDecompressionSessionDecodeFrame', '_CVPixelBufferGetIOSurface'))
    if value & 2:
        required.add('_VTDecompressionSessionWaitForAsynchronousFrames')
    if value & 8:
        required.add('_kCVPixelBufferIOSurfacePropertiesKey')
    if value & 512:
        required.add('_CMSampleBufferCreateReady')
    if value & 8192:
        required.update(('_CMBlockBufferCreateWithMemoryBlock', '_CMBlockBufferReplaceDataBytes'))
    if value & 16384:
        required.add('_CMVideoFormatDescriptionCreateFromHEVCParameterSets')
    if value & 262144:
        required.add('_VTIsHardwareDecodeSupported')
    return required


def audit(binary, profile):
    expected = str(mode(profile)).encode()
    names = SYSTEM['sdk_imports'](binary, BASE['FRAMEWORKS'])
    BASE['check_delivery_imports'](names, required_imports(profile))
    BASE['audit_main720'](binary)
    if re.findall(rb'check27\.access\.(\d+)\x00', binary.read_bytes()) != [expected]:
        raise ValueError("Missing, mixed or incorrect first-access profile")


def build(folder, temp, profile):
    verify(folder, profile)
    binary = temp / NAME
    if binary.exists() or binary.is_symlink():
        raise ValueError("Choose an empty link directory")
    SYSTEM['run']('xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64-apple-ios27.0',
                  '-Wl,-no_adhoc_codesign', '-fobjc-arc', '-fobjc-arc-exceptions', '-fblocks',
                  '-fno-modules', '-Os', '-Wall', '-Wextra', '-Werror', *flags(profile),
                  *(folder / name for name in SOURCES), *BASE['LINK'], '-o', binary)
    audit(binary, profile)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--profile', required=True, choices=tuple(PROFILES))
    parser.add_argument('--project', type=Path, metavar='NEW_DIR')
    parser.add_argument('--link', action='store_true', help='Verify a temporary unsigned arm64 SDK link')
    args = parser.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix='check27-access-') as path:
            root = Path(path)
            export(root / 'app', args.profile)
            build(root / 'app', root, args.profile)
        print('Verified unsigned link and first-access imports.')
    if args.project:
        export(args.project, args.profile)
    elif not args.link:
        sources(args.profile)
    print('Verified first-access inputs. No signing, installation or execution.')


if __name__ == '__main__':
    main()
