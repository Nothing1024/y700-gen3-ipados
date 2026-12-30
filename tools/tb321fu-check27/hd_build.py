#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export only the manual HD check. Never install, sign or run the application."""
import argparse
from hashlib import sha256
import json
import os
import subprocess
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]
PREVIEW = runpy.run_path(str(HERE/"preview_build.py"))
DECODER = PREVIEW["DECODER"]
run = PREVIEW["run"]
PBX = "Check27HD.xcodeproj/project.pbxproj"
SOURCES = ("Check27HD.m", "PreviewHD.m")
PRIVACY = "PrivacyInfo.xcprivacy"
DEFINE = "CHECK27_PREVIEW_HD=1"
FRAMEWORKS = ("UIKit", "Foundation", "CoreFoundation", "CoreGraphics", "QuartzCore")
LINK = ["-lavcodec", "-lavutil", "-lz", *(arg for f in FRAMEWORKS for arg in ("-framework", f))]
LICENSE = "COPYING.LGPLv2.1"
# Just the transitive closure of <libavcodec/avcodec.h> for this arm64 configuration.
HEADERS = [f"{lib}/{name}.h" for lib, names in (
    ("libavcodec", "avcodec codec codec_desc codec_id codec_par defs packet version version_major"),
    ("libavutil", "attributes avconfig avutil buffer channel_layout common dict error frame hwcontext "
                  "intfloat log macros mathematics mem pixfmt rational samplefmt version"),
) for name in names.split()]
PUBLIC_SHA = "8540485cfa43fb6d5704610e7afee127d48d4dfd7bbb85cc3f1ee8fcada3a240"
# An optional shortcut for a previously verified ordinary Check27 iOS 27 arm64
# NEON export. Never accept a cache's own checksum as proof of its provenance.
SEALED = {
    "libavcodec.a": "c2dd82f8491e67e7a583308f19e60a8a21d7c044d9274a1248ac1da1e6434138",
    "libavutil.a": "7f29096b6c7da06410bd340fee40e0d560ddc0d3ef06c5c8c83d86b439c2d0e0",
}


def read(root, name):
    path = root/name
    if root.is_symlink() or path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular file {name}")
    return path.read_bytes()


def libraries(temp, support):
    if (PREVIEW["RELEASE"] != "ffmpeg-9.0.2" or
            DECODER["SOURCE_SHA"] != "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e"):
        raise ValueError("Review the HD inputs before changing the FFmpeg release")
    if support is None:
        # Build only in a new scratch directory from the existing pinned local tarball.
        work = PREVIEW["device_libraries"](temp/"decoder", neon=True)
        src = work/PREVIEW["RELEASE"]
        files = {name: read(work if name == "libavutil/avconfig.h" else src, name)
                 for name in [*HEADERS, LICENSE]}
        libs = {Path(name).name: read(work, name) for name in PREVIEW["ARCHIVES"]}
    else:
        files = {name: read(support, name) for name in [*HEADERS, LICENSE]}
        libs = {name: read(support, name) for name in SEALED}
        if any(sha256(data).hexdigest() != SEALED[name] for name, data in libs.items()):
            raise ValueError("Unrecognized arm64 NEON archive. Omit --support for a fresh offline build")
    digest = sha256()
    for name, data in sorted(files.items()):
        digest.update(name.encode()+b"\0"+sha256(data).digest())
    if digest.hexdigest() != PUBLIC_SHA:
        raise ValueError("Unexpected FFmpeg 9.0.2 headers or license")
    files.update(libs)
    files["FFmpeg.txt"] = (
        "FFmpeg 9.0.2, copyright the FFmpeg developers. LGPL version 2.1 or later.\n"
        "See COPYING.LGPLv2.1. Private local development build only.\n"
        "Source archive https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz\n"
        f"SHA-256 {DECODER['SOURCE_SHA']}\n"
        "Static H.264 and HEVC only. ARMv8-A NEON. No runtime CPU detection.\n"
        "Build recipe: tools/tb321fu-check27/preview_build.py device_libraries(neon=True).\n"
    ).encode()
    return {"Support/"+name: data for name, data in files.items()}


