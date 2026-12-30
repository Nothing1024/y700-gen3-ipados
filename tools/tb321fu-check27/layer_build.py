#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export only the manual AVPlayerLayer app, independently of Check27 and FFmpeg."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
BOARD = ROOT.parents[1]
PBX = "Check27.xcodeproj/project.pbxproj"
SOURCE = "Check27Layer.m"
EXTRA = ["-framework", "AVFoundation", "-lz"]


def run(*cmd):
    return subprocess.check_output(cmd, env={k: v for k, v in os.environ.items() if k != "SDKROOT"},
                                   timeout=90, text=True)


def sources():
    """Derive project settings and the single-scene manifest from the stock app."""
    motion = runpy.run_path(str(ROOT.parent / "tb321fu-frame27/motion.py"))
    movies = motion["fixtures"]()
    if len(movies) != 2 or any(Path(name).name != name for name in movies):
        raise ValueError("Need the two fixed motion clips")
    files = {name: (ROOT / name).read_bytes() for name in (SOURCE, "Check27Layer.h")}
    files.update(movies)
    files["MovieFixtures.h"] = motion["movie_header"]().encode()
    info = plistlib.loads((ROOT / "Info.plist").read_bytes())
    info["CFBundleDisplayName"] = "暂停取图"
    files["Info.plist"] = plistlib.dumps(info, sort_keys=False)
    privacy = plistlib.loads((ROOT / "PrivacyInfo.xcprivacy").read_bytes())
    privacy["NSPrivacyAccessedAPITypes"].append(dict(
        NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryFileTimestamp",
        NSPrivacyAccessedAPITypeReasons=["C617.1"]))  # fstat on the pinned bundle file
    files["PrivacyInfo.xcprivacy"] = plistlib.dumps(privacy, sort_keys=False)
    project = json.loads(run("plutil", "-convert", "json", "-o", "-", ROOT / PBX))
    objects = project["objects"]
    root = objects[project["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    phases = {objects[key]["isa"]: objects[key] for key in target["buildPhases"]}
    if (set(phases) != {"PBXSourcesBuildPhase", "PBXFrameworksBuildPhase", "PBXResourcesBuildPhase"}
            or phases["PBXFrameworksBuildPhase"]["files"] or target["dependencies"] or target["buildRules"]):
        raise ValueError("Unexpected base project phases")
    group = objects[root["mainGroup"]]["children"]
    for ref, obj in list(objects.items()):
        if obj["isa"] == "PBXBuildFile":
            del objects[ref]
        if obj["isa"] == "PBXFileReference" and ref != target["productReference"]:
            group.remove(ref)
            del objects[ref]
    phases["PBXSourcesBuildPhase"]["files"] = []
    phases["PBXResourcesBuildPhase"]["files"] = []
    for i, name in enumerate(files):
        ref, build = (f"F6{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Project ID collision")
        kind = {".m": "sourcecode.c.objc", ".h": "sourcecode.c.h", ".plist": "text.plist.xml",
                ".xcprivacy": "text.xml", ".mp4": "file"}[Path(name).suffix]
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=kind, path=name, sourceTree="<group>")
        group.append(ref)
        if name == SOURCE or name in movies or name == "PrivacyInfo.xcprivacy":
            phase = "PBXSourcesBuildPhase" if name == SOURCE else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        objects[key]["buildSettings"].update(PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27.Layer",
            OTHER_LDFLAGS=["$(inherited)", *EXTRA], SUPPORTED_PLATFORMS="iphoneos", SUPPORTS_MACCATALYST="NO")
    files[PBX] = plistlib.dumps(project, sort_keys=False)
    return files


def verify(folder):
    files = sources()
    if (folder.is_symlink() or (folder / PBX).parent.is_symlink() or
            sorted(p.name for p in folder.glob("*.mp4")) != sorted(n for n in files if n.endswith(".mp4"))):
        raise ValueError("Unexpected layer project layout")
    for name, data in files.items():
        p = folder / name
        if p.is_symlink() or not p.is_file() or p.read_bytes() != data:
            raise ValueError("Mismatched layer source, manifest or movie")
    checks = runpy.run_path(str(ROOT / "verify.py"))
    project = plistlib.loads(files[PBX])
    objects = project["objects"]
    target, = (objects[k] for k in objects[project["rootObject"]]["targets"])
    movies = checks["verify_resources"](folder, project, target, local=True)
    if [objects[objects[k]["fileRef"]]["path"] for k in movies] != [n for n in files if n.endswith(".mp4")]:
        raise ValueError("Mismatched bundle resources")


def export(dest):
    if dest.is_symlink() or dest.resolve().is_relative_to(BOARD) or dest.exists():
        raise ValueError("Choose a new external directory")
    files = sources()
    dest.mkdir(mode=0o700)
    (dest / PBX).parent.mkdir()
    for name, data in files.items():
        with (dest / name).open("xb") as f:
            f.write(data)
    verify(dest)


def build(folder, temp):
    verify(folder)
    binary = temp / "Check27Layer"
    run("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0", "-Wl,-no_adhoc_codesign",
        "-fobjc-arc", "-fmodules", "-fmodules-cache-path=" + str(temp / "LayerModules"), "-O2", "-Wall",
        "-Wextra", "-Werror", folder / SOURCE, *EXTRA, "-o", binary)
    loads = run("xcrun", "otool", "-l", binary)
    imports = run("xcrun", "nm", "-u", binary)
    if (run("xcrun", "lipo", "-archs", binary).strip() != "arm64" or "LC_CODE_SIGNATURE" in loads or
            re.findall(r"^\s*platform\s+(\S+)$", loads, re.M) != ["2"] or
            re.findall(r"^\s*minos\s+(\S+)$", loads, re.M) != ["27.0"]):
        raise ValueError("Expected an unsigned arm64 iPhoneOS 27.0 app")
    if (set(re.findall(r"_OBJC_CLASS_\$_(AV\w+)", imports)) != {"AVPlayer", "AVPlayerLayer", "AVPlayerItem", "AVURLAsset"}
            or not all(k in imports for k in ("_CVPixelBufferLockBaseAddress", "_CVPixelBufferGetBaseAddressOfPlane",
                                               "_CVPixelBufferUnlockBaseAddress", "_crc32"))
            or re.search(r"IOSurface|PixelBuffer(Create|Pool)|VideoToolbox|VTDecompression|AVAudio|AudioToolbox|"
                         r"NSURLSession|_nw_|_socket$|_connect$|_sysctl|_os_log|_NSLog", imports, re.M)):
        raise ValueError("Unexpected AVPlayerLayer link imports")
    body = binary.read_bytes()
    if not all(k in body for k in (b"copyDisplayedPixelBuffer\0", b"setMuted:\0", b"pause\0",
                                    b"seekToTime:toleranceBefore:toleranceAfter:completionHandler:\0")):
        raise ValueError("Missing manual paused check")
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", metavar="NEW_DIR", type=Path, help="Also export to a new private folder")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="layer67-") as path:
        root = Path(path)
        export(root / "app")
        build(root / "app", root)
        if args.project:
            export(args.project)
    print("Verified two pinned silent motion fixtures. Linked iPhoneOS arm64 without signing or execution.")
