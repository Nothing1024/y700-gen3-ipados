# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline HD export checks with synthetic library bytes. Never execute the app."""
from hashlib import sha256
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
HD = runpy.run_path(str(APP/"hd_build.py"))
G = HD["sources"].__globals__


class HDProject(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.temp = Path(scratch.name)
        self.support = self.temp/"Support"
        for name in [*HD["HEADERS"], HD["LICENSE"], *HD["SEALED"]]:
            path = self.support/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
        (self.support/"Fixtures.h").write_bytes(b"old inputs")
        (self.support/"libavcodec/private.h").write_bytes(b"unused")
        digest = sha256()
        for name in sorted([*HD["HEADERS"], HD["LICENSE"]]):
            digest.update(name.encode()+b"\0"+sha256(name.encode()).digest())
        self.mock = patch.dict(G, PUBLIC_SHA=digest.hexdigest(),
                               SEALED={name: sha256(name.encode()).hexdigest() for name in HD["SEALED"]})

    def test_closed_dependencies(self):
        with self.assertRaisesRegex(ValueError, "arm64 NEON"):
            HD["libraries"](self.temp, self.support)
        with self.mock:
            deps = HD["libraries"](self.temp, self.support)
            self.assertEqual(len(deps), 32)
            self.assertNotIn("Support/Fixtures.h", deps)
            self.assertNotIn("Support/libavcodec/private.h", deps)
            self.assertIn(HD["DECODER"]["SOURCE_SHA"].encode(), deps["Support/FFmpeg.txt"])
            for name in [*HD["HEADERS"], HD["LICENSE"], *HD["SEALED"]]:
                path = self.support/name
                path.write_bytes(b"?")
                with self.assertRaises(ValueError, msg=name):
                    HD["libraries"](self.temp, self.support)
                path.write_bytes(name.encode())
            archive = self.support/"libavcodec.a"
            real = self.temp/"elsewhere"
            archive.rename(real)
            archive.symlink_to(real)
            with self.assertRaisesRegex(ValueError, "regular file"):
                HD["libraries"](self.temp, self.support)

    def test_fresh_layout_matches_shortcut(self):
        def fresh(work, *, neon):
            self.assertIs(neon, True)
            self.assertEqual(work, self.temp/"decoder")
            for name in [*HD["HEADERS"], HD["LICENSE"], *HD["SEALED"]]:
                dest = work/HD["PREVIEW"]["RELEASE"]/name
                if name == "libavutil/avconfig.h":
                    dest = work/name
                if name.endswith(".a"):
                    dest = work/Path(name).stem/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(name.encode())
            return work
        with self.mock, patch.dict(HD["PREVIEW"], device_libraries=fresh):
            self.assertEqual(HD["libraries"](self.temp, None), HD["libraries"](self.temp, self.support))

    def test_link_audit(self):
        outputs = {"-L": "app:\n/usr/lib/libz.1.dylib", "-uj": "_UIApplicationMain\n_CACurrentMediaTime\n"
                   "_CGImageCreate\n_crc32", "-gj": "_RunPreviewHDUntil\n_avcodec_send_packet\n_avcodec_receive_frame"}
        with patch.dict(G, run=lambda args: outputs[args[2]]):
            HD["audit_dependencies"]("app")
            for flag, data in (("-L", "app:\n@rpath/other.dylib"), ("-L", "app:"),
                               ("-uj", outputs["-uj"]+"\n_AudioQueueNewOutput"),
                               ("-uj", outputs["-uj"]+"\n_OBJC_CLASS_$_NSURL"),
                               ("-gj", "_RunPreviewHDUntil\n_avcodec_send_packet")):
                with patch.dict(outputs, {flag: data}), self.assertRaises(ValueError):
                    HD["audit_dependencies"]("app")

    @unittest.skipUnless(sys.platform == "darwin", "uses plutil")
    def test_only_hd(self):
        with self.mock:
            files = HD["sources"](self.temp, self.support)
        self.assertEqual(len(files), 39)
        self.assertEqual(files["PrivacyInfo.xcprivacy"], (APP/"PrivacyInfo.xcprivacy").read_bytes())
        self.assertFalse(any(k.endswith("UsageDescription") for k in plistlib.loads(files["Info.plist"])))
        hd = runpy.run_path(str(APP.parent/"tb321fu-swdecode27/hd.py"))
        self.assertEqual(files["Support/HDClips.h"], hd["sw_header"]().encode())
        self.assertEqual([(x["codec"], len(x["crc"]), x["all"]) for x in hd["clips"]()],
                         [(264, 30, 0xc23d2372), (265, 30, 0x77217939)])
        pbx = files[HD["PBX"]]
        self.assertNotIn(b"Main.m", pbx)
        self.assertNotIn(b"Check27HD", (APP/"Check27.xcodeproj/project.pbxproj").read_bytes())
        objects = plistlib.loads(pbx)["objects"]
        def names(isa):
            phase, = (obj for obj in objects.values() if obj["isa"] == isa)
            return [objects[objects[ref]["fileRef"]]["path"] for ref in phase["files"]]
        self.assertEqual(names("PBXSourcesBuildPhase"), ["Check27HD.m", "PreviewHD.m"])
        self.assertEqual(names("PBXResourcesBuildPhase"),
                         ["PrivacyInfo.xcprivacy", "Support/FFmpeg.txt", "Support/COPYING.LGPLv2.1"])
        self.assertEqual(names("PBXFrameworksBuildPhase"), [])
        target, = (obj for obj in objects.values() if obj["isa"] == "PBXNativeTarget")
        configs = objects[target["buildConfigurationList"]]["buildConfigurations"]
        self.assertEqual({objects[key]["name"] for key in configs}, {"Release", "Debug"})
        for key in configs:
            settings = objects[key]["buildSettings"]
            self.assertEqual(settings["ARCHS"], "arm64")
            self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"], ["$(inherited)", "CHECK27_PREVIEW_HD=1"])
            self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
            self.assertEqual(settings["TARGETED_DEVICE_FAMILY"], "2")
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *HD["LINK"]])
            self.assertNotIn("CODE_SIGN_ENTITLEMENTS", settings)
            self.assertNotIn("DEVELOPMENT_TEAM", settings)
            for kind in ("HEADER", "LIBRARY"):
                self.assertEqual(settings[kind+"_SEARCH_PATHS"], ['"$(SRCROOT)/Support"'])

    @unittest.skipUnless(sys.platform == "darwin", "uses plutil")
    def test_output_is_new_closed_and_verified(self):
        dest = self.temp/"project"
        with self.mock:
            files = HD["sources"](self.temp, self.support)
        with self.assertRaises(ValueError):
            HD["export"](dest, {**files, "../other.m": b"?"})
        self.assertFalse(dest.exists())
        HD["export"](dest, files)
        with self.assertRaises(ValueError):
            HD["export"](dest, files)
        for name, data in files.items():
            path = dest/name
            path.write_bytes(data[:-1])
            with self.assertRaises(ValueError, msg=name):
                HD["verify"](dest, files)
            path.write_bytes(data)
        stray = dest/"Other.mp4"
        stray.touch()
        with self.assertRaises(ValueError):
            HD["verify"](dest, files)
        stray.unlink()
        path = dest/"Support/libavcodec.a"
        path.unlink()
        path.symlink_to(self.support/path.name)
        with self.assertRaises(ValueError):
            HD["verify"](dest, files)


if __name__ == "__main__":
    unittest.main()
