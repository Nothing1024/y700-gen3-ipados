# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Source contracts + deterministic main/worker replay. No codec, UIKit or device."""
from pathlib import Path
import math
import unittest

SOURCE = (Path(__file__).resolve().parents[1] / "tools/tb321fu-check27/Check27HDPlay.m").read_text()
PERIOD = 1 / 30


def source_section(start, end):
    return SOURCE[SOURCE.index(start):SOURCE.index(end, SOURCE.index(start) + len(start))]


class Contract(unittest.TestCase):
    def ordered(self, section, *tokens):
        cursor = 0
        for token in tokens:
            cursor = section.index(token, cursor) + len(token)

    def test_opt_in_and_one_shot(self):
        self.assertEqual(SOURCE.count("UIApplicationMain("), 1)
        self.assertEqual(SOURCE.count("RunHDPlay108("), 1)
        self.assertIn("!CHECK27_HD_PLAY || !CHECK27_PREVIEW_HD", SOURCE)
        self.assertNotIn("[self toggle]", SOURCE)
        self.ordered(source_section("- (void)toggle", "- (void)inactive {"),
                     "start = CACurrentMediaTime()", "deadline = start + HDSeconds",
                     "if (self.run)", "if (active108)", "history108[index]",
                     "!cool108()", "![self visible]", "job.wake = dispatch_semaphore_create(0)",
                     "active108 = job", "history108[index] =", "self.run = job",
                     "CAFrameRateRangeMake(30, 30, 30)", "repeats:NO", "[self startWorker:job]")
        for forbidden in ("AVPlayer", "Audio", "NSURL", "VideoToolbox", "IOSurface", "NSLog(",
                          "dispatch_sync(", "DISPATCH_TIME_FOREVER", "beginBackgroundTask",
                          "idleTimerDisabled", "RunPreviewHDUntil(", "PreviewAhead107"):
            self.assertNotIn(forbidden, SOURCE)

    def test_guarded_single_handoff(self):
        worker = source_section("- (void)startWorker:", "- (void)toggle")
        self.assertEqual(SOURCE.count("dispatch_semaphore_wait("), 1)
        self.ordered(worker, "dispatch_group_async(tasks, _work", "HDPlaySink108 sink",
                     "frame != job.acknowledged", "!shape108(image)", "CGImageRetain(image)",
                     "dispatch_async(dispatch_get_main_queue()", "[owner receive:",
                     "job.deadline - CACurrentMediaTime()", "dispatch_semaphore_wait(job.wake",
                     "if (!allowed())", "job.acknowledged != frame + 1", "RunHDPlay108(job.hevc",
                     "dispatch_group_notify(tasks, dispatch_get_main_queue()", "active108 != job",
                     "status != PreviewHDOK", "owner->_pending", "owner->_received != HDCount108",
                     "owner->_assigned != HDCount108", "job.acknowledged != HDCount108",
                     "[owner accept:job]", "[owner finish:reason", "active108 = nil", "owner.run = nil")
        self.ordered(source_section("- (void)receive:", "- (void)tick:"), "[self accept:job]",
                     "_pending || frame >= HDCount108", "frame != _received", "frame != _assigned",
                     "frame != job.acknowledged", "_pending = image", "++_received")
        for expected in ("== 1920", "== 1080", "== 7680", "kCGImageAlphaPremultipliedLast",
                         "kCGBitmapByteOrder32Big", "now >= job.start && now < job.deadline"):
            self.assertIn(expected, SOURCE)

    def test_display_and_cleanup(self):
        tick = source_section("- (void)tick:", "- (void)startWorker:")
        self.ordered(tick, "link != _link", "target < _target", "target == _target",
                     "_assigned == HDCount108", "job.acknowledged == HDCount108 - 1",
                     "target >= _next", "CACurrentMediaTime() - _last >= interval108",
                     "[self accept:job]", "job.acknowledged = HDCount108", "dispatch_semaphore_signal",
                     "!_pending", "initWithCGImage:", "[self accept:job]", "_screen.image = picture",
                     "_pending = nil", "assignedAt = CACurrentMediaTime()", "[self accept:job]",
                     "++_assigned == HDCount108", "target + interval108", "else {",
                     "job.acknowledged = _assigned", "dispatch_semaphore_signal")
        self.ordered(source_section("- (void)finish:", "- (BOOL)accept:"), "job.cancelled = YES",
                     "[_link invalidate]", "[_timer invalidate]", "_screen.image = nil",
                     "_pending = nil", "dispatch_semaphore_signal(job.wake)")
        self.assertIn("赋图不证明实际显示或硬件解码", SOURCE)
        self.assertIn("if (gap >= .050) ++_longGaps", SOURCE)

    def test_lifecycle(self):
        self.ordered(SOURCE, "(void)cool108()", "NSProcessInfoThermalStateDidChangeNotification",
                     "UISceneActivationStateForegroundActive", "CGRectContainsRect", "CGRectEqualToRect")
        for token in ("UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification",
                      "sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:",
                      "scrollViewWillBeginDragging:", "viewWillTransitionToSize:", "viewWillDisappear:",
                      "didReceiveMemoryWarning", "owner.run == job && owner->_timer == timer"):
            self.assertIn(token, SOURCE)
        self.ordered(source_section("- (void)thermal:", "- (void)scrollViewWillBeginDragging:"),
                     "job.cancelled = YES", "dispatch_semaphore_signal(job.wake)", "NSThread.isMainThread",
                     "dispatch_async(dispatch_get_main_queue()", "self.run == job")


