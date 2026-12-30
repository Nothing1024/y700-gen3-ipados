#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the AVFoundation checks and their independent pixel references."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Preserve the runpy interface used by packagers and host checks.
_fixed = runpy.run_path(str(HERE / "fixed_movies.py"))
NAME = _fixed["NAME"]
SELECTION = _fixed["SELECTION"]
DIGEST = _fixed["DIGEST"]
references = _fixed["references"]
_movies = _fixed["_movies"]
fixtures = _fixed["fixtures"]
header = _fixed["header"]
del _fixed


def _player349_sources(tmp, check):
    """Share the pinned 720p input helpers and pixels without building either decoder."""
    # Compile a local projection in the normal temporary build directory.
    # Fail closed if the boundary between file validation and Reader changes.
    prefix, sep, rest = (check / "HD97Reader.m").read_text().partition(
        '#if defined(TB_AV_READER329)\n#include "../tb321fu-av27/AvReader329.h"')
    if not sep or not rest or "static BOOL exact(" not in prefix or "copyNextSampleBuffer]" in prefix:
        raise ValueError("Player input helper boundary changed")
    files = {"AvInput349.h": prefix, "HD97.h": (check / "HD97.h").read_text(),
             "HD97Pixel.m": (check / "HD97Pixel.m").read_text()}
    for name, source in files.items():
        if "TB_AV_READER329" not in source or "TB_AV_PLAYER349" in source:
            raise ValueError("Unexpected player input or pixel configuration")
        (Path(tmp) / name).write_text(source.replace("TB_AV_READER329", "TB_AV_PLAYER349"))
    return [HERE / "TbAvHD89.m", Path(tmp) / "HD97Pixel.m"]


