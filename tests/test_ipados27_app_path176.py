# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the actual App27 Wi-Fi path function with a fake monitor and private serial queues."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27/TbApp27.m'

STUB = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdbool.h>
#include <string.h>

typedef NSNumber *nw_path_t;
typedef void (^Update)(nw_path_t);
@interface FakeMonitor : NSObject
@property(nonatomic,strong) dispatch_queue_t queue;
@property(nonatomic,copy) Update update;
@end
@implementation FakeMonitor @end
typedef FakeMonitor *nw_path_monitor_t;
enum { nw_interface_type_wifi=17, nw_path_status_satisfied=1,
       nw_path_status_unsatisfied=2, nw_path_status_satisfiable=3 };
enum Mode { NoMonitor, Silence, Normal, NoRoute, OnDemand, Unknown, Two,
            ExpireThenFinish, RemainInFlight };
static enum Mode mode;
static unsigned started, cancelled, waited, synchronized;
static __weak FakeMonitor *weakMonitor;
static __weak dispatch_semaphore_t weakFirst;
static __weak Update weakUpdate;
static dispatch_semaphore_t entered, releaseUpdate;
static dispatch_queue_t pendingQueue;

static nw_path_monitor_t nw_path_monitor_create_with_type(int type) {
    assert(type==nw_interface_type_wifi && !weakMonitor);
    return mode==NoMonitor ? nil : [FakeMonitor new];
}
static void nw_path_monitor_set_queue(FakeMonitor *m, dispatch_queue_t q) {
    assert(q && q!=dispatch_get_main_queue());
    weakMonitor=m;
    m.queue=q;
}
static void nw_path_monitor_set_update_handler(FakeMonitor *m, Update b) {
    assert(b); m.update=b;
}
static void gate(dispatch_semaphore_t sem) {
    assert(dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC))==0);
}
static int nw_path_get_status(nw_path_t path) {
    if (path.intValue==0x1f1) {
        dispatch_semaphore_signal(entered);
        gate(releaseUpdate);  // Stop inside the update, before it can signal first.
    }
    return path.intValue & 15;
}
static bool nw_path_uses_interface_type(nw_path_t path, int type) {
    assert(type==nw_interface_type_wifi); return path.intValue & 0x10;
}
static bool nw_path_has_ipv4(nw_path_t p) { return p.intValue & 0x20; }
static bool nw_path_has_ipv6(nw_path_t p) { return p.intValue & 0x40; }
static bool nw_path_has_dns(nw_path_t p) { return p.intValue & 0x80; }
static void nw_path_monitor_start(FakeMonitor *m) {
    assert(m.queue && m.update && started==cancelled);
    ++started;
    Update b=m.update;
    if (mode==Silence) return;
    if (mode==ExpireThenFinish || mode==RemainInFlight) {
        assert(!pendingQueue);
        entered=dispatch_semaphore_create(0);
        releaseUpdate=dispatch_semaphore_create(0);
        weakUpdate=b;
        pendingQueue=m.queue;
        dispatch_async(m.queue, ^{ b(@0x1f1); });
        gate(entered);
        return;
    }
    dispatch_sync(m.queue, ^{
        if (mode==Two || mode==Normal) b(@0xf1);
        if (mode==Two || mode==NoRoute) b(@2);
        if (mode==OnDemand) b(@3);
        if (mode==Unknown) b(@4);
    });
}
static void nw_path_monitor_cancel(FakeMonitor *m) {
    assert(m==weakMonitor && m.update && m.queue && started==cancelled+1);
    ++cancelled;
    // The in-flight block is now the only owner of its callback state.
    m.update=nil; m.queue=nil;
}
static dispatch_time_t testDeadline(dispatch_time_t origin, int64_t budget) {
    assert(origin==DISPATCH_TIME_NOW && budget==2*NSEC_PER_SEC);
    return DISPATCH_TIME_NOW; // No sleeps or real two-second waits.
}
static long testWait(dispatch_semaphore_t sem, dispatch_time_t deadline) {
    assert(deadline==DISPATCH_TIME_NOW);
    ++waited;
    const long result=dispatch_semaphore_wait(sem, deadline);
    if (mode==ExpireThenFinish || mode==RemainInFlight) {
        assert(result!=0);
        weakFirst=sem;
        if (mode==ExpireThenFinish) {
            dispatch_semaphore_signal(releaseUpdate);
            dispatch_sync(pendingQueue, ^{}); // Finish between timeout and cancellation.
        }
    }
    return result;
}
static void testReadback(dispatch_queue_t queue, dispatch_block_t block) {
    ++synchronized;
    assert(queue!=dispatch_get_main_queue());
    assert(mode!=RemainInFlight); // A timeout must never wait for the stalled update.
    dispatch_sync(queue,block);
}
#define dispatch_time testDeadline
#define dispatch_semaphore_wait testWait
#define dispatch_sync testReadback
"""
MAIN = r"""
#undef dispatch_time
#undef dispatch_semaphore_wait
#undef dispatch_sync
static void check(enum Mode m, const char *state, unsigned count, bool flags) {
    mode=m;
    const unsigned before=started, syncs=synchronized;
    @autoreleasepool {
        const struct Path p=observe_path();
        assert(!strcmp(p.state,state) && p.callbacks==count);
        assert(p.wifi==flags && p.v4==flags && p.v6==flags && p.dns==flags);
    }
    assert(!weakMonitor && started==before+(m!=NoMonitor));
    assert(started==cancelled && started==waited && synchronized==syncs+(count!=0));
}
int main(void) {
    @autoreleasepool {
        check(NoMonitor,"unavailable",0,false);
        check(Silence,"timeout",0,false);
        check(Normal,"satisfied",1,true);
        check(NoRoute,"unsatisfied",1,false);
        check(OnDemand,"satisfiable",1,false);
        check(Unknown,"invalid",1,false);
        check(Two,"unsatisfied",2,false);
        check(ExpireThenFinish,"timeout",0,false);
        assert(!weakFirst && !weakUpdate);
        pendingQueue=nil;
        check(RemainInFlight,"timeout",0,false);
        assert(weakFirst && weakUpdate);
        // A fresh observation must complete while the old callback is still stopped.
        check(NoRoute,"unsatisfied",1,false);
        assert(weakFirst && weakUpdate);
        dispatch_semaphore_signal(releaseUpdate);
        dispatch_sync(pendingQueue, ^{});
        pendingQueue=nil;
        assert(!weakFirst && !weakUpdate);
        check(Silence,"timeout",0,false);
        assert(started==10 && cancelled==10 && synchronized==6);
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'requires macOS SDK')
class AppPath176(unittest.TestCase):
    def test_callback_timeout_and_ownership(self):
        text = APP.read_text()
        start = text.index('struct Path {')
        fields = text[start:text.index('struct Interface {', start)]
        start = text.index('static struct Path observe_path(void)')
        function = text[start:text.index('\n}', start) + 2]
        with tempfile.TemporaryDirectory() as tmp:
            source, program = Path(tmp) / 'path.m', Path(tmp) / 'path'
            source.write_text(STUB + fields + function + '\n' + MAIN)
            env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
            subprocess.run(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fblocks','-O1',
                            '-Wall','-Wextra','-Werror',source,'-framework','Foundation','-o',program],
                           env=env, check=True, timeout=30)
            subprocess.run([program], env=env, check=True, timeout=8)
