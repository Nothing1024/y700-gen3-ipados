#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export the silent foreground 720p comparison with one manual choice per process."""
import argparse
from pathlib import Path
import plistlib
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
ACCESS = runpy.run_path(str(HERE / 'delivery_access_build.py'))
BASE = ACCESS['BASE']
SYSTEM = BASE['SYSTEM']
TEMPLATE = BASE['TEMPLATE']
NAME = 'Check27Pair199'
PBX = NAME + '.xcodeproj/project.pbxproj'
SOURCES = (*ACCESS['SOURCES'], 'HD199Selection.m')
HEADERS = (*ACCESS['HEADERS'], 'HD199Menu.h')
PROFILES = ('record', 'wait', 'async', 'surface')
MARKER = b'check27.pair199.1-3-7-15\0'


def flags():
    return (*BASE['flags'](False, True), '-DCHECK27_DELIVERY_PAIR199=1')


def sources():
    if tuple(ACCESS['mode'](k) for k in PROFILES) != (1, 3, 7, 15):
        raise ValueError("Expected the four adjacent first-access settings")
    files = ACCESS['sources']('surface')
    del files[ACCESS['PBX']]
    for name in ('HD199Selection.m', 'HD199Menu.h'):
        files[name] = SYSTEM['read'](HERE / name)
    movie, = (k for k in files if k.endswith('.mp4'))
    info = plistlib.loads(files['Info.plist'])
    info['CFBundleDisplayName'] = '首帧对照'
    files['Info.plist'] = plistlib.dumps(info)
    project = SYSTEM['video_project'](
        TEMPLATE['sources']()[TEMPLATE['PBX']], NAME, 'Pair199', SOURCES, HEADERS,
        (movie,), BASE['LINK'], strict_objc=True)
    tree = plistlib.loads(project)
    objects = tree['objects']
    target, = (objects[k] for k in objects[tree['rootObject']]['targets'])
    for k in objects[target['buildConfigurationList']]['buildConfigurations']:
        objects[k]['buildSettings']['OTHER_CFLAGS'].extend(flags())
    files[PBX] = plistlib.dumps(tree)
    return files


def verify(folder):
    SYSTEM['verify_files'](folder, PBX, sources())


def export(dest):
    SYSTEM['export_files'](dest, PBX, sources, verify)


def audit(binary):
    names = SYSTEM['sdk_imports'](binary, BASE['FRAMEWORKS'])
    expected = set().union(*(ACCESS['required_imports'](k) for k in PROFILES))
    BASE['check_delivery_imports'](names, expected)
    BASE['audit_main720'](binary)
    extra = {'_CMBlockBufferCreateWithMemoryBlock', '_CMBlockBufferReplaceDataBytes',
             '_CMPropagateAttachments', '_CMSampleBufferCreateReady',
             '_CMVideoFormatDescriptionCreateFromHEVCParameterSets'}
    if extra.intersection(names):
        raise ValueError("The four-profile project must preserve the original compressed sample")
    raw = binary.read_bytes()
    if raw.count(MARKER) != 1 or raw.count(b'check27.pair199.') != 1 or b'check27.access.' in raw:
        raise ValueError("Missing or mixed Pair199 marker")


def build(folder, temp, *, debug=False):
    if type(debug) is not bool:
        raise ValueError("Select a boolean optimization setting")
    verify(folder)
    binary = temp / (NAME + ('Debug' if debug else ''))
    if binary.exists() or binary.is_symlink():
        raise ValueError("Choose an empty link directory")
    SYSTEM['run']('xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64-apple-ios27.0',
                  '-Wl,-no_adhoc_codesign', '-fobjc-arc', '-fobjc-arc-exceptions', '-fblocks',
                  '-fno-modules', '-O0' if debug else '-Os', '-Wall', '-Wextra', '-Werror', *flags(),
                  *(folder / name for name in SOURCES), *BASE['LINK'], '-o', binary)
    audit(binary)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--project', type=Path, metavar='NEW_DIR')
    parser.add_argument('--link', action='store_true', help='Check a temporary unsigned arm64 SDK link')
    args = parser.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix='check27-pair-') as path:
            root = Path(path)
            export(root / 'app')
            build(root / 'app', root)
            build(root / 'app', root, debug=True)
        print('Verified unsigned Pair199 unoptimized and size-optimized links and imports.')
    if args.project:
        export(args.project)
    elif not args.link:
        sources()
    print('Verified manual foreground project. No signing, installation or execution.')


if __name__ == '__main__':
    main()
