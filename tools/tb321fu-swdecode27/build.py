#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline build for a fixture-only FFmpeg decoder. Nothing is downloaded."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LAB = ROOT.parent / "runtime_capture/round25/ffmpeg-lab"
NAME = "tb321fu-swdecode27"
RELEASE = "ffmpeg-9.0.2"
SOURCE_SHA = "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e"
FIXTURE_SHA = "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"
ARCHIVES = ("libavcodec/libavcodec.a", "libavutil/libavutil.a")
FLAGS = """--disable-autodetect --disable-everything --enable-decoder=h264,hevc
--disable-asm --disable-debug --enable-pic --disable-shared --enable-static
--disable-programs --disable-doc --disable-avdevice --disable-avformat --disable-avfilter
--disable-swresample --disable-swscale --disable-protocols --disable-network
--disable-hwaccels --disable-videotoolbox --disable-audiotoolbox --disable-coreimage
--disable-pthreads --disable-gpl --disable-version3 --disable-nonfree""".split()
OPTIONAL = "arm-crc dotprod i8mm pmull eor3 sve sve2 sme sme-i16i64 sme2".split()
NEON_FLAGS = ([flag for flag in FLAGS if flag != "--disable-asm"] +
              ["--enable-neon", "--disable-inline-asm"] + ["--disable-" + x for x in OPTIONAL])


def target_flags(host, neon):
    target = [] if host else ["-target", "arm64e-apple-ios27.0"]
    if neon:
        # Keep the iOS arm64e ABI and pointer authentication. Avoid optional SIMD extensions.
        march = "-march=armv8-a+nolse" if host else "-march=armv8-a+pauth+nolse"
        target += ["-mcpu=generic", march, "-mno-outline-atomics", "-fno-jump-tables"]
    return target


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(argv, cwd=HERE, log=None):
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    if log:
        with (cwd / log).open("wb") as stream:
            subprocess.run(argv, cwd=cwd, env=env, check=True, stdout=stream, stderr=subprocess.STDOUT)
    else:
        return subprocess.check_output(argv, cwd=cwd, env=env, stderr=subprocess.STDOUT).decode().strip()


