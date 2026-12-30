#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export or verify one foreground iPad video project. Never launch, sign or install it."""
import argparse
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
HD = runpy.run_path(str(HERE / "hd_build.py"))
DELIVERY = runpy.run_path(str(HERE / "delivery_build.py"))
SYSTEM = DELIVERY["SYSTEM"]
TEMPLATE = SYSTEM["TEMPLATE"]
run = SYSTEM["run"]
NAME = "Check27Video"
PBX = NAME + ".xcodeproj/project.pbxproj"
HUB = ("VideoHub117.m", "VideoMenu117.m", "VideoHub117.h")
PLAY, PLAY_HEADERS = HD["target_files"](True)
SOURCES = (*HUB[:2], *DELIVERY["SOURCES"], *SYSTEM["SOURCES"], *PLAY)
HEADERS = (HUB[2], *DELIVERY["HEADERS"], SYSTEM["HEADERS"][0], "PreviewHD.h",
           "Support/HDClips.h", *PLAY_HEADERS)
MOVIES = SYSTEM["MOVIES"]
PRIVACY = SYSTEM["PRIVACY"]
NOTICES = ("Support/FFmpeg.txt", "Support/" + HD["LICENSE"])
RESOURCES = (PRIVACY, *MOVIES, *NOTICES)
DEFINES = ("CHECK27_VIDEO_HUB=1", HD["DEFINE"], HD["PLAY_DEFINE"])
FRAMEWORKS = DELIVERY["FRAMEWORKS"]
LINK = ["-lavcodec", "-lavutil", *DELIVERY["LINK"]]
EXPECTED = {PBX, "Info.plist", *SOURCES, *HEADERS, *RESOURCES,
            *("Support/" + name for name in (*HD["HEADERS"], *HD["SEALED"]))}


def project(base):
    """Extend the validated single iPad target with the two HD license resources."""
    data = SYSTEM["video_project"](base, NAME, "Video", SOURCES, HEADERS, MOVIES, LINK,
                                   strict_objc=True)
    tree = plistlib.loads(data)
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    group = objects[root["mainGroup"]]["children"]
    phase, = (objects[k] for k in target["buildPhases"] if objects[k]["isa"] == "PBXResourcesBuildPhase")
    for i, name in enumerate(NOTICES):
        ref, build = (f"FC{n:022X}" for n in (2*i, 2*i+1))
        if ref in objects or build in objects:
            raise ValueError("Video project identifier collision")
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType="text", path=name, sourceTree="<group>")
        objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
        group.append(ref)
        phase["files"].append(build)
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        objects[key]["buildSettings"].update(
            GCC_PREPROCESSOR_DEFINITIONS=["$(inherited)", *DEFINES],
            HEADER_SEARCH_PATHS=['"$(SRCROOT)/Support"'], LIBRARY_SEARCH_PATHS=['"$(SRCROOT)/Support"'])
    return plistlib.dumps(tree)


def sources(temp, support=None):
    # Keep the checked-in page bodies intact. The hub macro selects their factories.
    base = TEMPLATE["sources"]()
    system, delivery = SYSTEM["sources"](), DELIVERY["sources"]()
    play = HD["sources"](temp, support, play=True)
    if (len(set(MOVIES)) != 4 or DELIVERY["MOVIE"] != MOVIES[1] or
            set(HD["FRAMEWORKS"]) - set(FRAMEWORKS)):
        raise ValueError("Review the fixed video inputs and frameworks")
    files = {name: HD["read"](HERE, name) for name in HUB}
    info = plistlib.loads(base["Info.plist"])
    info["CFBundleDisplayName"] = "视频自检"
    if {"NSAppTransportSecurity", "UIFileSharingEnabled", "CFBundleDocumentTypes",
            "LSApplicationQueriesSchemes", "LSSupportsOpeningDocumentsInPlace"} & info.keys():
        raise ValueError("Expected only the local video app settings")
    # Both system paths check fixed bundle files. Playback adds no reason to this manifest.
    privacy = plistlib.loads(base[PRIVACY])
    privacy["NSPrivacyAccessedAPITypes"].append(dict(
        NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryFileTimestamp",
        NSPrivacyAccessedAPITypeReasons=["C617.1"]))
    for inputs, pbx in ((system, SYSTEM["PBX"]), (delivery, DELIVERY["PBX"]), (play, HD["PLAY_PBX"])):
        inputs.pop(pbx)
        manifest = base[PRIVACY] if inputs is play else plistlib.dumps(privacy)
        candidate = plistlib.loads(inputs.pop("Info.plist"))
        candidate["CFBundleDisplayName"] = info["CFBundleDisplayName"]
        if candidate != info or inputs.pop(PRIVACY) != manifest:
            raise ValueError("Inconsistent app configuration or privacy declarations")
        for name, data in inputs.items():
            if files.setdefault(name, data) != data:
                raise ValueError(f"Conflicting shared video input {name}")
    files["Info.plist"] = plistlib.dumps(info)
    files[PRIVACY] = plistlib.dumps(privacy)
    files[PBX] = project(base[TEMPLATE["PBX"]])
    if set(files) != EXPECTED or any(b"CHECK27_VIDEO_HUB" not in files[name] for name in
                                     (SYSTEM["SOURCES"][0], DELIVERY["SOURCES"][0], PLAY[0])):
        raise ValueError("Missing video page integration or unexpected project files")
    return files


