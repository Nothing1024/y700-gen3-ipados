#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export the manual HEVC delivery test, optionally checking its unsigned iPad link."""
import argparse
from hashlib import sha256
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
SYSTEM = runpy.run_path(str(HERE / "system_hd_build.py"))
TEMPLATE = SYSTEM["TEMPLATE"]
NAME = "Check27Delivery"
PBX = NAME + ".xcodeproj/project.pbxproj"
SOURCES = (NAME + ".m", "HD97Reader.m", "HD97VT.m", "HD97Pixel.m")
HEADERS = ("HD97.h", "HDMedia82.h")
MOVIE = SYSTEM["MOVIES"][1]
PRIVACY = SYSTEM["PRIVACY"]
FRAMEWORKS = (*SYSTEM["FRAMEWORKS"], "QuartzCore", "VideoToolbox")
LINK = [arg for name in FRAMEWORKS for arg in ("-framework", name)] + ["-lz"]


SHARED120 = "CHECK27_DELIVERY_SHARED120=1"
MAIN720147 = "CHECK27_DELIVERY_MAIN720147=1"


def flags(pool_shared, main720):
    if type(pool_shared) is not bool or type(main720) is not bool:
        raise ValueError("Expected boolean delivery selections")
    return tuple("-D" + key for key, enabled in ((SHARED120, pool_shared), (MAIN720147, main720))
                 if enabled)


def main720_gate():
    # Load the fixture generator only for this standalone foreground option.
    return runpy.run_path(str(SYSTEM["BOARD"] / "scripts/tb321fu_ipados27_gate2.py"))


def main720_movie(files):
    gate = main720_gate()
    name, size, digest = gate["MAIN720_NAME"], gate["MAIN720_BYTES"], gate["MAIN720_SHA"]
    marker = re.compile(rb"\b" + MAIN720147.partition("=")[0].encode() + rb"\b")
    reader = files["HD97Reader.m"]
    if (type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest) or
            type(size) is not int or name != f"tb321fu-av27-265-{digest[:16]}.mp4" or
            gate["av_fixtures"]().get(name) != (size, digest) or
            any(not marker.search(files[key]) for key in ("HD97.h", "HD97Reader.m", "HD97Pixel.m", SOURCES[0])) or
            any(f'"{token}"'.encode() not in reader for token in (name, digest))):
        raise ValueError("Expected matching foreground HEVC Main 720p sources and reference")
    data = gate["main720_asset"]()
    if type(data) is not bytes or len(data) != size or sha256(data).hexdigest() != digest:
        raise ValueError("Mismatched HEVC Main 720p movie")
    return name, data


def sources(*, pool_shared=False, main720=False):
    defines = flags(pool_shared, main720)
    read = SYSTEM["read"]
    files = {name: read(HERE / name) for name in (*SOURCES, HEADERS[0])}
    files[HEADERS[1]] = read(HERE / HEADERS[1], 2674, SYSTEM["TABLE_SHA"])
    if main720:
        movie, data = main720_movie(files)
        files[movie] = data
    else:
        group, codec, size, digest = SYSTEM["FIXED"][1]
        root = HERE.parent / "tb321fu-swdecode27"
        if (group, codec, size, MOVIE) != ("hd", 265, 92580, "tb321fu-av27-265-0be1a3eda669e1e8.mp4"):
            raise ValueError("Expected the fixed HEVC HD slot")
        if root.is_symlink() or (root / group).is_symlink():
            raise ValueError("Expected a local movie directory")
        movie = MOVIE
        files[movie] = read(root / group / movie, size, digest)

    base = TEMPLATE["sources"]()
    privacy = plistlib.loads(base[PRIVACY])
    privacy["NSPrivacyAccessedAPITypes"].append(dict(
        NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryFileTimestamp",
        NSPrivacyAccessedAPITypeReasons=["C617.1"]))
    files[PRIVACY] = plistlib.dumps(privacy)
    info = plistlib.loads(base["Info.plist"])
    info["CFBundleDisplayName"] = "首帧核验"
    files["Info.plist"] = plistlib.dumps(info)
    files[PBX] = SYSTEM["video_project"](
        base[TEMPLATE["PBX"]], NAME, "Delivery", SOURCES, HEADERS, (movie,), LINK,
        strict_objc=True)
    if defines:
        tree = plistlib.loads(files[PBX])
        objects = tree["objects"]
        target, = (objects[k] for k in objects[tree["rootObject"]]["targets"])
        for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
            objects[key]["buildSettings"]["OTHER_CFLAGS"].extend(defines)
        files[PBX] = plistlib.dumps(tree)
    return files


def verify(folder, *, pool_shared=False, main720=False):
    SYSTEM["verify_files"](folder, PBX, sources(pool_shared=pool_shared, main720=main720))


def export(dest, *, pool_shared=False, main720=False):
    options = dict(pool_shared=pool_shared, main720=main720)
    SYSTEM["export_files"](dest, PBX, lambda: sources(**options),
                           lambda folder: verify(folder, **options))


