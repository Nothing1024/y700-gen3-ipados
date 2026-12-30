# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the standalone 420v project with inert archives and recorded-shape tool replies."""
import contextlib
from hashlib import sha256
import io
from pathlib import Path
import plistlib
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
HD = runpy.run_path(str(APP/"hd_build.py"))
G = HD["sources"].__globals__
MODE = dict(play=True, sample420=True)
PRODUCT = "Check27Samples135"
PBX = PRODUCT + ".xcodeproj/project.pbxproj"
SOURCES = ("Check27Samples135.m", "Samples135.m", "PreviewHD.m")
HEADERS = ("Samples135.h", "Sample420133.h", "PreviewHD.h")
DEFINES = ["CHECK27_PREVIEW_HD=1", "CHECK27_HD_PLAY=1", "CHECK27_SAMPLES135=1"]
FRAMEWORKS = ("CoreMedia", "CoreVideo", "AVFoundation")
LINK = [*HD["LINK"], *(arg for name in FRAMEWORKS for arg in ("-framework", name))]
IMPORTS = {"_UIApplicationMain", "_CACurrentMediaTime", "_crc32", "_OBJC_CLASS_$_AVSampleBufferDisplayLayer",
           "_CMTimebaseCreateWithSourceClock", "_CMTimebaseSetRate", "_CMTimebaseSetTime",
           "_CMTimebaseGetTime", "_CMTimebaseGetEffectiveRate", "_CVPixelBufferCreateWithPlanarBytes",
           "_CMVideoFormatDescriptionCreateForImageBuffer", "_CMSampleBufferCreateReadyWithImageBuffer",
           "_CMSampleBufferGetImageBuffer", "_CMSampleBufferGetDuration", "_CMSampleBufferGetPresentationTimeStamp",
           "_CMSampleBufferGetDecodeTimeStamp", "_CVPixelBufferLockBaseAddress", "_CVPixelBufferUnlockBaseAddress",
           "_CVPixelBufferGetBaseAddressOfPlane", "_CVPixelBufferGetBytesPerRowOfPlane", "_CVPixelBufferGetDataSize"}
SYMBOLS = {"_main", "_RunSamples135", "_supply135", "_reference135", "_readback135",
           "_avcodec_send_packet", "_avcodec_receive_frame",
           "_OBJC_CLASS_$_SamplesController135", "_OBJC_CLASS_$_SceneDelegate", "_OBJC_CLASS_$_AppDelegate"}
SELECTORS = {"displayLinkWithTarget:selector:", "tick:", "targetTimestamp", "addToRunLoop:forMode:",
             "invalidate", "sampleBufferRenderer", "controlTimebase", "setControlTimebase:",
             "enqueueSampleBuffer:", "copyDisplayedPixelBuffer", "isReadyForDisplay",
             "isReadyForMoreMediaData", "flushWithRemovalOfDisplayedImage:completionHandler:"}
PROJECT_TOOLS = sys.platform == "darwin" and shutil.which("plutil")


def audit(*, frameworks=FRAMEWORKS, imports=IMPORTS, symbols=SYMBOLS, selectors=SELECTORS, **mode):
    def run(cmd):
        if cmd[1:3] == ["otool", "-L"]:
            return "app:\n" + "\n".join(
                f"\t/System/Library/Frameworks/{name}.framework/{name} (compatibility version 1)"
                for name in (*HD["FRAMEWORKS"], *frameworks))
        if cmd[1:3] == ["otool", "-v"]:
            return "\n".join(f"{i:016x}  {name}" for i, name in enumerate(selectors))
        if cmd[1:3] == ["nm", "-uj"]:
            return "\n".join(imports)
        if cmd[1:3] == ["nm", "-Uj"] and mode.get("sample420"):
            return "\n".join(symbols)
        if cmd[1:3] != ["nm", "-gj"] or mode.get("sample420"):
            raise AssertionError(cmd)
        return "\n".join(symbols | imports)
    with patch.dict(G, run=run):
        HD["audit_dependencies"]("app", **mode)


def files(**mode):
    stub = {"Support/"+k: k.encode() for k in (*HD["HEADERS"], *HD["SEALED"], HD["LICENSE"], "FFmpeg.txt")}
    with patch.dict(G, libraries=lambda temp, support: stub):
        return HD["sources"](None, **mode)


