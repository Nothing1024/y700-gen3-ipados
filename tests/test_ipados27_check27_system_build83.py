# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise only the local SystemHD project exporter and simulated linker inspection."""
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

BOARD = Path(__file__).resolve().parents[1]
APP = BOARD/"tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP/"system_hd_build.py"))
PBX = "Check27SystemHD.xcodeproj/project.pbxproj"
SOURCES = ["Check27SystemHD.m", "SystemHD82.m"]
HEADERS = ["SystemHD82.h", "HDMedia82.h"]


class SystemHDExport(unittest.TestCase):
    def test_fixed_movies_and_decoded_reference(self):
        files = TOOL["sources"]()
        expected, header = [], files["HDMedia82.h"].decode("ascii")
        for group in ("hd", "uhd"):
            root = BOARD/"tools/tb321fu-swdecode27"/group
            inv = json.loads((root/"inventory.json").read_bytes())
            checks = json.loads((root/"checks.json").read_bytes())
            for item, row in zip(inv["clips"], checks, strict=True):
                index = len(expected)
                name = item["file"]
                expected.append(name)
                self.assertEqual(files[name], (root/name).read_bytes())
                self.assertEqual((len(files[name]), sha256(files[name]).hexdigest()),
                                 (item["mp4Bytes"], item["mp4Sha256"]))
                self.assertIn(f'"{name}"', header)
                self.assertIn(f'"{item["mp4Sha256"]}"', header)
                self.assertEqual(item["pts"], item["dts"])
                self.assertEqual(item["pts"], [i*1000 for i in range(inv["count"])])
                self.assertEqual(item["duration"], [1000]*inv["count"])
                self.assertEqual(item["track"]["time_base"], "1/30000")
                fields = [item["codec"], inv["width"], inv["height"], inv["count"], item["mp4Bytes"],
                          item["nv12BytesPerFrame"], 30000, 1000]
                self.assertIn(", ".join(map(str, fields))+f", 0x{row['nvPrefix'][-1]:08x}u, HDMedia82CRC{index}", header)
                array = header.split(f"HDMedia82CRC{index}[{inv['count']}] = {{", 1)[1].split("};", 1)[0]
                self.assertEqual([int(s.strip()[:-1], 16) for s in array.split(",") if s.strip()], row["nv12"])
        self.assertEqual(expected, list(TOOL["MOVIES"]))
        self.assertEqual(len(expected), 4)
        self.assertEqual(set(files), {*SOURCES, *HEADERS, *expected, PBX, "PrivacyInfo.xcprivacy", "Info.plist"})

    def test_only_system_reader_and_five_bundle_resources(self):
        files = TOOL["sources"]()
        tree = plistlib.loads(files[PBX])
        objects = tree["objects"]
        root = objects[tree["rootObject"]]
        target, = (objects[key] for key in root["targets"])
        self.assertEqual(target["name"], "Check27SystemHD")
        self.assertEqual(objects[target["productReference"]]["path"], "Check27SystemHD.app")
        self.assertFalse(target["dependencies"] or target["buildRules"])
        phases = {objects[key]["isa"]:objects[key] for key in target["buildPhases"]}
        self.assertEqual(len(phases), 3)
        def paths(name):
            return [objects[objects[key]["fileRef"]]["path"] for key in phases[name]["files"]]
        self.assertEqual(paths("PBXSourcesBuildPhase"), SOURCES)
        self.assertEqual(paths("PBXResourcesBuildPhase"), ["PrivacyInfo.xcprivacy", *TOOL["MOVIES"]])
        self.assertEqual(paths("PBXFrameworksBuildPhase"), [])
        for value in (b"Gesture", b"libavcodec", b"libavutil", b"PreviewHD", b"Metal", b"VideoToolbox"):
            self.assertNotIn(value, files[PBX])
        for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
            settings = objects[key]["buildSettings"]
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *TOOL["LINK"]])
            self.assertIn("AVFoundation", settings["OTHER_LDFLAGS"])
            self.assertIn("-lz", settings["OTHER_LDFLAGS"])
            self.assertEqual(settings["CODE_SIGN_STYLE"], "Automatic")
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.SystemHD")
            self.assertEqual(settings["TARGETED_DEVICE_FAMILY"], "2")
            self.assertEqual(settings["ARCHS"], "arm64")
            self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
            self.assertFalse({"CODE_SIGN_ENTITLEMENTS", "DEVELOPMENT_TEAM", "CODE_SIGNING_ALLOWED",
                              "GCC_PREPROCESSOR_DEFINITIONS", "CODE_SIGN_IDENTITY"} & set(settings))

    def test_scene_and_privacy_declarations(self):
        files = TOOL["sources"]()
        info = plistlib.loads(files["Info.plist"])
        self.assertEqual(info["CFBundleDisplayName"], "系统视频核验")
        scene = info["UIApplicationSceneManifest"]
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

    def test_export_is_closed_and_refuses_overwrite_or_link(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)/"new"
            # Match the resolved checkout root even when TMPDIR is an alias.
            isolated = Path(td).resolve()/"isolated"
            isolated.mkdir()
            with patch.dict(TOOL["export"].__globals__, BOARD=isolated), self.assertRaises(ValueError):
                TOOL["export"](isolated/"child")
            self.assertEqual(list(isolated.iterdir()), [])
            TOOL["export"](dest)
            with self.assertRaises(ValueError):
                TOOL["export"](dest)
            for name in TOOL["sources"]():
                path = dest/name
                data = path.read_bytes()
                path.write_bytes(bytes([data[0]^1])+data[1:])
                with self.assertRaises(ValueError, msg=name):
                    TOOL["verify"](dest)
                path.write_bytes(data)
            (dest/"unexpected.mp4").touch()
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)
            (dest/"unexpected.mp4").unlink()
            selected = dest/TOOL["MOVIES"][0]
            selected.rename(Path(td)/"matching")
            selected.symlink_to(Path(td)/"matching")
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)

    def test_mismatch_rejected_even_before_export(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/TOOL["MOVIES"][0]
            _, _, length, digest = TOOL["FIXED"][0]
            for size in (length-1, length, length+1):
                path.write_bytes(bytes(size))
                with self.assertRaises(ValueError):
                    TOOL["read"](path, length, digest)
        template = TOOL["TEMPLATE"]
        base = plistlib.loads(template["sources"]()[template["PBX"]])
        objects = base["objects"]
        target, = (item for item in objects.values() if item["isa"] == "PBXNativeTarget")
        k = objects[target["buildConfigurationList"]]["buildConfigurations"][0]
        settings = objects[k]["buildSettings"]
        for key in ("CODE_SIGN_ENTITLEMENTS", "DEVELOPMENT_TEAM", "CODE_SIGN_IDENTITY", "OTHER_LDFLAGS",
                    "CODE_SIGNING_ALLOWED[sdk=iphoneos*]", "GCC_PREPROCESSOR_DEFINITIONS"):
            with patch.dict(settings, {key:"unexpected"}), self.assertRaises(ValueError):
                TOOL["project"](plistlib.dumps(base))
        with patch.dict(objects[k], baseConfigurationReference="outside"), self.assertRaises(ValueError):
            TOOL["project"](plistlib.dumps(base))

    def test_project_flag_never_compiles(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)/"local"
            args = ["system_hd_build.py", "--project", str(dest)]
            with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()), patch.dict(
                    TOOL["main"].__globals__, build=lambda *_: self.fail("unexpected link")):
                TOOL["main"]()
            TOOL["verify"](dest)

    def test_simulated_unsigned_link_and_no_playback(self):
        required = ["_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_AVURLAsset",
                    "_OBJC_CLASS_$_AVAssetReader", "_OBJC_CLASS_$_AVAssetReaderTrackOutput",
                    "_AVMediaTypeVideo", "_AVMediaTypeAudio", "_AVURLAssetReferenceRestrictionsKey",
                    "_clock_gettime_nsec_np", "_open", "_read", "_CC_SHA256", "_crc32", "_CMSampleBufferGetImageBuffer",
                    "_CMSampleBufferGetPresentationTimeStamp", "_CMSampleBufferGetDecodeTimeStamp",
                    "_CMSampleBufferGetDuration", "_CVPixelBufferLockBaseAddress",
                    "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferGetBytesPerRowOfPlane",
                    "_CVPixelBufferUnlockBaseAddress", "_CGImageCreate", "_fstat"]
        out = {"-archs":"arm64", "-l":"platform 2\nminos 27.0", "-L":"mock:\n/usr/lib/libSystem.B.dylib",
               "-uj":"\n".join(required)}
        audit = TOOL["audit"]
        with patch.dict(audit.__globals__, run=lambda *args: out[args[2]]):
            audit("mock")
            for flag, text in (("-archs", "arm64e"), ("-l", out["-l"]+"\nLC_CODE_SIGNATURE"),
                               ("-l", "platform 1\nminos 27.0"), ("-L", "mock:\n@rpath/Other.dylib")):
                with patch.dict(out, {flag:text}), self.assertRaises(ValueError):
                    audit("mock")
            for symbol in ("_AVMediaTypeAudio", "_OBJC_CLASS_$_AVAudioSession", "_OBJC_CLASS_$_AVPlayer",
                           "_VTDecompressionSessionCreate", "_MTLCreateSystemDefaultDevice", "_socket",
                           "_write", "_OBJC_CLASS_$_NSURLSession"):
                with patch.dict(out, {"-uj":out["-uj"]+"\n"+symbol}), self.assertRaises(ValueError):
                    audit("mock")
            for i in range(len(required)):
                with patch.dict(out, {"-uj":"\n".join(required[:i]+required[i+1:])}), self.assertRaises(ValueError):
                    audit("mock")


if __name__ == "__main__":
    unittest.main()
