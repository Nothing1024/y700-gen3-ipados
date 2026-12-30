#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build a standalone arm64e iPadOS VideoToolbox check or its Mac control."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]
FIXTURES = BOARD / "patches/video"
PINS = {
    "Tb321fuVideoSamples.h": "6ced227792fd5953216384b7ee56c072cfcc2effb7355d60428bc78fbd7bd241",
    "Tb321fuVideoClips.json": "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b",
}


def build_executable(output, host=False, *, async_decode=False, compare_software=False, negotiation=False,
                     colors=False, pool_order=False, raster=False, layout=False, attrs=False):
    if type(attrs) is not bool or (attrs and layout is not True):
        raise ValueError("Attribute evidence requires the output layout control")
    if type(layout) is not bool or (layout and any(x is not False for x in (
            async_decode, compare_software, negotiation, colors, pool_order, raster))):
        raise ValueError("Layout requires its own synchronous video probe")
    if type(raster) is not bool or (raster and pool_order is not True):
        raise ValueError("Raster counters require the output pool order comparison")
    if type(pool_order) is not bool or (pool_order and any(x is not False for x in (
            async_decode, compare_software, negotiation, colors))):
        raise ValueError("Pool order requires a synchronous standalone video probe")
    if type(colors) is not bool or (colors and
                                    (negotiation is not False or async_decode is not False or compare_software is not False)):
        raise ValueError("Color controls require a synchronous standalone video probe")
    if type(negotiation) is not bool or (negotiation and
                                        (async_decode is not False or compare_software is not False)):
        raise ValueError("Negotiation requires a synchronous standalone video probe")
    for name, digest in PINS.items():
        if hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Changed video fixture {name}. Revalidate reference pictures first.")
    hd = runpy.run_path(str(BOARD / "scripts/make-tb321fu-video-hd.py"))
    header = hd["header"](json.loads(hd["CLIPS"].read_bytes()))
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    sdk = "macosx" if host else "iphoneos"
    target = [] if host else ["-target", "arm64e-apple-ios27.0"]
    if async_decode:
        target.append("-DTB_VIDEO_ASYNC=1")
    if compare_software:
        target.append("-DTB_VIDEO_COMPARE=1")
    if negotiation:
        target.append("-DTB_VIDEO_NEGOTIATION=1")
    frameworks = []
    if pool_order or layout:
        target.append("-DTB_VIDEO_POOL_ORDER=1")
        frameworks.extend(("-framework", "VideoToolbox", "-framework", "CoreVideo"))
    if layout:
        target.append("-DTB_VIDEO_LAYOUT=1")
    if attrs:
        target.append("-DTB_VIDEO_ATTRS=1")
    if raster:
        target.append("-DTB_VIDEO_RASTER=1")
    if colors:
        if hashlib.sha256((HERE / "SourceJPEG27.h").read_bytes()).hexdigest() != (
                "0eb5118c4e8251537b513486952c85cd3852b78502acd0cb53dceb8d14eda19b"):
            raise ValueError("Changed synthetic JPEG. Revalidate the color samples first.")
        target.append("-DTB_VIDEO_COLORS=1")
        for framework in ("VideoToolbox", "CoreMedia", "CoreVideo", "ImageIO", "CoreGraphics"):
            frameworks.extend(("-framework", framework))
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        binary = Path(tmp) / "tb321fu-video27"
        (Path(tmp) / "Tb321fuVideoClips.h").write_text(header)
        subprocess.run(["xcrun", "--sdk", sdk, "clang", *target, "-O2", "-Wall", "-Wextra", "-Werror",
                        "-I", tmp, "-I", FIXTURES, HERE / "TbVideo27.c",
                        "-framework", "CoreFoundation", *frameworks, *([] if host else ["-lz"]),
                        "-o", binary], env=env, check=True)
        if not host:
            subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "4096",
                            "--digest-algorithm", "sha256", "--identifier", "org.unixnu.tb321fu-video27",
                            binary], env=env, check=True)
            subprocess.run(["codesign", "--verify", "--strict", binary], env=env, check=True)
        binary.replace(output)


def build(output_dir, *, async_decode=False, compare_software=False, negotiation=False, colors=False,
          pool_order=False, raster=False, layout=False, attrs=False):
    """Stage only the signed iPadOS executable in the caller's debug bundle."""
    if raster and colors is not False:
        raise ValueError("Raster counters cannot accompany color controls")
    if layout and colors is not False:
        raise ValueError("Layout cannot accompany color controls")
    output = Path(output_dir) / "bin/tb321fu-video27"
    build_executable(output, async_decode=async_decode, compare_software=compare_software,
                     negotiation=negotiation, **({"colors": True} if colors else {}),
                     **({"pool_order": pool_order} if pool_order is not False else {}),
                     **({"raster": raster} if raster is not False else {}),
                     **({"layout": layout} if layout is not False else {}),
                     **({"attrs": attrs} if attrs is not False else {}))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true", help="build the macOS control executable")
    parser.add_argument("--async-decode", action="store_true",
                        help="allow asynchronous output and wait for completion after each frame")
    parser.add_argument("--compare-software", action="store_true",
                        help="timed probe only: compare disabled hardware with default on two 192p clips")
    parser.add_argument("--video-negotiation", action="store_true",
                        help="compare public VideoToolbox client properties on synthetic clips")
    parser.add_argument("--video-colors", action="store_true",
                        help="compare a fixed JPEG and two video IDRs using ImageIO and VideoToolbox")
    parser.add_argument("--video-pool-order", action="store_true",
                        help="compare the first IDR with and without querying the session output pool")
    parser.add_argument("--video-raster", action="store_true",
                        help="include optional read-only copy counters in --video-pool-order")
    parser.add_argument("--video-layout", action="store_true",
                        help="observe output and independent pools after a failed synchronous AVC IDR")
    parser.add_argument("--video-attrs", action="store_true",
                        help="explain rejected public geometry in --video-layout without relaxing it")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    if options.video_attrs and not options.video_layout:
        parser.error("--video-attrs requires --video-layout")
    if options.video_layout and (options.video_raster or options.video_pool_order or options.video_colors or
                                 options.video_negotiation or options.async_decode or options.compare_software):
        parser.error("--video-layout requires an exclusive synchronous comparison")
    if options.video_raster and not options.video_pool_order:
        parser.error("--video-raster requires --video-pool-order")
    if options.video_pool_order and (options.async_decode or options.compare_software or
                                     options.video_negotiation or options.video_colors):
        parser.error("--video-pool-order requires an exclusive synchronous comparison")
    if options.video_colors and (options.async_decode or options.compare_software or options.video_negotiation):
        parser.error("--video-colors requires an exclusive synchronous comparison")
    if options.video_negotiation and (options.async_decode or options.compare_software):
        parser.error("--video-negotiation excludes --async-decode and --compare-software")
    build_executable(options.output, options.host, async_decode=options.async_decode,
                     compare_software=options.compare_software, negotiation=options.video_negotiation,
                     colors=options.video_colors, pool_order=options.video_pool_order, raster=options.video_raster,
                     layout=options.video_layout, attrs=options.video_attrs)
