# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic scene transitions and clocks. Never instantiate UIKit or send input."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
APP = TESTS.parent / 'tools/tb321fu-check27'

MODEL = r'''
#import <Foundation/Foundation.h>
#include <assert.h>
static double now;
static BOOL hot, draining, missing;
static unsigned started, stopped;
static dispatch_block_t watchdog, heat;
static double CACurrentMediaTime(void) { return now; }
@interface Process : NSObject @end
@implementation Process
+ (instancetype)processInfo { return [Process new]; }
- (NSInteger)thermalState { return hot ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateNominal; }
@end
@class Check27ResumeRun;
@interface Fake : NSObject
@property BOOL isKeyWindow, hidden, enabled, isInteractivelyResizing, dragging, decelerating;
@property NSInteger activationState;
@property double timestamp, targetTimestamp;
@property(nonatomic,strong) Fake *window, *windowScene, *screen, *effectiveGeometry, *configuration;
@property(nonatomic,weak) id rootViewController;
@property(nonatomic,weak) Check27ResumeRun *resumeRun;
@property(nonatomic,copy) NSString *title, *text;
@end
static Fake *latest;
@implementation Fake
- (Fake *)displayLinkWithTarget:(id)target selector:(SEL)selector {
    assert(target && selector);
    if (missing) return nil;
    latest = [Fake new];
    return latest;
}
- (void)addToRunLoop:(NSRunLoop *)loop forMode:(NSString *)mode {
    assert(loop == NSRunLoop.mainRunLoop && mode == NSRunLoopCommonModes);
    ++started;
}
- (void)invalidate { ++stopped; }
- (void)syncGeometry:(BOOL)changed { (void)changed; }
- (void)setTouchForeground:(BOOL)active { if (active) now += .002; }
@end
#define NSProcessInfo Process
#define UISceneActivationStateForegroundActive 1
#define UIWindowDidBecomeKeyNotification @"test.key"
#define UIWindowDidBecomeVisibleNotification @"test.visible"
#define NSProcessInfoThermalStateDidChangeNotification @"test.thermal"
#define UIScene Fake
#define UIView Fake
#define UIButtonConfiguration Fake
#define UIScreen Fake
#define UIWindow Fake
#define UIWindowScene Fake
#define UIWindowSceneGeometry Fake
#define CADisplayLink Fake
#define TouchWindow Fake
#define dispatch_async(queue, block) do { heat = [block copy]; } while (0)
#define dispatch_after(when, queue, block) do { (void)(when); watchdog = [block copy]; } while (0)
#define TB_CHECK_RESUME_IMPLEMENTATION
#define CHECK27_PREVIEW 1
#define CHECK27_PREVIEW_RENDERER 1
#define CHECK27_PREVIEW_LOCAL 1
#define tb_frame_local_busy() draining
// MONITOR
@interface Controller : NSObject {
@public
    Check27ResumeRun *_resume;
    NSString *_lastResumeReport;
    Fake *_resumeButton, *_resumeStatus, *_observe, *_presentScroll;
    id _link, _path, _present, _renderer;
    dispatch_group_t _jobs;
}
@property BOOL running, textRun, previewing, vtRun;
@property(nonatomic,strong) id localRun;
@property(nonatomic,strong) Fake *viewIfLoaded;
@end
@implementation Controller
- (void)inactive {}
// ACTIONS
@end
@interface SceneDelegate : NSObject
@property(nonatomic,strong) Fake *window;
@end
@implementation SceneDelegate
// DELEGATE
@end

#define HAS(part) assert([c->_resumeStatus.text containsString:part])
static void note(NSString *name,id object) {
    [NSNotificationCenter.defaultCenter postNotificationName:name object:object];
}
int main(void) {
    @autoreleasepool {
        Controller *c = [Controller new];
        c->_jobs = dispatch_group_create();
        c->_resumeButton = [Fake new]; c->_resumeButton.configuration = [Fake new];
        c->_resumeStatus = [Fake new]; c->_observe = [Fake new]; c->_observe.enabled = YES;
        Fake *w = [Fake new], *scene = [Fake new];
        SceneDelegate *d = [SceneDelegate new]; d.window = w; w.windowScene = scene;
        c.viewIfLoaded = [Fake new]; c.viewIfLoaded.window = w; w.rootViewController = c;
        w.isKeyWindow = YES; scene.activationState = 1; scene.screen = [Fake new];
        scene.effectiveGeometry = [Fake new];
        [d sceneDidBecomeActive:scene]; assert(!c->_resume && !watchdog && !started);
        dispatch_group_enter(c->_jobs); [c toggleResume]; assert(!c->_resume); dispatch_group_leave(c->_jobs);
        c->_renderer = @1; [c toggleResume]; assert(!c->_resume); c->_renderer = nil;
        draining = YES; [c toggleResume]; assert(!c->_resume); draining = NO;
        hot = YES; [c toggleResume]; assert(!c->_resume); hot = NO;
        [c toggleResume]; assert(c->_resume && w.resumeRun && !watchdog && !started);
        [w.resumeRun observe:C63Resign scene:[Fake new]]; // another scene cannot arm or terminate this one
        [w.resumeRun lost:w]; [d sceneWillResignActive:scene];
        [d sceneDidEnterBackground:scene]; assert(!watchdog && !started);
        now = 9.2; [d sceneWillEnterForeground:scene]; w.isKeyWindow = NO; w.hidden = YES;
        assert(!watchdog && !started);
        now = 10.; [d sceneDidBecomeActive:scene]; assert(!started && watchdog);
        dispatch_block_t old = watchdog;
        now = 10.18; w.isKeyWindow = YES; w.hidden = NO;
        note(@"test.key",[Fake new]); assert(!started);
        note(@"test.visible",w); note(@"test.key",w); assert(started == 1);
        Fake *previous = latest;
        latest.timestamp = 10.18; latest.targetTimestamp = 10.19;
        now = 10.21; [w.resumeRun tick:latest];
        assert(!w.resumeRun && !c->_resume && stopped == 1);
        HAS(@"回前台通知到激活 800.00 ms"); HAS(@"通知到首拍 1010.00 ms");
        HAS(@"经后台"); HAS(@"210.00 ms"); HAS(@"等窗及注册 178.00"); HAS(@"等回调 30.00"); HAS(@"迟于目标 20.00");
        hot = YES; [c toggleResume]; HAS(@"未开启"); HAS(@"上次观察（未更新）"); HAS(@"1010.00 ms");
        NSString *retained = [c->_resumeStatus.text copy];
        [c toggleResume]; assert([retained isEqualToString:c->_resumeStatus.text]); hot = NO;
        assert(!w.resumeRun && !c->_resume && started == stopped);
        [c toggleResume]; assert(![c->_resumeStatus.text containsString:@"上次观察"]);
        [d sceneWillResignActive:scene]; now = 12.; [d sceneDidBecomeActive:scene];
        [w.resumeRun lost:[Fake new]]; old(); [w.resumeRun tick:previous];
        assert(started == 2 && stopped == 1 && c->_resume);
        latest.timestamp = 11.997; latest.targetTimestamp = 12.012;
        now = 12.01; [w.resumeRun tick:latest];
        assert(![c->_resumeStatus.text containsString:@"回前台通知"]);
        HAS(@"仅失活"); HAS(@"10.00 ms"); HAS(@"周期跨激活"); assert(stopped == 2);
        [c toggleResume]; [d sceneWillResignActive:scene]; [d sceneDidEnterBackground:scene];
        [d sceneDidBecomeActive:scene]; HAS(@"未配对"); assert(started == stopped);
        [c toggleResume]; [d sceneWillResignActive:scene];
        w.windowScene = [Fake new]; [d sceneDidBecomeActive:w.windowScene];
        HAS(@"窗口"); assert(!w.resumeRun && !c->_resume && started == stopped); w.windowScene = scene;
        [c toggleResume]; [c toggleResume]; HAS(@"手动取消");
        for (int i = 0; i < 9; ++i) {
            [c toggleResume]; [d sceneWillResignActive:scene];
            now = 20 + 2*i; missing = i==7; w.isKeyWindow = i!=8;
            [d sceneDidBecomeActive:scene]; missing = NO;
            switch (i) {
                case 0: [w.resumeRun lost:w]; HAS(@"焦点"); break;
                case 1: [d sceneWillResignActive:scene]; HAS(@"再次失活"); break;
                case 2: [d sceneDidDisconnect:scene]; HAS(@"离开"); break;
                case 3: now += 1.; watchdog(); HAS(@"首拍超时"); HAS(@"仅失活后重新激活"); break;
                case 4: hot = YES; note(@"test.thermal",nil); note(@"test.thermal",nil); hot = NO;
                        [w.resumeRun tick:latest]; HAS(@"温控中止"); break;
                case 5: heat(); heat(); scene.screen = [Fake new]; [w.resumeRun tick:latest]; HAS(@"屏幕"); break;
                case 6: c.running = YES; [w.resumeRun tick:latest]; c.running = NO; HAS(@"其他检查"); break;
                case 7: HAS(@"无法创建"); break;
                case 8: now += 1.; watchdog(); HAS(@"窗口就绪"); break;
            }
            assert(!w.resumeRun && !c->_resume && started == stopped);
            w.isKeyWindow = YES;
        }
        // The same timeout after a full background transition must remain distinguishable.
        [c toggleResume]; [d sceneWillResignActive:scene]; [d sceneDidEnterBackground:scene];
        now = 40.; [d sceneWillEnterForeground:scene]; now = 40.2; [d sceneDidBecomeActive:scene];
        now += 1.; watchdog(); HAS(@"首拍超时"); HAS(@"经后台重新激活");
        assert(![c->_resumeStatus.text containsString:@" ms"]);
        assert(!w.resumeRun && !c->_resume && started == stopped);
        const double returned[] = {NAN, INFINITY, -1., 50.001, 50., 48.75};
        for (unsigned i=0; i<6; ++i) {
            [c toggleResume]; [d sceneWillResignActive:scene]; [d sceneDidEnterBackground:scene];
            now = returned[i]; [d sceneWillEnterForeground:scene];
            now = 50.; [d sceneWillEnterForeground:[Fake new]]; // unrelated event cannot replace the mark
            [d sceneDidBecomeActive:scene]; assert(c->_resume && started == stopped + 1);
            latest.timestamp = 50.005; latest.targetTimestamp = 50.018;
            now = 50.01; [w.resumeRun tick:latest];
            HAS(@"经后台"); HAS(@"激活到首次回调 10.00 ms");
            if (i < 4) HAS(@"回前台通知计时缺测");
            else if (i == 4) HAS(@"回前台通知到激活 0.00 ms，通知到首拍 10.00 ms");
            else HAS(@"回前台通知到激活 1250.00 ms，通知到首拍 1260.00 ms");
            assert(!w.resumeRun && !c->_resume && started == stopped);
        }
    }
}
'''


