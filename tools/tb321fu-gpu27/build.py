#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the single-command-buffer Metal probe or its macOS host control."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAME = 'tb321fu-gpu27'
IDENT = 'org.unixnu.tb321fu.gpu27'


def build_executable(output, host=False, *, callback=False, copy_only=False, supervise=False):
    if sum((callback, copy_only, supervise)) > 1 or (host and supervise):
        raise ValueError('Choose one control. Supervision requires the iPadOS timed probe.')
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    target = [] if host else ['-target', 'arm64e-apple-ios27.0']
    sdk = 'macosx' if host else 'iphoneos'
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        exe = Path(temp) / NAME
        subprocess.run(['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-fobjc-arc',
                        '-Wall', '-Wextra', '-Werror', '-fno-autolink',
                        f'-DTB_GPU_CALLBACK={int(callback)}', f'-DTB_GPU_COPY={int(copy_only)}',
                        f'-DTB_GPU_SUPERVISE={int(supervise)}',
                        HERE / 'TbGpu27.m', '-lz', '-Wl,-dead_strip_dylibs', '-o', exe],
                       env=env, check=True)
        if not host:
            subprocess.run(['codesign', '--force', '--sign', '-', '--pagesize', '4096',
                            '--digest-algorithm', 'sha256', '--identifier', IDENT, exe],
                           env=env, check=True)
            subprocess.run(['codesign', '--verify', '--strict', exe], env=env, check=True)
            details = subprocess.run(['codesign', '-d', '--verbose=4', exe], env=env,
                                     text=True, capture_output=True, check=True).stderr.splitlines()
            if 'Page size=4096' not in details or f'Identifier={IDENT}' not in details:
                raise ValueError('Unexpected GPU probe signature')
        exe.replace(output)
    return output


def build(output_dir, *, callback=False, copy_only=False, supervise=False):
    output = Path(output_dir) / 'bin' / NAME
    build_executable(output, callback=callback, copy_only=copy_only, supervise=supervise)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true')
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument('--callback', action='store_true', help='Use a completion handler instead of status polling')
    profile.add_argument('--copy-only', action='store_true', help='One shared-buffer blit with status polling')
    profile.add_argument('--supervise', action='store_true', help='Observe one iPadOS child running this same probe')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    build_executable(args.output, args.host, callback=args.callback, copy_only=args.copy_only,
                     supervise=args.supervise)