PLAY_PBX = "Check27HDPlay.xcodeproj/project.pbxproj"
PLAY_SOURCE = "Check27HDPlay.m"
PLAY_HEADERS = ("Support/HDColorChecks.h", "Support/TbColor720.h")
PLAY_DEFINE = "CHECK27_HD_PLAY=1"
SAMPLE_PRODUCT = "Check27Samples135"
SAMPLE_PBX = SAMPLE_PRODUCT + ".xcodeproj/project.pbxproj"
SAMPLE_SOURCES = ("Check27Samples135.m", "Samples135.m", "PreviewHD.m")
SAMPLE_HEADERS = ("Samples135.h", "Sample420133.h")
SAMPLE_DEFINE = "CHECK27_SAMPLES135=1"
SAMPLE_FRAMEWORKS = ("CoreMedia", "CoreVideo", "AVFoundation")
SAMPLE_LINK = [*LINK, *(arg for f in SAMPLE_FRAMEWORKS for arg in ("-framework", f))]


def target_files(play, *, sample420=False):
    if type(play) is not bool:
        raise ValueError("Invalid playback selector")
    if type(sample420) is not bool or sample420 and not play:
        raise ValueError("Sample playback requires explicit --play and --sample420")
    if sample420:
        return SAMPLE_SOURCES, SAMPLE_HEADERS
    return ((PLAY_SOURCE, "PreviewHD.m"), PLAY_HEADERS) if play else (SOURCES, ())


def _product(play, sample420):
    return SAMPLE_PRODUCT if sample420 else "Check27HDPlay" if play else "Check27HD"


def _defines(play, sample420):
    return [DEFINE] + ([PLAY_DEFINE] if play else []) + ([SAMPLE_DEFINE] if sample420 else [])


def color_checks(hd):
    # The pinned rows also bind each reference to the exact movie and Annex B inputs.
    # Validate the lengths and endpoints independently before emitting C declarations.
    identity = "0e15ffcdee972096fecbc041006d85e7d8a141931b5d5610faea64d2a66354da"
    raw = read(hd["HERE"], "checks.json")
    if sha256(raw).hexdigest() != identity or hd["CHECKS"] != identity:
        raise ValueError("Unexpected HD color reference digest")
    rows = json.loads(raw)
    if rows != [row for _, _, _, _, row in hd["_movies"]()] or len(rows) != 2:
        raise ValueError("Unexpected HD color references")
    for i, row in enumerate(rows):
        a, b = row["rgba"], row["rgbPrefix"]
        if (row["codec"] != 264+i or len(a) != 30 or len(b) != 31 or b[0] != 0 or
                any(type(v) is not int or not 0 <= v <= 0xffffffff for v in a+b) or
                a[0] != b[1] or a[0] != (0x96f3bfd6, 0x39f46def)[i] or
                b[-1] != (0xb862e2cc, 0x4e3d7a83)[i] or len(set(a)) != 30):
            raise ValueError("Invalid HD color frame or prefix table")
    lines = ["#pragma once", "#include <stdint.h>"]
    for field, name, count in (("rgba", "hdRGBA108", 30), ("rgbPrefix", "hdPrefix108", 31)):
        lines.append(f"static const uint32_t {name}[2][{count}] = {{")
        for row in rows:
            lines.append("    {" + ", ".join(f"0x{v:08x}u" for v in row[field]) + "},")
        lines.append("};")
    return ("\n".join(lines)+"\n").encode("ascii")