def header():
    data = (ROOT / "patches/video/Tb321fuVideoClips.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != FIXTURE_SHA:
        raise ValueError("Unverified video fixtures")
    body, clips = [], []
    for i, movie in enumerate(json.loads(data)[:2]):
        if (movie["codec"], movie["width"], movie["height"]) != (264 + i, 1280, 720):
            raise ValueError("Expected original 720p fixtures")
        units = [base64.b64decode(x, validate=True) for x in movie["units"]]
        types = [(x[0] >> 1) & 63 if i else x[0] & 31 for x in units]
        if types != ([32, 33, 34, 20] if i else [7, 8, 5]) + [1] * 29:
            raise ValueError("Expected parameter sets, IDR, and 29 P slices")
        # First packet includes parameter sets. Each subsequent P slice is one packet.
        packets = [b"\0\0\0\1" + unit for unit in units]
        packets = [b"".join(packets[:-29])] + packets[-29:]
        stream = b"".join(packets)
        if hashlib.sha256(stream).hexdigest() != movie["annex_b_sha256"]:
            raise ValueError("Compressed stream mismatch")
        offsets = [0]
        for packet in packets:
            offsets.append(offsets[-1] + len(packet))
        body.append(f"static const uint8_t data{i}[] = {{")
        body.extend(",".join(map(str, stream[k:k+32])) + "," for k in range(0, len(stream), 32))
        body.append("};")
        crcs = ",".join(f"{x}u" for x in movie["frame_crc32"])
        clips.append(f"{{data{i},sizeof data{i},{{{','.join(map(str, offsets))}}},"
                     f"{{{crcs}}},{movie['all_crc32']}u}},")
    return "\n".join(body + ["static const struct Clip clips[] = {", *clips, "};", ""])


def verify_config(work, *, neon=False):
    components = set(re.findall(r"^#define CONFIG_(\w+) 1$", (work / "config_components.h").read_text(), re.M))
    main = dict(re.findall(r"^#define CONFIG_(\w+) ([01])$", (work / "config.h").read_text(), re.M))
    off = ("GPL NONFREE VERSION3 SHARED NETWORK AUTODETECT AVFORMAT AVFILTER AVDEVICE SWRESAMPLE "
           "SWSCALE VIDEOTOOLBOX AUDIOTOOLBOX").split()
    if (components != {"H264_DECODER", "HEVC_DECODER"} or main.get("STATIC") != "1"
            or any(main.get(k) != "0" for k in off)
            or "License: LGPL version 2.1 or later" not in (work / "configure.log").read_text()):
        raise ValueError("Unexpected decoder configuration or license")
    if neon:
        macros = dict(re.findall(r"^#define (\w+) ([01])$", (work / "config.h").read_text(), re.M))
        required = ("ARCH_AARCH64", "HAVE_ARMV8", "HAVE_NEON", "HAVE_NEON_EXTERNAL")
        disabled = ["HAVE_" + opt.upper().replace("-", "_") for opt in OPTIONAL] + ["HAVE_INLINE_ASM"]
        if (any(macros.get(name) != "1" for name in required) or
                any(macros.get(name) != "0" for name in disabled)):
            raise ValueError("Expected baseline AArch64 + external NEON only")


# Check the linked code too. Compiler defaults can still emit LSE atomics even with
# an explicit architecture override. A source configuration alone cannot detect them.
FORBIDDEN = re.compile(
    r"^[0-9a-f]+:[ \t]+(?:"
    r"(?:cas|swp|ld(?:apr|apur)|(?:ld|st)(?:add|clr|eor|set|[su](?:max|min))|"
    r"crc32|aes|sha[125]|pmull|eor3|bcax|rax1|xar|[us]s?dot|sudot|[us]s?mmla|"
    r"bfmmla|bfdot|smstart|smstop|<unknown>|\.long|\.word)\w*"
    r"|[^;\n]*\b(?:x18|w18|z\d+|p\d+|za\d*)\b)", re.M)


def audit_neon(binary, host):
    if run(["xcrun", "lipo", "-archs", binary]) != ("arm64" if host else "arm64e"):
        raise ValueError("Unexpected NEON executable architecture")
    text = run(["xcrun", "llvm-objdump", "--macho", "--disassemble", "--no-show-raw-insn", binary])
    if ("_ff_h264_idct_add_neon:" not in text or "_ff_hevc_add_residual_16x16_8_neon:" not in text or
            (not host and ("\tpacibsp" not in text or "\tretab" not in text))):
        raise ValueError("Missing NEON kernels or arm64e call protection")
    match = FORBIDDEN.search(text)
    if match:
        raise ValueError(f"Unsupported instruction or register: {match.group(0)}")


def receipt(work, *, neon=False, host=False):
    src = work / RELEASE
    inputs = [work / f for f in ARCHIVES] + [work / "config.h", work / "config_components.h"]
    for lib in ("libavutil", "libavcodec"):
        inputs.extend((src / lib).glob("*.h"))
        inputs.extend((work / lib).glob("*.h"))
    flags = NEON_FLAGS + target_flags(host, True) if neon else FLAGS
    return {"source": SOURCE_SHA, "flags": flags, "files": {str(f.relative_to(work)): sha(f) for f in inputs}}


def prepare(host, *, neon=False):
    """Extract a pinned archive and build exactly two static libraries in a new private directory."""
    sdk = "macosx" if host else "iphoneos"
    cache = LAB / ("decoder-" + sdk + ("-neon" if neon else ""))
    archive = LAB / (RELEASE + ".tar.xz")
    if cache.exists():
        raise FileExistsError(f"Already prepared {cache}")
    with tempfile.TemporaryDirectory(prefix="swbuild-", dir=LAB) as tmp:
        work = Path(tmp)
        with archive.open("rb") as stream:
            if hashlib.sha256(stream.read()).hexdigest() != SOURCE_SHA:
                raise ValueError("Official FFmpeg release SHA256 mismatch")
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode="r:xz") as source:
                source.extractall(work, filter="data")
        cc = run(["xcrun", "--sdk", sdk, "--find", "clang"])
        sysroot = run(["xcrun", "--sdk", sdk, "--show-sdk-path"])
        target = [] if host else ["--enable-cross-compile", "--arch=aarch64", "--target-os=darwin"]
        compiler = " ".join(target_flags(host, neon))
        if compiler:
            target.extend(["--extra-cflags=" + compiler, "--extra-ldflags=" + compiler])
        options = NEON_FLAGS if neon else FLAGS
        run([work / RELEASE / "configure", "--cc=" + cc, "--host-cc=/usr/bin/clang",
             "--sysroot=" + sysroot, *target, *options], cwd=work, log="configure.log")
        verify_config(work, neon=neon)
        run(["make", "-j4", *ARCHIVES], cwd=work, log="make.log")
        (work / "receipt.json").write_text(json.dumps(receipt(work, neon=neon, host=host), indent=2))
        work.rename(cache)
    return cache


