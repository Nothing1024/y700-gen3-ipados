# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Static foreground boundaries. No SDK, host app, files from the media bundle or device."""
from pathlib import Path
import re
import unittest


SOURCE = (Path(__file__).resolve().parents[1]/"tools/tb321fu-check27/Check27SystemHD.m").read_text()


def section(start, end):
    pos = SOURCE.index(start)
    return SOURCE[pos:SOURCE.index(end, pos)]


class SystemHDPage(unittest.TestCase):
    def ordered(self, body, *tokens):
        end = 0
        for text in tokens:
            index = body.find(text, end)
            self.assertGreaterEqual(index, end, text)
            end = index + len(text)

    def test_manual_and_isolated(self):
        self.assertEqual(SOURCE.count("HDRead82Until("), 1)
        self.assertEqual(SOURCE.count("@selector(toggle)"), 1)
        self.assertIn("HDMedia82ClipCount == 4", SOURCE)
        self.assertIn('initWithItems:@[@"1080p · 30 帧", @"2160p · 4 帧"]', SOURCE)
        self.assertIn('initWithItems:@[@"H.264", @"HEVC"]', SOURCE)
        self.assertIn("size < 2 && codec < 2 ? (unsigned)(size*2+codec) : HDMedia82ClipCount", SOURCE)
        self.assertIn("self.window.rootViewController = [SystemHDController new]", SOURCE)
        self.assertNotRegex(SOURCE, r"AVPlayer|AVAudio|AudioToolbox|AVAsset|IOSurface|VideoToolbox|CVPixelBuffer|"
                            r"Metal|NSJSON|NSURL|NSFile|NSBundle|PHPhoto|UIImagePicker|UIPasteboard|"
                            r"NSUserDefaults|NSLog|os_log|writeToFile|dispatch_sync|dispatch_group_wait|"
                            r"beginBackgroundTask|\b(open|fopen|socket|connect|read|write)\s*\(")
        # Main can only fetch from the fixed local worker via the chosen index.
        self.assertNotIn(".mp4", SOURCE)
        self.assertNotIn("[self toggle]", SOURCE)
        self.assertNotIn("UIImage imageNamed", SOURCE)

    def test_six_seconds_including_queue_and_first_image(self):
        self.assertIn("clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)", SOURCE)
        self.assertIn("t >= tap && t < deadline", SOURCE)
        toggle = section("- (void)toggle", "- (void)inactive {")
        self.ordered(toggle, "if (_busy)", "tap = clockNS()", "if (activeRead)", "tap + 6ull*NSEC_PER_SEC",
                     "slot >= HDMedia82ClipCount", "activeRead = self.job = job", "_busy = YES",
                     "now < tap || now >= deadline", "dispatch_after(", "(int64_t)(deadline-now)",
                     "page->_busy && page.job == job && !job.cancelled", "dispatch_group_async(group,_worker,",
                     "@autoreleasepool", "!job.cancelled && cool() && within(tap,deadline)",
                     "if (!eligible()) return;", "HDRead82Until(slot,deadline,eligible)",
                     "if (!eligible()) return;", "summarize(row,slot,&detail,&pixels)", "if (eligible())")
        worker = section("dispatch_group_async(", "dispatch_group_notify(")
        self.assertNotRegex(worker, r"\b(self|owner|page|UIImage|UIView|UIWindow|activeRead)\b|->_")
        self.assertIn("DISPATCH_QUEUE_SERIAL", SOURCE)
        tail = section("dispatch_group_notify(", "- (void)inactive {")
        self.ordered(tail, "dispatch_get_main_queue()", "if (activeRead != job) return", "activeRead = nil",
                     "!page->_busy || page.job != job", "[page accept:job", "picture(gray)",
                     "[page accept:job", "page->_still.image = still", "[page accept:job", "page->_busy = NO")
        self.assertNotIn("page.job = nil", tail)

    def test_window_cancel_and_retirement(self):
        visible = section("- (BOOL)visible", "- (void)controls")
        for condition in ("UISceneActivationStateForegroundActive", "_scene == w.windowScene", "w.isKeyWindow",
                          "w.rootViewController == self", "CGRectEqualToRect(self.view.bounds,_bounds)",
                          "CGRectContainsRect", "_button.window == w"):
            self.assertIn(condition, visible)
        for token in ("UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                      "NSProcessInfoThermalStateDidChangeNotification", "NSProcessInfoThermalStateNominal",
                      "NSProcessInfoThermalStateFair", "didReceiveMemoryWarning", "viewWillDisappear",
                      "sceneDidEnterBackground:", "sceneWillResignActive:", "sceneDidDisconnect:"):
            self.assertIn(token, SOURCE)
        stop = section("- (void)stop:", "- (BOOL)accept:")
        self.assertIn("[self.job cancel]", stop)
        self.assertIn("[self clear]", stop)
        self.assertNotRegex(stop, r"activeRead\s*=|_busy\s*=|self.job\s*=")
        cleared = section("- (void)clear", "- (void)selected")
        self.assertIn("_still.image = nil", cleared)
        self.assertIn('_details.text = @""', cleared)
        self.assertIn("self.job = nil", section("- (void)selected", "- (void)stop:"))
        self.assertIn("if (self.job == job)", section("- (void)thermal:", "- (void)viewDidLayoutSubviews"))
        for guard in ("!_busy", "self.job != job", "job.cancelled", "index != [self slot]", "![self visible]",
                      "!cool()", "!within(tap,deadline)"):
            self.assertIn(guard, section("- (BOOL)accept:", "- (void)toggle"))

    def test_counts_and_missing_timing_are_not_strict_success(self):
        report = section("static NSString *summarize(", "static UIImage *picture(")
        for key in ("single_video_no_audio", "mp4_verified_bytes", "completed", "frames", "empty_markers",
                    "nv12_bytes", "pts_match", "pts_absent", "dts_match", "dts_absent", "duration_match", "duration_invalid",
                    "strict_timing", "crc", "crc_match", "all", "stage", "error", "reader_to_eof_us"):
            self.assertIn('@"'+key+'"', report)
        for condition in ("crc.count != frames", "frames*m->nv12Bytes", "== m->crc[i]", "verified != m->bytes",
                          "!tracks || !eof", "frames != m->count", "matched != frames", "all != m->all",
                          "pts != frames", "noPTS > frames-pts", "dts + noDTS != frames", "duration + noDuration != frames",
                          "strict != ok", "partial != (noDTS || noDuration)", "first < start || first > end"):
            self.assertIn(condition, report)
        self.ordered(report, "*gray = nil", 'isEqualToString:@"ok"', 'isEqualToString:@"decoded_pts"',
                     "if (!ok && !partial)", 'why[stage]', "error || verified != m->bytes", "strict != ok",
                     'row[@"luma160"]', "data.length != StillBytes", "crc32(0,data.bytes,StillBytes)",
                     "firstLumaCRC[index]", "*gray = [data copy]", "return ok ?")
        self.assertIn("DTS 或时长缺测", report)
        self.assertIn("首个差异", report)
        self.assertIn("前 %u 帧", report)
        self.assertIn("未取得可读图像", report)

    def test_only_pinned_grayscale_bytes_can_form_the_still(self):
        self.assertIn("StillWidth = 160, StillHeight = 90, StillBytes = StillWidth * StillHeight", SOURCE)
        constants = re.search(r"firstLumaCRC\[4\] = \{([0-9u,]+)\}", SOURCE).group(1)
        self.assertEqual([int(x.removesuffix("u")) for x in constants.split(",")],
                         [1771322052, 2786054229, 2344266497, 2463468966])
        picture = section("static UIImage *picture(", "static UILabel *label(")
        self.ordered(picture, "gray.length != StillBytes", "CGDataProviderCreateWithCFData",
                     "CGColorSpaceCreateDeviceGray", "CGImageCreate(StillWidth,StillHeight,8,8,StillWidth,space",
                     "kCGImageAlphaNone", "[UIImage imageWithCGImage:image]", "CGImageRelease",
                     "CGColorSpaceRelease", "CGDataProviderRelease")
        self.assertNotRegex(picture, r"calloc|malloc|memcpy|drawInRect|imageWithData")
        self.assertEqual(SOURCE.count("CGImageCreate("), 1)
        self.assertIn("无法判断是否硬件加速或屏幕实际呈现", SOURCE)


if __name__ == "__main__":
    unittest.main()
