# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline native source contracts only. No UI, WebKit, codec or platform tools."""
from pathlib import Path
import re
import unittest


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27-web"
SOURCE = (APP / "Check27Web.m").read_text()


def method(selector):
    start = SOURCE.index(selector)
    return SOURCE[start:SOURCE.index("\n}", start)]


class NativeWeb113(unittest.TestCase):
    def ordered(self, text, *parts):
        offset = 0
        for part in parts:
            self.assertIn(part, text[offset:], part)
            offset = text.index(part, offset) + len(part)

    def test_only_manual_local_page(self):
        self.assertEqual(set(re.findall(r"^#import [<\"]([^>\"]+)", SOURCE, re.M)),
                         {"Foundation/Foundation.h", "QuartzCore/QuartzCore.h",
                          "UIKit/UIKit.h", "WebKit/WebKit.h", "WebClip113.h"})
        for term in ("UIApplicationMain(", "WebClip113(", "loadHTMLString:", "[[WKWebView alloc]",
                     "nonPersistentDataStore", "timerWithTimeInterval:"):
            self.assertEqual(SOURCE.count(term), 1, term)
        self.assertNotIn("[self open:", SOURCE)
        self.assertEqual(SOURCE.count("@selector(open:)"), 2)
        for term in ("loadRequest:", "loadFileURL:", "loadData:", "loadURL:", "evaluateJavaScript:",
                     "callAsyncJavaScript:", "WKUserScript", "ScriptMessageHandler", "stringByEvaluating",
                     "NSUserDefaults", "NSLog(", "os_log", "UIPasteboard", "AVAudio", "AVPlayer",
                     "NSURLSession", "NSBundle", "NSURLRequest", "fileURL", "http:", "https:",
                     "idleTimerDisabled", "beginBackgroundTask", "repeats:YES", "dispatch_after("):
            self.assertNotIn(term, SOURCE, term)
        body = method("- (void)open:")
        self.ordered(body, "self.page || (sender != _avc && sender != _hevc)", "CACurrentMediaTime()",
                     "![self visible] || !cool113()", "[Page113 new]", "page.start = start",
                     "page.hevc = sender == _hevc", "self.page = page",
                     "_avc.enabled = _hevc.enabled = NO", "_stop.enabled = YES", "nonPersistentDataStore",
                     "[[WKWebView alloc]", "[self current:page]", "_web = web", "web.UIDelegate = self",
                     "web.navigationDelegate = self", "WebClip113(page.hevc)", "[self current:page]",
                     "Lifetime113 - (CACurrentMediaTime() - start)", "repeats:NO", "NSRunLoopCommonModes",
                     'loadHTMLString:html baseURL:[NSURL URLWithString:@"about:blank"]',
                     "[self current:page]", "if (!navigation)", "_navigation = navigation")
        self.assertIn("Lifetime113 = 30.", SOURCE)

    def test_inline_silent_and_no_popups(self):
        setup = method("- (void)open:")
        for rule in ("allowsInlineMediaPlayback = YES", "allowsPictureInPictureMediaPlayback = NO",
                     "allowsAirPlayForMediaPlayback = NO", "elementFullscreenEnabled = NO",
                     "mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeAll",
                     "javaScriptCanOpenWindowsAutomatically = NO", "textInteractionEnabled = NO",
                     "allowsLinkPreview = NO", "allowsBackForwardNavigationGestures = NO"):
            self.assertIn(rule, setup)
        for callback, decision in (("requestMediaCapturePermissionForOrigin:", "WKPermissionDecisionDeny"),
                                   ("requestDeviceOrientationAndMotionPermissionForOrigin:", "WKPermissionDecisionDeny"),
                                   ("requestGeolocationPermissionForOrigin:", "WKPermissionDecisionDeny"),
                                   ("runOpenPanelWithParameters:", "nil"), ("runJavaScriptAlertPanel", ""),
                                   ("runJavaScriptTextInputPanel", "nil"), ("runJavaScriptConfirmPanel", "NO")):
            body = method(callback)
            self.assertEqual(body.count("reply("), 1)
            self.ordered(body, f"reply({decision});", "[self deny:web]")
        self.ordered(method("createWebViewWithConfiguration:"), "[self deny:web]", "return nil;")
        self.assertNotIn("WKPermissionDecisionGrant", SOURCE)
        self.assertNotIn("WKPermissionDecisionPrompt", SOURCE)

    def test_no_navigation_after_initial_document(self):
        for kind, criteria in (("Action", ("!_actionSeen", "targetFrame.isMainFrame", "WKNavigationTypeOther",
                                          "!action.shouldPerformDownload", "action.request.URL.absoluteString")),
                               ("Response", ("!_responseSeen", "response.isForMainFrame", "response.canShowMIMEType",
                                             '@"text/html"', "response.response.URL.absoluteString"))):
            body = method("decidePolicyForNavigation" + kind + ":")
            self.assertEqual(body.count("decide("), 1)
            self.assertIn("!_loaded", body)
            self.ordered(body, "web == _web", "[self current:self.page]", *criteria, '@"about:blank"',
                         f"if (allow) _{kind.lower()}Seen = YES;",
                         f"decide(allow ? WKNavigation{kind}PolicyAllow : WKNavigation{kind}PolicyCancel);",
                         "if (!allow) [self deny:web]")
        self.ordered(method("didFinishNavigation:"), "web != _web", "[self current:page]", "_loaded || !navigation",
                     "navigation != _navigation", 'web.URL.absoluteString isEqualToString:@"about:blank"',
                     "_loaded = YES", "网页已载入")
        self.assertIn("web == _web", method("- (void)deny:"))
        self.assertIn("[self deny:web]", method("didReceiveServerRedirectForProvisionalNavigation:"))
        for name in ("didFailNavigation:", "didFailProvisionalNavigation:", "webViewWebContentProcessDidTerminate:"):
            self.ordered(method(name), "web == _web", "[self close:self.page")

    def test_stale_timer_and_immediate_teardown(self):
        close = method("- (void)close:")
        self.ordered(close, "!page || self.page != page", "self.page = nil", "[_timer invalidate]", "_timer = nil",
                     "_web = nil", "_navigation = nil", "web.userInteractionEnabled = NO", "web.hidden = YES",
                     "web.navigationDelegate = nil", "web.UIDelegate = nil", "[web stopLoading]",
                     "pauseAllMediaPlaybackWithCompletionHandler:nil", "closeAllMediaPresentationsWithCompletionHandler:nil",
                     "[web removeFromSuperview]", "_stop.enabled = NO", "_avc.enabled = _hevc.enabled = YES")
        self.assertIn("[weakSelf close:page", method("- (void)open:"))
        self.ordered(method("- (BOOL)current:"), "self.page != page", "!isfinite(age)", "age < 0", "age >= Lifetime113",
                     "page.hot || !cool113()", "![self visible]")
        for msg in ("reset", "inactive", "didReceiveMemoryWarning"):
            self.assertIn("[self close:self.page", SOURCE.split(f"- (void){msg} {{", 1)[1].split("}", 1)[0])

    def test_scene_heat_and_layout(self):
        self.ordered(method("- (void)viewDidLoad"), "@selector(reset)", "(void)cool113()",
                     "UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                     "NSProcessInfoThermalStateDidChangeNotification")
        self.ordered(method("- (void)thermal:"), "self.page", "cool113()", "page.hot = YES",
                     "NSThread.isMainThread", "dispatch_async(dispatch_get_main_queue()", "[self close:page")
        self.assertIn("NSProcessInfoThermalStateNominal || state == NSProcessInfoThermalStateFair", SOURCE)
        visible = method("- (BOOL)visible")
        for check in ("self.viewIfLoaded.window", "window.windowScene == scene", "window.isKeyWindow", "!window.hidden",
                      "window.rootViewController == self", "UISceneActivationStateForegroundActive",
                      "!self.presentedViewController", "CGRectGetWidth(_canvas.bounds) >= 260",
                      "CGRectGetHeight(_canvas.bounds) >= 180"):
            self.assertIn(check, visible)
        self.assertIn("[self current:self.page]", method("- (void)viewDidLayoutSubviews"))
        for edge in ("sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:"):
            self.ordered(method(edge), "self.window.windowScene", "inactive]")
        self.assertIn("[self inactive]", method("- (void)viewWillDisappear:"))
        self.assertNotIn("scrollEnabled = NO", SOURCE)
        for text in ("播放一次", "停止清空", "无音轨", "请目视确认"):
            self.assertIn(text, SOURCE)


if __name__ == "__main__":
    unittest.main()
