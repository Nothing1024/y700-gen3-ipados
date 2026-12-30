#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the standalone app API check for arm64e iPadOS or its macOS control."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
NAME = 'tb321fu-app27'
LABEL = 'org.unixnu.tb321fu.app27'
FRAMEWORKS = ('Foundation', 'JavaScriptCore', 'CoreGraphics', 'ImageIO', 'Network')
LIBS = [arg for name in FRAMEWORKS for arg in ('-framework', name)] + ['-lz']
SUITE_FLAGS = ['-DTB_APP_SUITE=1', '-framework', 'CoreText', '-lsqlite3']
PHASE_FLAGS = ['-DTB_APP_PHASES=1']
MTU_FLAGS = ['-DTB_APP_MTU=1']
TEXT_FLAGS = ['-DTB_APP_TEXT_STEPS=1']
PCM_FLAGS = ['-DTB_APP_PCM=1', '-framework', 'AudioToolbox']
RATE_FLAGS = ['-DTB_APP_RATE=1']
TEXT_TIMING_FLAGS = ['-DTB_APP_TEXT_TIMING=1']
PLANAR_FLAGS = ['-DTB_APP_PLANAR=1']
RESUME_FLAGS = ['-DTB_APP_RESUME=1']
ORIENTATION_FLAGS = ['-DTB_APP_ORIENTATION=1']
REPEAT_FLAGS = ['-DTB_APP_EARLY_REPEAT=1']
POWER_FLAGS = ['-DTB_APP_POWER_STATE=1']
IMAGE_PAIR_FLAGS = ['-DTB_APP_IMAGE_PAIR=1']
JPEG420_FLAGS = ['-DTB_APP_JPEG420=1']
APNG_FLAGS = ['-DTB_APP_APNG=1']
CPU_EVENTS_FLAGS = ['-DTB_APP_CPU_EVENTS=1']
IRQ_OBSERVE157_FLAGS = ['-DTB_APP_IRQ_OBSERVE157=1']
USAGE291_FLAGS = ['-DTB_APP_USAGE291=1']
USAGE320_FLAGS = ['-DTB_APP_USAGE320=1']
HEIC_RGB_FLAGS = ['-DTB_APP_HEIC_RGB=1']
IMAGE_EAGER_FLAGS = ['-DTB_APP_IMAGE_EAGER=1']
TEXT_PROFILE_FLAGS = ['-DTB_APP_TEXT_PROFILE=1']


def _check_irq_reader(binary, *, usage291=False, usage320=False):
    """Check the selected app before signing. These markers do not replace payload readback."""
    tokens = (b'TB321FU_APP_APNG_114\x00', b'TB321FU_APP_CPU_EVENTS_115\x00', b',"cpu_events":[',
              b'TB321FU_APP_IRQ_OBSERVE_157\x00', b'TB321FU_APP_IRQ_OBSERVE_157',
              b',"joint_q12":[', b'joint_q12')
    if any(binary.count(token) != 1 for token in tokens):
        raise ValueError('Missing or mixed v24 application markers')
    if type(usage291) is not bool or type(usage320) is not bool or (usage320 and not usage291):
        raise ValueError('Invalid self usage selection')
    for enabled, extra in (
            (usage291, (b'TB321FU_APP_USAGE_291\x00', b'TB321FU_APP_USAGE_291')),
            (usage291 and not usage320, (b',"usage291":', b'usage291')),
            (usage320, (b'TB321FU_APP_USAGE_320\x00', b'TB321FU_APP_USAGE_320', b',"usage320":', b'usage320'))):
        if any(binary.count(token) != int(enabled) for token in extra):
            raise ValueError('Missing or mixed self usage markers')


