# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in Check27 foreground preview support, separate from the board probe."""
import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]
FRAME_TOOL = HERE.parent / "tb321fu-frame27"
DECODER = runpy.run_path(str(HERE.parent / "tb321fu-swdecode27" / "build.py"))
LAB, RELEASE = DECODER["LAB"], DECODER["RELEASE"]
ARCHIVES, run = DECODER["ARCHIVES"], DECODER["run"]


def host_cache():
    cache = LAB / "decoder-macosx"
    DECODER["verify_config"](cache)
    if DECODER["receipt"](cache) != json.loads((cache / "receipt.json").read_bytes()):
        raise ValueError("Unexpected host decoder cache contents")
    return cache


def arm64_config(work):
    # FFmpeg 9.0.2 libavutil/aarch64/cpu.c checks HAVE_SYSCTLBYNAME even when
    # --disable-runtime-cpudetect is set. libavutil/cpu.c uses SYSCTL or SYSCONF
    # for core counts. These tests have no configure switches. Disable the probes
    # only in this private generated header, keeping the upstream source intact.
    config = work / "config.h"
    text = config.read_text()
    # FFmpeg also probes the highest supported .arch level. Keep .S files on
    # armv8-a even when the assembler itself accepts armv8.6-a instructions.
    text, edits = re.subn(r"^#define AS_ARCH_LEVEL armv8(?:\.[246])?-a(?:\+fp)?$",
                          "#define AS_ARCH_LEVEL armv8-a", text, flags=re.M)
    if edits != 1:
        raise ValueError("Unexpected AArch64 assembler baseline")
    for name in ("HAVE_SYSCTL", "HAVE_SYSCTLBYNAME", "HAVE_SYSCONF"):
        text, edits = re.subn(rf"^#define {name} [01]$", f"#define {name} 0", text, flags=re.M)
        if edits != 1:
            raise ValueError(f"Unexpected FFmpeg feature test for {name}")
    for name in ("CONFIG_RUNTIME_CPUDETECT", "HAVE_GETAUXVAL", "HAVE_ELF_AUX_INFO"):
        if not re.search(rf"^#define {name} 0$", text, flags=re.M):
            raise ValueError(f"Unexpected CPU detection feature {name}")
    config.write_text(text)


def audit_arm64(binary, *, host):
    """Check the actual linked preview, including target platform and decoder instructions."""
    load = run(["xcrun", "otool", "-l", binary])
    platforms = re.findall(r"^\s*platform\s+(\S+)$", load, re.M)
    if (run(["xcrun", "lipo", "-archs", binary]) != "arm64" or platforms != ["1" if host else "2"]
            or (not host and ("LC_CODE_SIGNATURE" in load or
                              re.findall(r"^\s*minos\s+(\S+)$", load, re.M) != ["27.0"]))):
        raise ValueError("Unexpected arm64 preview platform, architecture or signing")
    imports = run(["xcrun", "nm", "-u", binary])
    if re.search(r"_(sysctl(byname)?|sysconf|socket|connect)$", imports, re.M):
        raise ValueError("Unexpected host query or network import")
    # The Mach-O disassembler may annotate Objective-C references with non-UTF8 bytes.
    text = subprocess.check_output(
        ["xcrun", "llvm-objdump", "--macho", "--disassemble", "--no-show-raw-insn", binary],
        env={k: v for k, v in os.environ.items() if k != "SDKROOT"}, timeout=90).decode(errors="backslashreplace")
    text = re.sub(r"^[ \t]+(?=[0-9a-f]+:)", "", text, flags=re.M)
    if ("_ff_h264_idct_add_neon:" not in text or "_ff_hevc_add_residual_16x16_8_neon:" not in text
            or DECODER["FORBIDDEN"].search(text)
            or re.search(r"^[0-9a-f]+:\s+(?:pac[di]\w+|aut[di]\w+|reta[ab])\b", text, re.M)):
        raise ValueError("Missing decoder kernels or unsupported arm64 instruction")