def project(*, play=False, sample420=False):
    sources_for_target, additional = target_files(play, sample420=sample420)
    product = _product(play, sample420)
    tree = json.loads(run(["plutil", "-convert", "json", "-o", "-", HERE/"Check27.xcodeproj/project.pbxproj"]))
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[key] for key in root["targets"])
    phases = {objects[key]["isa"]: objects[key] for key in target["buildPhases"]}
    if (len(target["buildPhases"]) != 3 or target["dependencies"] or target["buildRules"] or
            set(phases) != {"PBXSourcesBuildPhase", "PBXFrameworksBuildPhase", "PBXResourcesBuildPhase"} or
            phases["PBXFrameworksBuildPhase"]["files"]):
        raise ValueError("Unexpected base target")
    target["name"] = target["productName"] = product
    objects[target["productReference"]]["path"] = product+".app"
    group = objects[root["mainGroup"]]["children"]
    for ref, obj in list(objects.items()):
        if obj["isa"] == "PBXBuildFile":
            del objects[ref]
        elif obj["isa"] == "PBXFileReference" and ref != target["productReference"]:
            group.remove(ref)
            del objects[ref]
    for phase in phases.values():
        phase["files"] = []
    types = {".m": "sourcecode.c.objc", ".h": "sourcecode.c.h", ".plist": "text.plist.xml",
             ".xcprivacy": "text.xml"}
    resources = (PRIVACY, "Support/FFmpeg.txt", "Support/"+LICENSE)
    for i, name in enumerate((*sources_for_target, "PreviewHD.h", *additional, "Support/HDClips.h", "Info.plist", *resources)):
        ref, build = (f"F8{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Project identifier collision")
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=types.get(Path(name).suffix, "text"),
                            path=name, sourceTree="<group>")
        group.append(ref)
        if name in sources_for_target or name in resources:
            phase = "PBXSourcesBuildPhase" if name in sources_for_target else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        objects[key]["buildSettings"].update(
            PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27." + product.removeprefix("Check27"),
            GCC_PREPROCESSOR_DEFINITIONS=["$(inherited)", *_defines(play, sample420)],
            HEADER_SEARCH_PATHS=['"$(SRCROOT)/Support"'], LIBRARY_SEARCH_PATHS=['"$(SRCROOT)/Support"'],
            CLANG_ENABLE_MODULES="NO", ALWAYS_SEARCH_USER_PATHS="NO",
            OTHER_CFLAGS=["$(inherited)", "-fblocks"] + (["-fobjc-arc-exceptions"] if sample420 else []),
            OTHER_LDFLAGS=["$(inherited)", *(SAMPLE_LINK if sample420 else LINK)],
            ARCHS="arm64", SUPPORTED_PLATFORMS="iphoneos", SUPPORTS_MACCATALYST="NO")
    return plistlib.dumps(tree, sort_keys=False)


def _inputs(play, sample420):
    target, _ = target_files(play, sample420=sample420)
    files = {name: read(HERE, name) for name in (*target, "PreviewHD.h", PRIVACY)}
    info = plistlib.loads(read(HERE, "Info.plist"))
    info["CFBundleDisplayName"] = "高清送层" if sample420 else "高清预览" if play else "高清核验"
    files["Info.plist"] = plistlib.dumps(info, sort_keys=False)
    pbx = SAMPLE_PBX if sample420 else PLAY_PBX if play else PBX
    files[pbx] = project(play=play, sample420=sample420)
    hd = runpy.run_path(str(HERE.parent/"tb321fu-swdecode27/hd.py"))
    clips = hd["sw_header"]().encode()
    if sha256(clips).hexdigest() != "f6190c7564367d143b958323c98dfc1916153a17450a52b7192589c6b7a68730":
        raise ValueError("Unexpected 1080p fixtures")
    files["Support/HDClips.h"] = clips
    if sample420:
        files["Samples135.h"] = read(HERE, "Samples135.h")
        files["Sample420133.h"] = read(HERE.parent/"tb321fu-swdecode27", "Sample420133.h")
    elif play:
        files[PLAY_HEADERS[0]] = color_checks(hd)
        files[PLAY_HEADERS[1]] = read(HERE, "TbColor720.h")
    return files


def sources(temp, support=None, *, play=False, sample420=False):
    files = _inputs(play, sample420)
    files.update(libraries(temp, support))
    return files