def early_fixture():
    """Only the verified AVC movie that supplies the embedded 1080p packets."""
    tool = runpy.run_path(str(HERE / "hd.py"))
    size, digest = tool["INPUTS"][0][:2]
    name = f"tb321fu-av27-264-{digest[:16]}.mp4"
    data = tool["fixtures"]()[name]
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Invalid AVC control file")
    return name, data


def _early_header(data):
    rows = [",".join(map(str, data[i:i+24])) for i in range(0, len(data), 24)]
    return "static const uint8_t tb_sw_early_mp4[] = {\n" + ",\n".join(rows) + "\n};\n"


def pixel_headers(hd):
    # Use the same pinned reference rows and conversion kernel as the
    # foreground player. Loading its generator never builds the project.
    player = HERE.parent / "tb321fu-check27"
    generator = runpy.run_path(str(player / "hd_build.py"))
    color = generator["read"](player, "TbColor720.h")
    checks = generator["color_checks"](hd)
    return {"TbColor720.h": color, "HDColorChecks.h": checks}


def build_executable(output, host=False, *, neon=False, hd=False, progress=False, alloc=False, footprint=False,
                     base_dispatch=False, hevc_first=False, parts=False, early_asset=False, local_url=False, cost=False,
                     cores=False, color=False, spans=False, pixels=False, asset_pixels=False,
                     pixel_qos=False, pixel_user=False, pixel_map=False, pixel_hevc=False, pixel_prep=False,
                     sample420=False):
    if type(sample420) is not bool or (sample420 and pixel_prep is not True):
        raise ValueError("420v samples require the full preparation timing control")
    if type(pixel_prep) is not bool or (pixel_prep and pixel_hevc is not True):
        raise ValueError("Preparation timing requires the complete HEVC-first pixel control")
    if type(pixel_hevc) is not bool or (pixel_hevc and (
            pixel_map is not True or pixel_user is not True or hevc_first is not False)):
        raise ValueError("Reversed picture checks require pixel_map and pixel_user without hevc_first")
    if type(pixel_map) is not bool or (pixel_map and pixel_qos is not True):
        raise ValueError("Frame CPU observations require the timing control")
    if (type(pixel_qos) is not bool or type(pixel_user) is not bool or
            (pixel_qos and asset_pixels is not True) or (pixel_user and not pixel_qos)):
        raise ValueError("Pixel QoS requires the fixed asset and timing control")
    if type(asset_pixels) is not bool or (asset_pixels and (
            early_asset is not True or parts is not True or any(x is not False for x in (
                pixels, local_url, cost, cores, color, spans, hevc_first, base_dispatch)))):
        raise ValueError("Asset-backed images require the early AVC precheck alone with --parts")
    if type(pixels) is not bool or (pixels and (
            parts is not True or any(x is not False for x in (
                early_asset, local_url, cost, cores, color, spans, hevc_first, base_dispatch)))):
        raise ValueError("All-picture verification requires the plain first-packet phases")
    if type(spans) is not bool or (spans and color is not True):
        raise ValueError("First-picture spans require explicit color verification")
    if type(color) is not bool or (color and cores is not True):
        raise ValueError("Full-size first pictures require CPU checkpoints")
    if type(cores) is not bool or (cores and cost is not True):
        raise ValueError("CPU checkpoints require software timing")
    if type(cost) is not bool or (cost and early_asset is not True):
        raise ValueError("Decoder timings require the fixed early AVC asset")
    if type(early_asset) is not bool or (early_asset and parts is not True):
        raise ValueError("Early asset requires the 1080p first packet phase control")
    if type(local_url) is not bool or (local_url and (parts is not True or early_asset)):
        raise ValueError("Local URL requires the first packet phases without early asset")
    if type(parts) is not bool or parts and (
            footprint is not True or base_dispatch is not False or hevc_first is not False):
        raise ValueError("First-packet phases require the ordinary AVC-first footprint control")
    if type(hevc_first) is not bool or hevc_first and (footprint is not True or base_dispatch is not False):
        raise ValueError("HEVC first requires the standard NEON footprint control")
    if type(base_dispatch) is not bool or base_dispatch and footprint is not True:
        raise ValueError("Baseline dispatch requires self memory observations")
    if type(footprint) is not bool or footprint and alloc is not True:
        raise ValueError("Footprint observation requires first allocation observation")
    if type(alloc) is not bool or alloc and progress is not True:
        raise ValueError("First allocation observation requires software progress")
    if type(progress) is not bool or progress and hd is not True:
        raise ValueError("Software progress requires the 1080p decoder")
    if type(hd) is not bool or hd and neon is not True:
        raise ValueError("The 1080p pair requires the NEON decoder")
    sdk = "macosx" if host else "iphoneos"
    work = LAB / ("decoder-" + sdk + ("-neon" if neon else ""))
    if not (work / "receipt.json").exists():
        raise FileNotFoundError("Run build.py --prepare" + (" --host" if host else "") +
                                (" --neon" if neon else "") + " first")
    verify_config(work, neon=neon)
    if json.loads((work / "receipt.json").read_bytes()) != receipt(work, neon=neon, host=host):
        raise ValueError("Decoder cache changed")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    target = target_flags(host, neon)
    if neon:
        target.append("-DTB_SWDECODE_NEON=1")
    if hd:
        target.append("-DTB_SWDECODE_HD=1")
    if progress:
        target.append("-DTB_SWDECODE_PROGRESS=1")
    if alloc:
        target.append("-DTB_SWDECODE_ALLOC=1")
    if footprint:
        target.append("-DTB_SWDECODE_FOOTPRINT=1")
    if base_dispatch:
        target.append("-DTB_SWDECODE_BASE_DISPATCH=1")
    if parts:
        target.append("-DTB_SWDECODE_PARTS=1")
    if spans:
        target.append("-DTB_SWDECODE_SPANS106=1")
    if color:
        target.append("-DTB_SWDECODE_COLOR104=1")
    if cores:
        target.append("-DTB_SWDECODE_CORES95=1")
    if cost:
        target.append("-DTB_SWDECODE_COST94=1")
    if pixel_map:
        target.append("-DTB_SWDECODE_PIXEL_MAP113=1")
    if sample420:
        target.append("-DTB_SWDECODE_SAMPLE420_133=1")
    if pixel_prep:
        target.append("-DTB_SWDECODE_PIXEL_PREP121=1")
    if pixel_hevc:
        target.append("-DTB_SWDECODE_PIXEL_HEVC118=1")
    if pixel_qos:
        target.append("-DTB_SWDECODE_PIXEL_QOS112=1")
    if pixel_user:
        target.append("-DTB_SWDECODE_PIXEL_USER112=1")
    frameworks = ()
    local_file = early_asset or local_url
    if pixels:
        target.extend(("-DTB_SWDECODE_PIXELS110=1", "-fno-autolink"))
        frameworks = ("CoreFoundation", "CoreGraphics")
    elif local_file:
        if asset_pixels:
            target.extend(("-DTB_SWDECODE_PIXELS110=1", "-DTB_SWDECODE_ASSET_PIXELS111=1"))
        frameworks = ("Foundation", "CoreFoundation", "AVFoundation")
        if sample420:
            frameworks += ("CoreMedia", "CoreVideo")
        elif color or asset_pixels:
            frameworks += ("CoreGraphics",)
        mode = "-DTB_SWDECODE_LOCAL_URL=1" if local_url else "-DTB_SWDECODE_EARLY_ASSET=1"
        target.extend((mode, "-fblocks", "-fobjc-arc", "-fno-autolink"))
    if hevc_first:
        target.append("-DTB_SWDECODE_HEVC_FIRST=1")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        binary = Path(tmp) / NAME
        fixtures = runpy.run_path(str(HERE / "hd.py")) if hd else None
        contents = fixtures["sw_header"]() if hd else header()
        if pixels or (asset_pixels and not sample420):
            for name, data in pixel_headers(fixtures).items():
                (Path(tmp) / name).write_bytes(data)
        if local_file:
            (Path(tmp) / "EarlyAssetBytes85.h").write_text(_early_header(early_fixture()[1]))
        (Path(tmp) / "Fixtures.h").write_text(contents)
        run(["xcrun", "--sdk", sdk, "clang", *target, "-std=c17", "-O2", "-Wall", "-Wextra", "-Werror",
             "-Wl,-dead_strip", "-I", tmp, "-I", work, "-I", work / RELEASE, HERE / "TbSwDecode27.c",
             *([HERE / "EarlyAsset85.m"] if local_file else []),
             *(arg for name in frameworks for arg in ("-framework", name)),
             *(work / x for x in ARCHIVES), "-lz", "-o", binary])
        libs = run(["otool", "-L", binary]).splitlines()[1:]
        allowed = {"/usr/lib/libSystem.B.dylib", "/usr/lib/libz.1.dylib"}
        if local_file:
            allowed.add("/usr/lib/libobjc.A.dylib")
        if frameworks:
            for name in frameworks:
                base = f"/System/Library/Frameworks/{name}.framework/"
                allowed.add(base + name)
                if host:
                    allowed.add(base + ("Versions/C/" if name == "Foundation" else "Versions/A/") + name)
        if not libs or any(line.strip().split()[0] not in allowed for line in libs):
            raise ValueError(f"Unexpected dynamic dependency {libs}")
        if neon:
            audit_neon(binary, host)
        if not host:
            run(["codesign", "--force", "--sign", "-", "--pagesize", "4096", "--digest-algorithm",
                 "sha256", "--identifier", "org.unixnu.tb321fu.swdecode27", binary])
            run(["codesign", "--verify", "--strict", binary])
            if "Page size=4096" not in run(["codesign", "-d", "--verbose=4", binary]):
                raise ValueError("Unexpected signing page size")
        binary.replace(output)
    return output