def device_libraries(work, *, neon=False, host=False):
    # The board daemon cache is arm64e. A normal iPhoneOS app must use arm64.
    # Rebuild from the same pinned source archive, writing only into a disposable directory.
    archive = LAB / (RELEASE + ".tar.xz")
    work.mkdir(mode=0o700)
    with archive.open("rb") as stream:
        if hashlib.sha256(stream.read()).hexdigest() != DECODER["SOURCE_SHA"]:
            raise ValueError("Unexpected decoder source archive")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:xz") as src:
            src.extractall(work, filter="data")
    platform = "macosx" if host else "iphoneos"
    cc = run(["xcrun", "--sdk", platform, "--find", "clang"])
    sdk = run(["xcrun", "--sdk", platform, "--show-sdk-path"])
    # The normal arm64 ABI uses the same baseline as the arm64 host. Do not
    # inherit the arm64e target or +pauth of the board's standalone decoder.
    target = [] if host else ["-target", "arm64-apple-ios27.0"]
    options = DECODER["FLAGS"]
    if neon:
        target.extend(DECODER["target_flags"](host=True, neon=True))
        options = [*DECODER["NEON_FLAGS"], "--disable-runtime-cpudetect"]
    cross = [] if host else ["--enable-cross-compile", "--arch=aarch64", "--target-os=darwin"]
    compiler = " ".join(target)
    run([work / RELEASE / "configure", "--cc=" + cc, "--host-cc=/usr/bin/clang",
         "--sysroot=" + sdk, *cross, "--extra-cflags=" + compiler, "--extra-ldflags=" + compiler, *options],
        cwd=work, log="configure.log")
    if neon:
        arm64_config(work)
    DECODER["verify_config"](work, neon=neon)
    run(["make", "-j3", *ARCHIVES], cwd=work, log="make.log")
    for name in ARCHIVES:
        if run(["xcrun", "lipo", "-archs", work / name]) != "arm64":
            raise ValueError(f"Expected an arm64 {platform} decoder library")
        if neon and re.search(r"_(sysctl(byname)?|sysconf)$", run(["xcrun", "nm", "-u", work / name]), re.M):
            raise ValueError("Unexpected CPU feature or core count query")
    return work


def motion_source(*, reorder=False):
    return runpy.run_path(str(FRAME_TOOL / ("reorder.py" if reorder else "motion.py")))


def fixture_header(*, motion=False, reorder=False, movie=False):
    """The app reader and decoder each consume the same signed PTS/DTS arrays."""
    if not motion:
        if reorder or movie:
            raise ValueError("Motion headers require the motion fixtures")
        return DECODER["header"]()
    source = motion_source(reorder=reorder)
    header = source["movie_header" if movie else "header"]()
    return header + (source["timing_header"]() if reorder else "")


def preview_checks(*, motion=False, reorder=False):
    """Share frame27's exact, per-clip 720p reference without adding a runtime dependency."""
    if motion:
        rows = [item[-1] for item in motion_source(reorder=reorder)["_movies"]()]
        values = {"FULL_RGBA_FRAME": [r["rgba"] for r in rows],
                  "FULL_RGBA_PREFIX": [r["rgbPrefix"] for r in rows]}
    else:
        values = runpy.run_path(str(FRAME_TOOL / "protocol.py"))
        if values["FULL_LENGTH"] != 1280 * 720 * 4:
            raise ValueError("Unexpected full-resolution byte count")
    text = "#include <stdint.h>\n"
    checks = [("previewCRC", "FULL_RGBA_FRAME", 30), ("previewPrefix", "FULL_RGBA_PREFIX", 31)]
    if reorder:
        if not motion:
            raise ValueError("Reorder requires motion preview")
        values["NV_PREFIX"] = [r["nvPrefix"] for r in rows]
        checks.append(("previewNVPrefix", "NV_PREFIX", 31))
    for name, field, count in checks:
        clips = values[field]
        if len(clips) != 2 or any(len(row) != count or (count == 31 and row[0] != 0)
                                  or any(type(n) is not int or not 0 <= n <= 0xffffffff for n in row)
                                  for row in clips):
            raise ValueError(f"Invalid {field} table")
        text += f"static const uint32_t {name}[2][{count}] = {{\n"
        for row in clips:
            text += "    {" + ", ".join(f"0x{n:08x}u" for n in row) + "},\n"
        text += "};\n"
    return text


