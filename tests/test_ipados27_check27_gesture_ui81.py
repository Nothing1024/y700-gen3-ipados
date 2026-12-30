# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline source, project and import checks. Never create touch events or run the application."""
from pathlib import Path
import plistlib
import re
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]/"tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP/"gesture_build.py"))
UI = (APP/"Check27Gesture.m").read_text()


def section(start, end):
    pos = UI.index(start)
    return UI[pos:UI.index(end, pos)]


class GestureEntry(unittest.TestCase):
    def test_window_only_during_explicit_run(self):
        entry = section("- (void)sendEvent:", "@end")
        self.assertEqual(UI.count("sendEvent:"), 2)
        self.assertEqual(entry.count("[super sendEvent:event]"), 1)
        self.assertLess(entry.index("_measuring && event.type == UIEventTypeTouches"), entry.index("_entered = CACurrentMediaTime()"))
        self.assertLess(entry.index("systemUptime"), entry.index("[super sendEvent:event]"))
        self.assertIn("@finally { _entered = old; _uptime = previous; }", entry)
        touch = section("- (void)touchesBegan:", "@end")
        for token in ("touch.window != w", "touch.view != self", "touches.count != 1", "local.count == 1",
                      "local.anyObject == touch", "touch.phase != UITouchPhaseBegan", "touch.type != UITouchTypeDirect",
                      "[event touchesForWindow:w]", "self.began(w, touch.timestamp)"):
            self.assertIn(token, touch)
        self.assertEqual(set(re.findall(r"\btouch\.(\w+)", UI)), {"window", "view", "timestamp", "type", "phase"})
        self.assertNotRegex(UI, r"(?im)locationinview|coalescedTouches|predictedTouches|@property.*\b(UIEvent|UITouch)\b|"
                                r"allTouches|^.*\b(NSLog|os_log|NSURL\w*|NSUserDefaults|UIPasteboard|NSFile\w*|"
                                r"AVAudio\w*|AVPlayer|IOHID\w*|socket|connect|open|fopen|writeToFile)\b")
        self.assertNotIn("Check27Gesture", (APP/"Check27.xcodeproj/project.pbxproj").read_text())

    def test_manual_and_cancel_guards(self):
        setup = section("- (void)viewDidLoad", "- (BOOL)visible")
        self.assertIn("_pad.userInteractionEnabled = NO", setup)
        self.assertNotIn("prepare(", setup)
        self.assertNotIn("G81Start(", setup)
        begin = section("- (void)toggle", "- (void)inactive {")
        for token in ("if (sessionHeld) return", "![self visible] || !cool()", "G81Start(", "dispatch_after(",
                      "active && owner.round == active", "dispatch_async(_worker", "prepare(s)"):
            self.assertIn(token, begin)
        self.assertLess(begin.index("G81Start("), begin.index("prepare(s)"))
        self.assertIn("G81DurationSeconds = 6.", UI)
        for token in ("w.rootViewController == self", "w.isKeyWindow", "UISceneActivationStateForegroundActive",
                      "UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification", "sceneWillResignActive:",
                      "sceneDidEnterBackground:", "sceneDidDisconnect:", "didReceiveMemoryWarning", "viewWillDisappear:",
                      "NSProcessInfoThermalStateDidChangeNotification", "self.round != s"):
            self.assertIn(token, UI)
        finish = section("- (void)finish:", "- (BOOL)current:")
        for token in ("atomic_store(&s->cancelled, true)", "self.round = nil", "_window.measuring = NO",
                      "_pad.userInteractionEnabled = NO", "removeFromSuperlayer", "G81Finish(", "G81Report(",
                      "sessionHeld = _preparing || _token != 0"):
            self.assertIn(token, finish)
        self.assertNotIn("_stats.pending", finish)

    def test_one_change_per_accepted_token(self):
        tap = section("- (void)tapped:", "- (void)ready:")
        ordered = ("G81Tap(", "if (!token) return", "if (_token)", "_token = token", "dispatch_async(_worker",
                   "submit(s, layer, token", "presented:t encoded:encoded handled:handled")
        self.assertEqual([tap.index(t) for t in ordered], sorted(tap.index(t) for t in ordered))
        for name in ("G81Shown", "G81GPU", "G81Sent"):
            self.assertEqual(tap.count("result:weakWork token:token kind:"+name), 1)
        reply = section("- (void)result:", "- (void)tapped:")
        self.assertIn("if (![self current:s]) return", reply)
        self.assertIn("_token == token && !(_seen & kind)", reply)
        self.assertLess(reply.index("G81Presented("), reply.index("_stats.samples[token-1].signals"))
        self.assertLess(reply.index("_stats.samples[token-1].signals"), reply.index("++_handlers"))
        self.assertIn("if (_stats.stopped)", reply)
        self.assertNotIn("if (error ||", reply)
        for name in ("G81Submit", "G81Completed", "G81Presented"):
            self.assertEqual(reply.count(name+"("), 1)
        submit = section("static NSString *submit(", "static UILabel *label(")
        for action in ("[layer nextDrawable]", "[blit copyFromTexture:", "[drawable addPresentedHandler:",
                       "[cmd addCompletedHandler:", "[cmd presentDrawable:drawable]", "[cmd commit]"):
            self.assertEqual(submit.count(action), 1)
        self.assertIn("if (!allowed(s))", submit[submit.index("presentDrawable:"):submit.index("[cmd commit]")])
        times = ("[blit endEncoding]", "encoded = CACurrentMediaTime()", "allowedAt(s, encoded)",
                 "[drawable addPresentedHandler:", "handled = CACurrentMediaTime()", "frame.presentedTime",
                 "presented(t, encoded, handled)", "[cmd presentDrawable:drawable]", "[cmd commit]")
        self.assertEqual([submit.index(t) for t in times], sorted(submit.index(t) for t in times))
        self.assertIn("G81Presented(&_stats,token,presented,encoded,handled,now)", reply)
        self.assertIn("allowsNextDrawableTimeout = YES", UI)
        self.assertNotRegex(UI, r"waitUntil|dispatch_sync|dispatch_semaphore_wait|CADisplayLink|preferredFrame|presentAtTime")
        self.assertIn("PadW = 256, PadH = 64, Variants = 4", UI)
        self.assertIn("unsigned offset = (token-1) % Variants * PadW", submit)
        self.assertIn("unsigned left = 14 + i*64", UI)
        colors = re.findall(r"0xff\w{6}", section("const uint32_t colors", "const size_t pitch"))
        self.assertEqual(len(set(colors)), 4)
        for i in range(4):
            self.assertLessEqual(14+i*64+36, 256)
        self.assertNotIn("stamp", submit)

    @unittest.skipUnless(sys.platform == "darwin", "uses plutil")
    def test_private_project(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)/"manual"
            TOOL["export"](dest)
            files = TOOL["sources"]()
            self.assertEqual(set(files), {"Check27Gesture.m", "Check27GestureStats.h", "PrivacyInfo.xcprivacy",
                                          "Info.plist", "Check27Gesture.xcodeproj/project.pbxproj"})
            self.assertEqual(files["PrivacyInfo.xcprivacy"], (APP/"PrivacyInfo.xcprivacy").read_bytes())
            info = plistlib.loads(files["Info.plist"])
            self.assertFalse(info["UIApplicationSceneManifest"]["UIApplicationSupportsMultipleScenes"])
            self.assertFalse(any(k.endswith("UsageDescription") for k in info))
            objects = plistlib.loads(files[TOOL["PBX"]])["objects"]
            target, = (o for o in objects.values() if o["isa"] == "PBXNativeTarget")
            self.assertEqual(target["name"], "Check27Gesture")
            def phase(isa):
                obj, = (o for o in objects.values() if o["isa"] == isa)
                return [objects[objects[k]["fileRef"]]["path"] for k in obj["files"]]
            self.assertEqual(phase("PBXSourcesBuildPhase"), ["Check27Gesture.m"])
            self.assertEqual(phase("PBXResourcesBuildPhase"), ["PrivacyInfo.xcprivacy"])
            self.assertEqual(phase("PBXFrameworksBuildPhase"), [])
            for ref in objects[target["buildConfigurationList"]]["buildConfigurations"]:
                settings = objects[ref]["buildSettings"]
                self.assertEqual(settings["ARCHS"], "arm64")
                self.assertEqual(settings["SUPPORTED_PLATFORMS"], "iphoneos")
                self.assertEqual(settings["OTHER_LDFLAGS"], ["$(inherited)", *TOOL["LINK"]])
                self.assertNotIn("CODE_SIGN_ENTITLEMENTS", settings)
                self.assertNotIn("DEVELOPMENT_TEAM", settings)
            with self.assertRaises(ValueError):
                TOOL["export"](dest)
            for name, data in files.items():
                (dest/name).write_bytes(data[:-1])
                with self.assertRaises(ValueError, msg=name):
                    TOOL["verify"](dest)
                (dest/name).write_bytes(data)
            stray = dest/"Other.m"
            stray.touch()
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)
            stray.unlink()
            path = dest/TOOL["SOURCE"]
            path.unlink()
            path.symlink_to(APP/TOOL["SOURCE"])
            with self.assertRaises(ValueError):
                TOOL["verify"](dest)

    def test_link_audit(self):
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td)/"fake"
            data = (b"sendEvent:\0touchesBegan:withEvent:\0touchesForWindow:\0nextDrawable\0presentDrawable:\0"
                    b"commit\0addCompletedHandler:\0addPresentedHandler:\0presentedTime\0systemUptime\0")
            binary.write_bytes(data)
            out = {"-archs": "arm64", "-l": "platform 2\nminos 27.0", "-L": "fake:\n/usr/lib/libSystem.B.dylib",
                   "-uj": "_UIApplicationMain\n_MTLCreateSystemDefaultDevice\n_CACurrentMediaTime\n"
                          "_OBJC_CLASS_$_CAMetalLayer\n_OBJC_CLASS_$_UIWindow"}
            with patch.dict(TOOL["audit"].__globals__, run=lambda *args: out[args[2]]):
                TOOL["audit"](binary)
                for flag, text in (("-archs", "arm64e"), ("-l", out["-l"]+"\nLC_CODE_SIGNATURE"),
                                   ("-l", "platform 1\nminos 27.0"), ("-L", "fake:\n@rpath/Other.dylib"),
                                   ("-uj", out["-uj"]+"\n_NSLog"), ("-uj", out["-uj"]+"\n_socket"),
                                   ("-uj", out["-uj"]+"\n_AudioQueueNewOutput")):
                    with patch.dict(out, {flag: text}), self.assertRaises(ValueError):
                        TOOL["audit"](binary)
                for bad in (b"locationInView:", b"setPreferredFrameRateRange:", b"waitUntilCompleted"):
                    binary.write_bytes(data+bad)
                    with self.assertRaises(ValueError):
                        TOOL["audit"](binary)


if __name__ == "__main__":
    unittest.main()