def _check_power(power_state, suite, phases, mtu, text_steps, orientation, early_repeat,
                 pcm, rate, text_timing, planar, resume, image_pair=False, image_eager=False, text_profile=False, heic_rgb=False,
                 jpeg420=False, apng=False, cpu_events=False, irq_observe157=False, usage291=False, usage320=False):
    if type(usage320) is not bool or usage320 and usage291 is not True:
        raise ValueError('Early self usage requires the full v25 suite')
    if type(usage291) is not bool or usage291 and irq_observe157 is not True:
        raise ValueError('Self usage observation requires the full v24 suite')
    if type(irq_observe157) is not bool or irq_observe157 and cpu_events is not True:
        raise ValueError('Joint CPU observations require the full v23 suite')
    if type(cpu_events) is not bool or cpu_events and apng is not True:
        raise ValueError('CPU events require the full v22 APNG suite')
    if type(apng) is not bool or apng and (
            power_state is not True or any(x is not False for x in
                                           (image_pair, image_eager, text_profile, heic_rgb, jpeg420))):
        raise ValueError('APNG requires the v16 power suite without other image or text extensions')
    if type(jpeg420) is not bool or jpeg420 and (
            power_state is not True or any(x is not False for x in
                                           (image_pair, image_eager, text_profile, heic_rgb))):
        raise ValueError('JPEG 4:2:0 requires the v16 power suite without other image or text extensions')
    if type(heic_rgb) is not bool or heic_rgb and (
            image_pair is not True or image_eager is not False or text_profile is not False):
        raise ValueError('HEIC RGB requires the v17 pair without eager decoding or text profiling')
    if (type(text_profile) is not bool or text_profile and
            (power_state is not True or image_pair is not False or image_eager is not False)):
        raise ValueError('CoreText profiling requires the v16 suite without the image pair')
    if type(image_eager) is not bool or image_eager and image_pair is not True:
        raise ValueError('Immediate HEIC decoding requires the v17 image pair')
    if type(image_pair) is not bool or image_pair and power_state is not True:
        raise ValueError('Static image checks require the v16 power state suite')
    if (type(power_state) is not bool or power_state and
            (not all(x is True for x in (suite, phases, mtu, text_steps, orientation, early_repeat))
             or any(x is not False for x in (pcm, rate, text_timing, planar, resume)))):
        raise ValueError('Power state requires the complete 55-second thumbnail follow-up')


def build_executable(output, host=False, suite=False, phases=False, mtu=False, text_steps=False,
                     pcm=False, rate=False, text_timing=False, planar=False, resume=False, orientation=False,
                     early_repeat=False, power_state=False, image_pair=False, image_eager=False, text_profile=False, heic_rgb=False,
                     jpeg420=False, apng=False, cpu_events=False, irq_observe157=False, usage291=False, usage320=False):
    _check_power(power_state, suite, phases, mtu, text_steps, orientation, early_repeat,
                 pcm, rate, text_timing, planar, resume, image_pair, image_eager, text_profile, heic_rgb, jpeg420, apng, cpu_events,
                 irq_observe157, usage291, usage320)
    if type(early_repeat) is not bool or early_repeat and not all(
            x is True for x in (suite, phases, mtu, text_steps, orientation)):
        raise ValueError('The 55-second follow-up requires the full thumbnail suite')
    if type(orientation) is not bool or orientation and (
            not text_steps or any((pcm, rate, text_timing, planar, resume))):
        raise ValueError('JPEG orientation requires only the v8 text steps suite')
    if resume and not planar:
        raise ValueError('Interrupted PCM conversion requires the planar PCM suite')
    if planar and not text_timing:
        raise ValueError('Planar PCM requires the timed text suite')
    if text_timing and not rate:
        raise ValueError('CoreText timing requires the rate conversion suite')
    if rate and not pcm:
        raise ValueError('Rate conversion requires the numerical PCM check')
    if pcm and not text_steps:
        raise ValueError('PCM requires the text steps suite')
    if text_steps and not mtu:
        raise ValueError('Text steps require the timed suite and MTU verification')
    if mtu and not (suite and phases):
        raise ValueError('MTU verification requires the timed application suite')
    if phases and not suite:
        raise ValueError('Phase timing requires the application suite')
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    target = [] if host else ['-target', 'arm64e-apple-ios27.0']
    sdk = 'macosx' if host else 'iphoneos'
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        exe = Path(temp) / NAME
        subprocess.run(['xcrun', '--sdk', sdk, 'clang', *target, '-O2', '-fobjc-arc',
                        '-Wall', '-Wextra', '-Werror', HERE / 'TbApp27.m', *LIBS,
                        *(SUITE_FLAGS if suite else []), *(PHASE_FLAGS if phases else []),
                        *(MTU_FLAGS if mtu else []), *(TEXT_FLAGS if text_steps else []),
                        *(PCM_FLAGS if pcm else []), *(RATE_FLAGS if rate else []),
                        *(TEXT_TIMING_FLAGS if text_timing else []), *(PLANAR_FLAGS if planar else []),
                        *(RESUME_FLAGS if resume else []), *(ORIENTATION_FLAGS if orientation else []),
                        *(REPEAT_FLAGS if early_repeat else []), *(POWER_FLAGS if power_state else []),
                        *(IMAGE_PAIR_FLAGS if image_pair else []),
                        *(JPEG420_FLAGS if jpeg420 else []),
                        *(APNG_FLAGS if apng else []),
                        *(CPU_EVENTS_FLAGS if cpu_events else []),
                        *(IRQ_OBSERVE157_FLAGS if irq_observe157 else []),
                        *(USAGE291_FLAGS if usage291 else []),
                        *(USAGE320_FLAGS if usage320 else []),
                        *(HEIC_RGB_FLAGS if heic_rgb else []),
                        *(IMAGE_EAGER_FLAGS if image_eager else []),
                        *(TEXT_PROFILE_FLAGS if text_profile else []), '-o', exe],
                       check=True, env=env)
        if irq_observe157:
            _check_irq_reader(exe.read_bytes(), usage291=usage291, usage320=usage320)
        if not host:
            subprocess.run(['codesign', '--force', '--sign', '-', '--pagesize', '4096',
                            '--digest-algorithm', 'sha256', '--identifier', LABEL, exe],
                           check=True, env=env)
            subprocess.run(['codesign', '--verify', '--strict', exe], check=True, env=env)
            info = subprocess.run(['codesign', '-d', '--verbose=4', exe], env=env,
                                  text=True, capture_output=True, check=True).stderr.splitlines()
            if 'Page size=4096' not in info or f'Identifier={LABEL}' not in info:
                raise ValueError('Unexpected app probe signature')
        exe.replace(output)
    return output