def preview_shader(directory, sdk):
    # Share the verified NV12 shader only. The app owns its Metal session and lifetime.
    compile_shader = runpy.run_path(str(FRAME_TOOL / "metal_build.py"))["shader_header"]
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        header = compile_shader(tmp, sdk, os.environ, yuv_gpu=True)
        shutil.copyfile(header, directory / header.name)


def local_movies(directory, support, *, motion=False, reorder=False):
    """Place the pinned movies beside the host control or at the project root."""
    if reorder and not motion:
        raise ValueError("Reorder requires motion preview")
    if motion:
        av = motion_source(reorder=reorder)
        header = fixture_header(motion=True, reorder=reorder, movie=True)
        expected = [row[:2] for row in av["INPUTS"]]
        media = av["fixtures"]()
    else:
        av = runpy.run_path(str(HERE.parent / "tb321fu-av27/fixed_movies.py"))
        media, header = av["sequence_inputs"]()
        expected = runpy.run_path(str(BOARD / "scripts/make-tb321fu-video-mp4.py"))["EXPECTED"][:2]
    names = [f"tb321fu-av27-{codec}-{digest[:16]}.mp4" for codec, (_, digest) in enumerate(expected, 264)]
    if len(names) != 2 or set(media) != set(names) or any(
            len(media[name]) != size or hashlib.sha256(media[name]).hexdigest() != digest
            or header.count(json.dumps(name)) != 1 for name, (size, digest) in zip(names, expected)):
        raise ValueError("Unexpected local preview fixtures")
    with (support / "MovieFixtures.h").open("x") as stream:
        stream.write(header)
    for name in names:
        with (directory / name).open("xb") as stream:
            stream.write(media[name])
    return names


