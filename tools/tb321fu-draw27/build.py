#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build a single-pass Metal probe using only the standard SDK."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAME = 'tb321fu-draw27'
IDENT = 'org.unixnu.tb321fu.draw27'


def shader_header(directory, sdk, offline, env):
    # Every variant uses the same in-tree shader. No pre-built MTLB input.
    source = HERE / 'Triangle27.metal'
    if offline:
        target = 'macosx' if sdk == 'macosx' else 'ios'
        library = directory / 'Triangle27.metallib'
        subprocess.run(['xcrun', '--sdk', sdk, 'metal', '-target', f'air64-apple-{target}27.0',
                        '-std=metal3.1', source, '-o', library], env=env, check=True, timeout=60)
        data = library.read_bytes()
        if not (256 <= len(data) <= 65536 and data.startswith(b'MTLB') and
                int.from_bytes(data[16:24], 'little') == len(data) and
                b'tb_vertex\0' in data and b'tb_fragment\0' in data):
            raise ValueError('Unexpected draw shader library')
        rows = [', '.join(str(b) for b in data[i:i+16]) for i in range(0, len(data), 16)]
        header = 'static const unsigned char shader[] = {\n' + ',\n'.join(rows) + '\n};\n'
    else:
        header = 'static const char shader[] = ' + json.dumps(source.read_text('ascii')) + ';\n'
    (directory / 'TbShader27.h').write_text(header, 'ascii')


def build_executable(output, host=False, *, offline=False, triple=False):
    if triple and not offline:
        raise ValueError('Triple draw requires offline compilation')
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    target = [] if host else ['-target', 'arm64e-apple-ios27.0']
    sdk = 'macosx' if host else 'iphoneos'
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        exe = Path(temp) / NAME
        shader_header(Path(temp), sdk, offline, env)
        subprocess.run(['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-fobjc-arc',
                        '-Wall', '-Wextra', '-Werror', '-fno-autolink',
                        '-I', temp, f'-DTB_DRAW_OFFLINE={int(offline)}', f'-DTB_DRAW_TRIPLE={int(triple)}',
                        HERE / 'TbDraw27.m', '-lz', '-Wl,-dead_strip_dylibs', '-o', exe],
                       env=env, check=True)
        if not host:
            subprocess.run(['codesign', '--force', '--sign', '-', '--pagesize', '4096',
                            '--digest-algorithm', 'sha256', '--identifier', IDENT, exe],
                           env=env, check=True)
            subprocess.run(['codesign', '--verify', '--strict', exe], env=env, check=True)
            details = subprocess.run(['codesign', '-d', '--verbose=4', exe], env=env,
                                     text=True, capture_output=True, check=True).stderr.splitlines()
            if 'Page size=4096' not in details or f'Identifier={IDENT}' not in details:
                raise ValueError('Unexpected draw probe signature')
        exe.replace(output)
    return output


def build(output_dir, *, offline=False, triple=False):
    output = Path(output_dir) / 'bin' / NAME
    build_executable(output, offline=offline, triple=triple)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true')
    parser.add_argument('--offline', action='store_true', help='Embed a same-source Apple Metal library')
    parser.add_argument('--triple', action='store_true', help='Draw three disjoint strips, including one indexed')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.triple and not args.offline:
        parser.error('--triple requires --offline')
    build_executable(args.output, args.host, offline=args.offline, triple=args.triple)