def build(output_dir, *, neon=False, hd=False, progress=False, alloc=False, footprint=False, base_dispatch=False,
          hevc_first=False, parts=False, early_asset=False, local_url=False, cost=False, cores=False, color=False, spans=False, pixels=False, asset_pixels=False,
                     pixel_qos=False, pixel_user=False, pixel_map=False, pixel_hevc=False, pixel_prep=False,
                     sample420=False):
    return build_executable(Path(output_dir) / "bin" / NAME, neon=neon, hd=hd, progress=progress,
                            alloc=alloc, footprint=footprint, base_dispatch=base_dispatch,
                            hevc_first=hevc_first, parts=parts,
                            **({} if sample420 is False else {'sample420': sample420}),
                            **({} if pixel_prep is False else {'pixel_prep': pixel_prep}),
                            **({} if pixel_hevc is False else {'pixel_hevc': pixel_hevc}),
                            **({} if pixel_map is False else {'pixel_map': pixel_map}),
                            **({} if pixel_user is False else {'pixel_user': pixel_user}),
                            **({} if pixel_qos is False else {'pixel_qos': pixel_qos}),
                            **({} if asset_pixels is False else {'asset_pixels': asset_pixels}),
                            **({} if pixels is False else {'pixels': pixels}),
                            **({} if spans is False else {'spans': spans}),
                            **({} if color is False else {'color': color}),
                            **({} if cores is False else {'cores': cores}),
                            **({} if cost is False else {'cost': cost}),
                            **({} if early_asset is False else {'early_asset': early_asset}),
                            **({} if local_url is False else {'local_url': local_url}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    parser.add_argument("--neon", action="store_true", help="Use a separate baseline AArch64 NEON cache")
    parser.add_argument("--hd", action="store_true", help="Embed the pinned 1080p/30 pair (requires --neon)")
    parser.add_argument("--progress", action="store_true", help="Use the bounded progress stream with --hd")
    parser.add_argument("--alloc", action="store_true", help="Observe the first clip buffer allocation with --progress")
    parser.add_argument("--early-asset", action="store_true",
                        help="check one local AVC asset before decoding the two embedded 1080p streams")
    parser.add_argument("--local-url", action="store_true",
                        help="verify the same local AVC file without constructing an AVURLAsset")
    parser.add_argument("--pixel-qos", action="store_true",
                        help="Observe thread QoS, CPU time and CPU endpoints with --asset-pixels")
    parser.add_argument("--sample420", action="store_true",
                        help="Wrap and verify 420v samples instead of RGBA images with --pixel-prep")
    parser.add_argument("--pixel-prep", action="store_true",
                        help="Report the local asset preparation times on the first open with --pixel-hevc")
    parser.add_argument("--pixel-hevc", action="store_true",
                        help="Run HEVC then AVC with --pixel-map --pixel-user and the same asset precheck")
    parser.add_argument("--pixel-map", action="store_true",
                        help="Sample the calling CPU after each verified image with --pixel-qos")
    parser.add_argument("--pixel-user", action="store_true",
                        help="Request user-initiated QoS during only the --pixel-qos decode work")
    parser.add_argument("--asset-pixels", action="store_true",
                        help="Verify all 60 offscreen images after the original --early-asset check")
    parser.add_argument("--pixels", action="store_true",
                        help="Verify all 60 offscreen 1080p RGBA images with plain --parts")
    parser.add_argument("--spans", action="store_true",
                        help="Measure the first-picture operations within --color")
    parser.add_argument("--color", action="store_true",
                        help="Check a full-size RGBA image after each first verified frame with --cores")
    parser.add_argument("--cores", action="store_true",
                        help="Record logical CPU samples after selected verified frames with --cost")
    parser.add_argument("--cost", action="store_true",
                        help="Measure asset, send, receive, verification and thread times with --early-asset")
    parser.add_argument("--parts", action="store_true", help="Observe two first AVC packet phases with --footprint")
    parser.add_argument("--hevc-first", action="store_true", help="Try HEVC before AVC with --footprint")
    parser.add_argument("--base-dispatch", action="store_true", help="Keep only ARMv8 in FFmpeg dispatch with --footprint")
    parser.add_argument("--footprint", action="store_true", help="Read this process's footprint with --alloc")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare", action="store_true")
    action.add_argument("--output", type=Path)
    options = parser.parse_args()
    if options.sample420 and not options.pixel_prep:
        parser.error("--sample420 requires --pixel-prep")
    if options.pixel_prep and not options.pixel_hevc:
        parser.error("--pixel-prep requires --pixel-hevc")
    if options.pixel_hevc and (not options.pixel_map or not options.pixel_user or options.hevc_first):
        parser.error("--pixel-hevc requires --pixel-map and --pixel-user without --hevc-first")
    if options.pixel_map and not options.pixel_qos:
        parser.error("--pixel-map requires --pixel-qos")
    if options.pixel_user and not options.pixel_qos:
        parser.error("--pixel-user requires --pixel-qos")
    if options.pixel_qos and not options.asset_pixels:
        parser.error("--pixel-qos requires --asset-pixels")
    if options.asset_pixels and (not options.parts or not options.early_asset or any((
            options.pixels, options.local_url, options.cost, options.cores,
            options.color, options.spans, options.hevc_first, options.base_dispatch))):
        parser.error("--asset-pixels requires --parts --early-asset without other comparison options")
    if options.pixels and (not options.parts or any((
            options.early_asset, options.local_url, options.cost, options.cores,
            options.color, options.spans, options.hevc_first, options.base_dispatch))):
        parser.error("--pixels requires plain --parts without asset, order, cost or first-picture options")
    if options.spans and not options.color:
        parser.error("--spans requires --color")
    if options.color and not options.cores:
        parser.error("--color requires --cores")
    if options.cores and not options.cost:
        parser.error("--cores requires --cost")
    if options.cost and not options.early_asset:
        parser.error("--cost requires --early-asset")
    if options.early_asset and not options.parts:
        parser.error("--early-asset requires --parts")
    if options.local_url and (not options.parts or options.early_asset):
        parser.error("--local-url requires --parts without --early-asset")
    if options.parts and (not options.footprint or options.hevc_first or options.base_dispatch):
        parser.error("--parts needs --footprint with standard AVC-first NEON dispatch")
    if options.hevc_first and (not options.footprint or options.base_dispatch):
        parser.error("--hevc-first needs --footprint with standard NEON dispatch")
    if options.base_dispatch and not options.footprint:
        parser.error("--base-dispatch requires --footprint")
    if options.footprint and not options.alloc:
        parser.error("--footprint requires --alloc")
    if options.alloc and not options.progress:
        parser.error("--alloc requires --progress")
    if options.progress and not options.hd:
        parser.error("--progress requires --hd")
    if options.hd and (not options.neon or options.prepare):
        parser.error("--hd requires --neon and --output")
    try:
        print(prepare(options.host, neon=options.neon) if options.prepare else
              build_executable(options.output, options.host, neon=options.neon, hd=options.hd,
                               progress=options.progress, alloc=options.alloc, footprint=options.footprint,
                               base_dispatch=options.base_dispatch, hevc_first=options.hevc_first, parts=options.parts,
                               early_asset=options.early_asset,
                               **({"pixel_user": True} if options.pixel_user else {}),
                               **({"pixel_qos": True} if options.pixel_qos else {}),
                               **({"sample420": True} if options.sample420 else {}),
                               **({"pixel_prep": True} if options.pixel_prep else {}),
                               **({"pixel_hevc": True} if options.pixel_hevc else {}),
                               **({"pixel_map": True} if options.pixel_map else {}),
                               **({"asset_pixels": True} if options.asset_pixels else {}),
                               **({"pixels": True} if options.pixels else {}),
                               **({"spans": True} if options.spans else {}),
                               **({"color": True} if options.color else {}),
                               **({"cores": True} if options.cores else {}),
                               **({"cost": True} if options.cost else {}),
                               **({"local_url": True} if options.local_url else {})))
    except subprocess.CalledProcessError as error:
        if error.output:
            print(error.output.decode(errors="replace"))
        raise
