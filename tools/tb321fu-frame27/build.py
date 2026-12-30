#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Link the isolated frame probe with the verified offline NEON caches and our own Metal shader."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
# Keep the sibling color header reachable when host tests stage modified sources elsewhere.
INCLUDE = HERE
DECODER = runpy.run_path(str(HERE.parent / "tb321fu-swdecode27/build.py"))
SHADER = runpy.run_path(str(HERE / "metal_build.py"))["shader_header"]
NAME = "tb321fu-frame27"
IDENT = "org.unixnu.tb321fu.frame27"


LOCAL_BUILD = HERE.parent / "tb321fu-av27/fixed_movies.py"
LOCAL_FRAMEWORKS = ("Foundation", "CoreFoundation", "CoreMedia", "AVFoundation")


def fixtures(*, motion=False, reorder=False):
    if type(reorder) is not bool or (reorder and motion is not True):
        raise ValueError("Reordered fixtures require the motion reader")
    if reorder:
        return runpy.run_path(str(HERE / "reorder.py"))["fixtures"]()
    """Return the same pinned single-track files staged by the AV reader probe."""
    if type(motion) is not bool:
        raise ValueError("Invalid motion option")
    if motion:
        return runpy.run_path(str(HERE / "motion.py"))["fixtures"]()
    return runpy.run_path(str(LOCAL_BUILD))["fixtures"]()


def frame_references(*, full_res=False, motion=False, reorder=False):
    if type(reorder) is not bool or (reorder and motion is not True):
        raise ValueError("Reordered references require motion checks")
    """Emit checksums and byte offsets only. No image data enters the header."""
    wire = runpy.run_path(str(HERE / "protocol.py"))
    if motion:
        if not full_res:
            raise ValueError("Motion references require 720p")
        # v21 never builds or uses the sparse inputs' RLE offsets.
        lines = []
        for name, key, width in (("expected", "MOTION_RGBA_FRAME", 30), ("rgbPrefix", "MOTION_RGBA_PREFIX", 31)):
            rows = wire[key.replace("MOTION_", "REORDER_") if reorder else key]
            if len(rows) != 2 or any(len(row) != width for row in rows):
                raise ValueError("Invalid motion references")
            lines.append(f"static const unsigned {name}[2][{width}] = {{")
            lines.extend("    {" + ",".join(str(n)+"u" for n in row) + "}," for row in rows)
            lines.append("};")
        return "\n".join(lines) + "\n"
    prefix = "FULL_" if full_res else ""
    offsets = wire[prefix + "PACKED_PREFIX"]
    total = sum(row[-1] for row in offsets)
    sizes = wire[prefix + "PACKED_SIZES"]
    if (total != (184070 if full_res else 90968)
            or max(map(max, sizes)) > (8192 if full_res else 4096)
            or any(len(s) != 30 or len(o) != 31 or o[0] != 0 or
                   any(n <= 0 or n != b-a for n,a,b in zip(s, o, o[1:]))
                   for s,o in zip(sizes, offsets, strict=True))):
        raise ValueError("Invalid row storage budget")
    lines = ["enum { FrameBytes = %d };" % total]
    for name, rows, width in (("expected", wire[prefix + "RGBA_FRAME"], 30),
                              ("rgbPrefix", wire[prefix + "RGBA_PREFIX"], 31),
                              ("packedOffsets", offsets, 31)):
        if len(rows) != 2 or any(len(row) != width for row in rows):
            raise ValueError("Invalid frame table")
        lines.append(f"static const unsigned {name}[2][{width}] = {{")
        lines.extend("    {" + ",".join(str(n)+"u" for n in row) + "}," for row in rows)
        lines.append("};")
    return "\n".join(lines) + "\n"


