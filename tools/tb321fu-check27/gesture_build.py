#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export one local touch check. No signing, installation, UI or GPU execution."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]
PBX = "Check27Gesture.xcodeproj/project.pbxproj"
SOURCE = "Check27Gesture.m"
HEADER = "Check27GestureStats.h"
DRAG_HEADER = "Check27DragTiming.h"
PRIVACY = "PrivacyInfo.xcprivacy"
FRAMEWORKS = ("UIKit", "Foundation", "CoreFoundation", "CoreGraphics", "Metal", "QuartzCore")
LINK = [x for name in FRAMEWORKS for x in ("-framework", name)]


def run(*args):
    return subprocess.check_output(args, text=True, timeout=30,
                                   env={k: v for k, v in os.environ.items() if k != "SDKROOT"})


def sources(drag=False):
    files = {}
    names = (SOURCE, HEADER, PRIVACY, "Info.plist")
    if drag:
        names += (DRAG_HEADER,)
    for name in names:
        path = HERE/name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected regular file {name}")
        files[name] = path.read_bytes()
    if drag:
        files[SOURCE] = b"#define CHECK27_DRAG_TIMING 1\n" + files[SOURCE]
    privacy = plistlib.loads(files[PRIVACY])
    boot = dict(NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategorySystemBootTime",
                NSPrivacyAccessedAPITypeReasons=["35F9.1"])
    if (privacy != dict(NSPrivacyTracking=False, NSPrivacyCollectedDataTypes=[], NSPrivacyAccessedAPITypes=[boot])
            or privacy["NSPrivacyTracking"] is not False):
        raise ValueError("Unexpected privacy manifest")
    info = plistlib.loads(files["Info.plist"])
    scene = info["UIApplicationSceneManifest"]
    config, = scene["UISceneConfigurations"]["UIWindowSceneSessionRoleApplication"]
    if (scene["UIApplicationSupportsMultipleScenes"] is not False or config["UISceneDelegateClassName"] != "SceneDelegate"
            or any(k.endswith("UsageDescription") or k in ("UIBackgroundModes", "CFBundleURLTypes",
                                                         "CADisableMinimumFrameDurationOnPhone") for k in info)):
        raise ValueError("Expected the stock single foreground scene")
    info["CFBundleDisplayName"] = "滑动与色块" if drag else "触摸与色块"
    files["Info.plist"] = plistlib.dumps(info, sort_keys=False)

    tree = json.loads(run("plutil", "-convert", "json", "-o", "-", HERE/"Check27.xcodeproj/project.pbxproj"))
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    phases = {objects[key]["isa"]: objects[key] for key in target["buildPhases"]}
    if (len(target["buildPhases"]) != 3 or target["dependencies"] or target["buildRules"] or
            set(phases) != {"PBXSourcesBuildPhase", "PBXFrameworksBuildPhase", "PBXResourcesBuildPhase"} or
            phases["PBXFrameworksBuildPhase"]["files"]):
        raise ValueError("Unexpected base target")
    target["name"] = target["productName"] = "Check27Gesture"
    objects[target["productReference"]]["path"] = "Check27Gesture.app"
    group = objects[root["mainGroup"]]["children"]
    for ref, obj in list(objects.items()):
        if obj["isa"] == "PBXBuildFile":
            del objects[ref]
        elif obj["isa"] == "PBXFileReference" and ref != target["productReference"]:
            group.remove(ref)
            del objects[ref]
    for phase in phases.values():
        phase["files"] = []
    types = {".m": "sourcecode.c.objc", ".h": "sourcecode.c.h", ".xcprivacy": "text.xml", ".plist": "text.plist.xml"}
    for i, name in enumerate(files):
        ref, build = (f"FA{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Project identifier collision")
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=types[Path(name).suffix],
                            path=name, sourceTree="<group>")
        group.append(ref)
        if name in (SOURCE, PRIVACY):
            phase = "PBXSourcesBuildPhase" if name == SOURCE else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        settings = objects[key]["buildSettings"]
        if any(k in settings for k in ("CODE_SIGN_ENTITLEMENTS", "DEVELOPMENT_TEAM")):
            raise ValueError("Expected an unconfigured development project")
        settings.update(PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27.Gesture",
                        CLANG_ENABLE_MODULES="NO", OTHER_CFLAGS=["$(inherited)", "-fblocks"],
                        OTHER_LDFLAGS=["$(inherited)", *LINK], ARCHS="arm64",
                        SUPPORTED_PLATFORMS="iphoneos", SUPPORTS_MACCATALYST="NO")
        if drag:
            settings["PRODUCT_BUNDLE_IDENTIFIER"] += "Drag"
    files[PBX] = plistlib.dumps(tree, sort_keys=False)
    return files