class Resume(unittest.TestCase):
    def replay(self, files, *extra):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = dict(os.environ, TMPDIR=temp)
            env.pop('SDKROOT', None)
            for name, code in files.items():
                (root / name).write_text(code)
            command = ['cc', '-Wall', '-Wextra', '-Werror', '-I', APP, *files, *extra, '-o', 'replay']
            subprocess.run(command, cwd=root, env=env, check=True, timeout=20)
            subprocess.run([root / 'replay'], cwd=root, env=env, check=True, timeout=5)

    @unittest.skipUnless(shutil.which('cc'), 'requires C compiler')
    def test_transition_model(self):
        self.replay({'test.c': (TESTS / 'ipados27_check27_resume63.c').read_text()}, '-std=c11')

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Foundation')
    def test_one_window(self):
        source = (APP / 'Main.m').read_text()
        header = (APP / 'Check27Resume.h').read_text()
        for line in ('#pragma once', '#import <UIKit/UIKit.h>', '#import <QuartzCore/QuartzCore.h>'):
            header = header.replace(line, '')
        actions = source[source.index('- (BOOL)resumeIdle {'):source.index('\n#endif\n\n#if TARGET_OS_IOS\n- (void)addPresentTo:')]
        delegate = source[source.index('- (void)windowScene:'):source.index('@end', source.index('@implementation SceneDelegate'))]
        code = MODEL.replace('// MONITOR', header).replace('// ACTIONS', actions).replace('// DELEGATE', delegate)
        self.replay({'test.m': code}, '-fobjc-arc', '-fno-autolink', '-framework', 'Foundation')


if __name__ == '__main__':
    unittest.main()