def verify(folder, files):
    expected = {Path(name) for name in files}
    expected.update(p for name in files for p in Path(name).parents if p != Path("."))
    if folder.is_symlink() or {p.relative_to(folder) for p in folder.rglob("*")} != expected:
        raise ValueError("Unexpected HD project layout")
    for name, data in files.items():
        if read(folder, name) != data:
            raise ValueError(f"Mismatched project file {name}")


def check_play_inputs(files):
    hd = runpy.run_path(str(HERE.parent/"tb321fu-swdecode27/hd.py"))
    target, _ = target_files(True)
    if (files.get(PLAY_PBX) != project(play=True) or PBX in files or
            files.get("Support/HDClips.h") != hd["sw_header"]().encode() or
            files.get(PLAY_HEADERS[0]) != color_checks(hd) or
            files.get(PLAY_HEADERS[1]) != read(HERE, "TbColor720.h") or
            any(files.get(k) != read(HERE, k) for k in (*target, "PreviewHD.h", PRIVACY))):
        raise ValueError("Unverified HD playback project")


def _check_inputs(files, play, sample420):
    target, additional = target_files(play, sample420=sample420)
    pbx = SAMPLE_PBX if sample420 else PLAY_PBX if play else PBX
    allowed = {*target, *additional, "PreviewHD.h", PRIVACY, "Info.plist", pbx,
               *("Support/"+n for n in (*HEADERS, *SEALED, "HDClips.h", LICENSE, "FFmpeg.txt"))}
    if set(files) != allowed:
        raise ValueError("Unexpected HD export contents")
    if sample420:
        if any(files[k] != data for k, data in _inputs(play, sample420).items()):
            raise ValueError("Unverified HD 420v project")
    elif play:
        check_play_inputs(files)


def export(dest, files, *, play=False, sample420=False):
    _check_inputs(files, play, sample420)
    if (dest.is_symlink() or dest.exists() or dest.resolve().is_relative_to(BOARD) or
            dest.resolve().is_relative_to(PREVIEW["LAB"].resolve())):
        raise ValueError("Choose a new directory outside the repository and decoder lab")
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        path = dest/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    verify(dest, files)


def build(folder, temp, files, *, play=False, sample420=False):
    target, _ = target_files(play, sample420=sample420)
    if sample420:
        _check_inputs(files, play, sample420)
    elif play:
        check_play_inputs(files)
    verify(folder, files)
    folder, temp = folder.resolve(), temp.resolve()
    binary = temp/_product(play, sample420)
    support = folder/"Support"
    run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
         "-Wl,-no_adhoc_codesign", "-Wl,-dead_strip", "-fobjc-arc", "-fblocks", "-fno-modules",
         "-Os", "-Wall", "-Wextra", "-Werror", *(["-fobjc-arc-exceptions"] if sample420 else []),
         *("-D"+name for name in _defines(play, sample420)), "-I", support, "-L", support,
         *(folder/name for name in target), *(SAMPLE_LINK if sample420 else LINK), "-o", binary])
    PREVIEW["audit_arm64"](binary, host=False)
    audit_dependencies(binary, play=play, sample420=sample420)
    return binary