def delivery_imports():
    return {"_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                "_OBJC_CLASS_$_AVAssetReader", "_OBJC_CLASS_$_AVAssetReaderTrackOutput",
                "_OBJC_CLASS_$_AVSampleBufferDisplayLayer", "_AVMediaTypeVideo",
                "_AVURLAssetReferenceRestrictionsKey", "_clock_gettime_nsec_np", "_open", "_read",
                "_CC_SHA256", "_crc32", "_CMSampleBufferGetImageBuffer",
                "_CMSampleBufferCreateReadyWithImageBuffer", "_CVPixelBufferLockBaseAddress",
                "_CVPixelBufferUnlockBaseAddress", "_CVPixelBufferGetBaseAddressOfPlane",
                "_CVPixelBufferGetBytesPerRowOfPlane", "_VTDecompressionSessionCreate",
                "_VTDecompressionSessionDecodeFrameWithOutputHandler",
                "_VTDecompressionSessionInvalidate", "_VTSessionCopyProperty",
                "_kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder"}


def check_delivery_imports(names, required):
    if (not required.issubset(names) or names.count("_AVMediaTypeAudio") != 1 or
            not set(names).intersection(("_fstat", "_fstat$INODE64"))):
        raise ValueError(f"Missing delivery imports or track check: {sorted(required - set(names))}")
    # Inspect the audio track count to reject any movie containing one.
    surfaces = required.intersection({"_CVPixelBufferGetIOSurface", "_kCVPixelBufferIOSurfacePropertiesKey"})
    unexpected = [n for n in names if n != "_AVMediaTypeAudio" and n not in surfaces and
                  (re.search(r"AVPlayer|AVCapture|Audio|IOSurface|Metal|_MTL|NSURLSession|_nw_|"
                             r"_connect$|_socket$|_write$|_fopen$|PHPhoto|UIImagePicker|_sysctl|"
                             r"_os_log|_NSLog|_avcodec_", n) or
                   (n.startswith(("_VT", "_kVT")) and n not in required))]
    if unexpected:
        raise ValueError(f"Unexpected delivery imports: {unexpected}")


def audit(binary, *, pool_shared=False):
    names = SYSTEM["sdk_imports"](binary, FRAMEWORKS)
    required = delivery_imports()
    if pool_shared:
        required.add("_kVTDecompressionPropertyKey_PixelBufferPoolIsShared")
    check_delivery_imports(names, required)


def main720_const_array(binary, symbol, offset, length):
    # Debug builds may put a static char array directly after a float. Require
    # its exact start and extent in __TEXT,__const instead of assuming padding.
    run = SYSTEM["run"]
    symbols = run("xcrun", "nm", "-nm", binary)
    addresses = re.findall(r"^([0-9a-fA-F]+) \(__TEXT,__const\) non-external _" +
                           re.escape(symbol) + r"$", symbols, re.M)
    if len(addresses) != 1:
        return False
    loads = run("xcrun", "otool", "-l", binary)
    sections = re.findall(r"^\s*sectname __const\s+segname __TEXT\s+addr (0x[\da-fA-F]+)"
                          r"\s+size (0x[\da-fA-F]+)\s+offset (\d+)$", loads, re.M)
    if len(sections) != 1:
        return False
    address, size, start = sections[0]
    delta = int(addresses[0], 16) - int(address, 16)
    return 0 <= delta <= int(size, 16) - length and int(start) + delta == offset


def audit_main720(binary):
    gate = main720_gate()
    body = binary.read_bytes()
    for key, symbol in (("MAIN720_NAME", "filename"), ("MAIN720_SHA", "sha720")):
        token = gate[key].encode() + b"\0"
        offset = body.find(token)
        if (offset <= 0 or body.count(token) != 1 or
                (body[offset - 1] != 0 and not main720_const_array(binary, symbol, offset, len(token)))):
            raise ValueError("Missing or ambiguous HEVC Main 720p reference")
    if any(gate[key].encode() + b"\0" in body for key in ("HD_HEVC_NAME", "HD_HEVC_SHA")):
        raise ValueError("Mixed delivery movie references")


def build(folder, temp, *, pool_shared=False, main720=False):
    verify(folder, pool_shared=pool_shared, main720=main720)
    binary = temp / NAME
    SYSTEM["run"]("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
                  "-Wl,-no_adhoc_codesign", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks",
                  "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
                  *flags(pool_shared, main720),
                  *(folder / n for n in SOURCES), *LINK, "-o", binary)
    audit(binary, pool_shared=pool_shared)
    if main720:
        audit_main720(binary)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, metavar="NEW_DIR")
    parser.add_argument("--link", action="store_true", help="check a temporary unsigned arm64 SDK link")
    parser.add_argument("--pool-shared", action="store_true",
                        help="observe the shared-pool flag once on the matching foreground HEVC failure")
    parser.add_argument("--main720", action="store_true",
                        help="select the fixed silent HEVC Main 720p clip for both manual routes")
    args = parser.parse_args()
    options = dict(pool_shared=args.pool_shared, main720=args.main720)
    if args.link:
        with tempfile.TemporaryDirectory(prefix="check27-delivery-") as path:
            temp = Path(path)
            export(temp / "app", **options)
            build(temp / "app", temp, **options)
        print("Verified temporary unsigned arm64 link and delivery imports.")
    if args.project:
        export(args.project, **options)
    elif not args.link:
        sources(**options)
    print("Verified local inputs. No signing, installation or execution.")


if __name__ == "__main__":
    main()
