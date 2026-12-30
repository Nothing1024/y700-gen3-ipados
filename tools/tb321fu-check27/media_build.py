#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One manual choice per launch. Export and link a separate, unsigned iPad project only."""
import argparse
from pathlib import Path
import plistlib
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
HD = runpy.run_path(str(HERE/"hd_build.py"))
LAYER = runpy.run_path(str(HERE/"layer_build.py"))
IMAGES = runpy.run_path(str(HERE/"image_build.py"))
run = HD["run"]
PBX = "Check27Media.xcodeproj/project.pbxproj"
MENU = "Check27Media.m"
PAGES = {"Layer": "LayerController", "HD": "HDController", "Images": "ImageController"}
EXTRA_SOURCES = (MENU, "Check27Layer.m", "Check27Images.m")
SOURCES = (*HD["SOURCES"], *EXTRA_SOURCES)
MOVIES = ("tb321fu-av27-264-01786fcb48bac490.mp4", "tb321fu-av27-265-9d83781d2f6a0236.mp4")
EXTRA = (*EXTRA_SOURCES, "Check27Layer.h", "MovieFixtures.h", *MOVIES,
         "Check27Images.h", "AppImage69.h", "AppImageFixtures69.h")
RESOURCES = (HD["PRIVACY"], "Support/FFmpeg.txt", "Support/"+HD["LICENSE"], *MOVIES)
FRAMEWORKS = (*HD["FRAMEWORKS"], "CoreMedia", "CoreVideo", "AVFoundation", "ImageIO")
LINK = ["-lavcodec", "-lavutil", "-lz", *(arg for f in FRAMEWORKS for arg in ("-framework", f))]
DEFINES = ("CHECK27_MEDIA=1", HD["DEFINE"])
SOFTWARE_HEADER = "HEICSoftware132.h"
SOFTWARE_DEFINE = "CHECK27_HEIC_SOFTWARE=1"


def definitions(heic_software):
    if type(heic_software) is not bool:
        raise ValueError("Invalid HEIC comparison selector")
    return (*DEFINES, SOFTWARE_DEFINE) if heic_software else DEFINES


def factory(name, source):
    """Keep each controller in its own translation unit, including its original static helpers."""
    controller = PAGES[name].encode()
    marker = b"@end\n\n@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>"
    body, match, tail = source.partition(marker)
    if (not match or marker in tail or source.count(b"@interface SceneDelegate") != 1
            or source.count(b"@interface AppDelegate") != 1 or source.count(b"int main(") != 1
            or b"@interface AppDelegate" not in tail or b"int main(" not in tail
            or body.count(b"@implementation "+controller+b" {") != 1
            or body.count(b"- (void)inactive {") != 1 or b"["+controller+b" new]" not in tail):
        raise ValueError(f"Review the standalone {name} entry point")
    return body + b"@end\n\n" + (
        "#if !CHECK27_MEDIA\n#error Expected the combined media target\n#endif\n"
        f"UIViewController *Check27Media{name}(void) {{ return [{PAGES[name]} new]; }}\n").encode()