def _audit_samples(imports, symbols, selectors):
    # The decoder must still be software. The only new producer is the
    # app-owned planar sample. Check both the display layer and its readback.
    required = {"_UIApplicationMain", "_CACurrentMediaTime", "_crc32",
                "_OBJC_CLASS_$_AVSampleBufferDisplayLayer", "_CMTimebaseCreateWithSourceClock",
                "_CMTimebaseSetRate", "_CMTimebaseSetTime", "_CMTimebaseGetTime",
                "_CMTimebaseGetEffectiveRate", "_CVPixelBufferCreateWithPlanarBytes",
                "_CMVideoFormatDescriptionCreateForImageBuffer", "_CMSampleBufferCreateReadyWithImageBuffer",
                "_CMSampleBufferGetImageBuffer", "_CMSampleBufferGetDuration", "_CMSampleBufferGetPresentationTimeStamp",
                "_CMSampleBufferGetDecodeTimeStamp", "_CVPixelBufferLockBaseAddress", "_CVPixelBufferUnlockBaseAddress",
                "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferGetBytesPerRowOfPlane", "_CVPixelBufferGetDataSize"}
    defined = {"_main", "_RunSamples135", "_supply135", "_reference135", "_readback135",
               "_avcodec_send_packet", "_avcodec_receive_frame",
               "_OBJC_CLASS_$_SamplesController135", "_OBJC_CLASS_$_SceneDelegate", "_OBJC_CLASS_$_AppDelegate"}
    methods = {"displayLinkWithTarget:selector:", "tick:", "targetTimestamp", "addToRunLoop:forMode:",
               "invalidate", "sampleBufferRenderer", "controlTimebase", "setControlTimebase:",
               "enqueueSampleBuffer:", "copyDisplayedPixelBuffer", "isReadyForDisplay",
               "isReadyForMoreMediaData", "flushWithRemovalOfDisplayedImage:completionHandler:"}
    missing = (required - imports) | (defined - (set(symbols) - imports)) | (methods - selectors)
    if missing:
        raise ValueError(f"Missing HD 420v components: {sorted(missing)}")
    if (any(symbols.count(n) != 1 for n in defined) or
            {"_RunHDPlay108", "_RunPreviewHDUntil"} & (set(symbols) | imports) or "setImage:" in selectors or
            any(re.search(r"IOSurface|Audio|AVPlayer|AVAsset|AVURLAsset|AVCapture|_VT|_kVT|_MTL|Metal|"
                          r"NSURL|_nw_|_sysctl|_os_log|_NSLog|PHPhoto|UIImagePicker|CGImageCreate|"
                          r"CVPixelBufferPool|DisplayImmediately|^_connect$|^_socket$", name)
                or name.startswith("_CVPixelBufferCreate") and name != "_CVPixelBufferCreateWithPlanarBytes"
                for name in imports)):
        raise ValueError("Unexpected HD 420v dependencies or alternate display path")


def audit_dependencies(binary, *, play=False, sample420=False):
    target_files(play, sample420=sample420)
    entry = "_RunHDPlay108" if play else "_RunPreviewHDUntil"
    frameworks = FRAMEWORKS + (SAMPLE_FRAMEWORKS if sample420 else ())
    allowed = {"/usr/lib/libz.1.dylib", "/usr/lib/libobjc.A.dylib", "/usr/lib/libSystem.B.dylib",
               *(f"/System/Library/Frameworks/{name}.framework/{name}" for name in frameworks)}
    linked = run(["xcrun", "otool", "-L", binary]).splitlines()[1:]
    imports = run(["xcrun", "nm", "-uj", binary])
    # The sample target also accepts local definitions emitted by the Xcode build.
    symbols = run(["xcrun", "nm", "-Uj" if sample420 else "-gj", binary]).splitlines()
    if play:
        # UIWindowScene vends the link. It does not import the CADisplayLink class symbol.
        metadata = run(["xcrun", "otool", "-v", "-s", "__TEXT", "__objc_methname", binary])
        selectors = {line.split()[1] for line in metadata.splitlines() if re.match(r"^[0-9a-fA-F]+\s+\S", line)}
        if sample420:
            paths = {line.split()[0] for line in linked if line.split()}
            required = {f"/System/Library/Frameworks/{name}.framework/{name}" for name in SAMPLE_FRAMEWORKS}
            if not required <= paths <= allowed:
                raise ValueError("Unexpected HD 420v frameworks")
            return _audit_samples(set(imports.splitlines()), symbols, selectors)
        if not {"displayLinkWithTarget:selector:", "tick:", "targetTimestamp", "setImage:",
                "addToRunLoop:forMode:", "invalidate"}.issubset(selectors):
            raise ValueError("Missing HD playback display link or image assignment")
    if (not linked or any(line.split()[0] not in allowed for line in linked)
            or not {"_UIApplicationMain", "_CACurrentMediaTime", "_CGImageCreate", "_crc32"}.issubset(imports.splitlines())
            or ("_RunHDPlay108" in symbols) != play
            or not {entry, "_avcodec_send_packet", "_avcodec_receive_frame"}.issubset(symbols)
            or re.search(r"IOSurface|CVPixelBuffer|VTDecompression|Audio|AVPlayer|NSURL|_nw_|"
                         r"_sysctl|_os_log|_NSLog|PHPhoto|UIImagePicker", imports)):
        raise ValueError("Unexpected HD dependencies or missing decode path")


