# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the closed HEVC foreground project without signing, installing or opening it."""
from hashlib import sha256
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP / "delivery_build.py"))
NAME = "Check27Delivery"
PBX = NAME + ".xcodeproj/project.pbxproj"
MOVIE = "tb321fu-av27-265-0be1a3eda669e1e8.mp4"
SOURCES = ("Check27Delivery.m", "HD97Reader.m", "HD97VT.m", "HD97Pixel.m")


class DeliveryBuild(unittest.TestCase):
    def test_only_the_second_reference(self):
        files = TOOL["sources"]()
        self.assertEqual(set(files), {PBX, *SOURCES, "HDMedia82.h", "HD97.h", "PrivacyInfo.xcprivacy",
                                      "Info.plist", MOVIE})
        self.assertEqual(len(files[MOVIE]), 92580)
        self.assertEqual(sha256(files[MOVIE]).hexdigest(),
                         "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f")
        for source in (*SOURCES, "HDMedia82.h", "HD97.h"):
            self.assertEqual(files[source], (APP / source).read_bytes())
        self.assertIn(b"0x848353e4u", files["HDMedia82.h"])
        self.assertEqual(files, TOOL["sources"]())

    def test_bundle_settings_and_phases(self):
        tree = plistlib.loads(TOOL["sources"]()[PBX])
        obj = tree["objects"]
        project = obj[tree["rootObject"]]
        target, = [obj[k] for k in project["targets"]]
        self.assertEqual(target["name"], NAME)
        self.assertEqual(obj[target["productReference"]]["path"], NAME+".app")
        phases = [obj[k] for k in target["buildPhases"]]
        self.assertEqual(len(phases), 3)
        actual = {phase["isa"]:tuple(obj[obj[i]["fileRef"]]["path"] for i in phase["files"])
                  for phase in phases}
        self.assertEqual(actual, {"PBXSourcesBuildPhase":SOURCES,
                                  "PBXResourcesBuildPhase":("PrivacyInfo.xcprivacy", MOVIE),
                                  "PBXFrameworksBuildPhase":()})
        for k in obj[target["buildConfigurationList"]]["buildConfigurations"]:
            settings = obj[k]["buildSettings"]
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Delivery")
            self.assertEqual(settings["OTHER_CFLAGS"], ["$(inherited)", "-fblocks", "-fobjc-arc-exceptions"])
            self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
            self.assertEqual(settings["TARGETED_DEVICE_FAMILY"], "2")
            self.assertEqual(settings["ARCHS"], "arm64")
            self.assertEqual(settings["ALWAYS_SEARCH_USER_PATHS"], "NO")
            self.assertFalse({"DEVELOPMENT_TEAM","CODE_SIGN_ENTITLEMENTS","CODE_SIGN_IDENTITY"} & settings.keys())
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *TOOL["LINK"]])
            self.assertEqual(set(TOOL["FRAMEWORKS"]), {"Foundation","UIKit","CoreFoundation","CoreGraphics",
                             "AVFoundation","CoreMedia","CoreVideo","QuartzCore","VideoToolbox"})

    def test_scene_and_privacy(self):
        files = TOOL["sources"]()
        info = plistlib.loads(files["Info.plist"])
        scene = info["UIApplicationSceneManifest"]
        self.assertEqual(info["CFBundleDisplayName"], "首帧核验")
        self.assertIs(scene["UIApplicationSupportsMultipleScenes"], False)
        self.assertFalse(any(k.endswith("UsageDescription") or k in ("UIBackgroundModes", "CFBundleURLTypes")
                             for k in info))
        privacy = plistlib.loads(files["PrivacyInfo.xcprivacy"])
        self.assertIs(privacy["NSPrivacyTracking"], False)
        self.assertEqual(privacy["NSPrivacyCollectedDataTypes"], [])
        self.assertEqual(privacy["NSPrivacyAccessedAPITypes"], [
            dict(NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategory"+category,
                 NSPrivacyAccessedAPITypeReasons=[reason])
            for category, reason in (("SystemBootTime", "35F9.1"), ("FileTimestamp", "C617.1"))])

    def test_export_refuses_modified_input_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "export"
            TOOL["export"](folder)
            TOOL["verify"](folder)
            with self.assertRaises(ValueError):
                TOOL["export"](folder)
            # Corrupt only the disposable export. Never touch packaged samples.
            original = (folder / MOVIE).read_bytes()
            (folder / MOVIE).write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            with self.assertRaises(ValueError):
                TOOL["verify"](folder)
            (folder / MOVIE).write_bytes(original)
            (folder / "other").mkdir()
            with self.assertRaises(ValueError):
                TOOL["verify"](folder)
            with patch.dict(TOOL["sources"].__globals__, MOVIE="different.mp4"), self.assertRaises(ValueError):
                TOOL["sources"]()

    def test_project_export_does_not_execute_or_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "local"
            with patch.object(sys, "argv", ["delivery_build.py", "--project", str(dest)]), patch.dict(
                    TOOL["main"].__globals__, build=lambda *_: self.fail("unexpected link")):
                TOOL["main"]()
            TOOL["verify"](dest)

    def test_optional_shared_pool_in_both_configs(self):
        plain = TOOL["sources"]()
        shared = TOOL["sources"](pool_shared=True)
        self.assertEqual(plain.keys(), shared.keys())
        self.assertEqual([k for k in plain if plain[k] != shared[k]], [PBX])
        original, project = (plistlib.loads(files[PBX]) for files in (plain, shared))
        objects = project["objects"]
        target, = (objects[k] for k in objects[project["rootObject"]]["targets"])
        configs = objects[target["buildConfigurationList"]]["buildConfigurations"]
        self.assertCountEqual([objects[key]["name"] for key in configs], ["Debug", "Release"])
        for key in configs:
            flags = objects[key]["buildSettings"]["OTHER_CFLAGS"]
            self.assertEqual(flags.pop(), "-DCHECK27_DELIVERY_SHARED120=1")
            self.assertFalse(any("CHECK27_DELIVERY_SHARED120" in word for word in flags))
        self.assertEqual(original, project)
        self.assertEqual(TOOL["sources"](), plain)

    def test_cli_and_verifier_keep_pool_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            for shared in (False, True):
                dest = Path(tmp) / ("pool" if shared else "base")
                args = ["delivery_build.py", "--project", str(dest)]
                if shared:
                    args.append("--pool-shared")
                with patch.object(sys, "argv", args), patch.dict(
                        TOOL["main"].__globals__, build=lambda *a, **kw: self.fail("unexpected link")):
                    TOOL["main"]()
                TOOL["verify"](dest, pool_shared=shared)
                with self.assertRaises(ValueError):
                    TOOL["verify"](dest, pool_shared=not shared)

    def test_temporary_pool_link_selects_same_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            for shared in (False, True):
                root = Path(tmp)
                src = root / ("pool" if shared else "base")
                TOOL["export"](src, pool_shared=shared)
                commands, audit = [], []
                build = TOOL["build"]
                with patch.dict(TOOL["SYSTEM"], run=lambda *args: commands.append(args)), patch.dict(
                        build.__globals__, audit=lambda binary, **kw: audit.append((binary, kw))):
                    binary = build(src, root, pool_shared=shared)
                self.assertEqual(len(commands), 1)
                self.assertEqual(commands[0].count("-DCHECK27_DELIVERY_SHARED120=1"), int(shared))
                self.assertEqual(audit, [(binary, {"pool_shared": shared})])
                self.assertEqual(commands[0][-2:], ("-o", binary))

    def test_sdk_import_scope(self):
        required = ["_UIApplicationMain","_OBJC_CLASS_$_UIWindow","_OBJC_CLASS_$_AVURLAsset",
                    "_OBJC_CLASS_$_AVAssetReader","_OBJC_CLASS_$_AVAssetReaderTrackOutput",
                    "_OBJC_CLASS_$_AVSampleBufferDisplayLayer","_AVMediaTypeVideo","_AVMediaTypeAudio",
                    "_AVURLAssetReferenceRestrictionsKey","_clock_gettime_nsec_np","_open","_read",
                    "_CC_SHA256","_crc32","_CMSampleBufferGetImageBuffer",
                    "_CMSampleBufferCreateReadyWithImageBuffer","_CVPixelBufferLockBaseAddress",
                    "_CVPixelBufferUnlockBaseAddress","_CVPixelBufferGetBaseAddressOfPlane",
                    "_CVPixelBufferGetBytesPerRowOfPlane","_VTDecompressionSessionCreate",
                    "_VTDecompressionSessionDecodeFrameWithOutputHandler","_VTDecompressionSessionInvalidate",
                    "_VTSessionCopyProperty","_kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder","_fstat"]
        audit = TOOL["audit"]
        sdk = TOOL["SYSTEM"]["sdk_imports"]
        with patch.dict(sdk.__globals__, run=lambda *a: {
                "-l":"platform 2\nminos 27.0", "-archs":"arm64", "-uj":"\n".join(required),
                "-L":"mock:\n/usr/lib/libSystem.B.dylib"}[a[-2]]):
            audit("mock")
            for bad in ("_OBJC_CLASS_$_AVPlayer","_AVMediaTypeAudio","_OBJC_CLASS_$_AVAudioSession",
                        "_socket","_write","_VTCompressionSessionCreate","_MTLCreateSystemDefaultDevice"):
                required.append(bad)
                with self.assertRaises(ValueError):
                    audit("mock")
                required.pop()
            for i in range(len(required)):
                old = required.pop(i)
                with self.assertRaises(ValueError):
                    audit("mock")
                required.insert(i, old)
            pool = "_kVTDecompressionPropertyKey_PixelBufferPoolIsShared"
            with self.assertRaises(ValueError):
                audit("mock", pool_shared=True)
            required.append(pool)
            audit("mock", pool_shared=True)
            with self.assertRaises(ValueError):
                audit("mock")
            for extra in ("_kVTDecompressionPropertyKey_PixelBufferPool", "_VTSessionSetProperty",
                          "_AVMediaTypeAudio", "_NSURLSession", "_write"):
                required.append(extra)
                with self.assertRaises(ValueError):
                    audit("mock", pool_shared=True)
                required.pop()
            required.pop()


if __name__ == "__main__":
    unittest.main()
