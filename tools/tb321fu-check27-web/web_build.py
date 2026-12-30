#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the two local, silent video pages and optionally link or export an unsigned project."""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import runpy
import struct
import tempfile

HERE = Path(__file__).resolve().parent
HD = runpy.run_path(str(HERE.parent/"tb321fu-check27"/"system_hd_build.py"))
NAME = "Check27Web"
PBX = NAME + ".xcodeproj/project.pbxproj"
SOURCE = NAME + ".m"
HEADER = "WebClip113.h"
FRAMEWORKS = ("UIKit", "Foundation", "CoreFoundation", "CoreGraphics", "QuartzCore", "WebKit")
LINK = [arg for f in FRAMEWORKS for arg in ("-framework", f)]
PAGE_SHA = "bb29a702c28a4a6c49f5eb5f19c2d18dea36f963d9e7deb9dcac352e233ba31d"


def boxes(data):
    pos = 0
    while pos < len(data):
        size = int.from_bytes(data[pos:pos+4], "big")
        if size < 8 or pos + size > len(data):
            raise ValueError("Invalid box in local clip")
        yield data[pos+4:pos+8], data[pos+8:pos+size]
        pos += size


def child(data, tag):
    item, = [value for kind, value in boxes(data) if kind == tag]
    return item


def check_track(data, kind):
    # Deliberately restricted to the two byte-pinned fixtures, not a generic MP4 reader.
    media = child(child(child(data, b"moov"), b"trak"), b"mdia")
    header = child(media, b"mdhd")
    table = child(child(media, b"minf"), b"stbl")
    desc = child(table, b"stsd")
    if (child(media, b"hdlr")[8:12] != b"vide" or header[:4] != bytes(4)
            or header[12:20] != struct.pack(">II", 30000, 30000)
            or desc[:8] != struct.pack(">II", 0, 1)
            or desc[12:16] != kind or desc[40:44] != struct.pack(">HH", 1920, 1080)
            or child(table, b"stsz")[:12] != struct.pack(">III", 0, 0, 30)
            or child(table, b"stts") != struct.pack(">IIII", 0, 1, 30, 1000)):
        raise ValueError("Expected a single 1080p30 video track of one second")


def clips():
    root = HERE.parent/"tb321fu-swdecode27"
    if root.is_symlink() or (root/"hd").is_symlink():
        raise ValueError("Expected local clip directories")
    # Check regular files before invoking the shared Annex B and frame reference checks.
    expected = []
    for spec, name in zip(HD["FIXED"][:2], HD["MOVIES"][:2], strict=True):
        group, codec, length, digest = spec
        data = HD["read"](root/group/name, length, digest)
        check_track(data, {264: b"avc1", 265: b"hvc1"}[codec])
        expected.append((name, data))
    parsed = runpy.run_path(str(root/"hd.py"))["_movies"]()
    if [(name, data) for name, data, _, _, _ in parsed] != expected:
        raise ValueError("Mismatched HD references")
    return [data for _, data in expected]


def render(template, label, data):
    if (label not in ("H.264", "HEVC") or "\r" in template or "\x00" in template
            or any(template.count(key) != 1 for key in
                   ("@@CODEC@@", "@@B64@@", "@@SCRIPT_HASH@@", "<script>", "</script>"))):
        raise ValueError("Unexpected playback template")
    page = template.replace("@@CODEC@@", label).replace("@@B64@@", b64encode(data).decode("ascii"))
    head, script = page.split("<script>")
    script, _ = script.split("</script>")
    if "script-src 'sha256-@@SCRIPT_HASH@@'" not in head:
        raise ValueError("Missing script policy")
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    return page.replace("@@SCRIPT_HASH@@", digest)


def pages():
    template = HD["read"](HERE/"WebClip113.html", digest=PAGE_SHA).decode("utf-8")
    return [render(template, label, data) for label, data in zip(("H.264", "HEVC"), clips(), strict=True)]


def header():
    def literal(text):
        # UTF-8 input, no backslash line continuation or extra newlines in the resulting NSString.
        return "\n        ".join("@" + json.dumps(text[i:i+1024], ensure_ascii=False)
                             for i in range(0, len(text), 1024))
    avc, hevc = pages()
    return ("// SPDX-License-Identifier: BSD-2-Clause-Patent\n"
            "#import <Foundation/Foundation.h>\n\n"
            "static NSString *WebClip113(BOOL hevc) {\n"
            f"    if (hevc) return\n        {literal(hevc)};\n"
            f"    return\n        {literal(avc)};\n"
            "}\n").encode("utf-8")


def sources():
    base = HD["TEMPLATE"]["sources"]()
    privacy = HD["PRIVACY"]
    info = plistlib.loads(base["Info.plist"])
    info["CFBundleDisplayName"] = "网页视频核验"
    project = HD["video_project"](base[HD["TEMPLATE"]["PBX"]], NAME, "Web", (SOURCE,), (HEADER,),
                                  (), LINK, strict_objc=True)
    return {SOURCE: HD["read"](HERE/SOURCE), HEADER: header(), PBX: project,
            "Info.plist": plistlib.dumps(info), privacy: base[privacy]}


def verify(folder):
    HD["verify_files"](folder, PBX, sources())


def export(dest):
    HD["export_files"](dest, PBX, sources, verify)


def audit(binary):
    symbols = set(HD["sdk_imports"](binary, FRAMEWORKS))
    required = {"_UIApplicationMain", "_OBJC_CLASS_$_UIWindow", "_OBJC_CLASS_$_WKWebView",
                "_OBJC_CLASS_$_WKWebViewConfiguration", "_OBJC_CLASS_$_WKWebsiteDataStore"}
    forbidden = {"_dlopen", "_dlsym", "_socket", "_connect", "_system", "_popen", "_posix_spawn",
                 "_NSTemporaryDirectory", "_NSHomeDirectory", "_NSClassFromString"}
    if (not required <= symbols or forbidden & symbols
            or any(name.startswith(("_OBJC_CLASS_$_AV", "_OBJC_CLASS_$_NSURLSession",
                                    "_OBJC_CLASS_$_NSFile", "_OBJC_CLASS_$_UIPasteboard"))
                   for name in symbols)):
        raise ValueError("Unexpected web project imports")


def build(folder, temp):
    verify(folder)
    binary = temp/NAME
    HD["run"]("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
              "-Wl,-no_adhoc_codesign", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks",
              "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror",
              folder/SOURCE, *LINK, "-o", binary)
    audit(binary)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, help="export to a fresh directory outside the checkout")
    parser.add_argument("--link", action="store_true", help="check an unsigned iPhoneOS SDK link on macOS")
    args = parser.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix="check27-web-") as folder:
            temp = Path(folder)
            export(temp/"app")
            build(temp/"app", temp)
        print("Verified temporary unsigned arm64 link and system imports.")
    if args.project:
        export(args.project)
    elif not args.link:
        sources()
    print("Verified two embedded local pages. No signing, installation or playback.")


if __name__ == "__main__":
    main()