def host_test(temp, files):
    """Mac-only CPU check, separate from the iOS target. Build against the pinned source."""
    check_play_inputs(files)
    work = PREVIEW["device_libraries"](temp/"mac-neon", neon=True, host=True)
    verify_host_frames(temp, files, work)


def verify_host_frames(temp, files, work):
    # Only use the generated clip and color headers. The binary must use the
    # macOS-configured decoder headers rather than the exported iOS Support.
    hd = runpy.run_path(str(HERE.parent/"tb321fu-swdecode27/hd.py"))
    PREVIEW["DECODER"]["verify_config"](work, neon=True)
    check_play_inputs(files)
    inputs = temp/"headers"
    inputs.mkdir()
    for name in ("Support/HDClips.h", PLAY_HEADERS[0]):
        (inputs/Path(name).name).write_bytes(files[name])
    exe = temp/"HostHDPlay"
    run(["xcrun", "--sdk", "macosx", "clang", "-Wall", "-Wextra", "-Werror",
         "-fobjc-arc", "-fblocks", "-Os", "-D"+DEFINE, "-D"+PLAY_DEFINE,
         *DECODER["target_flags"](host=True, neon=True), "-I", inputs, "-I", work,
         "-I", work/PREVIEW["RELEASE"], HERE/"PreviewHD.m", HERE/"HDPlayHost108.m",
         *(work/p for p in PREVIEW["ARCHIVES"]), "-lz", "-framework", "Foundation",
         "-framework", "CoreGraphics", "-framework", "QuartzCore", "-o", exe])
    PREVIEW["audit_arm64"](exe, host=True)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    with tempfile.TemporaryFile(dir=temp) as reference:
        for i, movie in enumerate(hd["fixtures"]().values(), 1):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "pipe",
                            "-threads", "1", "-i", "pipe:0", "-map", "0:v:0", "-an", "-sn", "-dn",
                            "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"],
                           input=movie, stdout=reference, check=True, env=env, timeout=20)
            if reference.tell() != i * 30 * 1920 * 1080 * 3 // 2:
                raise ValueError("Unexpected command-line reference frame count")
        reference.seek(0)
        subprocess.run([exe], stdin=reference, check=True, env=env, timeout=35)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", metavar="NEW_DIR", type=Path)
    parser.add_argument("--support", type=Path, help="Reuse a pinned Check27 arm64 iOS NEON Support directory")
    parser.add_argument("--play", action="store_true", help="Manually preview all 30 verified frames per clip")
    parser.add_argument("--sample420", action="store_true",
                        help="Use the separate manual 420v sample display target (requires --play)")
    parser.add_argument("--host-test", action="store_true", help="Check both movie outputs byte for byte on macOS")
    args = parser.parse_args()
    if args.sample420 and not args.play:
        parser.error("--sample420 requires --play")
    if args.host_test and (not args.play or args.sample420):
        parser.error("--host-test requires the original --play target without --sample420")
    mode = dict(play=args.play, sample420=args.sample420)
    with tempfile.TemporaryDirectory(prefix="check27-hd-") as temp:
        scratch = Path(temp)
        files = sources(scratch, args.support, **mode)
        export(scratch/"app", files, **mode)
        build(scratch/"app", scratch, files, **mode)
        if args.host_test:
            host_test(scratch, files)
        if args.project:
            export(args.project, files, **mode)
    print("Verified the two fixed HD inputs and unsigned arm64 link. No device installation or launch.")


if __name__ == "__main__":
    main()
