# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Test the one-choice export with its real fixed inputs and inert stand-ins for static libraries."""
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
MEDIA = runpy.run_path(str(APP/"media_build.py"))
HD = MEDIA["HD"]


class MediaExport(unittest.TestCase):
    def test_factories_only_on_copies(self):
        for name, controller in MEDIA["PAGES"].items():
            path = APP/f"Check27{name}.m"
            data = path.read_bytes()
            factory = MEDIA["factory"](name, data)
            anchor = b"@end\n\n@interface SceneDelegate"
            self.assertEqual(factory[:data.index(anchor)+4], data[:data.index(anchor)+4])
            self.assertIn(f"UIViewController *Check27Media{name}(void)".encode(), factory)
            self.assertIn(f"return [{controller} new];".encode(), factory)
            for text in (b"@interface SceneDelegate", b"@interface AppDelegate", b"int main("):
                self.assertNotIn(text, factory)
                self.assertEqual(data.count(text), 1)
            for bad in (factory, data+data, data.replace(anchor, b"?"), data.replace(b"int main(", b"?"),
                        data.replace(b"- (void)inactive {", b"?")):
                with self.assertRaises(ValueError):
                    MEDIA["factory"](name, bad)
            self.assertEqual(path.read_bytes(), data)

    def test_layer_needs_the_zero_track_check_and_rejects_playback(self):
        lines = ["_OBJC_CLASS_$_AVPlayer", "_OBJC_CLASS_$_AVPlayerItem", "_OBJC_CLASS_$_AVURLAsset",
                 "_open", "_read", "_fstat", "_AVURLAssetReferenceRestrictionsKey", "_AVMediaTypeVideo",
                 "_OBJC_CLASS_$_AVPlayerLayer", "_CVPixelBufferLockBaseAddress",
                 "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferUnlockBaseAddress",
                 "_crc32", "_AVMediaTypeAudio"]
        audit = MEDIA["audit_imports"]
        audit("\n".join(lines), layer=True)
        audit("\n".join([*lines, "_objc_msgSend$setAudiovisualBackgroundPlaybackPolicy:"]), layer=True)
        audit("_UIApplicationMain", layer=False)
        for index in range(len(lines)):
            with self.assertRaises(ValueError):
                audit("\n".join(lines[:index]+lines[index+1:]), layer=True)
        for bad in ("_OBJC_CLASS_$_AVCaptureSession", "_AVMediaTypeAudio", "_AudioQueueNewOutput",
                    "_objc_msgSend$setAudiovisualBackgroundPlaybackPolicy:other:",
                    "_OBJC_CLASS_$_AVAudioSession", "_CVPixelBufferCreate", "_NSURLSession",
                    "_socket", "_sysctl", "_IOSurfaceCreate", "_VTDecompressionSessionCreate",
                    "_objc_msgSend$play", "_objc_msgSend$playImmediatelyAtRate:", "_objc_msgSend$setRate:"):
            with self.assertRaises(ValueError, msg=bad):
                audit("\n".join([*lines, bad]), layer=True)
        for bad in ("_AVMediaTypeAudio", "_OBJC_CLASS_$_AVPlayer", "_OBJC_CLASS_$_NSURL", "_open", "_read"):
            with self.assertRaises(ValueError, msg=bad):
                audit(bad, layer=False)

    @unittest.skipUnless(sys.platform == "darwin", "uses plutil")
    def test_closed_export(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            deps = {"Support/"+n: n.encode() for n in
                    [*HD["HEADERS"], *HD["SEALED"], HD["LICENSE"], "FFmpeg.txt"]}
            with patch.dict(HD["sources"].__globals__, libraries=lambda temp, support: deps):
                files = MEDIA["sources"](root)
            self.assertEqual(len(files), 49)
            self.assertEqual({n for n in files if n.endswith(".m")}, set(MEDIA["SOURCES"]))
            self.assertEqual(set(n for n in files if n.endswith(".mp4")), set(MEDIA["MOVIES"]))
            self.assertNotIn("Check27HD.xcodeproj/project.pbxproj", files)
            self.assertNotIn("Check27.xcodeproj/project.pbxproj", files)
            old_layer = MEDIA["LAYER"]["sources"]()
            old_images = MEDIA["IMAGES"]["sources"]()
            for name in (*MEDIA["MOVIES"], "MovieFixtures.h", "Check27Layer.h", "PrivacyInfo.xcprivacy"):
                self.assertEqual(files[name], old_layer[name])
            for name in ("Check27Images.h", "AppImage69.h", "AppImageFixtures69.h"):
                self.assertEqual(files[name], old_images[name])
            tree = plistlib.loads(files[MEDIA["PBX"]])
            objects = tree["objects"]
            target, = (obj for obj in objects.values() if obj["isa"] == "PBXNativeTarget")
            self.assertEqual(target["name"], "Check27Media")
            def paths(isa):
                phase, = (obj for obj in objects.values() if obj["isa"] == isa)
                return [objects[objects[k]["fileRef"]]["path"] for k in phase["files"]]
            self.assertEqual(set(paths("PBXSourcesBuildPhase")), set(MEDIA["SOURCES"]))
            self.assertEqual(paths("PBXResourcesBuildPhase"),
                             ["PrivacyInfo.xcprivacy", "Support/FFmpeg.txt", "Support/COPYING.LGPLv2.1",
                              *MEDIA["MOVIES"]])
            for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
                settings = objects[key]["buildSettings"]
                self.assertEqual(settings["ARCHS"], "arm64")
                self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Media")
                self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"],
                                 ["$(inherited)", "CHECK27_MEDIA=1", "CHECK27_PREVIEW_HD=1"])
                self.assertNotIn("CODE_SIGN_ENTITLEMENTS", settings)
                self.assertNotIn("DEVELOPMENT_TEAM", settings)
                self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *MEDIA["LINK"]])
            dest = root/"media"
            with self.assertRaises(ValueError):
                MEDIA["export"](dest, {**files, "../Other.m": b"?"})
            MEDIA["export"](dest, files)
            with self.assertRaises(ValueError):
                MEDIA["export"](dest, files)
            damaged = dict(files)
            privacy = plistlib.loads(files["PrivacyInfo.xcprivacy"])
            privacy["NSPrivacyAccessedAPITypes"].pop()
            damaged["PrivacyInfo.xcprivacy"] = plistlib.dumps(privacy)
            with self.assertRaisesRegex(ValueError, "privacy"):
                MEDIA["export"](root/"missing-reason", damaged)
            ref, = [v for v in objects.values() if v.get("path") == MEDIA["MOVIES"][0]]
            ref["sourceTree"] = "SOURCE_ROOT"
            with self.assertRaisesRegex(ValueError, "resource"):
                MEDIA["export"](root/"redirect", {**files, MEDIA["PBX"]: plistlib.dumps(tree)})
            for name in (*MEDIA["MOVIES"], "PreviewHD.m", "Check27Images.m", "Check27Layer.m",
                         "Check27Media.m", "Support/HDClips.h", "PrivacyInfo.xcprivacy"):
                (dest/name).write_bytes(b"?")
                with self.assertRaises(ValueError, msg=name):
                    MEDIA["verify"](dest, files)
                (dest/name).write_bytes(files[name])
            (dest/"other.mp4").touch()
            with self.assertRaises(ValueError):
                MEDIA["verify"](dest, files)


if __name__ == "__main__":
    unittest.main()
