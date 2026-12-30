# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Single-window video target. Use real resources and inert archives for structural tests."""
from pathlib import Path
import plistlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
HUB = runpy.run_path(str(APP / "hub_build.py"))
HD = HUB["HD"]
PAGE = ("Check27Delivery.m", "Check27SystemHD.m", "Check27HDPlay.m")


def inputs():
    # No cache, architecture or codec assumptions in the project-layout tests.
    stub = {"Support/" + key: key.encode() for key in
            (*HD["HEADERS"], *HD["SEALED"], HD["LICENSE"], "FFmpeg.txt")}
    with patch.dict(HD["sources"].__globals__, libraries=lambda *_: stub):
        return HUB["sources"](None)


class VideoProject117(unittest.TestCase):
    def test_local_sources_and_single_scene(self):
        files = inputs()
        self.assertEqual(len(files), 57)
        self.assertEqual(set(files), HUB["EXPECTED"])
        self.assertEqual(set(HUB["SOURCES"]), {*PAGE, "VideoMenu117.m", "VideoHub117.m",
                         "HD97Reader.m", "HD97VT.m", "HD97Pixel.m", "SystemHD82.m", "PreviewHD.m"})
        system = HUB["SYSTEM"]["sources"]()
        self.assertEqual(len(HUB["MOVIES"]), 4)
        self.assertEqual({n for n in files if n.endswith(".mp4")}, set(HUB["MOVIES"]))
        for name in HUB["MOVIES"]:
            self.assertEqual(files[name], system[name])
        for name in HUB["SOURCES"]:
            self.assertEqual(files[name], (APP / name).read_bytes())
        self.assertEqual(files[HUB["PRIVACY"]], system[HUB["PRIVACY"]])
        info = plistlib.loads(files["Info.plist"])
        self.assertEqual(info["CFBundleDisplayName"], "视频自检")
        self.assertFalse(info["UIApplicationSceneManifest"]["UIApplicationSupportsMultipleScenes"])
        self.assertFalse(any(k.endswith("UsageDescription") or k in {
            "UIBackgroundModes", "CFBundleURLTypes", "UIFileSharingEnabled", "NSAppTransportSecurity"
        } for k in info))
        self.assertEqual(HUB["DEFINES"], ("CHECK27_VIDEO_HUB=1", "CHECK27_PREVIEW_HD=1", "CHECK27_HD_PLAY=1"))

    def test_build_phases_and_settings(self):
        files = inputs()
        tree = plistlib.loads(files[HUB["PBX"]])
        objects = tree["objects"]
        target, = [objects[k] for k in objects[tree["rootObject"]]["targets"]]
        self.assertEqual(target["name"], "Check27Video")
        self.assertFalse(target["dependencies"] or target["buildRules"])
        self.assertEqual(len(target["buildPhases"]), 3)
        phases = {objects[k]["isa"]: objects[k]["files"] for k in target["buildPhases"]}
        for phase, expected in (("PBXSourcesBuildPhase", HUB["SOURCES"]),
                                ("PBXResourcesBuildPhase", HUB["RESOURCES"]),
                                ("PBXFrameworksBuildPhase", ())):
            paths = [objects[objects[k]["fileRef"]]["path"] for k in phases[phase]]
            self.assertEqual(paths, list(expected))
            self.assertEqual(len(paths), len(set(paths)))
        self.assertIn("Support/COPYING.LGPLv2.1", HUB["RESOURCES"])
        self.assertIn("Support/FFmpeg.txt", HUB["RESOURCES"])
        cfg = [objects[k] for k in objects[target["buildConfigurationList"]]["buildConfigurations"]]
        self.assertEqual({c["name"] for c in cfg}, {"Debug", "Release"})
        for item in cfg:
            settings = item["buildSettings"]
            self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"], ["$(inherited)", *HUB["DEFINES"]])
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Video")
            self.assertIn("-fobjc-arc-exceptions", settings["OTHER_CFLAGS"])
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *HUB["LINK"]])
            self.assertEqual(settings["ARCHS"], "arm64")
            self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
            self.assertFalse({"DEVELOPMENT_TEAM", "CODE_SIGN_IDENTITY", "CODE_SIGN_ENTITLEMENTS"} & settings.keys())
            for k in ("LIBRARY_SEARCH_PATHS", "HEADER_SEARCH_PATHS"):
                self.assertEqual(settings[k], ['"$(SRCROOT)/Support"'])

    def test_reject_shared_resource_or_privacy_conflict(self):
        delivery = HUB["DELIVERY"]
        for key in (delivery["MOVIE"], "HDMedia82.h", HUB["PRIVACY"]):
            source = delivery["sources"]()
            source[key] = b"incorrect"
            with self.subTest(key=key), patch.dict(delivery, sources=lambda: source):
                with self.assertRaises(ValueError):
                    inputs()

    def test_export_and_tamper(self):
        files = inputs()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Video"
            HUB["export"](path, files)
            HUB["verify"](path, files)
            with self.assertRaises(ValueError):
                HUB["export"](path, files)
            for entry in ("VideoHub117.h", HUB["PBX"], HUB["MOVIES"][1], "Support/libavcodec.a"):
                target = path / entry
                original = target.read_bytes()
                target.write_bytes(original + b"x")
                with self.assertRaises(ValueError):
                    HUB["verify"](path, files)
                target.unlink()
                with self.assertRaises(ValueError):
                    HUB["verify"](path, files)
                backup = Path(tmp) / "copy"
                backup.write_bytes(original)
                target.symlink_to(backup)
                with self.assertRaises(ValueError):
                    HUB["verify"](path, files)
                target.unlink()
                backup.replace(target)
            HUB["verify"](path, files)
            (path / "surplus").mkdir()
            with self.assertRaises(ValueError):
                HUB["verify"](path, files)

    def test_unsigned_product_resources_and_metadata(self):
        files = inputs()
        check = HUB["verify_unsigned_app"]
        calls = []
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                check.__globals__, audit=lambda binary, *, xcode: calls.append((binary, xcode))):
            app = Path(tmp) / "Check27Video.app"
            app.mkdir()
            for k in HUB["RESOURCES"]:
                (app / Path(k).name).write_bytes(files[k])
            (app / "PkgInfo").write_bytes(b"APPL????")
            binary = app / "Check27Video"
            binary.write_bytes(b"mock")
            info = plistlib.loads(files["Info.plist"])
            info.update(CFBundleExecutable="Check27Video", CFBundleName="Check27Video",
                        CFBundleIdentifier="org.example.TB321FU.Check27.Video",
                        UIDeviceFamily=[2], UIRequiredDeviceCapabilities=["arm64"],
                        MinimumOSVersion="27.0", CFBundleSupportedPlatforms=["iPhoneOS"],
                        DTPlatformName="iphoneos")
            metadata = app / "Info.plist"
            metadata.write_bytes(plistlib.dumps(info))
            check(app, files)
            for update in ({"UIBackgroundModes": ["audio"]}, {"MinimumOSVersion": "26.0"},
                           {"UIDeviceFamily": [1, 2]}, {"CFBundleIdentifier": "other"},
                           {"NSMicrophoneUsageDescription": "extra"}):
                metadata.write_bytes(plistlib.dumps({**info, **update}))
                with self.subTest(update=update), self.assertRaises(ValueError):
                    check(app, files)
            metadata.write_bytes(plistlib.dumps(info))
            movie = app / HUB["MOVIES"][0]
            movie.write_bytes(files[HUB["MOVIES"][1]])
            with self.assertRaises(ValueError):
                check(app, files)
            movie.write_bytes(files[movie.name])
            (app / "embedded.mobileprovision").write_bytes(b"unexpected")
            with self.assertRaises(ValueError):
                check(app, files)
            self.assertEqual(calls, [(binary, True)])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"),
                         "Requires the iPhoneOS SDK")
    def test_hub_and_three_controllers_compile_for_ipad(self):
        # This lightweight check covers the optional UIKit paths. The full
        # arm64 link and two Xcode device builds are separate offline gates.
        subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
                        "-fsyntax-only", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks", "-fno-modules",
                        "-Os", "-Wall", "-Wextra", "-Werror", *("-D" + k for k in HUB["DEFINES"]),
                        *(APP / name for name in ("VideoHub117.m", "VideoMenu117.m", *PAGE))], check=True)


if __name__ == "__main__":
    unittest.main()