def private_project(dest, work, *, full_res=False, metal=False, local=False, motion=False, reorder=False, vt_pool=False, loop=False, renderer=False, ahead=False):
    if type(ahead) is not bool or (ahead and (local is not True or metal is not False)):
        raise ValueError("Lookahead requires the local full-size CPU preview")
    if type(renderer) is not bool:
        raise ValueError("The optional sample renderer requires a boolean")
    if type(loop) is not bool or (loop and not (local is True and motion is True and reorder is True)):
        raise ValueError("A bounded loop requires the explicit local reordered preview")
    if type(vt_pool) is not bool:
        raise ValueError("The optional video pool check requires a preview project")
    """Create a standalone iPad project in a new external folder. Keep the default target unchanged."""
    if reorder and not motion:
        raise ValueError("Reorder requires motion preview")
    if motion and not local:
        raise ValueError("Motion requires local preview")
    full_res = full_res or local
    if metal and not full_res:
        raise ValueError("The Metal preview requires full resolution")
    dest = dest.resolve()
    if dest.is_relative_to(BOARD) or dest.is_relative_to(LAB.resolve()) or dest.exists():
        raise ValueError("Choose a new private project directory outside the repository and decoder lab")
    dest.mkdir(mode=0o700)
    for name in ("Main.m", "Checks.m", "Checks.h", "Video.m", "FirstFrames.h", "Info.plist",
                 "PrivacyInfo.xcprivacy", "Check27Touch.h", "Check27Drag.h", "Check27Resume.h",
                 "Check27Present.h", "Check27Present.m",
                 "Check27Power.h", "CheckPath27.h", "Check27Text.h", "Check27Text.m", "PreviewVT.h", "PreviewVT.m",
                 "Preview.m", "Preview.h", "PreviewMetrics.h", "TbColor720.h" if full_res else "TbColor27.h"):
        shutil.copyfile(HERE / name, dest / name)
    if ahead:
        shutil.copyfile(HERE / "PreviewAhead107.h", dest / "PreviewAhead107.h")
    support = dest / "Support"
    support.mkdir()
    (support / "Fixtures.h").write_text(fixture_header(motion=motion, reorder=reorder))
    if reorder:
        (support / "PreviewVTFixtures.h").write_text(fixture_header(motion=True))
    if full_res:
        (support / "Preview720Checks.h").write_text(preview_checks(motion=motion, reorder=reorder))
    if metal:
        for name in ("PreviewMetal.h", "PreviewMetal.m"):
            shutil.copyfile(HERE / name, dest / name)
        preview_shader(support, "iphoneos")
    if local:
        # Only the bundled MP4 reader uses fstat to check file type and size.
        manifest = dest / "PrivacyInfo.xcprivacy"
        privacy = plistlib.loads(manifest.read_bytes())
        privacy["NSPrivacyAccessedAPITypes"].append({
            "NSPrivacyAccessedAPIType": "NSPrivacyAccessedAPICategoryFileTimestamp",
            "NSPrivacyAccessedAPITypeReasons": ["C617.1"],
        })
        manifest.write_bytes(plistlib.dumps(privacy, sort_keys=False))
        for name in ("TbFrameLocal27.h", "TbFrameLocal27.m"):
            shutil.copyfile(FRAME_TOOL / name, dest / name)
        movies = local_movies(dest, support, motion=motion, reorder=reorder)
    for archive in ARCHIVES:
        lib = Path(archive).parent
        (support / lib).mkdir()
        shutil.copyfile(work / archive, support / Path(archive).name)
        for prefix in (work / RELEASE, work):
            for header in (prefix / lib).glob("*.h"):
                shutil.copyfile(header, support / lib / header.name)
    shutil.copyfile(work / RELEASE / "COPYING.LGPLv2.1", support / "COPYING.LGPLv2.1")
    project = Path("Check27.xcodeproj/project.pbxproj")
    tree = json.loads(run(["plutil", "-convert", "json", "-o", "-", HERE / project]))
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[key] for key in root["targets"])
    sources, = (objects[k] for k in target["buildPhases"] if objects[k]["isa"] == "PBXSourcesBuildPhase")
    modules = [("Preview", "123"), ("PreviewVT", "789")]
    if metal:
        modules.append(("PreviewMetal", "456"))
    if local:
        modules.append(("TbFrameLocal27", "ABC"))
    if renderer:
        for name in ("Check27Renderer.h", "Check27Renderer.m"):
            shutil.copyfile(HERE / name, dest / name)
        modules.append(("Check27Renderer", "DEF"))
    for stem, keys in modules:
        source, header, build = ("E1000000000000000000000" + k for k in keys)
        if any(ref in objects for ref in (source, header, build)):
            raise ValueError("Unexpected project object collision")
        for ref, path, kind in ((source, stem + ".m", "sourcecode.c.objc"), (header, stem + ".h", "sourcecode.c.h")):
            objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=kind, path=path, sourceTree="<group>")
            objects[root["mainGroup"]]["children"].append(ref)
        objects[build] = dict(isa="PBXBuildFile", fileRef=source)
        sources["files"].append(build)
    if local:
        resources, = (objects[k] for k in target["buildPhases"] if objects[k]["isa"] == "PBXResourcesBuildPhase")
        for i, movie in enumerate(movies):
            ref, build = (f"E2{n:022X}" for n in (2*i + 1, 2*i + 2))
            if ref in objects or build in objects:
                raise ValueError("Unexpected movie reference collision")
            objects[ref] = dict(isa="PBXFileReference", lastKnownFileType="file", path=movie, sourceTree="<group>")
            objects[root["mainGroup"]]["children"].append(ref)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
            resources["files"].insert(i, build)  # Keep both movies before the manifest.
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        settings = objects[key]["buildSettings"]
        settings.update(GCC_PREPROCESSOR_DEFINITIONS=["$(inherited)", "CHECK27_PREVIEW=1"],
                        HEADER_SEARCH_PATHS=["$(inherited)", '"$(SRCROOT)/Support"'],
                        LIBRARY_SEARCH_PATHS=["$(inherited)", '"$(SRCROOT)/Support"'],
                        OTHER_LDFLAGS=["$(inherited)", "-lavcodec", "-lavutil", "-lz"],
                        SUPPORTED_PLATFORMS="iphoneos", SUPPORTS_MACCATALYST="NO")
        if full_res:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_FULL_RES=1")
        if metal:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_METAL=1")
        if local:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].extend(["CHECK27_PREVIEW_LOCAL=1", "TB_AV_LOCAL=1"])
        if motion:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].extend(["CHECK27_PREVIEW_MOTION=1", "TB_FRAME_MOTION=1"])
        if ahead:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_AHEAD=1")
        if loop:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_LOOP=1")
        if vt_pool:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_VT_POOL=1")
        if renderer:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].append("CHECK27_PREVIEW_RENDERER=1")
            settings["OTHER_LDFLAGS"].extend(["-framework", "AVFoundation"])
        if reorder:
            settings["GCC_PREPROCESSOR_DEFINITIONS"].extend(["CHECK27_PREVIEW_REORDER=1", "TB_FRAME_REORDER=1"])
    (dest / project).parent.mkdir()
    (dest / project).write_bytes(plistlib.dumps(tree, sort_keys=False))
    return dest


