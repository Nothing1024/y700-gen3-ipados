#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Export the standalone, manual system-reader project. Optional unsigned SDK link only."""
import argparse
from hashlib import sha256
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BOARD = HERE.parents[1]
TEMPLATE = runpy.run_path(str(HERE/"gesture_build.py"))
run = TEMPLATE["run"]
NAME = "Check27SystemHD"
PBX = NAME+".xcodeproj/project.pbxproj"
PRIVACY = "PrivacyInfo.xcprivacy"
SOURCES = (NAME+".m", "SystemHD82.m")
HEADERS = ("SystemHD82.h", "HDMedia82.h")
FRAMEWORKS = ("UIKit", "Foundation", "CoreFoundation", "CoreGraphics",
              "AVFoundation", "CoreMedia", "CoreVideo")
LINK = [arg for framework in FRAMEWORKS for arg in ("-framework", framework)] + ["-lz"]
# Same four complete MP4s and active NV12 table as the separate host reference.
TABLE_SHA = "cbacbdad08fc5788d6d2501f300789677c75eaa3c5c6a6814d4e0a535525e65c"
FIXED = (
    ("hd", 264, 116251, "9bed7293171efea720514a0499ac910b85ffe62d65f123c9b79911754f265bf3"),
    ("hd", 265, 92580, "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f"),
    ("uhd", 264, 29650, "4eb4be20ff5fb72c35a20fed5c2e96cd876f7a5f1cfa06a1739b5a8af0ff8db4"),
    ("uhd", 265, 37728, "49c2ef541cae194909a4e052f263b51ea66d8e4dedb595784aa117a0dc67b8a8"),
)
MOVIES = tuple(f"tb321fu-av27-{codec}-{digest[:16]}.mp4" for _, codec, _, digest in FIXED)
RESOURCES = (PRIVACY, *MOVIES)


def read(path, size=None, digest=None):
    if (path.is_symlink() or not path.is_file() or
            size is not None and path.stat().st_size != size):
        raise ValueError(f"Expected regular file {path.name} of the correct length")
    data = path.read_bytes()
    if (size is not None and len(data) != size or
            digest is not None and sha256(data).hexdigest() != digest):
        raise ValueError(f"Mismatched reference bytes for {path.name}")
    return data


def project(base):
    return video_project(base, NAME, "SystemHD", SOURCES, HEADERS, MOVIES, LINK)


