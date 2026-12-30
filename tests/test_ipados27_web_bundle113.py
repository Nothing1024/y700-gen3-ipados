# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Local checks for the opt-in WKWebView project. No browser or media execution."""
import base64
import hashlib
from pathlib import Path
import plistlib
import re
import runpy
from subprocess import check_output
import sys
from tempfile import TemporaryDirectory
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27-web"
M = runpy.run_path(str(APP/"web_build.py"))
MOVIES = (
    ("H.264", b"avc1", 116251, "9bed7293171efea720514a0499ac910b85ffe62d65f123c9b79911754f265bf3"),
    ("HEVC", b"hvc1", 92580, "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f"),
)


class WebBundle(unittest.TestCase):
    def test_each_page_binds_its_single_script_and_single_silent_clip(self):
        for page, (label, kind, length, digest) in zip(M["pages"](), MOVIES, strict=True):
            self.assertNotIn("@@", page)
            self.assertIn("<h1>" + label, page)
            self.assertNotIn("\r", page)
            body, = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
            policy, = re.findall(r"script-src 'sha256-([^']+)';", page)
            self.assertEqual(base64.b64decode(policy, validate=True), hashlib.sha256(body.encode()).digest())
            encoded, = re.findall(r"atob\('([^']+)'\)", body)
            clip = base64.b64decode(encoded, validate=True)
            self.assertEqual((len(clip), hashlib.sha256(clip).hexdigest()), (length, digest))
            M["check_track"](clip, kind)

    def test_reject_wrong_track_type_duration_shape_and_box_bounds(self):
        clip = M["clips"]()[0]
        moov = M["child"](clip, b"moov")
        track = M["child"](moov, b"trak")
        def box(kind, content):
            return (8 + len(content)).to_bytes(4, "big") + kind + content
        duplicate = box(b"moov", moov + box(b"trak", track))
        for invalid in (clip[:-1], clip + b"\0", bytes(8), duplicate, clip.replace(b"vide", b"soun", 1),
                        clip.replace(b"avc1", b"hvc1"),
                        clip.replace(bytes.fromhex("07800438"), bytes.fromhex("050002d0")),
                        clip.replace(bytes.fromhex("0000753000007530"), bytes.fromhex("0000753000007531"))):
            with self.assertRaises(ValueError):
                M["check_track"](invalid, b"avc1")

    def test_template_rejects_duplicates_broken_policy_and_line_normalization(self):
        template = (APP/"WebClip113.html").read_text()
        for invalid in (template + "@@B64@@", template.replace("@@CODEC@@", "H.264"),
                        template.replace("sha256-", "sha1-"), template + "<script></script>",
                        template + "\0", template.replace("\n", "\r\n")):
            with self.assertRaises(ValueError):
                M["render"](invalid, "HEVC", b"x")

    def test_project_is_single_scene_unprivileged_and_contains_no_movie_resource(self):
        files = M["sources"]()
        self.assertEqual(set(files), {"Check27Web.m", "WebClip113.h", M["PBX"], "Info.plist",
                                      "PrivacyInfo.xcprivacy"})
        info = plistlib.loads(files["Info.plist"])
        scene = info["UIApplicationSceneManifest"]
        self.assertFalse(scene["UIApplicationSupportsMultipleScenes"])
        self.assertFalse(set(info) & {"UIBackgroundModes", "NSAppTransportSecurity",
                                      "CFBundleURLTypes", "LSSupportsOpeningDocumentsInPlace"})
        self.assertFalse(any(k.endswith("UsageDescription") for k in info))
        project = plistlib.loads(files[M["PBX"]])
        items = list(project["objects"].values())
        targets = [o["buildSettings"] for o in items if o["isa"] == "XCBuildConfiguration"
                   and "TARGETED_DEVICE_FAMILY" in o["buildSettings"]]
        self.assertEqual(len(targets), 2)
        for config in targets:
            self.assertEqual(config["OTHER_LDFLAGS"], ["$(inherited)", *M["LINK"]])
            self.assertEqual(config["TARGETED_DEVICE_FAMILY"], "2")
            self.assertEqual(config["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Web")
            self.assertFalse(set(config) & {"CODE_SIGN_ENTITLEMENTS", "DEVELOPMENT_TEAM", "PROVISIONING_PROFILE"})
            self.assertIn("-fobjc-arc-exceptions", config["OTHER_CFLAGS"])

    def test_new_export_only_and_full_revalidation(self):
        with TemporaryDirectory() as root:
            dest = Path(root)/"bundle"
            M["export"](dest)
            M["verify"](dest)
            link = Path(root)/"alias"
            link.symlink_to(dest, target_is_directory=True)
            for existing in (link, dest):
                with self.assertRaises(ValueError):
                    M["export"](existing)
            with self.assertRaises(ValueError):
                M["verify"](link)
            self.assertFalse((dest/"extra").exists())
            (dest/"extra").write_bytes(b"")
            with self.assertRaises(ValueError):
                M["verify"](dest)
            (dest/"extra").unlink()
            original = dest/M["HEADER"]
            original.write_bytes(original.read_bytes()[:-1]+b" ")
            with self.assertRaises(ValueError):
                M["verify"](dest)

    @unittest.skipUnless(sys.platform == "darwin", "macOS Foundation and iPhoneOS SDK required")
    def test_unsigned_link_and_foundation_strings_match_page_bytes(self):
        source = r'''#import "WebClip113.h"
#include <stdio.h>
int main(int argc, const char **argv) {
    (void)argv;
    @autoreleasepool {
        NSData *text = [WebClip113(argc == 2) dataUsingEncoding:NSUTF8StringEncoding];
        return text.length && fwrite(text.bytes, 1, text.length, stdout) == text.length ? 0 : 1;
    }
}
'''
        with TemporaryDirectory() as root:
            temp = Path(root)
            app = temp/"app"
            M["export"](app)
            binary = M["build"](app, temp)
            self.assertTrue(binary.is_file())
            helper = temp/"literal"
            path = temp/"literal.m"
            path.write_text(source)
            M["HD"]["run"]("xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fno-modules", "-Os",
                           "-Wall", "-Wextra", "-Werror", "-I", app, path,
                           "-framework", "Foundation", "-o", helper)
            for args, expected in zip(([helper], [helper, "hevc"]), M["pages"](), strict=True):
                self.assertEqual(check_output(args, timeout=10), expected.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
