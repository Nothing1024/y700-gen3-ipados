# SPDX-License-Identifier: BSD-2-Clause-Patent
"""HD playback project checks with inert archives. No devices or signing."""
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
HD = runpy.run_path(str(APP/"hd_build.py"))
H = HD["sources"].__globals__
CLIPS = runpy.run_path(str(APP.parent/"tb321fu-swdecode27/hd.py"))


class HDPlayBuild(unittest.TestCase):
    def test_pinned_color_reference(self):
        header = HD["color_checks"](CLIPS)
        self.assertEqual(sha256(header).hexdigest(), "e598e163afc83c0fc4b70a53fec2e2616cb422c8b9c70a08445b2ef4bbc65c2e")
        crc = [int(x, 16) for x in re.findall(rb"0x([0-9a-f]{8})u", header)]
        rows = json.loads((CLIPS["HERE"]/"checks.json").read_bytes())
        self.assertEqual(crc, [v for name in ("rgba", "rgbPrefix") for row in rows for v in row[name]])
        with self.assertRaises(ValueError):
            HD["color_checks"]({**CLIPS, "_movies": lambda: reversed(list(CLIPS["_movies"]()))})
        with self.assertRaises(ValueError):
            HD["color_checks"]({**CLIPS, "CHECKS": "0"*64})
        with tempfile.TemporaryDirectory() as d:
            rows[1]["rgba"][1] ^= 1
            (Path(d)/"checks.json").write_text(json.dumps(rows))
            with self.assertRaises(ValueError):
                HD["color_checks"]({**CLIPS, "HERE": Path(d)})

    def test_play_flag_has_to_be_explicit(self):
        for value in (1, 0, None, "yes"):
            with self.assertRaises(ValueError):
                HD["target_files"](value)
            with self.assertRaises(ValueError):
                HD["project"](play=value)
            with self.assertRaises(ValueError):
                HD["sources"](None, play=value)
        self.assertEqual(HD["target_files"](False), (HD["SOURCES"], ()))
        self.assertEqual(HD["target_files"](True)[0], ("Check27HDPlay.m", "PreviewHD.m"))

    def test_scene_display_selectors_and_imports(self):
        selectors = ["displayLinkWithTarget:selector:", "tick:", "targetTimestamp", "setImage:",
                     "addToRunLoop:forMode:", "invalidate"]
        imports = ["_UIApplicationMain", "_CACurrentMediaTime", "_CGImageCreate", "_crc32"]
        symbols = ["_RunHDPlay108", "_avcodec_send_packet", "_avcodec_receive_frame"]
        def inspect(visible=selectors, extra=(), exported=symbols):
            def tool(cmd):
                if cmd[1:3] == ["otool", "-L"]:
                    return "app:\n\t/usr/lib/libz.1.dylib (compatibility version 1)"
                if cmd[1:3] == ["otool", "-v"]:
                    return "\n".join(f"{i:016x}  {s}" for i, s in enumerate(visible))
                if cmd[1:3] == ["nm", "-uj"]:
                    return "\n".join([*imports, *extra])
                self.assertEqual(cmd[1:3], ["nm", "-gj"])
                return "\n".join(exported)
            with patch.dict(H, run=tool):
                HD["audit_dependencies"]("app", play=True)
        inspect()
        for missing in selectors:
            with self.assertRaises(ValueError):
                inspect([x for x in selectors if x != missing], ["_OBJC_CLASS_$_CADisplayLink"])
        for symbol in ("_AudioQueueStart", "_OBJC_CLASS_$_AVPlayer", "_NSURLSession", "_VTDecompressionSessionCreate"):
            with self.assertRaises(ValueError):
                inspect(extra=[symbol])
        for i in range(len(symbols)):
            with self.assertRaises(ValueError):
                inspect(exported=symbols[:i]+symbols[i+1:])

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("plutil"), "macOS project tools required")
    def test_private_project_and_export(self):
        stub = {"Support/"+k: k.encode() for k in (*HD["HEADERS"], *HD["SEALED"], HD["LICENSE"], "FFmpeg.txt")}
        with patch.dict(H, libraries=lambda temp, support: stub):
            files = HD["sources"](None, play=True)
            control = HD["sources"](None)
        self.assertEqual(len(files), 41)
        self.assertNotIn(HD["PBX"], files)
        self.assertNotIn("HDPlayHost108.m", files)
        self.assertNotIn("Check27HD.m", files)
        self.assertNotIn(HD["PLAY_PBX"], control)
        self.assertEqual(files["Support/HDClips.h"], control["Support/HDClips.h"])
        self.assertEqual(files["PrivacyInfo.xcprivacy"], control["PrivacyInfo.xcprivacy"])
        for name in stub:
            self.assertEqual(files[name], control[name])
        objects = plistlib.loads(files[HD["PLAY_PBX"]])["objects"]
        def names(kind):
            phase, = (obj for obj in objects.values() if obj["isa"] == kind)
            return [objects[objects[k]["fileRef"]]["path"] for k in phase["files"]]
        self.assertEqual(names("PBXSourcesBuildPhase"), ["Check27HDPlay.m", "PreviewHD.m"])
        self.assertEqual(names("PBXResourcesBuildPhase"),
                         ["PrivacyInfo.xcprivacy", "Support/FFmpeg.txt", "Support/COPYING.LGPLv2.1"])
        target, = (obj for obj in objects.values() if obj["isa"] == "PBXNativeTarget")
        self.assertEqual(target["name"], "Check27HDPlay")
        configs = objects[target["buildConfigurationList"]]["buildConfigurations"]
        self.assertEqual({objects[key]["name"] for key in configs}, {"Debug", "Release"})
        for k in configs:
            settings = objects[k]["buildSettings"]
            self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"],
                             ["$(inherited)", "CHECK27_PREVIEW_HD=1", "CHECK27_HD_PLAY=1"])
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *HD["LINK"]])
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.HDPlay")
            self.assertNotIn("DEVELOPMENT_TEAM", settings)
            self.assertNotIn("CODE_SIGN_ENTITLEMENTS", settings)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/"standalone"
            for name in (HD["PLAY_PBX"], "PreviewHD.m", "Check27HDPlay.m", "Support/HDClips.h", *HD["PLAY_HEADERS"]):
                with self.assertRaises(ValueError):
                    HD["export"](root, {**files, name: files[name]+b"!"}, play=True)
                self.assertFalse(root.exists())
            with self.assertRaises(ValueError):
                HD["export"](root, files)
            with self.assertRaises(ValueError):
                HD["export"](root, control, play=True)
            HD["export"](root, files, play=True)
            HD["verify"](root, files)
            with self.assertRaises(ValueError):
                HD["export"](root, files, play=True)
            (root/"HDPlayHost108.m").touch()
            with self.assertRaises(ValueError):
                HD["verify"](root, files)

    def test_visual_answer_is_separate_and_expires(self):
        src = (APP/"Check27HDPlay.m").read_text()
        self.assertEqual(src.count("observed108[clip] ="), 1)
        answer = src.split("- (void)observed:", 1)[1].split("- (void)selected", 1)[0]
        for term in ("sender != _observation", "!sender.enabled", "window.isKeyWindow",
                     "UISceneActivationStateForegroundActive", "active108 || self.run",
                     "_answerClip !=", "observed108[clip]", "_answerClip = 0"):
            self.assertIn(term, answer)
        for start in ("- (void)selected {", "- (void)inactive {"):
            self.assertIn("_answerClip = 0", src.split(start, 1)[1].split("\n}", 1)[0])
        self.assertIn("report108[job.hevc] = [_details.text copy]", src)
        self.assertIn("_details.text = report108[clip]", src)
        self.assertNotIn(r"\\n", src)

    def test_verified_worker_lifetime_and_gate_order(self):
        src = (APP/"PreviewHD.m").read_text()
        core = src.split("static NSString *deliver108", 1)[1].split("static uint8_t channel", 1)[0]
        sequence = ["r->rgbaCRC != hdPrefix108", "malloc(", "tb_color720_row_pair", "av_frame_unref(frame)",
                    "guards108(base)", "crc32(0, pixels", "crc32_combine", "hdRGBA108", "hdPrefix108",
                    "CGDataProviderCreateWithData", "CGImageCreate", "CGImageGetDataProvider",
                    "guards108(base)", "r->sink(n, image)", "guards108(base)", "++r->handed", "@finally",
                    "CGImageRelease", "CGDataProviderRelease"]
        pos = 0
        for name in sequence:
            pos = core.index(name, pos)+len(name)
        self.assertIn("if (!(y % Strip108) && !gate())", core)
        self.assertIn("Strip108 = 60", src)
        self.assertIn("NSThread.isMainThread", src)
        self.assertIn("r->handed != Frames", src)
        self.assertIn("span > b->size - offset", src)


if __name__ == "__main__":
    unittest.main()

