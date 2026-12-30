# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the two local player assets, Xcode metadata, export and mocked SDK audit."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP / "player_build.py"))
PBX = "Check27Player.xcodeproj/project.pbxproj"
SOURCES = ("Check27Player.m", "PlayerSample128.m")
HEADERS = ("PlayerSample128.h", "PlayerClock128.h", "HDMedia82.h")
CLIPS = {
    "tb321fu-av27-264-9bed7293171efea7.mp4": (116251, "9bed7293171efea720514a0499ac910b85ffe62d65f123c9b79911754f265bf3"),
    "tb321fu-av27-265-0be1a3eda669e1e8.mp4": (92580, "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f"),
}


class PlayerExport(unittest.TestCase):
    def test_pinned_resources_project_and_privacy(self):
        files = TOOL["sources"]()
        self.assertEqual(set(files), {*SOURCES, *HEADERS, *CLIPS, PBX, "Info.plist", "PrivacyInfo.xcprivacy"})
        for name in (*SOURCES, *HEADERS):
            self.assertEqual(files[name], (APP / name).read_bytes())
        for name, expected in CLIPS.items():
            self.assertEqual((len(files[name]), sha256(files[name]).hexdigest()), expected)
            self.assertIn(name.encode(), files["HDMedia82.h"])
        self.assertEqual(sha256(files["HDMedia82.h"]).hexdigest(), TOOL["SYSTEM"]["TABLE_SHA"])
        info = plistlib.loads(files["Info.plist"])
        self.assertEqual(info["CFBundleDisplayName"], "系统播放检查")
        self.assertFalse(any(k.endswith("UsageDescription") or k in ("UIBackgroundModes", "CFBundleURLTypes")
                             for k in info))
        scene = info["UIApplicationSceneManifest"]
        self.assertIs(scene["UIApplicationSupportsMultipleScenes"], False)
        config, = scene["UISceneConfigurations"]["UIWindowSceneSessionRoleApplication"]
        self.assertEqual(config["UISceneDelegateClassName"], "SceneDelegate")
        privacy = plistlib.loads(files["PrivacyInfo.xcprivacy"])
        self.assertIs(privacy["NSPrivacyTracking"], False)
        self.assertEqual(privacy["NSPrivacyCollectedDataTypes"], [])
        self.assertEqual(privacy["NSPrivacyAccessedAPITypes"], [
            dict(NSPrivacyAccessedAPIType="NSPrivacyAccessedAPICategory"+kind, NSPrivacyAccessedAPITypeReasons=[reason])
            for kind, reason in (("SystemBootTime", "35F9.1"), ("FileTimestamp", "C617.1"))])

        proj = plistlib.loads(files[PBX])
        obj = proj["objects"]
        root = obj[proj["rootObject"]]
        target, = (obj[k] for k in root["targets"])
        self.assertEqual(target["name"], "Check27Player")
        self.assertEqual(obj[target["productReference"]]["path"], "Check27Player.app")
        self.assertFalse(target["dependencies"] or target["buildRules"])
        phases = [obj[k] for k in target["buildPhases"]]
        self.assertEqual({p["isa"]: tuple(obj[obj[k]["fileRef"]]["path"] for k in p["files"]) for p in phases}, {
            "PBXSourcesBuildPhase": SOURCES, "PBXResourcesBuildPhase": ("PrivacyInfo.xcprivacy", *CLIPS),
            "PBXFrameworksBuildPhase": ()})
        self.assertCountEqual(TOOL["FRAMEWORKS"], ("UIKit", "Foundation", "QuartzCore", "AVFoundation",
                                                  "CoreMedia", "CoreVideo", "CoreGraphics", "CoreFoundation"))
        self.assertEqual(TOOL["LINK"][-1], "-lz")
        for owner in (root, target):
            configs = [obj[k] for k in obj[owner["buildConfigurationList"]]["buildConfigurations"]]
            self.assertCountEqual([c["name"] for c in configs], ["Debug", "Release"])
            for config in configs:
                settings = config["buildSettings"]
                self.assertFalse({"CODE_SIGN_ENTITLEMENTS","DEVELOPMENT_TEAM","CODE_SIGN_IDENTITY"} & settings.keys())
                if owner is root:
                    self.assertEqual(settings["IPHONEOS_DEPLOYMENT_TARGET"], "27.0")
                    self.assertEqual(settings["SDKROOT"], "iphoneos")
                else:
                    self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Player")
                    self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *TOOL["LINK"]])
                    self.assertEqual(settings["OTHER_CFLAGS"], ["$(inherited)", "-fblocks", "-fobjc-arc-exceptions"])
                    self.assertEqual(settings["ARCHS"], "arm64")
                    self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
                    self.assertEqual(settings["TARGETED_DEVICE_FAMILY"], "2")

    def test_export_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "player"
            TOOL["export"](dest)
            TOOL["verify"](dest)
            with self.assertRaises(ValueError):
                TOOL["export"](dest)
            header = dest / HEADERS[1]
            content = header.read_bytes()
            header.unlink()
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)
            header.symlink_to(APP / HEADERS[1])
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)
            header.unlink()
            header.write_bytes(content)
            for name in (PBX, SOURCES[0], "Info.plist", *CLIPS):
                f = dest / name
                data = f.read_bytes()
                f.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                with self.assertRaises(ValueError):
                    TOOL["verify"](dest)
                f.write_bytes(data)
            TOOL["verify"](dest)
            (dest / "extra.mp4").write_bytes(b"")
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)

    def test_settings_require_explicit_safe_values(self):
        check = TOOL["check_settings"]
        good = (b"player.muted = YES; player.volume = 0; player.allowsExternalPlayback = NO;\n"
                b"player.audiovisualBackgroundPlaybackPolicy = AVPlayerAudiovisualBackgroundPlaybackPolicyPauses;")
        check(good + b"\nif (player.volume == 0) {}")
        for assignment in good.split(b";")[:-1]:
            assignment = assignment.strip()
            for hidden in (b"/*" + assignment + b"*/", b'@"' + assignment + b';"'):
                with self.assertRaises(ValueError):
                    check(good.replace(assignment, hidden))
        for unsafe in (b"player.volume = 1;", b"player.muted = NO;", b"_player.allowsExternalPlayback = YES;",
                       b"player.audiovisualBackgroundPlaybackPolicy = 0;", b"[player setMuted:NO];"):
            with self.assertRaises(ValueError):
                check(good + unsafe)

    def test_cli_uses_only_requested_actions(self):
        main = TOOL["main"]
        for args in ([], ["--project", "new"], ["--link"], ["--project", "new", "--link"]):
            sources, export, build = Mock(), Mock(), Mock()
            with patch.object(sys, "argv", ["player_build.py", *args]), redirect_stdout(StringIO()), patch.dict(
                    main.__globals__, sources=sources, export=export, build=build):
                main()
            self.assertEqual(sources.call_count, int(not args))
            self.assertEqual(export.call_count, int("--project" in args) + int("--link" in args))
            self.assertEqual(build.call_count, int("--link" in args))
            if "--project" in args:
                export.assert_called_with(Path("new"))

    def test_unsigned_link_arguments_only(self):
        build = TOOL["build"]
        verify, run, audit = Mock(), Mock(), Mock()
        app, temp = Path("mock/app"), Path("mock")
        with patch.dict(TOOL["SYSTEM"], run=run), patch.dict(build.__globals__, verify=verify, audit=audit):
            binary = build(app, temp)
        verify.assert_called_once_with(app)
        audit.assert_called_once_with(binary)
        run.assert_called_once()
        args = run.call_args.args
        self.assertEqual(args[:6], ("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0"))
        self.assertIn("-Wl,-no_adhoc_codesign", args)
        self.assertIn("-fobjc-arc-exceptions", args)
        self.assertEqual(args[args.index(app/SOURCES[0]):],
                         (*(app/n for n in SOURCES), *TOOL["LINK"], "-o", temp/"Check27Player"))

    def test_mock_sdk_imports_and_selectors(self):
        required = ["_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                    "_OBJC_CLASS_$_AVPlayer", "_OBJC_CLASS_$_AVPlayerItem", "_OBJC_CLASS_$_AVPlayerLayer",
                    "_AVMediaTypeVideo", "_AVMediaTypeAudio", "_AVURLAssetReferenceRestrictionsKey",
                    "_open", "_read", "_fstat", "_CC_SHA256", "_crc32", "_CVPixelBufferLockBaseAddress",
                    "_CVPixelBufferUnlockBaseAddress", "_CVPixelBufferGetBaseAddressOfPlane",
                    "_CVPixelBufferGetBytesPerRowOfPlane"]
        selectors = [b"setMuted:", b"setVolume:", b"setAllowsExternalPlayback:",
                     b"setAudiovisualBackgroundPlaybackPolicy:", b"play", b"pause", b"copyDisplayedPixelBuffer"]
        audit = TOOL["audit"]
        sdk = TOOL["SYSTEM"]["sdk_imports"]
        binary = Mock()
        def check(imports, methods):
            binary.read_bytes.return_value = b"\0".join([*methods, b""])
            with patch.dict(sdk.__globals__, run=lambda *args: {
                    "-l":"platform 2\nminos 27.0", "-archs":"arm64", "-uj":"\n".join(imports),
                    "-L":"mock:\n/usr/lib/libSystem.B.dylib"}[args[-2]]):
                audit(binary)
        check(required, selectors)
        check([s if s != "_fstat" else "_fstat$INODE64" for s in required], selectors)
        for symbol in required:
            with self.assertRaises(ValueError):
                check([s for s in required if s != symbol], selectors)
        for symbol in ("_AVMediaTypeAudio", "_OBJC_CLASS_$_AVAudioSession", "_OBJC_CLASS_$_AVCaptureSession",
                       "_OBJC_CLASS_$_AVPlayerItemVideoOutput", "_VTSessionCopyProperty", "_socket", "_write"):
            with self.assertRaises(ValueError):
                check(required+[symbol], selectors)
        for selector in selectors:
            with self.assertRaises(ValueError):
                check(required, [s for s in selectors if s != selector])
        for extra in (b"setRate:", b"playImmediatelyAtRate:"):
            with self.assertRaises(ValueError):
                check(required, selectors+[extra])


if __name__ == "__main__":
    unittest.main()