def build_executable(output, host=False, *, local=False, sequence=False, hd=False, hd_hevc=False, delivery=False, idr=False, handoff=False, shared=False, eligibility=False, main720=False, surface185=False,
          wait215=False, async215=False, port227=False, record227=False, sync271=False, format305=False, reader329=False, player349=False, plain377=False, native389=False, error399=False):
    if type(error399) is not bool or (error399 and native389 is not True):
        raise ValueError("Reader error observation requires the native 2vuy control")
    if type(native389) is not bool or (native389 and (reader329 is not True or plain377 is not True)):
        raise ValueError("The native control requires the paired HEVC and uncompressed Reader")
    if type(plain377) is not bool or (plain377 and reader329 is not True):
        raise ValueError("The uncompressed control requires the decoded HEVC Reader")
    if type(player349) is not bool or (player349 and (
            not all(x is True for x in (local, hd, hd_hevc)) or
            any(x is not False for x in (sequence, delivery, idr, handoff, shared, eligibility, main720,
                                         surface185, wait215, async215, port227, record227, sync271,
                                         format305, reader329)))):
        raise ValueError("Player v24 requires only the fixed local HEVC player and its own counters")
    if type(reader329) is not bool or (reader329 and (
            not all(x is True for x in (local, hd, hd_hevc)) or
            any(x is not False for x in (sequence, delivery, idr, handoff, shared, eligibility, main720,
                                         surface185, wait215, async215, port227, record227, sync271, format305)))):
        raise ValueError("Reader v23 requires only the fixed local HEVC reader and its own counters")
    if type(format305) is not bool or (format305 and sync271 is not True):
        raise ValueError("Slot format observations require the direct-sync counters")
    if type(sync271) is not bool or (sync271 and record227 is not True):
        raise ValueError("Direct-sync observations require the session callback record")
    if type(record227) is not bool or (record227 and port227 is not True):
        raise ValueError("Session callback recording requires the single-use receipt port")
    if type(port227) is not bool or (port227 and async215 is not True):
        raise ValueError("The single-use receipt port requires asynchronous submission")
    if type(async215) is not bool or (async215 and wait215 is not True):
        raise ValueError("Asynchronous submission requires explicit waiting")
    if type(wait215) is not bool or (wait215 and surface185 is not True):
        raise ValueError("Explicit waiting requires the IOSurface control")
    if type(surface185) is not bool or (surface185 and main720 is not True):
        raise ValueError("The IOSurface control requires the fixed Main 720p run")
    if type(main720) is not bool or (main720 and eligibility is not True):
        raise ValueError("Main 720p requires the single HEVC IDR eligibility controls")
    if type(eligibility) is not bool or (eligibility and shared is not True):
        raise ValueError("Eligibility requires the complete shared HEVC IDR control")
    if type(shared) is not bool or (shared and handoff is not True):
        raise ValueError("Shared pool observation requires explicit HEVC handoff counters")
    if type(handoff) is not bool or (handoff and idr is not True):
        raise ValueError("Single-sample handoff observations require the explicit IDR mode")
    if type(idr) is not bool or (idr and (hd_hevc is not True or delivery is not False)):
        raise ValueError("IDR requires one fixed HD HEVC clip and excludes delivery counters")
    if type(delivery) is not bool or (delivery and hd_hevc is not True):
        raise ValueError("Delivery counters require the fixed HD HEVC reader")
    if type(hd_hevc) is not bool or (hd_hevc and hd is not True):
        raise ValueError("HEVC requires the HD reader")
    if type(hd) is not bool or (hd and (local is not True or sequence is not False)):
        raise ValueError("HD reader requires one fixed local input")
    if sequence and not local:
        raise ValueError("AV sequence requires local=True")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    sdk = "macosx" if host else "iphoneos"
    target = ["-mmacosx-version-min=14.4"] if host else ["-target", "arm64e-apple-ios27.0"]
    if local:
        target.append("-DTB_AV_LOCAL=1")
    if sequence:
        target.append("-DTB_AV_SEQUENCE=1")
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        exe = Path(tmp) / NAME
        extra_frameworks = []
        if hd:
            # Use exactly the public system reader that the standalone iPad project builds.
            sources = [HERE / "TbAvHD89.m", HERE.parent / "tb321fu-check27/SystemHD82.m"]
            target.append("-DTB_AV_HD89=1")
            if hd_hevc:
                target.append("-DTB_AV_HEVC90=1")
                if player349:
                    check = HERE.parent / "tb321fu-check27"
                    target.append("-DTB_AV_PLAYER349=1")
                    sources = _player349_sources(tmp, check)
                    (Path(tmp) / "HDMedia82.h").write_bytes((check / "HDMedia82.h").read_bytes())
                elif reader329:
                    target.append("-DTB_AV_READER329=1")
                    if plain377:
                        target.append("-DTB_AV_PLAIN377=1")
                        if native389:
                            target.append("-DTB_AV_NATIVE389=1")
                            if error399:
                                target.append("-DTB_AV_ERROR399=1")
                            extra_frameworks = ["-framework", "VideoToolbox"]
                    check = HERE.parent / "tb321fu-check27"
                    sources = [HERE / "TbAvHD89.m", check / "HD97Reader.m", check / "HD97Pixel.m"]
                elif delivery:
                    target.append("-DTB_AV_DELIVERY92=1")
                elif idr:
                    # The same compressed sample and VT callback as Check27Delivery B.
                    # This tool has no display layer or application entry point.
                    target.append("-DTB_AV_IDR101=1")
                    if handoff:
                        target.append("-DTB_AV_HANDOFF109=1")
                        if shared:
                            target.append("-DTB_AV_SHARED126=1")
                            if eligibility:
                                target.append("-DTB_AV_ELIGIBILITY136=1")
                                if main720:
                                    target.append("-DTB_AV_MAIN720145=1")
                                    if surface185:
                                        target.append("-DTB_AV_SURFACE185=1")
                    if wait215:
                        target.append("-DTB_AV_WAIT215=1")
                    if async215:
                        target.append("-DTB_AV_ASYNC215=1")
                    if port227:
                        target.append("-DTB_AV_PORT227=1")
                    if record227:
                        target.append("-DTB_AV_RECORD227=1")
                    if sync271:
                        target.append("-DTB_AV_SYNC271=1")
                    if format305:
                        target.append("-DTB_AV_FORMAT305=1")
                    check = HERE.parent / "tb321fu-check27"
                    sources = [HERE / "TbAvHD89.m", check / "HD97Reader.m",
                               check / "HD97VT.m", check / "HD97Pixel.m"]
                    extra_frameworks = ["-framework", "VideoToolbox"]
        else:
            (Path(tmp) / "Fixtures.h").write_text(header(sequence=sequence))
            sources = [HERE / "TbAv27.m"]
        subprocess.run(["xcrun", "--sdk", sdk, "clang", *target, "-fobjc-arc", "-fblocks", "-O2",
                        "-Wall", "-Wextra", "-Werror", "-I", tmp, *sources,
                        "-framework", "Foundation", "-framework", "AVFoundation", "-framework", "CoreMedia",
                        "-framework", "CoreVideo", "-framework", "CoreGraphics", *extra_frameworks, "-lz", "-o", exe],
                       check=True, env=env)
        if not host:
            subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "4096",
                            "--digest-algorithm", "sha256", "--identifier", "org.unixnu.tb321fu.av27",
                            exe], env=env, check=True)
            subprocess.run(["codesign", "--verify", "--strict", exe], env=env, check=True)
        exe.replace(output)
    return output