def project(base, *, heic_software=False):
    """Extend the already restricted HD target, retaining its two required FFmpeg notices."""
    flags = definitions(heic_software)
    tree = plistlib.loads(base)
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[key] for key in root["targets"])
    target["name"] = target["productName"] = "Check27Media"
    objects[target["productReference"]]["path"] = "Check27Media.app"
    phases = {objects[key]["isa"]: objects[key] for key in target["buildPhases"]}
    group = objects[root["mainGroup"]]["children"]
    for i, name in enumerate((*EXTRA, SOFTWARE_HEADER) if heic_software else EXTRA):
        ref, build = (f"F9{n:022X}" for n in (i*2, i*2+1))
        if ref in objects or build in objects:
            raise ValueError("Media project identifier collision")
        kind = {".m": "sourcecode.c.objc", ".h": "sourcecode.c.h", ".mp4": "file"}[Path(name).suffix]
        objects[ref] = dict(isa="PBXFileReference", path=name, sourceTree="<group>", lastKnownFileType=kind)
        group.append(ref)
        if name in SOURCES or name in MOVIES:
            phase = "PBXSourcesBuildPhase" if name in SOURCES else "PBXResourcesBuildPhase"
            phases[phase]["files"].append(build)
            objects[build] = dict(isa="PBXBuildFile", fileRef=ref)
    expected = {"PBXSourcesBuildPhase": SOURCES, "PBXResourcesBuildPhase": RESOURCES,
                "PBXFrameworksBuildPhase": ()}
    if (len(target["buildPhases"]) != 3 or set(phases) != set(expected) or
            target["buildRules"] or target["dependencies"]):
        raise ValueError("Unexpected media target")
    for phase, names in expected.items():
        if tuple(objects[objects[k]["fileRef"]]["path"] for k in phases[phase]["files"]) != names:
            raise ValueError(f"Unexpected {phase} inputs")
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        settings = objects[key]["buildSettings"]
        if (settings.get("ARCHS") != "arm64" or settings.get("SUPPORTED_PLATFORMS") != "iphoneos"
                or any(k in settings for k in ("CODE_SIGN_ENTITLEMENTS", "DEVELOPMENT_TEAM"))):
            raise ValueError("Unexpected settings in the HD base target")
        settings.update(PRODUCT_BUNDLE_IDENTIFIER="org.example.TB321FU.Check27.Media",
                        GCC_PREPROCESSOR_DEFINITIONS=["$(inherited)", *flags],
                        OTHER_LDFLAGS=["$(inherited)", *LINK])
    return plistlib.dumps(tree, sort_keys=False)


def sources(temp, support=None, *, heic_software=False):
    # Reuse all three input validators. Never edit or merge the on-disk projects.
    definitions(heic_software)
    layer, images = LAYER["sources"](), IMAGES["sources"]()
    if tuple(n for n in layer if n.endswith(".mp4")) != MOVIES:
        raise ValueError("Unexpected local motion clips")
    files = HD["sources"](temp, support)
    files[PBX] = project(files.pop(HD["PBX"]), heic_software=heic_software)
    if heic_software:
        files[SOFTWARE_HEADER] = HD["read"](HERE, SOFTWARE_HEADER)
    for name in EXTRA:
        files[name] = HD["read"](HERE, name) if name == MENU else (images[name] if name in images else layer[name])
    for kind in PAGES:
        path = f"Check27{kind}.m"
        files[path] = factory(kind, files[path])
    info = plistlib.loads(files["Info.plist"])
    if (info["UIApplicationSceneManifest"]["UIApplicationSupportsMultipleScenes"] is not False
            or any(key.endswith("UsageDescription") or key == "UIBackgroundModes" for key in info)):
        raise ValueError("Expected the single foreground scene")
    info["CFBundleDisplayName"] = "媒体核验"
    files["Info.plist"] = plistlib.dumps(info, sort_keys=False)
    # The paused layer alone uses fstat on its verified bundle resources.
    files[HD["PRIVACY"]] = layer[HD["PRIVACY"]]
    return files