class Samples135Build(unittest.TestCase):
    def test_only_explicit_play_mode(self):
        for play, sample in ((False, True), (1, True), (True, 1), (True, 0), (True, "yes"), (True, None)):
            for name, args in (("target_files", (play,)), ("project", ()), ("sources", (None,)),
                               ("build", (None, None, {})), ("export", (None, {})), ("audit_dependencies", (None,))):
                kw = {} if name == "target_files" else dict(play=play)
                with self.subTest(name=name, pair=(play,sample)), self.assertRaises(ValueError):
                    HD[name](*args, **kw, sample420=sample)
        self.assertEqual(HD["target_files"](True, sample420=True), (SOURCES, HEADERS[:2]))
        for args in (["--sample420"], ["--play", "--sample420", "--host-test"], ["--play", "--sample4"]):
            with patch.object(sys, "argv", ["hd_build.py", *args]), contextlib.redirect_stderr(io.StringIO()), \
                    patch.object(tempfile, "TemporaryDirectory", side_effect=AssertionError("unexpected build")), \
                    self.assertRaises(SystemExit) as rejected:
                HD["main"]()
            self.assertEqual(rejected.exception.code, 2)

    def test_cli_forwards_mode_and_never_starts_rgba_check(self):
        output, support = Path("sample-export"), Path("support")
        args = ["hd_build.py", "--play", "--sample420", "--project", str(output), "--support", str(support)]
        sources, export, build = Mock(), Mock(), Mock()
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()), \
                patch.dict(G, sources=sources, export=export, build=build,
                           host_test=Mock(side_effect=AssertionError("wrong host control"))):
            HD["main"]()
        scratch = sources.call_args.args[0]
        sources.assert_called_once_with(scratch, support, **MODE)
        build.assert_called_once_with(scratch/"app", scratch, sources.return_value, **MODE)
        self.assertEqual(export.call_count, 2)
        export.assert_any_call(scratch/"app", sources.return_value, **MODE)
        export.assert_any_call(output, sources.return_value, **MODE)

    def test_symbols_cannot_be_missing_or_substituted(self):
        audit(**MODE)
        for name, required in (("imports", IMPORTS), ("symbols", SYMBOLS), ("selectors", SELECTORS),
                               ("frameworks", set(FRAMEWORKS))):
            for missing in required:
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    audit(**MODE, **{name: required - {missing}})
        for name in ("_OBJC_CLASS_$_AVPlayer", "_AVMediaTypeAudio", "_VTDecompressionSessionCreate",
                     "_OBJC_CLASS_$_AVAssetReader", "_OBJC_CLASS_$_AVURLAsset", "_AudioQueueStart",
                     "_CGImageCreate", "_CVPixelBufferCreate", "_CVPixelBufferCreateWithBytes",
                     "_CVPixelBufferPoolCreate", "_CVPixelBufferGetIOSurface", "_MTLCreateSystemDefaultDevice",
                     "_kCMSampleAttachmentKey_DisplayImmediately", "_NSURLSession", "_sysctlbyname", "_NSLog"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit(**MODE, imports=IMPORTS | {name})
        for external in SYMBOLS:
            with self.assertRaises(ValueError):
                audit(**MODE, imports=IMPORTS | {external})
            with self.assertRaises(ValueError):
                audit(**MODE, symbols=[*SYMBOLS, external])
        for old in ("_RunHDPlay108", "_RunPreviewHDUntil"):
            with self.assertRaises(ValueError):
                audit(**MODE, symbols=SYMBOLS | {old})
        with self.assertRaises(ValueError):
            audit(**MODE, selectors=SELECTORS | {"setImage:"})
        with self.assertRaises(ValueError):
            audit(**MODE, frameworks=(*FRAMEWORKS, "VideoToolbox"))
        for play in (True, False):
            with self.assertRaises(ValueError):
                audit(play=play)

    @unittest.skipUnless(PROJECT_TOOLS, "macOS project conversion")
    def test_independent_project_and_original_inputs(self):
        data = files(**MODE)
        control = files(play=True)
        self.assertEqual(control, files(play=True, sample420=False))
        self.assertEqual(files(), files(play=False, sample420=False))
        for project, name in ((data, PBX), (control, HD["PLAY_PBX"]), (files(), HD["PBX"])):
            config = plistlib.loads(project[name])["objects"]
            target, = (obj for obj in config.values() if obj["isa"] == "PBXNativeTarget")
            ids = config[target["buildConfigurationList"]]["buildConfigurations"]
            self.assertEqual({config[key]["name"] for key in ids}, {"Debug", "Release"})
            for key in ids:
                settings = config[key]["buildSettings"]
                self.assertEqual(settings["ALWAYS_SEARCH_USER_PATHS"], "NO")
                self.assertEqual(settings["HEADER_SEARCH_PATHS"], ['"$(SRCROOT)/Support"'])
        self.assertEqual(data["Support/HDClips.h"], control["Support/HDClips.h"])
        self.assertEqual(sha256(data["Support/HDClips.h"]).hexdigest(),
                         "f6190c7564367d143b958323c98dfc1916153a17450a52b7192589c6b7a68730")
        self.assertEqual(data["Sample420133.h"], (APP.parent/"tb321fu-swdecode27/Sample420133.h").read_bytes())
        self.assertEqual(set(data), {*SOURCES, *HEADERS, PBX, "Info.plist", HD["PRIVACY"],
                                     *("Support/"+k for k in (*HD["HEADERS"], *HD["SEALED"],
                                                              "HDClips.h", HD["LICENSE"], "FFmpeg.txt"))})
        for name in (*HD["PLAY_HEADERS"], HD["PLAY_PBX"], HD["PBX"], "Check27HDPlay.m", "Check27HD.m"):
            self.assertNotIn(name, data)
        for name in (PBX, *SOURCES[:2], *HEADERS[:2]):
            self.assertNotIn(name, control)
        self.assertEqual(data[HD["PRIVACY"]], control[HD["PRIVACY"]])
        self.assertEqual(plistlib.loads(data["Info.plist"])["CFBundleDisplayName"], "高清送层")
        objects = plistlib.loads(data[PBX])["objects"]
        def entries(kind):
            phase, = (obj for obj in objects.values() if obj["isa"] == kind)
            return [objects[objects[k]["fileRef"]]["path"] for k in phase["files"]]
        self.assertEqual(entries("PBXSourcesBuildPhase"), list(SOURCES))
        self.assertEqual(entries("PBXFrameworksBuildPhase"), [])
        self.assertEqual(entries("PBXResourcesBuildPhase"),
                         [HD["PRIVACY"], "Support/FFmpeg.txt", "Support/"+HD["LICENSE"]])
        target, = (obj for obj in objects.values() if obj["isa"] == "PBXNativeTarget")
        self.assertEqual(target["name"], PRODUCT)
        self.assertEqual(objects[target["productReference"]]["path"], PRODUCT+".app")
        configs = objects[target["buildConfigurationList"]]["buildConfigurations"]
        self.assertEqual({objects[k]["name"] for k in configs}, {"Debug", "Release"})
        for key in configs:
            settings = objects[key]["buildSettings"]
            self.assertEqual(settings["ARCHS"], "arm64")
            self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
            self.assertEqual(settings["PRODUCT_BUNDLE_IDENTIFIER"], "org.example.TB321FU.Check27.Samples135")
            self.assertEqual(settings["GCC_PREPROCESSOR_DEFINITIONS"], ["$(inherited)", *DEFINES])
            self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *LINK])
            self.assertEqual(settings["OTHER_CFLAGS"], ["$(inherited)", "-fblocks", "-fobjc-arc-exceptions"])
            self.assertNotIn("DEVELOPMENT_TEAM", settings)
            self.assertNotIn("CODE_SIGN_ENTITLEMENTS", settings)

    @unittest.skipUnless(PROJECT_TOOLS, "macOS project conversion")
    def test_closed_export_and_unsigned_link_plan(self):
        data = files(**MODE)
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp).resolve()
            root = temp/"app"
            for name in (PBX, *SOURCES, *HEADERS, "Info.plist", "Support/HDClips.h", HD["PRIVACY"]):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    HD["export"](root, {**data, name: data[name]+b"!"}, **MODE)
            for wrong in (files(), files(play=True), dict(data, **{"extra.mp4": b"?"})):
                with self.assertRaises(ValueError):
                    HD["export"](root, wrong, **MODE)
            with self.assertRaises(ValueError):
                HD["export"](root, data, play=True)
            with self.assertRaises(ValueError):
                HD["check_play_inputs"](data)
            self.assertFalse(root.exists())
            HD["export"](root, data, **MODE)
            HD["verify"](root, data)
            commands = []
            def run(cmd):
                if cmd[0] == "plutil":
                    return HD["run"](cmd)
                self.assertEqual(cmd[:4], ["xcrun", "--sdk", "iphoneos", "clang"])
                commands.append(cmd)
            arch, deps = Mock(), Mock()
            with patch.dict(G, run=run, audit_dependencies=deps), patch.dict(HD["PREVIEW"], audit_arm64=arch):
                binary = HD["build"](root, temp, data, **MODE)
                self.assertEqual(binary, temp/PRODUCT)
                arch.assert_called_once_with(binary, host=False)
                deps.assert_called_once_with(binary, **MODE)
                cmd, = commands
                self.assertIn("-Wl,-no_adhoc_codesign", cmd)
                self.assertIn("-fobjc-arc-exceptions", cmd)
                self.assertEqual([x for x in cmd if str(x).startswith("-D")], ["-D"+d for d in DEFINES])
                self.assertEqual([x for x in cmd if str(x).endswith(".m")], [root/n for n in SOURCES])
                self.assertEqual(cmd[-len(LINK)-2:], [*LINK, "-o", binary])
                with self.assertRaises(ValueError):
                    HD["build"](root, temp, data, play=True)
                (root/"Samples135.m").write_bytes(b"bad")
                with self.assertRaises(ValueError):
                    HD["build"](root, temp, data, **MODE)
                self.assertEqual(len(commands), 1)


if __name__ == "__main__":
    unittest.main()
