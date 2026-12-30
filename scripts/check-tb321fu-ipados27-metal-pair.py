#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the two declared driver builds and their matched timed RAM image reports."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import tb321fu_ipados27_native_metal as lab
from tb321fu_ipados27_live import config, require


def check(images):
    controls = []
    runs = []
    reference, candidate = images
    patched = config(candidate)['metal_lab']
    require(patched in lab.PATCHES, 'Expected a patched comparison image')
    for variant, path in (('reference', reference), (patched, candidate)):
        options = config(path)
        require(options['metal_lab'] == variant, 'Unexpected driver variant')
        folder = lab.CACHE / lab.revision(variant)
        bundle = lab.verify(folder, variant)
        driver = json.loads((folder / 'bundle-receipt.json').read_bytes())
        report = json.loads(path.with_name(path.name[:-9] + '_report.json').read_bytes())
        require(options['metal_sha256'] == lab.digest(bundle / 'NativeAdrenoMetal') ==
                driver['signed_executable_sha256'], 'Driver digest mismatch')
        hashes = sorted(report['addon_cdhashes'])
        require(hashes.count(driver['cdhash']) == 1, 'Driver signature absent or repeated')
        hashes.remove(driver['cdhash'])
        controls.append(dict(kernel=options['kernel_sha256'], addon_files=sorted(report['addon_files']),
                             modes={k: v for k, v in options.items()
                                    if k not in ('image_sha256', 'metal_sha256', 'metal_lab')},
                             features=report['features'], args=report['variants']['live']['kernel_args'],
                             fd=report['fd_sha256'], vroot=report['vroot_policies_sha256'],
                             seed=report['data_seed_sha256'], other_code=hashes))
        runs.append(dict(driver=variant, executable_sha256=options['metal_sha256'],
                         image_sha256=options['image_sha256']))
    require(controls[0] == controls[1], 'Unmatched arguments, firmware, seed or other staged code')
    require(runs[0]['executable_sha256'] != runs[1]['executable_sha256'], 'Identical Metal executables')
    return dict(scope='Offline report and build consistency. No device access or runtime verdict.',
                images=runs, kernel_sha256=controls[0]['kernel'], patch_sha256=lab.digest(lab.PATCHES[patched]),
                common_code_hashes=len(controls[0]['other_code']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('patched', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check((args.reference, args.patched)), indent=2))
    except (KeyError, OSError, TypeError, ValueError, subprocess.CalledProcessError) as e:
        sys.exit(f'Inconsistent Metal controls: {e}')