def build_executable(output, host=False, *, progress=False, deferred=False, compact=False, all_frames=False,
                     profile=False, pair=False, poll=False, notify=False, color_pair=False, full_res=False,
                     stripes=False, single=False, neon_pair=False, row_pair=False, yuv_gpu=False,
                     nv12_prefetch=False, local=False, paced=False, deadlines=False, motion=False, rows180=False, lead=False, reader_wake=False, reorder=False,
                     linear_target=False, linear_upload=False, three_stripes=False, asset_parts=False, verified_read=False,
                     first_step=False, early_asset=False):
    if type(early_asset) is not bool or (early_asset and first_step is not True):
        raise ValueError("Early AVURLAsset requires first frame steps")
    if type(first_step) is not bool or (first_step and verified_read is not True):
        raise ValueError("First image steps require the v30 verified reader")
    if type(verified_read) is not bool or (verified_read and asset_parts is not True):
        raise ValueError("Verified MP4 input requires the full v29 reader audit")
    if type(asset_parts) is not bool or (asset_parts and three_stripes is not True):
        raise ValueError("Asset timing requires the three-stripe reader")
    if type(three_stripes) is not bool or (three_stripes and linear_upload is not True):
        raise ValueError("Three 240-row stripes require the shared input and target")
    if type(linear_upload) is not bool or (linear_upload and linear_target is not True):
        raise ValueError("Shared input requires the shared render target")
    if type(linear_target) is not bool or (linear_target and reorder is not True):
        raise ValueError("Linear target requires reordered motion and the four-band path")
    if type(reorder) is not bool or (reorder and reader_wake is not True):
        raise ValueError("B-picture timing requires the measured reader")
    if type(reader_wake) is not bool or (reader_wake and lead is not True):
        raise ValueError("Reader wake timing requires HEVC preroll")
    if type(lead) is not bool or (lead and rows180 is not True):
        raise ValueError("HEVC preroll requires the four-band comparison")
    if type(rows180) is not bool or (rows180 and motion is not True):
        raise ValueError("Four 180-row bands require the motion fixtures")
    if type(motion) is not bool or (motion and not deadlines):
        raise ValueError("Motion samples require the full deadline comparison")
    if type(deadlines) is not bool or (deadlines and not paced):
        raise ValueError("Deadline comparison requires scheduled frames")
    if type(paced) is not bool or (paced and not local):
        raise ValueError("Paced decoding requires both local MP4s")
    if type(local) is not bool or (local and (not single or yuv_gpu or row_pair or color_pair or neon_pair)):
        raise ValueError("Local MP4s require the CPU 720p single pass without color comparison")
    if type(nv12_prefetch) is not bool or (nv12_prefetch and not yuv_gpu):
        raise ValueError("NV12 prefetch requires GPU conversion")
    if type(yuv_gpu) is not bool or (yuv_gpu and (not single or row_pair or color_pair or neon_pair)):
        raise ValueError("GPU conversion requires the single 720p pass without a color comparison")
    if type(row_pair) is not bool or (row_pair and (not single or color_pair or neon_pair)):
        raise ValueError("The row comparison requires the 720p single pass without a second color mode")
    if type(neon_pair) is not bool or (neon_pair and (not notify or color_pair or full_res or stripes or single)):
        raise ValueError("The NEON comparison requires v9 without the v10 control or 720p options")
    if type(single) is not bool or (single and not stripes):
        raise ValueError("A single completion pass requires striped frames")
    if type(stripes) is not bool or (stripes and not full_res):
        raise ValueError("Striped drawing requires full-resolution input")
    if type(full_res) is not bool or (full_res and (not notify or color_pair)):
        raise ValueError("The full-size path requires v9 and excludes the v10 color comparison")
    if color_pair and not notify:
        raise ValueError("The color comparison requires the notification comparison")
    if notify and not poll:
        raise ValueError("Notification comparison requires paired polling")
    if poll and not pair:
        raise ValueError("Polling comparison requires paired rendering")
    if pair and not profile:
        raise ValueError("Paired rendering requires the profiled path")
    if profile and not all_frames:
        raise ValueError("Profiling requires full frame rendering")
    if all_frames and not compact:
        raise ValueError("Full frame rendering requires compact storage")
    if compact and not deferred:
        raise ValueError("Compact drawing requires deferred rendering")
    if deferred and not progress:
        raise ValueError("Deferred rendering requires the progress stream")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    sdk = "macosx" if host else "iphoneos"
    work = DECODER["LAB"] / ("decoder-" + sdk + "-neon")
    DECODER["verify_config"](work, neon=True)
    if json.loads((work / "receipt.json").read_bytes()) != DECODER["receipt"](work, neon=True, host=host):
        raise ValueError("Unexpected decoder cache contents")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        temp = Path(tmp)
        binary = temp / NAME
        moving = runpy.run_path(str(HERE / ("reorder.py" if reorder else "motion.py"))) if motion else None
        timing = moving["timing_header"]() if reorder else ""
        (temp / "Fixtures.h").write_text(moving["header"]() + timing if moving else DECODER["header"]())
        if local:
            movie = moving["movie_header"]() if moving else runpy.run_path(str(LOCAL_BUILD))["header"](sequence=True)
            (temp / "MovieFixtures.h").write_text(movie + timing)
        if all_frames:
            (temp / "FrameRefs.h").write_text(frame_references(full_res=full_res, motion=motion, reorder=reorder))
        SHADER(temp, sdk, env, **({"yuv_gpu": True} if yuv_gpu else {}))
        subprocess.run(["xcrun", "--sdk", sdk, "clang", *DECODER["target_flags"](host, True),
                        *(["-DTB_FRAME_PROGRESS=1"] if progress else []),
                        *(["-DTB_FRAME_DEFERRED=1"] if deferred else []),
                        *(["-DTB_FRAME_COMPACT=1"] if compact else []),
                        *(["-DTB_FRAME_ALL=1"] if all_frames else []),
                        *(["-DTB_FRAME_PROFILE=1"] if profile else []),
                        *(["-DTB_FRAME_PAIR=1"] if pair else []),
                        *(["-DTB_FRAME_POLL=1"] if poll else []),
                        *(["-DTB_FRAME_NOTIFY=1"] if notify else []),
                        *(["-DTB_FRAME_COLOR_PAIR=1"] if color_pair else []),
                        *(["-DTB_FRAME_NEON_PAIR=1"] if neon_pair else []),
                        *(["-DTB_FRAME_FULL_RES=1"] if full_res else []),
                        *(["-DTB_FRAME_STRIPES=1"] if stripes else []),
                        *(["-DTB_FRAME_SINGLE=1"] if single else []),
                        *(["-DTB_FRAME_ROW_PAIR=1"] if row_pair else []),
                        *(["-DTB_FRAME_YUV_GPU=1"] if yuv_gpu else []),
                        *(["-DTB_FRAME_NV12_PREFETCH=1"] if nv12_prefetch else []),
                        *(["-DTB_FRAME_THREE_STRIPES=1"] if three_stripes else []),
                        *(["-DTB_FRAME_VERIFIED_READ=1"] if verified_read else []),
                        *(["-DTB_FRAME_EARLY_ASSET=1"] if early_asset else []),
                        *(["-DTB_FRAME_FIRST_STEP=1"] if first_step else []),
                        *(["-DTB_FRAME_ASSET_PARTS=1"] if asset_parts else []),
                        *(["-DTB_FRAME_LINEAR_UPLOAD=1"] if linear_upload else []),
                        *(["-DTB_FRAME_LINEAR_TARGET=1"] if linear_target else []),
                        *(["-DTB_FRAME_REORDER=1"] if reorder else []),
                        *(["-DTB_FRAME_LOCAL_WAKE=1"] if reader_wake else []),
                        *(["-DTB_FRAME_LEAD=1"] if lead else []),
                        *(["-DTB_FRAME_ROWS180=1"] if rows180 else []),
                        *(["-DTB_FRAME_MOTION=1"] if motion else []),
                        *(["-DTB_FRAME_DEADLINES=1"] if deadlines else []),
                        *(["-DTB_FRAME_PACED=1"] if paced else []),
                        *(["-DTB_FRAME_LOCAL=1", "-DTB_AV_LOCAL=1", "-fblocks"] if local else []),
                        "-O2", "-Wall", "-Wextra", "-Werror", "-fno-autolink", "-fobjc-arc",
                        "-Wl,-dead_strip", "-Wl,-dead_strip_dylibs", "-iquote", INCLUDE, "-I", temp, "-I", work,
                        "-I", work / DECODER["RELEASE"], HERE / "TbFrame27.c", HERE / "TbFrameMetal27.m",
                        *([HERE / "TbFrameTimer27.m"] if deadlines else []),
                        *([HERE / "TbFrameLocal27.m"] if local else []),
                        *(arg for name in LOCAL_FRAMEWORKS if local for arg in ("-framework", name)),
                        *(work / x for x in DECODER["ARCHIVES"]), "-lz", "-o", binary],
                       check=True, env=env, timeout=45)
        run = DECODER["run"]
        libs = run(["otool", "-L", binary]).splitlines()[1:]
        allowed = {"/usr/lib/libSystem.B.dylib", "/usr/lib/libz.1.dylib", "/usr/lib/libobjc.A.dylib"}
        if local:
            for name in LOCAL_FRAMEWORKS:
                base = f"/System/Library/Frameworks/{name}.framework/"
                allowed.add(base + name)
                if host:
                    allowed.add(base + ("Versions/C/" if name == "Foundation" else "Versions/A/") + name)
        if not libs or any(line.strip().split()[0] not in allowed for line in libs):
            raise ValueError(f"Unexpected frame dependencies {libs}")
        DECODER["audit_neon"](binary, host)
        if not host:
            run(["codesign", "--force", "--sign", "-", "--pagesize", "4096", "--digest-algorithm",
                 "sha256", "--identifier", IDENT, binary])
            run(["codesign", "--verify", "--strict", binary])
            details = run(["codesign", "-d", "--verbose=4", binary]).splitlines()
            if "Page size=4096" not in details or "Identifier=" + IDENT not in details:
                raise ValueError("Unexpected frame probe signature")
        binary.replace(output)
    return output