def check_samples(samples):
    """Compare actual preview RGBA samples to an independent local CLI decode and float conversion."""
    movies = json.loads((BOARD / "patches/video/Tb321fuVideoClips.json").read_bytes())[:2]
    offset = 0
    for movie, fmt in zip(movies, ("h264", "hevc")):
        stream = b"".join(bytes((0, 0, 0, 1)) + base64.b64decode(u) for u in movie["units"])
        decoded = subprocess.run(["env", "-u", "SDKROOT", "ffmpeg", "-v", "error", "-nostdin",
                                  "-hwaccel", "none", "-threads", "1", "-f", fmt, "-i", "pipe:0",
                                  "-an", "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"],
                                 input=stream, stdout=subprocess.PIPE, check=True, timeout=15).stdout
        if len(decoded) != 30 * 1382400:
            raise ValueError("Unexpected 720p frame count")
        for frame in range(30):
            for i in range(16):
                x, y = (i * 173 + 31 * frame) % 640, (i * 41 + 13 * frame) % 360
                start = 1382400 * frame
                luma = start + 2 * (1280 * y + x)
                uv = start + 1280 * 720 + 640 * y + x
                pixel = (sum(decoded[luma + k] for k in (0, 1, 1280, 1281)) + 2) // 4
                c = (pixel - 16) * 255 / 219
                u, v = ((decoded[uv + k] - 128) * 255 / 224 for k in (0, 640 * 360))
                rgb = (c + 1.5748 * v, c - 0.1873 * u - 0.4681 * v, c + 1.8556 * u)
                if any(abs(samples[offset + j] - min(255, max(0, round(ch)))) > 1
                       for j, ch in enumerate(rgb)) or samples[offset + 3] != 255:
                    raise ValueError(f"Preview RGB mismatch for {fmt} frame {frame}")
                offset += 4
        del decoded
    print("Preview reference matched 960 RGBA samples across 60 frames", flush=True)


def motion_pixels(ref, env, *, reorder=False):
    """Finish the independent scalar conversion before starting the four-second host trial."""
    packed = []
    for index, (_, movie, _, _, row) in enumerate(motion_source(reorder=reorder)["_movies"]()):
        pixels = subprocess.check_output([
            "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror",
            "-hwaccel", "none", "-threads", "1", "-protocol_whitelist", "pipe", "-i", "pipe:0",
            "-map", "0:v:0", "-an", "-sn", "-dn", "-threads:v", "1",
            "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"], input=movie, env=env, timeout=20)
        size = ref["FRAME"]
        if len(pixels) != 30 * size:
            raise ValueError("Unexpected motion frame count")
        total = 0
        for n in range(30):
            rgba = ref["rgba"](pixels[n*size:(n+1)*size])
            total = zlib.crc32(rgba, total)
            if zlib.crc32(rgba) != row["rgba"][n] or total != row["rgbPrefix"][n+1]:
                raise ValueError("Unexpected motion reference pixels")
            packed.append((index, n, zlib.compress(rgba, 1)))
        del pixels
    return ((i, n, zlib.decompress(block)) for i, n, block in packed)


