#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export the standalone manual image check without modifying the base project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
BOARD = ROOT.parents[1]
PBX = "Check27.xcodeproj/project.pbxproj"
SOURCE = "Check27Images.m"
HEADERS = {
    "AppImage69.h": "126e16ae314bceca78793258759d129f32ae4e22f26c18560198fbc90c94a999",
    "AppImageFixtures69.h": "74c30bb8870b62ae6b6fc717b68618c35aa14510417b3b5b97651d48044fba3f",
}
FRAMEWORKS = ("UIKit", "Foundation", "CoreFoundation", "ImageIO", "CoreGraphics", "QuartzCore")
LINK = [arg for f in FRAMEWORKS for arg in ("-framework", f)]


def run(*args):
    return subprocess.check_output(args, env={k: v for k, v in os.environ.items() if k != "SDKROOT"},
                                   text=True, timeout=30)


def sources():
    files = {name: (ROOT/name).read_bytes() for name in (SOURCE, "Check27Images.h", "PrivacyInfo.xcprivacy")}
    for name, expected in HEADERS.items():
        data = (ROOT.parent/"tb321fu-app27"/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Expected the reviewed v18 static image inputs")
        files[name] = data
    info = plistlib.loads((ROOT/"Info.plist").read_bytes())
    info["CFBundleDisplayName"] = "图像核验"
    files["Info.plist"] = plistlib.dumps(info, sort_keys=False)
    project = json.loads(run("plutil", "-convert", "json", "-o", "-", ROOT/PBX))
    objects = project["objects"]
    root = objects[project["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    phases = {objects[key]["isa"]: objects[key] for key in target["buildPhases"]}
    if (len(target["buildPhases"]) != 3 or target["dependencies"] or target["buildRules"] or
            set(phases) != {"PBXSourcesBuildPhase", "PBXFrameworksBuildPhase", "PBXResourcesBuildPhase"} or
            phases["PBXFrameworksBuildPhase"]["files"]):
        raise ValueError("Unexpected base target")
    group = objects[root["mainGroup"]]["children"]
    for ref, obj in list(objects.items()):
        if obj["isa"] == "PBXBuildFile":
            del objects[ref]
        elif obj["isa"] == "PBXFileReference" and ref != target["productReference"]:
            group.remove(ref)
            del objects[ref]
    phases["PBXSourcesBuildPhase"]["files"] = []
    phases["PBXResourcesBuildPhase"]["files"] = []
    for i, name in enumerate(files):
        ref, build = (f"F7{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Project identifier collision")
        kind = {".m": "sourcecode.c.objc", ".h": "sourcecode.c.h", ".plist": "text.plist.xml",
                ".xcprivacy": "text.xml"}[Path(name).suffix]
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=kind, path=name, sourceTree="<group>")
        group.append(ref)
        if name in (SOURCE, "PrivacyInfo.xcprivacy"):
            phase = "PBXSourcesBuildPhase" if name == SOURCE else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        objects[key]["buildSettings"].update(PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27.Images",
            OTHER_LDFLAGS=["$(inherited)", *LINK], SUPPORTED_PLATFORMS="iphoneos", SUPPORTS_MACCATALYST="NO")
    files[PBX] = plistlib.dumps(project, sort_keys=False)
    return files


def verify(folder):
    files = sources()
    if (folder.is_symlink() or (folder/PBX).parent.is_symlink() or
            {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} != set(files)):
        raise ValueError("Unexpected static image project layout")
    for name, data in files.items():
        path = folder/name
        if path.is_symlink() or path.read_bytes() != data:
            raise ValueError("Mismatched image project content")


def export(dest):
    if dest.is_symlink() or dest.resolve().is_relative_to(BOARD) or dest.exists():
        raise ValueError("Choose a new external directory")
    files = sources()
    dest.mkdir(mode=0o700)
    (dest/PBX).parent.mkdir()
    for name, data in files.items():
        with (dest/name).open("xb") as f:
            f.write(data)
    verify(dest)


def build(folder, temp):
    verify(folder)
    binary = temp/"Check27Images"
    run("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0", "-Wl,-no_adhoc_codesign",
        "-fobjc-arc", "-fno-modules", "-O2", "-Wall", "-Wextra", "-Werror", folder/SOURCE,
        *LINK, "-o", binary)
    loads = run("xcrun", "otool", "-l", binary)
    symbols = run("xcrun", "nm", "-uj", binary)
    if (run("xcrun", "lipo", "-archs", binary).strip() != "arm64" or "LC_CODE_SIGNATURE" in loads or
            re.findall(r"^\s*platform\s+(\S+)$", loads, re.M) != ["2"] or
            re.findall(r"^\s*minos\s+(\S+)$", loads, re.M) != ["27.0"]):
        raise ValueError("Expected an unsigned arm64 iPhoneOS 27.0 executable")
    needs = {"_CGImageSourceCreateImageAtIndex", "_CGContextDrawImage", "_CGImageCreate",
             "_kCGImageSourceShouldCache", "_kCGImageSourceShouldCacheImmediately"}
    if (not needs.issubset(symbols.splitlines()) or
            re.search(r"IOSurface|CVPixelBuffer|VTDecompression|Audio|AVPlayer|NSURL|_nw_|_socket$|"
                      r"_connect$|_sysctl|_os_log|_NSLog|PHPhoto|UIImagePicker", symbols, re.M)):
        raise ValueError("Unexpected imports")
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", metavar="NEW_DIR", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="images72-") as path:
        temp = Path(path)
        export(temp/"app")
        build(temp/"app", temp)
        if args.project:
            export(args.project)
    print("Verified static fixtures and unsigned arm64 link. No installation or execution.")