def video_project(base, product, suffix, sources, headers, movies, link, *, strict_objc=False):
    """Build one manual, offline video app from the checked iPad template."""
    resources = (PRIVACY, *movies)
    tree = plistlib.loads(base)
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    group = objects[root["mainGroup"]]
    phases = {objects[k]["isa"]: objects[k] for k in target["buildPhases"]}
    if (target["name"] != "Check27Gesture" or target["dependencies"] or target["buildRules"]
            or root["projectDirPath"] or root["projectRoot"] or target["productType"] != "com.apple.product-type.application"
            or group.get("path") or group["sourceTree"] != "<group>" or len(target["buildPhases"]) != 3):
        raise ValueError("Unexpected base target")
    target["name"] = target["productName"] = product
    objects[target["productReference"]]["path"] = product+".app"
    for old, new in ((TEMPLATE["SOURCE"], sources[0]), (TEMPLATE["HEADER"], headers[0])):
        item, = (objects[k] for k in group["children"] if objects[k].get("path") == old)
        item["path"] = new
    for i, name in enumerate((*sources[1:], *headers[1:], *movies)):
        ref, build = (f"FB{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Project identifier collision")
        kind = {".m":"sourcecode.c.objc", ".h":"sourcecode.c.h", ".mp4":"file"}[Path(name).suffix]
        objects[ref] = dict(isa="PBXFileReference", lastKnownFileType=kind, path=name, sourceTree="<group>")
        group["children"].append(ref)
        if name in sources or name in movies:
            phase = "PBXSourcesBuildPhase" if name in sources else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    expected = {"PBXSourcesBuildPhase":sources, "PBXResourcesBuildPhase":resources, "PBXFrameworksBuildPhase":()}
    for isa, names in expected.items():
        phase = phases[isa]
        if (str(phase["buildActionMask"]) != "2147483647" or
                str(phase["runOnlyForDeploymentPostprocessing"]) != "0"):
            raise ValueError("Unexpected phase settings")
        for key, name in zip(phase["files"], names, strict=True):
            item = objects[key]
            ref = item["fileRef"]
            kind = "file" if name in movies else "text.xml" if name == PRIVACY else "sourcecode.c.objc"
            if (item != dict(isa="PBXBuildFile", fileRef=ref) or group["children"].count(ref) != 1 or
                    objects[ref] != dict(isa="PBXFileReference", lastKnownFileType=kind, path=name, sourceTree="<group>")):
                raise ValueError("Unexpected source or resource")
    for owner in (root, target):
        configs = objects[owner["buildConfigurationList"]]["buildConfigurations"]
        if len(configs) != 2 or {objects[k]["name"] for k in configs} != {"Debug", "Release"}:
            raise ValueError("Expected debug and release configurations")
        for key in configs:
            config = objects[key]
            settings = config["buildSettings"]
            # Refuse additional signing settings, xcconfig references, macros and inherited link flags.
            want = (dict(CLANG_ENABLE_MODULES="YES", CLANG_ENABLE_OBJC_ARC="YES",
                         GCC_OPTIMIZATION_LEVEL="0" if config["name"] == "Debug" else "s",
                         IPHONEOS_DEPLOYMENT_TARGET="27.0", SDKROOT="iphoneos")
                    if owner is root else dict(CODE_SIGN_STYLE="Automatic", TARGETED_DEVICE_FAMILY="2",
                        PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27.Gesture", PRODUCT_NAME="$(TARGET_NAME)",
                        INFOPLIST_FILE="Info.plist", ARCHS="arm64", SUPPORTED_PLATFORMS="iphoneos",
                        CLANG_ENABLE_MODULES="NO", OTHER_CFLAGS=["$(inherited)", "-fblocks"],
                        SUPPORTS_MACCATALYST="NO", OTHER_LDFLAGS=["$(inherited)", *TEMPLATE["LINK"]]))
            if set(config) != {"isa", "name", "buildSettings"} or settings != want:
                raise ValueError("Unexpected iPadOS template settings")
            if owner is target:
                settings.update(PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27."+suffix,
                                OTHER_LDFLAGS=["$(inherited)", *link])
                if strict_objc:
                    settings["ALWAYS_SEARCH_USER_PATHS"] = "NO"
                    settings["OTHER_CFLAGS"].append("-fobjc-arc-exceptions")
    return plistlib.dumps(tree)


def sources():
    # Only project metadata is inherited. No gesture source or graphic resources are exported.
    base = TEMPLATE["sources"]()
    files = {n: read(HERE/n) for n in (*SOURCES, HEADERS[0])}
    files[HEADERS[1]] = read(HERE/HEADERS[1], 2674, TABLE_SHA)
    root = HERE.parent/"tb321fu-swdecode27"
    for name, (group, _, size, digest) in zip(MOVIES, FIXED, strict=True):
        if root.is_symlink() or (root/group).is_symlink():
            raise ValueError("Expected local fixed resource directories")
        files[name] = read(root/group/name, size, digest)
    privacy = plistlib.loads(base[PRIVACY])
    privacy["NSPrivacyAccessedAPITypes"].append(dict(
        NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategoryFileTimestamp",
        NSPrivacyAccessedAPITypeReasons=["C617.1"]))
    files[PRIVACY] = plistlib.dumps(privacy)
    info = plistlib.loads(base["Info.plist"])
    info["CFBundleDisplayName"] = "系统视频核验"
    files["Info.plist"] = plistlib.dumps(info)
    files[PBX] = project(base[TEMPLATE["PBX"]])
    return files


def verify(folder):
    verify_files(folder, PBX, sources())


def verify_files(folder, pbx, files):
    directory = Path(pbx).parent
    if (folder.is_symlink() or (folder/directory).is_symlink() or
            {p.relative_to(folder).as_posix() for p in folder.rglob("*")} != {*files, directory.as_posix()}):
        raise ValueError("Unexpected video app project layout")
    for name, data in files.items():
        if read(folder/name, len(data)) != data:
            raise ValueError(f"Changed video app project file {name}")


