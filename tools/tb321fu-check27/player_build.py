#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export the manual, silent 1080p player check. Optional temporary unsigned iPad link."""
import argparse
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
SYSTEM = runpy.run_path(str(HERE / "system_hd_build.py"))
TEMPLATE = SYSTEM["TEMPLATE"]
NAME = "Check27Player"
PBX = NAME + ".xcodeproj/project.pbxproj"
SOURCES = (NAME + ".m", "PlayerSample128.m")
HEADERS = ("PlayerSample128.h", "PlayerClock128.h", "HDMedia82.h")
MOVIES = SYSTEM["MOVIES"][:2]
PRIVACY = SYSTEM["PRIVACY"]
FRAMEWORKS = (*SYSTEM["FRAMEWORKS"], "QuartzCore")
LINK = [arg for name in FRAMEWORKS for arg in ("-framework", name)] + ["-lz"]


def check_settings(data):
    # Check explicit defaults on this page. Selector presence alone does not tell us the values.
    code = re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', " ", data.decode("utf-8"), flags=re.S)
    for key, expected in (("muted", "YES"), ("volume", r"0(?:\.0*)?[fF]?"),
                          ("allowsExternalPlayback", "NO"),
                          ("audiovisualBackgroundPlaybackPolicy", "AVPlayerAudiovisualBackgroundPlaybackPolicyPauses")):
        writes = re.findall(rf"\b(\w+)\s*\.\s*{key}\s*=(?!=)\s*([^;]+);", code)
        setter = "set" + key[0].upper() + key[1:]
        if (not any(name == "player" for name, _ in writes)
                or any(not re.fullmatch(expected, value.strip()) for _, value in writes)
                or re.search(rf"\b{setter}\s*:", code)):
            raise ValueError(f"Unexpected player setting: {key}")


def sources():
    read = SYSTEM["read"]
    files = {n: read(HERE / n) for n in (*SOURCES, *HEADERS[:-1])}
    check_settings(files[SOURCES[0]])
    files["HDMedia82.h"] = read(HERE / "HDMedia82.h", 2674, SYSTEM["TABLE_SHA"])
    root = HERE.parent / "tb321fu-swdecode27"
    if root.is_symlink() or (root / "hd").is_symlink():
        raise ValueError("Expected local HD fixture directories")
    for name, codec, entry in zip(MOVIES, (264, 265), SYSTEM["FIXED"][:2], strict=True):
        group, actual, size, digest = entry
        if (group, actual, name) != ("hd", codec, f"tb321fu-av27-{codec}-{digest[:16]}.mp4"):
            raise ValueError("Expected the two fixed 1080p slots")
        files[name] = read(root / group / name, size, digest)

    base = TEMPLATE["sources"]()
    info = plistlib.loads(base["Info.plist"])
    info["CFBundleDisplayName"] = "系统播放检查"
    files["Info.plist"] = plistlib.dumps(info)
    privacy = plistlib.loads(base[PRIVACY])
    privacy["NSPrivacyAccessedAPITypes"].append(dict(
        NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryFileTimestamp",
        NSPrivacyAccessedAPITypeReasons=["C617.1"]))
    files[PRIVACY] = plistlib.dumps(privacy)
    files[PBX] = SYSTEM["video_project"](
        base[TEMPLATE["PBX"]], NAME, "Player", SOURCES, HEADERS, MOVIES, LINK, strict_objc=True)
    return files


def verify(folder):
    SYSTEM["verify_files"](folder, PBX, sources())


def export(dest):
    SYSTEM["export_files"](dest, PBX, sources, verify)


def audit(binary):
    names = SYSTEM["sdk_imports"](binary, FRAMEWORKS)
    required = {"_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                "_OBJC_CLASS_$_AVPlayer", "_OBJC_CLASS_$_AVPlayerItem", "_OBJC_CLASS_$_AVPlayerLayer",
                "_AVMediaTypeVideo", "_AVURLAssetReferenceRestrictionsKey",
                "_open", "_read", "_CC_SHA256", "_crc32", "_CVPixelBufferLockBaseAddress",
                "_CVPixelBufferUnlockBaseAddress", "_CVPixelBufferGetBaseAddressOfPlane",
                "_CVPixelBufferGetBytesPerRowOfPlane"}
    # The single audio media type import is for rejecting clips with an audio track.
    if (not required.issubset(names) or names.count("_AVMediaTypeAudio") != 1 or
            not set(names).intersection(("_fstat", "_fstat$INODE64"))):
        raise ValueError(f"Missing player imports or track check: {sorted(required - set(names))}")
    forbidden = re.compile(r"Audio|AVCapture|AVAssetReader|AVPlayerItemVideoOutput|AVSampleBufferDisplayLayer|"
                           r"AVRoute|AVPictureInPicture|IOSurface|Metal|_MTL|^_k?VT|_avcodec_|"
                           r"NSURLSession|_nw_|_connect$|_socket$|_write$|_fopen$|PHPhoto|UIImagePicker|"
                           r"_sysctl|_os_log|_NSLog")
    if any(forbidden.search(n) for n in names if n != "_AVMediaTypeAudio"):
        raise ValueError("Unexpected player import")
    body = binary.read_bytes()
    needed = (b"setMuted:", b"setVolume:", b"setAllowsExternalPlayback:",
              b"setAudiovisualBackgroundPlaybackPolicy:", b"play", b"pause", b"copyDisplayedPixelBuffer")
    if (not all(s + b"\0" in body for s in needed) or
            any(s in body for s in (b"setRate:\0", b"playImmediatelyAtRate:\0"))):
        raise ValueError("Unexpected playback controls")


def build(folder, temp):
    verify(folder)
    binary = temp / NAME
    SYSTEM["run"]("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
                  "-Wl,-no_adhoc_codesign", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks",
                  "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
                  *(folder / n for n in SOURCES), *LINK, "-o", binary)
    audit(binary)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, metavar="NEW_DIR")
    parser.add_argument("--link", action="store_true", help="check a temporary unsigned arm64 SDK link")
    args = parser.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix="check27-player-") as path:
            temp = Path(path)
            export(temp / "app")
            build(temp / "app", temp)
        print("Verified temporary unsigned arm64 link and player imports.")
    if args.project:
        export(args.project)
    elif not args.link:
        sources()
    print("Verified local inputs. No signing, installation or execution.")


if __name__ == "__main__":
    main()