def build(output_dir, suite=False, phases=False, mtu=False, text_steps=False, pcm=False,
          rate=False, text_timing=False, planar=False, resume=False, orientation=False, early_repeat=False,
          power_state=False, image_pair=False, image_eager=False, text_profile=False, heic_rgb=False,
          jpeg420=False, apng=False, cpu_events=False, irq_observe157=False, usage291=False, usage320=False):
    _check_power(power_state, suite, phases, mtu, text_steps, orientation, early_repeat,
                 pcm, rate, text_timing, planar, resume, image_pair, image_eager, text_profile, heic_rgb, jpeg420, apng, cpu_events,
                 irq_observe157, usage291, usage320)
    output = Path(output_dir) / 'bin' / NAME
    extra = {'text_steps': True} if text_steps else {}
    if power_state:
        extra['power_state'] = True
    if image_pair:
        extra['image_pair'] = True
    if jpeg420:
        extra['jpeg420'] = True
    if apng:
        extra['apng'] = True
    if cpu_events:
        extra['cpu_events'] = True
    if irq_observe157:
        extra['irq_observe157'] = True
    if usage291:
        extra['usage291'] = True
    if usage320:
        extra['usage320'] = True
    if heic_rgb:
        extra['heic_rgb'] = True
    if image_eager:
        extra['image_eager'] = True
    if text_profile:
        extra['text_profile'] = True
    if pcm:
        extra['pcm'] = True
    if rate:
        extra['rate'] = True
    if text_timing:
        extra['text_timing'] = True
    if planar:
        extra['planar'] = True
    if resume:
        extra['resume'] = True
    if early_repeat is not False:
        extra['early_repeat'] = early_repeat
    if orientation is not False:
        extra['orientation'] = orientation
    build_executable(output, suite=suite, phases=phases, mtu=mtu, **extra)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', action='store_true')
    parser.add_argument('--suite', action='store_true', help='Include in-memory SQL, text and PDF controls (v5)')
    parser.add_argument('--phases', action='store_true', help='Time SQL, PDF and text separately (v6)')
    parser.add_argument('--mtu', action='store_true', help='Verify the fixed en0 device MTU (v7)')
    parser.add_argument('--text-steps', action='store_true', help='Observe fixed CoreText steps from t=45 (v8)')
    parser.add_argument('--pcm', action='store_true', help='Check numeric PCM type conversion in memory (v9)')
    parser.add_argument('--rate', action='store_true', help='Compare two in-memory 44.1 to 48 kHz conversions (v10)')
    parser.add_argument('--text-timing', action='store_true', help='Time the five fixed CoreText steps (v11)')
    parser.add_argument('--planar', action='store_true', help='Check packed 24-bit and planar float PCM (v12)')
    parser.add_argument('--resume', action='store_true', help='Verify interrupted 48 to 44.1 kHz PCM conversion (v13)')
    parser.add_argument('--early-repeat', action='store_true',
                        help='Check the app path again at 55 seconds instead of 75 or 80 (v15)')
    parser.add_argument('--power-state', action='store_true',
                        help='Observe thermal and Low Power Mode states after the v15 follow-up (v16)')
    parser.add_argument('--image-pair', action='store_true',
                        help='Verify synthetic WebP and HEIC pixels in the existing phase budget (v17)')
    parser.add_argument('--jpeg420', action='store_true',
                        help='Check a detailed 128x64 JPEG on the v16 power suite (v21)')
    parser.add_argument('--apng', action='store_true',
                        help='Check APNG frames, timing metadata and the volume read-only bit (v22)')
    parser.add_argument('--usage291', action='count', default=0,
                        help='Compare self task ticks and resource usage at the last v24 event (v25)')
    parser.add_argument('--usage320', action='count', default=0,
                        help='Move the sole v25 self read before the first CPU event (v26)')
    parser.add_argument('--irq-observe157', action='store_true',
                        help='Compute four anonymous joint CPU values from the same five events (v24)')
    parser.add_argument('--cpu-events', action='store_true',
                        help='Read aggregate interrupt events at the existing v22 power checks (v23)')
    parser.add_argument('--heic-rgb', action='store_true',
                        help='Compare HEIC RGB bytes from a calibrated image data provider (v20)')
    parser.add_argument('--image-eager', action='store_true',
                        help='Request immediate decoding of the HEIC fixture (v18)')
    parser.add_argument('--text-profile', action='store_true',
                        help='Time the five CoreText steps on the v16 power suite (v19)')
    parser.add_argument('--orientation', action='store_true', help='Verify eight oriented JPEG thumbnails (v14)')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.phases and not args.suite:
        parser.error('--phases requires --suite')
    if args.mtu and not args.phases:
        parser.error('--mtu requires --suite and --phases')
    if args.text_steps and not args.mtu:
        parser.error('--text-steps requires --suite, --phases and --mtu')
    if args.pcm and not args.text_steps:
        parser.error('--pcm requires --suite, --phases, --mtu and --text-steps')
    if args.rate and not args.pcm:
        parser.error('--rate requires --pcm and all its prerequisites')
    if args.text_timing and not args.rate:
        parser.error('--text-timing requires --rate and all its prerequisites')
    if args.planar and not args.text_timing:
        parser.error('--planar requires --text-timing and all its prerequisites')
    if args.resume and not args.planar:
        parser.error('--resume requires --planar and all its prerequisites')
    if args.early_repeat and not args.orientation:
        parser.error('--early-repeat requires --orientation')
    if args.power_state and not args.early_repeat:
        parser.error('--power-state requires --early-repeat')
    if args.image_pair and not args.power_state:
        parser.error('--image-pair requires --power-state')
    if args.jpeg420 and (not args.power_state or args.image_pair or args.image_eager or
                         args.text_profile or args.heic_rgb):
        parser.error('--jpeg420 requires the v16 power-state suite alone')
    if args.apng and (not args.power_state or args.image_pair or args.image_eager or
                      args.text_profile or args.heic_rgb or args.jpeg420):
        parser.error('--apng requires the v16 power-state suite alone')
    if args.usage320 and (not args.usage291 or args.usage320 != 1 or
                          sys.argv[1:].count('--usage320') != 1):
        parser.error('Specify --usage320 exactly once with --usage291')
    if args.usage291 and (not args.irq_observe157 or args.usage291 != 1 or
                          sys.argv[1:].count('--usage291') != 1):
        parser.error('Specify --usage291 exactly once with --irq-observe157')
    if args.irq_observe157 and (not args.cpu_events or sys.argv[1:].count('--irq-observe157') != 1):
        parser.error('Specify --irq-observe157 exactly once with --cpu-events')
    if args.cpu_events and not args.apng:
        parser.error('--cpu-events requires --apng')
    if args.heic_rgb and (not args.image_pair or args.image_eager or args.text_profile):
        parser.error('--heic-rgb requires --image-pair without --image-eager or --text-profile')
    if args.image_eager and not args.image_pair:
        parser.error('--image-eager requires --image-pair')
    if args.text_profile and (not args.power_state or args.image_pair or args.image_eager):
        parser.error('--text-profile requires --power-state without --image-pair or --image-eager')
    if args.orientation and (not args.text_steps or args.pcm):
        parser.error('--orientation requires --text-steps and is incompatible with --pcm and its extensions')
    build_executable(args.output, args.host, args.suite, args.phases, args.mtu,
                     args.text_steps, args.pcm, args.rate, args.text_timing, args.planar, args.resume, args.orientation,
                     args.early_repeat, args.power_state, args.image_pair, args.image_eager, args.text_profile,
                     args.heic_rgb, args.jpeg420, args.apng, args.cpu_events,
                     **({'irq_observe157': True} if args.irq_observe157 else {}),
                     **({'usage291': True} if args.usage291 else {}),
                     **({'usage320': True} if args.usage320 else {}))