def verify(folder, files=None):
    """Check the complete export before Xcode adds workspace or user files."""
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected a regular video export directory")
    if files is None:
        # Verify against the pinned hashes, never a receipt provided by the export.
        files = sources(None, folder / "Support")
    if set(files) != EXPECTED:
        raise ValueError("Unexpected video export contents")
    HD["verify"](folder, files)


def export(dest, files):
    if set(files) != EXPECTED:
        raise ValueError("Unexpected video export contents")
    if (dest.is_symlink() or dest.exists() or dest.resolve().is_relative_to(HD["BOARD"]) or
            dest.resolve().is_relative_to(HD["PREVIEW"]["LAB"].resolve())):
        raise ValueError("Choose a new directory outside the checkout and decoder lab")
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    verify(dest, files)


def audit(binary, *, xcode=False):
    HD["PREVIEW"]["audit_arm64"](binary, host=False)
    names = SYSTEM["sdk_imports"](binary, FRAMEWORKS)
    vt = {"_VTDecompressionSessionCreate", "_VTDecompressionSessionDecodeFrameWithOutputHandler",
          "_VTDecompressionSessionInvalidate", "_VTSessionCopyProperty",
          "_kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder"}
    required = {"_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                "_OBJC_CLASS_$_AVAssetReader", "_OBJC_CLASS_$_AVAssetReaderTrackOutput",
                "_OBJC_CLASS_$_AVSampleBufferDisplayLayer", "_AVURLAssetReferenceRestrictionsKey",
                "_AVMediaTypeVideo", "_open", "_read", "_CC_SHA256", "_clock_gettime_nsec_np",
                "_CACurrentMediaTime", "_CGImageCreate", "_crc32", "_CMSampleBufferGetImageBuffer",
                "_CMSampleBufferCreateReadyWithImageBuffer", "_CMSampleBufferGetDuration",
                "_CMSampleBufferGetPresentationTimeStamp", "_CMSampleBufferGetDecodeTimeStamp",
                "_CVPixelBufferLockBaseAddress", "_CVPixelBufferUnlockBaseAddress",
                "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferGetBytesPerRowOfPlane", *vt}
    if (not required.issubset(names) or not set(names).intersection(("_fstat", "_fstat$INODE64"))
            or names.count("_AVMediaTypeAudio") != 1):
        raise ValueError(f"Missing video imports or track check: {sorted(required - set(names))}")
    # The two readers use AVMediaTypeAudio only to reject any file with an audio track.
    denied = re.compile(r"AVPlayer|AVCapture|Audio|IOSurface|Metal|_MTL|NSURLSession|NSURLConnection|"
                        r"_nw_|_connect$|_socket$|PHPhoto|UIImagePicker|_sysctl|_os_log|_NSLog|_avcodec_")
    unexpected = [n for n in names if n != "_AVMediaTypeAudio" and
                  (denied.search(n) or (n.startswith(("_VT", "_kVT")) and n not in vt))]
    if unexpected:
        raise ValueError(f"Unexpected video imports: {unexpected}")
    # Xcode marks definitions private. Count defined symbols, including local ones, in its build.
    symbols = run("xcrun", "nm", "-Uj" if xcode else "-gj", binary).splitlines()
    entries = ("_main", "_OBJC_CLASS_$_SceneDelegate", "_OBJC_CLASS_$_AppDelegate",
               "_VideoMenu117", "_VideoChoose117", "_VideoBack117",
               "_VideoDelivery117", "_VideoReader117", "_VideoPlay117",
               "_VideoDeliveryBusy117", "_VideoReaderBusy117", "_VideoPlayBusy117",
               "_HDRead82Until", "_HD97CopyIDR", "_HD97CopyVTImage", "_HD97Check420",
               "_RunHDPlay108", "_avcodec_send_packet", "_avcodec_receive_frame")
    if any(symbols.count(n) != 1 for n in entries):
        raise ValueError("Missing or duplicate video entry point")
    data = binary.read_bytes()
    if not all(key + b"\0" in data for key in (
            b"sampleBufferRenderer", b"copyDisplayedPixelBuffer", b"displayLinkWithTarget:selector:",
            b"tick:", b"targetTimestamp", b"setImage:", b"addToRunLoop:forMode:", b"invalidate")):
        raise ValueError("Missing video renderer or playback display link")