def verify(folder, drag=False):
    files = sources(drag)
    directory = Path(PBX).parent
    if (folder.is_symlink() or (folder/directory).is_symlink() or
            {p.relative_to(folder).as_posix() for p in folder.rglob("*")} != {*files, directory.as_posix()}):
        raise ValueError("Unexpected gesture project layout")
    for name, data in files.items():
        path = folder/name
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            raise ValueError(f"Mismatched gesture project file {name}")


def export(dest, drag=False):
    if dest.is_symlink() or dest.resolve().is_relative_to(BOARD) or dest.exists():
        raise ValueError("Choose a new external directory")
    files = sources(drag)
    dest.mkdir(mode=0o700)
    (dest/PBX).parent.mkdir()
    for name, data in files.items():
        with (dest/name).open("xb") as stream:
            stream.write(data)
    verify(dest, drag)


def audit(binary, drag=False):
    loads = run("xcrun", "otool", "-l", binary)
    if (run("xcrun", "lipo", "-archs", binary).strip() != "arm64" or "LC_CODE_SIGNATURE" in loads or
            re.findall(r"^\s*platform\s+(\S+)$", loads, re.M) != ["2"] or
            re.findall(r"^\s*minos\s+(\S+)$", loads, re.M) != ["27.0"]):
        raise ValueError("Expected an unsigned arm64 iPhoneOS 27.0 app")
    allowed = {"/usr/lib/libobjc.A.dylib", "/usr/lib/libSystem.B.dylib",
               *(f"/System/Library/Frameworks/{name}.framework/{name}" for name in FRAMEWORKS)}
    linked = run("xcrun", "otool", "-L", binary).splitlines()[1:]
    imports = run("xcrun", "nm", "-uj", binary)
    required = {"_UIApplicationMain", "_MTLCreateSystemDefaultDevice", "_CACurrentMediaTime",
                "_OBJC_CLASS_$_CAMetalLayer", "_OBJC_CLASS_$_UIWindow"}
    if (not linked or any(line.split()[0] not in allowed for line in linked)
            or not required.issubset(imports.splitlines())
            or re.search(r"Audio|AVPlayer|IOSurface|CVPixelBuffer|IOHID|NSURL|_nw_|_socket$|_connect$|"
                         r"_sysctl|_os_log|_NSLog|_open$|_fopen$|_read$|_write$|NSFile|NSUserDefaults", imports, re.M)):
        raise ValueError("Unexpected gesture imports")
    body = binary.read_bytes()
    for phase in (b"Moved", b"Ended", b"Cancelled"):
        if ((b"touches" + phase + b":withEvent:\0" in body) != drag):
            raise ValueError("Unexpected gesture mode")
    if (not all(s+b"\0" in body for s in (b"sendEvent:", b"touchesBegan:withEvent:", b"touchesForWindow:",
             b"nextDrawable", b"presentDrawable:", b"commit", b"addCompletedHandler:", b"addPresentedHandler:",
             b"presentedTime", b"systemUptime")) or
            any(s in body for s in (b"locationInView:", b"preciseLocationInView:", b"previousLocationInView:",
                                    b"setPreferredFrameRateRange:", b"setPreferredFramesPerSecond:",
                                    b"coalescedTouchesForTouch:", b"predictedTouchesForTouch:",
                                    b"waitUntilCompleted", b"waitUntilScheduled"))):
        raise ValueError("Unexpected drawing, timing or touch path")


def build(folder, temp, drag=False):
    verify(folder, drag)
    binary = temp/"Check27Gesture"
    run("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0", "-Wl,-no_adhoc_codesign",
        "-fobjc-arc", "-fblocks", "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror", folder/SOURCE,
        *LINK, "-o", binary)
    audit(binary, drag)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, metavar="NEW_DIR")
    parser.add_argument("--drag", action="store_true", help="Measure one continuous drag in a separate app")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="check27-gesture-") as path:
        temp = Path(path)
        export(temp/"app", args.drag)
        build(temp/"app", temp, args.drag)
        if args.project:
            export(args.project, args.drag)
    mode = "drag" if args.drag else "gesture"
    print(f"Verified {mode} project and unsigned arm64 link. No installation or execution.")