def compare_full(program, env, *, motion=False, reorder=False):
    """Compare each actual CGImage's bytes against a separate local decode, one frame at a time."""
    if reorder and not motion:
        raise ValueError("Reorder requires motion preview")
    ref = runpy.run_path(str(FRAME_TOOL / "reference720.py"))
    expected = motion_pixels(ref, env, reorder=reorder) if motion else ref["decode"]()
    size, count = 1280 * 720 * 4, 0
    with subprocess.Popen([program], stdout=subprocess.PIPE, env=env) as child:
        try:
            for clip, n, pixels in expected:
                if (clip, n) != divmod(count, 30) or child.stdout.read(size) != (pixels if motion else ref["rgba"](pixels)):
                    raise ValueError(f"720p preview mismatch at clip {clip}, frame {n}")
                count += 1
            if count != 60 or child.stdout.read(1) or child.wait(timeout=8):
                raise ValueError("Incomplete or unexpected 720p preview output")
        finally:
            if child.poll() is None:
                child.kill()
    print(f"macOS 1280x720 preview matched {count * size} RGBA bytes across 60 frames and passed cancellation",
          flush=True)


def host_test(temp, reference, *, full_res=False, neon=False, metal=False, local=False, motion=False, reorder=False, ahead=False):
    if type(ahead) is not bool or (ahead and (local is not True or metal is not False)):
        raise ValueError("Lookahead requires the local full-size CPU preview")
    if reorder and not motion:
        raise ValueError("Reorder requires motion preview")
    if motion and not local:
        raise ValueError("Motion requires local preview")
    full_res = full_res or local
    if metal and not full_res:
        raise ValueError("The Metal preview requires full resolution")
    work = device_libraries(temp / "mac-neon", neon=True, host=True) if neon else host_cache()
    sdk = run(["xcrun", "--sdk", "macosx", "--show-sdk-path"])
    (temp / "Fixtures.h").write_text(fixture_header(motion=motion, reorder=reorder))
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    program = temp / "CheckPreview"
    flags = DECODER["target_flags"](host=True, neon=True) if neon else []
    if ahead:
        flags.append("-DCHECK27_PREVIEW_AHEAD=1")
    if local:
        local_movies(temp, temp, motion=motion, reorder=reorder)
        flags.extend(["-DCHECK27_PREVIEW_LOCAL=1", "-DTB_AV_LOCAL=1", "-I", FRAME_TOOL])
    if motion:
        flags.extend(["-DCHECK27_PREVIEW_MOTION=1", "-DTB_FRAME_MOTION=1"])
    if reorder:
        flags.extend(["-DCHECK27_PREVIEW_REORDER=1", "-DTB_FRAME_REORDER=1"])
    if metal:
        preview_shader(temp, "macosx")
        flags.append("-DCHECK27_PREVIEW_METAL=1")
    if full_res:
        (temp / "Preview720Checks.h").write_text(preview_checks(motion=motion, reorder=reorder))
        flags.append("-DCHECK27_PREVIEW_FULL_RES=1")
        if reference:
            flags.append("-DCHECK27_COMPARE_PIXELS=1")
    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-isysroot", sdk,
                    "-fmodules", "-fmodules-cache-path=" + str(temp / "Modules"),
                    "-fobjc-arc", "-O2", "-Wall", "-Wextra", "-Werror", "-DCHECK27_PREVIEW=1",
                    *flags, "-I", temp, "-I", work, "-I", work / RELEASE, "PreviewHost.m", "Preview.m",
                    *(["PreviewMetal.m"] if metal else []),
                    *([FRAME_TOOL / "TbFrameLocal27.m"] if local else []),
                    *(work / p for p in ARCHIVES), "-lz", "-o", program], env=env, cwd=HERE,
                   timeout=90, check=True)
    if neon:
        audit_arm64(program, host=True)
    if metal:
        print("Checking Metal color conversion on a Mac worker queue", flush=True)
    if full_res and reference:
        compare_full(program, env, motion=motion, reorder=reorder)
        return
    samples = subprocess.run([program], env=env, stdout=subprocess.PIPE, check=True, timeout=8).stdout
    if len(samples) != 2 * 30 * 16 * 4:
        raise ValueError("Missing preview samples")
    print("macOS preview tested 60 verified frames and cancellation", flush=True)
    if reference:
        check_samples(samples)