def build(folder, temp, files):
    verify(folder, files)
    folder, temp = folder.resolve(), temp.resolve()
    support = folder / "Support"
    binary = temp / NAME
    run("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
        "-Wl,-no_adhoc_codesign", "-Wl,-dead_strip", "-fobjc-arc", "-fobjc-arc-exceptions",
        "-fblocks", "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
        *("-D" + d for d in DEFINES), "-I", support, "-L", support,
        *(folder / name for name in SOURCES), *LINK, "-o", binary)
    audit(binary)
    return binary


def verify_unsigned_app(app, files):
    """Check an unstripped Xcode device product before signing. Never run the app."""
    expected = {"Info.plist", "PkgInfo", NAME, *(Path(k).name for k in RESOURCES)}
    if (app.is_symlink() or not app.is_dir() or app.name != NAME + ".app" or
            {p.name for p in app.iterdir()} != expected or
            any(p.is_symlink() or not p.is_file() for p in app.iterdir())):
        raise ValueError("Expected only the clean unsigned device app and its fixed resources")
    for key in RESOURCES:
        if (app / Path(key).name).read_bytes() != files[key]:
            raise ValueError(f"Mismatched bundled resource {key}")
    info = plistlib.loads((app / "Info.plist").read_bytes())
    base = plistlib.loads(files["Info.plist"])
    base.update(CFBundleExecutable=NAME, CFBundleName=NAME,
                CFBundleIdentifier="org.example.TB321FU.Check27.Video",
                UIDeviceFamily=[2], UIRequiredDeviceCapabilities=["arm64"], MinimumOSVersion="27.0",
                CFBundleSupportedPlatforms=["iPhoneOS"], DTPlatformName="iphoneos")
    if (not isinstance(info, dict) or any(info.get(k) != v for k, v in base.items()) or
            any(k not in base and k != "BuildMachineOSBuild" and not k.startswith("DT") for k in info) or
            (app / "PkgInfo").read_bytes() != b"APPL????"):
        raise ValueError("Unexpected bundle identity, deployment, capabilities or platform")
    audit(app / NAME, xcode=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--project", type=Path, metavar="NEW_DIR")
    output.add_argument("--verify", type=Path, metavar="DIR", help="verify an unmodified clean export")
    parser.add_argument("--support", type=Path, help="reuse pinned HDPlay arm64 NEON libraries and headers")
    parser.add_argument("--unsigned-app", type=Path, metavar="APP",
                        help="check a local unstripped unsigned Xcode device build before signing")
    parser.add_argument("--link", action="store_true", help="audit a temporary unsigned iPhoneOS SDK link")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="check27-video-") as path:
        temp = Path(path)
        support = args.support
        if args.verify and support is None:
            if args.verify.is_symlink():
                parser.error("expected a regular video project directory")
            support = args.verify / "Support"
        files = sources(temp, support)
        if args.verify:
            verify(args.verify, files)
        if args.unsigned_app:
            verify_unsigned_app(args.unsigned_app, files)
        if args.link:
            export(temp / "app", files)
            build(temp / "app", temp, files)
        if args.project:
            export(args.project, files)
    print("Verified video inputs" + (" and unsigned arm64 link" if args.link else "") +
          ". No signing, installation or execution.")


if __name__ == "__main__":
    main()