def verify(folder, files):
    HD["verify"](folder, files)
    reasons = [("SystemBootTime", "35F9.1"), ("FileTimestamp", "C617.1")]
    expected = [dict(NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategory"+category,
                     NSPrivacyAccessedAPITypeReasons=[reason]) for category, reason in reasons]
    privacy = plistlib.loads(files[HD["PRIVACY"]])
    if (privacy != dict(NSPrivacyTracking=False, NSPrivacyCollectedDataTypes=[], NSPrivacyAccessedAPITypes=expected)
            or privacy["NSPrivacyTracking"] is not False):
        raise ValueError("Unexpected media privacy declaration")
    tree = plistlib.loads(files[PBX])
    objects = tree["objects"]
    root = objects[tree["rootObject"]]
    target, = (objects[k] for k in root["targets"])
    group = objects[root["mainGroup"]]
    software = SOFTWARE_HEADER in files
    expected_flags = ["$(inherited)", *definitions(software)]
    refs = [k for k, v in objects.items() if v.get("path") == SOFTWARE_HEADER]
    if len(refs) != int(software) or any(
            objects[k]["buildSettings"].get("GCC_PREPROCESSOR_DEFINITIONS") != expected_flags
            for k in objects[target["buildConfigurationList"]]["buildConfigurations"]):
        raise ValueError("HEIC header and build settings disagree")
    if software:
        images = IMAGES["sources"]()
        if (files[SOFTWARE_HEADER] != HD["read"](HERE, SOFTWARE_HEADER)
                or tree != plistlib.loads(project(HD["project"](), heic_software=True))
                or files["Check27Images.m"] != factory("Images", images["Check27Images.m"])
                or any(files[n] != images[n] for n in ("Check27Images.h", *IMAGES["HEADERS"]))):
            raise ValueError("Unexpected HEIC comparison project")
    phase, = (objects[k] for k in target["buildPhases"] if objects[k]["isa"] == "PBXResourcesBuildPhase")
    if (group.get("path") or group["sourceTree"] != "<group>" or str(phase["buildActionMask"]) != "2147483647"
            or str(phase["runOnlyForDeploymentPostprocessing"]) != "0"):
        raise ValueError("Unexpected resource group")
    for key, name in zip(phase["files"], RESOURCES, strict=True):
        item = objects[key]
        ref = item["fileRef"]
        kind = "text.xml" if name == HD["PRIVACY"] else "file" if name in MOVIES else "text"
        if (item != dict(isa="PBXBuildFile", fileRef=ref) or group["children"].count(ref) != 1 or
                objects[ref] != dict(isa="PBXFileReference", path=name, sourceTree="<group>", lastKnownFileType=kind)):
            raise ValueError("Unexpected bundled resource")


def export(dest, files):
    allowed = {*EXTRA, *HD["SOURCES"], "PreviewHD.h", HD["PRIVACY"], "Info.plist", PBX,
               *("Support/"+n for n in (*HD["HEADERS"], *HD["SEALED"], "HDClips.h", HD["LICENSE"], "FFmpeg.txt"))}
    if SOFTWARE_HEADER in files:
        allowed.add(SOFTWARE_HEADER)
    if set(files) != allowed:
        raise ValueError("Unexpected media export contents")
    if (dest.is_symlink() or dest.exists() or dest.resolve().is_relative_to(HD["BOARD"])
            or dest.resolve().is_relative_to(HD["PREVIEW"]["LAB"].resolve())):
        raise ValueError("Choose a new directory outside the repository and decoder lab")
    dest.mkdir(mode=0o700)
    for name, data in files.items():
        path = dest/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
    verify(dest, files)


def audit_imports(imports, *, layer):
    # The paused player checks for zero audio tracks and explicitly pauses
    # on backgrounding. Object files may expose the Objective-C setter stub.
    if layer:
        if imports.splitlines().count("_AVMediaTypeAudio") != 1:
            raise ValueError("Missing the zero audio track check")
        imports = re.sub(r"^(_AVMediaTypeAudio|_objc_msgSend\$setAudiovisualBackgroundPlaybackPolicy:)$",
                         "", imports, flags=re.M)
    if re.search(r"IOSurface|PixelBuffer(Create|Pool)|VideoToolbox|VTDecompression|Audio|NSURLSession|"
                 r"_nw_|_socket$|_connect$|_sysctl|_os_log|_NSLog|PHPhoto|UIImagePicker|"
                 r"_objc_msgSend\$(play|playImmediatelyAtRate:|setRate:)$", imports, re.M):
        raise ValueError("Unexpected media imports")
    if layer:
        if (set(re.findall(r"_OBJC_CLASS_\$_(AV\w+)", imports)) !=
                {"AVPlayer", "AVPlayerLayer", "AVPlayerItem", "AVURLAsset"} or
                not {"_open", "_read", "_fstat", "_AVURLAssetReferenceRestrictionsKey", "_AVMediaTypeVideo",
                     "_CVPixelBufferLockBaseAddress", "_CVPixelBufferGetBaseAddressOfPlane",
                     "_CVPixelBufferUnlockBaseAddress", "_crc32"}.issubset(imports.splitlines())):
            raise ValueError("Unexpected paused layer dependencies")
    elif re.search(r"AVPlayer|AVURLAsset|CVPixelBuffer|NSURL|^_(open|fstat|read)$", imports, re.M):
        raise ValueError("Only the paused layer can open local movies")