class Flow:
    """Independent replay of frame ownership, target phase and terminal conditions."""
    def __init__(self):
        self.received = self.assigned = self.ack = self.long = 0
        self.target = self.next = self.last = 0.
        self.screen = self.pending = None
        self.live = True

    def stop(self):
        self.live = False
        self.screen = self.pending = None

    def offer(self, n):
        if not self.live:
            return
        if self.pending is not None or not (n == self.assigned == self.ack == self.received < 30):
            self.stop()
            return
        self.pending = n
        self.received += 1

    def tick(self, target, now, slot=PERIOD):
        if not self.live:
            return
        if (not 0 <= now < 6 or not math.isfinite(target) or not math.isfinite(slot)
                or slot <= 0 or target <= 0 or target < self.target):
            self.stop()
            return
        if target == self.target:
            return
        self.target = target
        if self.assigned == 30:
            if self.ack == 29 and target >= self.next and now - self.last >= PERIOD:
                self.ack = 30
            return
        slop = min(PERIOD / 2 - 1e-6, slot / 2 + 1e-6)
        if self.pending is None or target + slop < self.next:
            return
        if not self.next or target > self.next + slop:
            self.next = target
        self.next += PERIOD
        if self.assigned and now <= self.last:
            self.stop()
            return
        self.long += bool(self.assigned and now - self.last >= .05)
        self.last = now
        self.screen, self.pending = self.pending, None
        self.assigned += 1
        if self.assigned == 30:
            self.next = target + PERIOD
        else:
            self.ack = self.assigned

    def done(self, valid=True, now=2.):
        passed = (self.live and valid and 0 <= now < 6 and self.pending is None
                  and self.received == self.assigned == self.ack == 30)
        self.stop()
        return passed


class Replay(unittest.TestCase):
    def clip(self):
        flow = Flow()
        for n in range(30):
            flow.offer(n)
            flow.tick((n + 1) * PERIOD, (n + 1) * PERIOD)
            self.assertEqual((flow.screen, flow.ack), (n, min(n + 1, 29)))
        return flow

    def test_terminal_hold_both_clocks(self):
        flow = self.clip()
        flow.tick(1.01, 1.034)
        self.assertEqual(flow.ack, 29)
        flow = self.clip()
        flow.tick(1.04, 1.02)
        self.assertEqual(flow.ack, 29)
        flow.tick(1.04, 1.05)
        self.assertEqual(flow.ack, 29)
        flow.tick(1.07, 1.06)
        self.assertEqual(flow.ack, 30)
        self.assertTrue(flow.done())
        self.assertIsNone(flow.screen)
        self.assertFalse(flow.done())

    def test_no_false_pass_or_stale_image(self):
        self.assertFalse(self.clip().done())
        for valid, now in ((False, 1.1), (True, 6.), (True, math.nan)):
            flow = self.clip()
            flow.tick(1.05, 1.04)
            self.assertEqual(flow.ack, 30)
            self.assertFalse(flow.done(valid, now))
            self.assertIsNone(flow.screen)
        for n in range(30):
            for phase in ("pending", "assigned"):
                flow = Flow()
                for i in range(n + 1):
                    flow.offer(i)
                    if phase == "assigned" or i != n:
                        flow.tick((i + 1) * PERIOD, (i + 1) * PERIOD)
                flow.stop()
                flow.offer(n + 1)
                flow.tick(1.05, 1.05)
                self.assertIsNone(flow.pending)
                self.assertIsNone(flow.screen)
                self.assertFalse(flow.done())

    def test_single_slot_and_clock_faults(self):
        for n in (0, 1, 29, 30):
            flow = Flow()
            flow.offer(0)
            flow.offer(n)
            self.assertFalse(flow.live)
        for target, now, slot in ((1., 6., PERIOD), (.05, .2, PERIOD), (math.nan, .2, PERIOD),
                                  (.2, .09, PERIOD), (.2, .2, 0.), (.2, .2, math.inf)):
            flow = Flow()
            flow.offer(0)
            flow.tick(.1, .1)
            flow.offer(1)
            flow.tick(target, now, slot)
            self.assertFalse(flow.live)
            self.assertEqual(flow.ack, 1)

    def test_variable_rate_and_late_reanchor(self):
        for hz in (30, 60, 75, 80, 90, 120, 144, 165):
            flow = Flow()
            for tick in range(2 * hz):
                if flow.ack == 30:
                    break
                if flow.received == flow.ack:
                    flow.offer(flow.ack)
                flow.tick((tick + 1) / hz, (tick + 1) / hz, 1 / hz)
            self.assertTrue(flow.done())
            self.assertEqual(flow.long, 0)
        flow = Flow()
        flow.offer(0)
        flow.tick(.05, .05)
        flow.offer(1)
        flow.tick(.2, .2)
        self.assertEqual(flow.long, 1)
        flow.offer(2)
        flow.tick(.21, .21, .01)
        self.assertEqual(flow.assigned, 2)


if __name__ == "__main__":
    unittest.main()