def build(output_dir, *, local=False, sequence=False, hd=False, hd_hevc=False, delivery=False, idr=False, handoff=False, shared=False, eligibility=False, main720=False, surface185=False,
          wait215=False, async215=False, port227=False, record227=False, sync271=False, format305=False, reader329=False, player349=False, plain377=False, native389=False, error399=False):
    return build_executable(Path(output_dir) / "bin" / NAME, local=local, sequence=sequence,
                            hd=hd, hd_hevc=hd_hevc, delivery=delivery, idr=idr,
                            **({"handoff": handoff} if handoff is not False else {}),
                            **({"shared": shared} if shared is not False else {}),
                            **({"eligibility": eligibility} if eligibility is not False else {}),
                            **({"main720": main720} if main720 is not False else {}),
                            **({"surface185": surface185} if surface185 is not False else {}),
                            **({"wait215": wait215} if wait215 is not False else {}),
                            **({"async215": async215} if async215 is not False else {}),
                            **({"port227": port227} if port227 is not False else {}),
                            **({"record227": record227} if record227 is not False else {}),
                            **({"sync271": sync271} if sync271 is not False else {}),
                            **({"player349": player349} if player349 is not False else {}),
                            **({"plain377": plain377} if plain377 is not False else {}),
                            **({"native389": native389} if native389 is not False else {}),
                            **({"error399": error399} if error399 is not False else {}),
                            **({"reader329": reader329} if reader329 is not False else {}),
                            **({"format305": format305} if format305 is not False else {}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    parser.add_argument("--local", action="store_true",
                        help="without --hd, verify and use the two files returned by fixtures() via file URLs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--hd", action="store_true",
                      help="read one fixed silent file (1080p AVC by default)")
    parser.add_argument("--hd-hevc", action="store_true",
                        help="with --hd, use 1080p HEVC unless --main720, --reader329 or --player349 is set")
    single = parser.add_mutually_exclusive_group()
    # Preserve all earlier short-option interpretations, including --re for --record227.
    if any(x in sys.argv[1:] for x in ("--reader329", "--player349", "--plain377", "--native389", "--error399")):
        parser.allow_abbrev = False
    if any(flag in sys.argv[1:] for flag in ("--reader329", "-h", "--help")):
        single.add_argument("--reader329", action="count", default=0,
                            help="with --local --hd --hd-hevc, verify the first 720p decoded time range (AV v23)")
    if any(flag in sys.argv[1:] for flag in ("--player349", "-h", "--help")):
        single.add_argument("--player349", action="count", default=0,
                            help="with --local --hd --hd-hevc, inspect one paused 720p player output (AV v24)")
    if any(flag in sys.argv[1:] for flag in ("--plain377", "-h", "--help")):
        parser.add_argument("--plain377", action="count", default=0,
                            help="with --reader329, read an uncompressed 720p control after HEVC (AV v25)")
    if any(flag in sys.argv[1:] for flag in ("--native389", "-h", "--help")):
        parser.add_argument("--native389", action="count", default=0,
                            help="with --reader329 --plain377, use the native 2vuy control (AV v26)")
    if any(flag in sys.argv[1:] for flag in ("--error399", "-h", "--help")):
        parser.add_argument("--error399", action="count", default=0,
                            help="with --native389, observe Reader errors (AV v27)")
    single.add_argument("--idr", action="store_true",
                        help="with --hd --hd-hevc only, request a single VT output from the original IDR")
    single.add_argument("--delivery", action="store_true",
                        help="with --hd --hd-hevc only, observe three cumulative delivery counter snapshots")
    parser.add_argument("--handoff", action="store_true",
                        help="with --idr only, bracket the single decoding session with read-only delivery counters")
    parser.add_argument("--shared", action="store_true",
                        help="with --handoff only, observe the public pool flag on a specific no-image callback")
    parser.add_argument("--eligibility", action="store_true",
                        help="with --shared only, observe HEVC support and loaded playability keys")
    parser.add_argument("--main720", action="store_true",
                        help="with --eligibility, select the fixed 720p HEVC Main IDR (AV v15)")
    parser.add_argument("--surface185", action="store_true",
                        help="with --main720, request an IOSurface-backed buffer for the same IDR (AV v16)")
    parser.add_argument("--wait215", action="store_true",
                        help="with --surface185, wait after successful submission (AV v17)")
    parser.add_argument("--async215", action="store_true",
                        help="with --wait215, also allow asynchronous decoding (AV v18)")
    parser.add_argument("--port227", action="store_true",
                        help="with --async215, route the output block through a single-use receipt port (AV v19)")
    parser.add_argument("--record227", action="store_true",
                        help="with --port227, register the same receiver at session creation (AV v20)")
    parser.add_argument("--sync271", action="store_true",
                        help="with --record227, observe aggregate direct-sync counters (AV v21)")
    parser.add_argument("--format305", action="count", default=0,
                        help="with --sync271, read the two aggregate slot format partitions (AV v22)")
    mode.add_argument("--sequence", action="store_true",
                        help="use local files, omit generators and sample VPU sequence counters once")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    player349 = getattr(args, "player349", 0)
    if player349 and (player349 != 1 or any(sys.argv[1:].count(option) != 1
            for option in ("--local", "--hd", "--hd-hevc", "--player349"))):
        parser.error("Specify --local --hd --hd-hevc --player349 exactly once")
    reader329 = getattr(args, "reader329", 0)
    plain377 = getattr(args, "plain377", 0)
    native389 = getattr(args, "native389", 0)
    error399 = getattr(args, "error399", 0)
    if error399 and (error399 != 1 or native389 != 1 or sys.argv[1:].count("--error399") != 1):
        parser.error("Specify --error399 exactly once with --native389")
    if native389 and (native389 != 1 or reader329 != 1 or plain377 != 1 or sys.argv[1:].count("--native389") != 1):
        parser.error("Specify --native389 exactly once with --reader329 --plain377")
    if plain377 and (plain377 != 1 or reader329 != 1 or sys.argv[1:].count("--plain377") != 1):
        parser.error("Specify --plain377 exactly once with --reader329")
    if reader329 and (reader329 != 1 or any(sys.argv[1:].count(option) != 1
            for option in ("--local", "--hd", "--hd-hevc", "--reader329"))):
        parser.error("Specify --local --hd --hd-hevc --reader329 exactly once")
    if args.format305 and not args.sync271:
        parser.error("--format305 requires --sync271")
    if args.format305 and (args.format305 != 1 or sys.argv[1:].count("--format305") != 1):
        parser.error("Specify --format305 exactly once")
    if args.sync271 and not args.record227:
        parser.error("--sync271 requires --record227")
    if args.record227 and not args.port227:
        parser.error("--record227 requires --port227")
    if args.port227 and not args.async215:
        parser.error("--port227 requires --async215")
    if args.async215 and not args.wait215:
        parser.error("--async215 requires --wait215")
    if args.wait215 and not args.surface185:
        parser.error("--wait215 requires --surface185")
    if args.surface185 and not args.main720:
        parser.error("--surface185 requires --main720")
    if args.main720 and not args.eligibility:
        parser.error("--main720 requires --eligibility")
    if args.eligibility and not args.shared:
        parser.error("--eligibility requires --shared")
    if args.shared and not args.handoff:
        parser.error("--shared requires --handoff")
    if args.handoff and not args.idr:
        parser.error("--handoff requires --idr")
    if args.idr and not args.hd_hevc:
        parser.error("--idr requires --hd-hevc")
    if args.delivery and not args.hd_hevc:
        parser.error("--delivery requires --hd-hevc")
    if args.hd_hevc and not args.hd:
        parser.error("--hd-hevc requires --hd")
    build_executable(args.output, args.host, local=args.local or args.sequence or args.hd,
                     sequence=args.sequence, hd=args.hd, hd_hevc=args.hd_hevc, delivery=args.delivery, idr=args.idr,
                     handoff=args.handoff, shared=args.shared, eligibility=args.eligibility,
                     main720=args.main720, surface185=args.surface185,
                     wait215=args.wait215, async215=args.async215,
                     port227=args.port227, record227=args.record227, sync271=args.sync271,
                     **({"player349": True} if player349 else {}),
                     **({"plain377": True} if plain377 else {}),
                     **({"native389": True} if native389 else {}),
                     **({"error399": True} if error399 else {}),
                     **({"reader329": True} if reader329 else {}),
                     **({"format305": True} if args.format305 else {}))