def audit(binary):
    HD["PREVIEW"]["audit_arm64"](binary, host=False)
    allowed = {"/usr/lib/libz.1.dylib", "/usr/lib/libobjc.A.dylib", "/usr/lib/libSystem.B.dylib",
               *(f"/System/Library/Frameworks/{name}.framework/{name}" for name in FRAMEWORKS)}
    linked = run(["xcrun", "otool", "-L", binary]).splitlines()[1:]
    imports = run(["xcrun", "nm", "-uj", binary])
    symbols = run(["xcrun", "nm", "-gj", binary]).splitlines()
    audit_imports(imports, layer=True)
    needs = {"_UIApplicationMain", "_CACurrentMediaTime", "_CGImageCreate", "_CGImageSourceCreateImageAtIndex",
             "_CGContextDrawImage", "_kCGImageSourceShouldCache", "_kCGImageSourceShouldCacheImmediately"}
    entry = {"_main", "_OBJC_CLASS_$_SceneDelegate", "_OBJC_CLASS_$_AppDelegate", "_RunPreviewHDUntil",
             "_avcodec_send_packet", "_avcodec_receive_frame", *("_Check27Media"+name for name in PAGES)}
    if (not linked or any(line.split()[0] not in allowed for line in linked)
            or not needs.issubset(imports.splitlines()) or any(symbols.count(key) != 1 for key in entry)):
        raise ValueError("Unexpected media dependencies or missing entry points")
    body = binary.read_bytes()
    if not all(k in body for k in (b"copyDisplayedPixelBuffer\0", b"setMuted:\0", b"setVolume:\0", b"pause\0",
                                    b"setAllowsExternalPlayback:\0", b"setAudiovisualBackgroundPlaybackPolicy:\0",
                                    b"seekToTime:toleranceBefore:toleranceAfter:completionHandler:\0")):
        raise ValueError("Missing paused layer checks")


def build(folder, temp, files):
    verify(folder, files)
    folder, temp = folder.resolve(), temp.resolve()
    support = folder/"Support"
    clang = ["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0"]
    software = SOFTWARE_HEADER in files
    objects = []
    for name in SOURCES:
        obj = temp/(name+".o")
        run([*clang, "-fobjc-arc", "-fblocks", "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
             *("-D"+flag for flag in definitions(software)), "-I", support, "-c", folder/name, "-o", obj])
        imports = run(["xcrun", "nm", "-uj", obj])
        audit_imports(imports, layer=name == "Check27Layer.m")
        if name == "Check27Images.m":
            markers = {"_CC_SHA256", "_avcodec_send_packet", "_avcodec_receive_frame"}
            if markers.intersection(imports.splitlines()) != (markers if software else set()):
                raise ValueError("Unexpected HEIC comparison imports")
        objects.append(obj)
    binary = temp/"Check27Media"
    run([*clang, "-Wl,-no_adhoc_codesign", "-Wl,-dead_strip", "-L", support, *objects, *LINK, "-o", binary])
    audit(binary)
    return binary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--support", type=Path, help="Reuse the pinned HD arm64 iOS NEON Support directory")
    parser.add_argument("--project", metavar="NEW_DIR", type=Path)
    parser.add_argument("--heic-software", action="store_true", help="Offer one manual software comparison on the image page")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="check27-media-") as temp:
        scratch = Path(temp)
        files = sources(scratch, args.support, heic_software=args.heic_software)
        export(scratch/"app", files)
        build(scratch/"app", scratch, files)
        if args.project:
            export(args.project, files)
    print("Verified the three manual pages and unsigned arm64 link. No installation or execution.")