def build(path, *, progress=False, deferred=False, compact=False, all_frames=False, profile=False, pair=False,
          poll=False, notify=False, color_pair=False, full_res=False, stripes=False, single=False,
          neon_pair=False, row_pair=False, yuv_gpu=False, nv12_prefetch=False, local=False, paced=False, deadlines=False, motion=False, rows180=False, lead=False, reader_wake=False, reorder=False,
          linear_target=False, linear_upload=False, three_stripes=False, asset_parts=False, verified_read=False,
          first_step=False, early_asset=False):
    return build_executable(Path(path) / "bin" / NAME, progress=progress, deferred=deferred,
                            compact=compact, all_frames=all_frames, profile=profile, pair=pair, poll=poll,
                            notify=notify, color_pair=color_pair, full_res=full_res, stripes=stripes, single=single,
                            neon_pair=neon_pair, row_pair=row_pair, yuv_gpu=yuv_gpu,
                            nv12_prefetch=nv12_prefetch, local=local, paced=paced, deadlines=deadlines, motion=motion,
                            rows180=rows180, lead=lead, reader_wake=reader_wake, reorder=reorder,
                            linear_target=linear_target, linear_upload=linear_upload,
                            **({} if three_stripes is False else {"three_stripes": three_stripes}),
                            **({} if early_asset is False else {"early_asset": early_asset}),
                            **({} if first_step is False else {"first_step": first_step}),
                            **({} if verified_read is False else {"verified_read": verified_read}),
                            **({} if asset_parts is False else {"asset_parts": asset_parts}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    parser.add_argument("--progress", action="store_true", help="Emit progress and a terminal report")
    parser.add_argument("--deferred", action="store_true", help="Use v3 deferred drawing with --progress")
    parser.add_argument("--compact", action="store_true", help="Use v4 row buffers with --progress --deferred")
    parser.add_argument("--all-frames", action="store_true", help="Use v5 to draw each of the 60 decoded frames")
    parser.add_argument("--profile", action="store_true", help="Use v6 with CPU prefetch and phase timing")
    parser.add_argument("--frame-pair", action="store_true", help="Alternate v5 and v6 in a single v7 process")
    parser.add_argument("--frame-poll", action="store_true", help="Compare fixed and adaptive polling in v8")
    parser.add_argument("--frame-notify", action="store_true", help="Compare adaptive polling and completion in v9")
    parser.add_argument("--frame-color-pair", action="store_true", help="Also compare both CPU color loops in v10")
    parser.add_argument("--frame-neon-pair", "--neon-pair", action="store_true",
                        help="Compare the previous and current 640x360 NEON conversions in v14")
    parser.add_argument("--frame-full-res", action="store_true", help="Compare both waits at 1280x720 in v11")
    parser.add_argument("--frame-stripes", action="store_true", help="Reuse four 1280x180 stripes per 720p frame in v12")
    parser.add_argument("--frame-single", action="store_true", help="Use one completion pass on each striped image in v13")
    parser.add_argument("--frame-row-pair", "--row-pair", action="store_true",
                        help="Compare single and shared-chroma row conversion on each verified 720p frame")
    parser.add_argument("--frame-yuv-gpu", action="store_true",
                        help="Convert each decoded NV12 stripe to RGBA in a fragment shader (v16)")
    parser.add_argument("--frame-nv12-prefetch", action="store_true",
                        help="Restore the next NV12 stripe while the current command is pending (v17)")
    parser.add_argument("--frame-local", action="store_true",
                        help="Use AVAssetReader on both pinned local MP4s before CPU decode (v18)")
    parser.add_argument("--frame-paced", action="store_true",
                        help="Decode, draw and verify each local frame at consecutive 30 Hz slots (v19)")
    parser.add_argument("--frame-deadlines", action="store_true",
                        help="Time first image separately and use one-shot timers for 59 intervals (v20)")
    parser.add_argument("--frame-motion", action="store_true",
                        help="Use the pinned moving 720p patterns for the v21 deadline check")
    parser.add_argument("--frame-rows180", action="store_true",
                        help="Use four 180-row commands and split first-frame timings (v22)")
    parser.add_argument("--early-asset", action="store_true",
                        help="construct a restricted asset after the first verified local MP4 read")
    parser.add_argument("--first-step", action="store_true",
                        help="Trace the first H.264 image from prepared packet to verified draw (v31)")
    parser.add_argument("--verified-read", action="store_true",
                        help="Read the two verified MP4s before playback and audit both with AVAssetReader after it (v30)")
    parser.add_argument("--asset-parts", action="store_true",
                        help="Split asset loading and reader startup on the three-stripe path (v29)")
    parser.add_argument("--three-stripes", action="store_true",
                        help="Keep v27 timing and both shared buffers but use three 240-row commands (v28)")
    parser.add_argument("--linear-upload", action="store_true",
                        help="Write RGBA directly into a separate shared input buffer (v27)")
    parser.add_argument("--linear-target", action="store_true",
                        help="Render directly into the shared RGBA buffer for reordered clips (v26)")
    parser.add_argument("--frame-reorder", action="store_true",
                        help="Check both pinned B-picture clips in display order with one final drain (v25)")
    parser.add_argument("--frame-reader-wake", action="store_true",
                        help="Wake the reader loop on completion and split both local reads into eight spans (v24)")
    parser.add_argument("--frame-lead", action="store_true",
                        help="Allow up to 12 ms early CPU work only on the first HEVC packet (v23)")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.deferred and not args.progress:
        parser.error("--deferred requires --progress")
    if args.compact and not args.deferred:
        parser.error("--compact requires --deferred")
    if args.all_frames and not args.compact:
        parser.error("--all-frames requires --compact")
    if args.profile and not args.all_frames:
        parser.error("--profile requires --all-frames")
    if args.frame_pair and not args.profile:
        parser.error("--frame-pair requires --profile")
    if args.frame_poll and not args.frame_pair:
        parser.error("--frame-poll requires --frame-pair")
    if args.frame_notify and not args.frame_poll:
        parser.error("--frame-notify requires --frame-poll")
    if args.frame_color_pair and not args.frame_notify:
        parser.error("--frame-color-pair requires --frame-notify")
    if args.frame_neon_pair and (not args.frame_notify or args.frame_color_pair or args.frame_full_res):
        parser.error("--frame-neon-pair requires --frame-notify without --frame-color-pair or --frame-full-res")
    if args.frame_full_res and (not args.frame_notify or args.frame_color_pair):
        parser.error("--frame-full-res requires --frame-notify without --frame-color-pair")
    if args.frame_stripes and not args.frame_full_res:
        parser.error("--frame-stripes requires --frame-full-res")
    if args.frame_single and not args.frame_stripes:
        parser.error("--frame-single requires --frame-stripes")
    if args.frame_row_pair and (not args.frame_single or args.frame_color_pair or args.frame_neon_pair):
        parser.error("--frame-row-pair requires --frame-single and no other color comparison")
    if args.frame_yuv_gpu and (not args.frame_single or args.frame_row_pair):
        parser.error("--frame-yuv-gpu requires --frame-single and no row comparison")
    if args.frame_nv12_prefetch and not args.frame_yuv_gpu:
        parser.error("--frame-nv12-prefetch requires --frame-yuv-gpu")
    if args.early_asset and not args.first_step:
        parser.error("--early-asset requires --first-step")
    if args.first_step and not args.verified_read:
        parser.error("--first-step requires --verified-read")
    if args.verified_read and not args.asset_parts:
        parser.error("--verified-read requires --asset-parts")
    if args.asset_parts and not args.three_stripes:
        parser.error("--asset-parts requires --three-stripes")
    if args.three_stripes and not args.linear_upload:
        parser.error("--three-stripes requires --linear-upload")
    if args.linear_upload and not args.linear_target:
        parser.error("--linear-upload requires --linear-target")
    if args.linear_target and not args.frame_reorder:
        parser.error("--linear-target requires --frame-reorder")
    if args.frame_reorder and not args.frame_reader_wake:
        parser.error("--frame-reorder requires --frame-reader-wake")
    if args.frame_reader_wake and not args.frame_lead:
        parser.error("--frame-reader-wake requires --frame-lead")
    if args.frame_lead and not args.frame_rows180:
        parser.error("--frame-lead requires --frame-rows180")
    if args.frame_rows180 and not args.frame_motion:
        parser.error("--frame-rows180 requires --frame-motion")
    if args.frame_motion and not args.frame_deadlines:
        parser.error("--frame-motion requires --frame-deadlines")
    if args.frame_deadlines and not args.frame_paced:
        parser.error("--frame-deadlines requires --frame-paced")
    if args.frame_paced and not args.frame_local:
        parser.error("--frame-paced requires --frame-local")
    if args.frame_local and (not args.frame_single or args.frame_row_pair or args.frame_yuv_gpu):
        parser.error("--frame-local requires CPU --frame-single without color comparison")
    print(build_executable(args.output, args.host, progress=args.progress, deferred=args.deferred,
                           compact=args.compact, all_frames=args.all_frames, profile=args.profile, pair=args.frame_pair,
                           poll=args.frame_poll, notify=args.frame_notify, color_pair=args.frame_color_pair,
                           full_res=args.frame_full_res, stripes=args.frame_stripes, single=args.frame_single,
                           neon_pair=args.frame_neon_pair, row_pair=args.frame_row_pair, yuv_gpu=args.frame_yuv_gpu,
                           nv12_prefetch=args.frame_nv12_prefetch, local=args.frame_local, paced=args.frame_paced,
                           deadlines=args.frame_deadlines, motion=args.frame_motion,
                           rows180=args.frame_rows180, lead=args.frame_lead, reader_wake=args.frame_reader_wake,
                           reorder=args.frame_reorder, linear_target=args.linear_target,
                           linear_upload=args.linear_upload, three_stripes=args.three_stripes,
                           asset_parts=args.asset_parts, verified_read=args.verified_read,
                           **({"early_asset": True} if args.early_asset else {}),
                           **({"first_step": True} if args.first_step else {})))
