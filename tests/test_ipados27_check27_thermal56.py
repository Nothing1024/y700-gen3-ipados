# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise Check27's thermal observer registration with an isolated notification center."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

HOST = runpy.run_path(str(Path(__file__).with_name('test_ipados27_check27_status26.py')))

MODEL = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdatomic.h>

static _Atomic unsigned reads, level;
static unsigned registrations, unprimed, stopped, renderers;
@interface Info : NSObject @end
@implementation Info
+ (instancetype)processInfo { static Info *process; return process ?: (process = [Info new]); }
- (NSProcessInfoThermalState)thermalState { ++reads; return (NSProcessInfoThermalState)level; }
@end
#define NSProcessInfo Info
#define NSProcessInfoThermalStateDidChangeNotification @"synthetic-thermal"
#define UIWindowDidResignKeyNotification @"resign"
#define UIWindowDidBecomeHiddenNotification @"hide"
@interface Center : NSNotificationCenter
+ (instancetype)defaultCenter;
@end
@implementation Center
+ (instancetype)defaultCenter { static Center *local; return local ?: (local = [Center new]); }
- (void)addObserver:(id)who selector:(SEL)action name:(NSString *)name object:(id)obj {
    assert(NSThread.isMainThread);
    if ([name isEqual:NSProcessInfoThermalStateDidChangeNotification]) {
        ++registrations;
        if (!reads) { ++unprimed; return; } // Model the SDK's precondition.
    }
    [super addObserver:who selector:action name:name object:obj];
}
@end
#define NSNotificationCenter Center
// COOL

@interface Controller : NSObject {
    // FIELDS
}
@property(atomic,strong) NSProgress *imageRun, *textRun, *vtRun, *localRun;
@end
@implementation Controller
- (void)windowLost:(NSNotification *)note { (void)note; }
- (void)stopText:(NSString *)reason {
    assert(NSThread.isMainThread && [reason containsString:@"温控"]);
    ++stopped;
}
- (void)finish:(NSString *)reason { [self stopText:reason]; }
- (void)stopVT:(NSString *)reason { [self stopText:reason]; }
- (void)stopPreview:(NSString *)reason { [self stopText:reason]; }
#if CHECK27_PREVIEW && !CHECK27_PREVIEW_LOCAL
- (void)addPreviewTo:(id)body { (void)body; }
#endif
#if CHECK27_PREVIEW_RENDERER
- (void)addRendererTo:(id)body { (void)body; ++renderers; }
#endif
// METHODS
- (void)install {
    id body = nil;
    // LOAD
}
@end

static void drain(void) {
    __block BOOL done = NO;
    dispatch_async(dispatch_get_main_queue(), ^{ done = YES; });
    for (int i=0; !done && i<100; ++i)
        [NSRunLoop.mainRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.001]];
    assert(done);
}

int main(void) {
    @autoreleasepool {
        Controller *c = [Controller new];
        unsigned tasks = 2 + CHECK27_PREVIEW + CHECK27_PREVIEW_LOCAL;
        [c install];
        assert(renderers == CHECK27_PREVIEW_RENDERER);
        unsigned first = registrations;
        [c install]; // Rebuilding a controller's view must not multiply observers.
        assert(renderers == 2 * CHECK27_PREVIEW_RENDERER);
        printf("tasks=%u first=%u reloaded=%u unprimed=%u\n",tasks,first,registrations,unprimed);
        if (unprimed || first != tasks || registrations != tasks) return 1;
        for (unsigned k=0; k<tasks; ++k) {
            NSString *key = (@[@"imageRun", @"textRun", @"vtRun", @"localRun"])[k];
            for (unsigned i=0; i<16; ++i) {
                level = i%4;
                BOOL hot = level >= NSProcessInfoThermalStateSerious;
                BOOL offMain = i&4, replaced = i&8;
                assert(cool() == !hot);
                NSProgress *task = [NSProgress discreteProgressWithTotalUnitCount:1];
                [c setValue:task forKey:key];
                stopped = 0;
                void (^notify)(void) = ^{
                    assert(NSThread.isMainThread == !offMain);
                    [Center.defaultCenter postNotificationName:NSProcessInfoThermalStateDidChangeNotification
                                                        object:Info.processInfo];
                };
                if (!offMain) notify();
                else {
                    dispatch_semaphore_t done = dispatch_semaphore_create(0);
                    dispatch_async(dispatch_get_global_queue(0,0), ^{ notify(); dispatch_semaphore_signal(done); });
                    assert(!dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC)));
                }
                assert(task.cancelled == hot && !stopped);
                level = 0;
                if (replaced) [c setValue:[NSProgress discreteProgressWithTotalUnitCount:1] forKey:key];
                drain();
                assert(stopped == (hot && !replaced));
                if (replaced) assert(![[c valueForKey:key] isCancelled]);
                [c setValue:nil forKey:key];
            }
        }
    }
}
"""


def replay(source):
    def cut(start, stop):
        pos = source.index(start)
        return source[pos:source.index(stop, pos)]

    # Keep the original load order and guards. Omit UIKit layout and button creation.
    load = cut('    [scroll addSubview:body];', '    UILayoutGuide *safe').split('\n', 1)[1]
    # Keep all nested flags and their original closing directives.
    load += cut('#if CHECK27_PREVIEW\n    _previewScroll = scroll;', '    _names = @[').replace(
        '    _previewScroll = scroll;\n', '')
    load += cut('    [self addTextTo:body];', '    [body addArrangedSubview:')
    methods = cut('- (void)imageThermal:', '\n}') + '\n}\n'
    for kind, guard in (('text', '1'), ('vt', 'CHECK27_PREVIEW'), ('local', 'CHECK27_PREVIEW_LOCAL')):
        method = {'text': 'Text', 'vt': 'VT', 'local': 'Preview'}[kind]
        body = cut(f'- (void)add{method}To:', '\n}')
        start = body.rindex('\n', 0, body.index(f'@selector({kind}Thermal:)'))
        methods += f'#if {guard}\n- (void)add{method}To:(id)body {{ (void)body;\n'
        methods += body[start:body.index(';', start)+1] + '\n}\n'
        methods += cut(f'- (void){kind}Thermal:', '\n}') + '\n}\n#endif\n'
    return (MODEL.replace('// COOL', cut('static BOOL cool(void)', '\n}') + '\n}')
            .replace('// FIELDS', cut('dispatch_group_t _jobs;', '    UIButton *_textButton;'))
            .replace('// LOAD', load).replace('// METHODS', methods))


@unittest.skipUnless(sys.platform == 'darwin' and HOST['SDK'].is_dir(), 'requires macOS SDK')
class ThermalObservers(unittest.TestCase):
    def test_load_reentry_hot_gate_and_cancel(self):
        code = replay((HOST['HERE'] / 'Main.m').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            for preview, local, renderer in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (1, 0, 1), (1, 1, 1)):
                with self.subTest(preview=preview, local=local, renderer=renderer):
                    flags = (f'#define CHECK27_PREVIEW_LOCAL {local}\n'
                             f'#define CHECK27_PREVIEW_RENDERER {renderer}\n')
                    HOST['build_and_replay'](flags + code, HOST['HERE'], Path(tmp), preview)


if __name__ == '__main__':
    unittest.main()