def export(dest):
    export_files(dest, PBX, sources, verify)


def export_files(dest, pbx, source_files, verify_export):
    if dest.is_symlink() or dest.exists() or dest.resolve().is_relative_to(BOARD):
        raise ValueError("Choose a new directory outside the checkout")
    files = source_files()
    dest.mkdir(mode=0o700)
    (dest/pbx).parent.mkdir()
    for name, data in files.items():
        with (dest/name).open("xb") as stream:
            stream.write(data)
    verify_export(dest)


def sdk_imports(binary, frameworks):
    loads = run("xcrun", "otool", "-l", binary)
    if (run("xcrun", "lipo", "-archs", binary).strip() != "arm64" or "LC_CODE_SIGNATURE" in loads or
            re.findall(r"^\s*platform\s+(\S+)$", loads, re.M) != ["2"] or
            re.findall(r"^\s*minos\s+(\S+)$", loads, re.M) != ["27.0"]):
        raise ValueError("Expected an unsigned arm64 iPhoneOS 27.0 app")
    allowed = {"/usr/lib/libobjc.A.dylib", "/usr/lib/libSystem.B.dylib", "/usr/lib/libz.1.dylib",
               *(f"/System/Library/Frameworks/{name}.framework/{name}" for name in frameworks)}
    linked = run("xcrun", "otool", "-L", binary).splitlines()[1:]
    imports = run("xcrun", "nm", "-uj", binary).splitlines()
    if not linked or any(not line.split() or line.split()[0] not in allowed for line in linked):
        raise ValueError("Unexpected SDK framework")
    return imports


def audit(binary):
    imports = sdk_imports(binary, FRAMEWORKS)
    required = {"_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                "_OBJC_CLASS_$_AVAssetReader", "_OBJC_CLASS_$_AVAssetReaderTrackOutput",
                "_AVMediaTypeVideo", "_AVMediaTypeAudio", "_AVURLAssetReferenceRestrictionsKey",
                "_clock_gettime_nsec_np", "_open", "_read", "_CC_SHA256", "_crc32", "_CMSampleBufferGetImageBuffer",
                "_CMSampleBufferGetPresentationTimeStamp", "_CMSampleBufferGetDecodeTimeStamp",
                "_CMSampleBufferGetDuration", "_CVPixelBufferLockBaseAddress",
                "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferGetBytesPerRowOfPlane",
                "_CVPixelBufferUnlockBaseAddress", "_CGImageCreate"}
    if (not required.issubset(imports) or imports.count("_AVMediaTypeAudio") != 1
            or not any(x in imports for x in ("_fstat", "_fstat$INODE64"))):
        raise ValueError("Unexpected framework or missing system reader import")
    # AVMediaTypeAudio is used solely to reject any asset containing an audio track.
    imports.remove("_AVMediaTypeAudio")
    if re.search(r"AVPlayer|AVCapture|Audio|VideoToolbox|VTDecompression|IOSurface|Metal|_MTL|"
                 r"NSURLSession|_nw_|_connect$|_socket$|_write$|_fopen$|PHPhoto|UIImagePicker|"
                 r"_sysctl|_os_log|_NSLog|_avcodec_", "\n".join(imports), re.M):
        raise ValueError("Unexpected system reader imports")


def build(folder, temp):
    verify(folder)
    binary = temp/NAME
    run("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0", "-Wl,-no_adhoc_codesign",
        "-fobjc-arc", "-fblocks", "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
        *(folder/n for n in SOURCES), *LINK, "-o", binary)
    audit(binary)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, metavar="NEW_DIR")
    parser.add_argument("--link", action="store_true", help="also check a temporary unsigned arm64 SDK link")
    args = parser.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix="check27-system-hd-") as path:
            temp = Path(path)
            export(temp/"app")
            build(temp/"app", temp)
        print("Verified temporary unsigned arm64 link and system imports.")
    if args.project:
        export(args.project)
    elif not args.link:
        sources()
    print("Verified local inputs. No signing, installation or execution.")


if __name__ == "__main__":
    main()
