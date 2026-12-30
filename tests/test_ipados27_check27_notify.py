# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise Check27 copyOnce with scripted command states and real local semaphores."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

MODEL = r"""
#import "Checks.h"
#import <CoreVideo/CoreVideo.h>
#import <IOSurface/IOSurfaceRef.h>
#import <Metal/Metal.h>
#import <dispatch/dispatch.h>
#include <assert.h>
#include <stdio.h>
#include <time.h>

enum { Normal, InitFails, StopBeforeCommit, StopWhileWaiting, Late, Missing, Early, Error,
       ErrorNoCode, CompletedWithError, CancelAtStatus, Unreadable, Mismatch, Unchanged, Timeout };
static int mode;
static BOOL active;
static unsigned hooks, commits, waits, notified, reads, polls, allocated;
static uint64_t deadline;
static MTLCommandBufferHandler delayed;
static __weak id pendingCommand;
static __weak dispatch_semaphore_t oldWake;

@interface Buffer : NSObject {
@public uint8_t bytes[32768];
}
@property BOOL destination;
@end
@implementation Buffer
- (NSUInteger)length { return sizeof bytes; }
- (void *)contents {
    if (_destination && commits) {
        assert(active && polls && mode != Error && mode != ErrorNoCode && mode != CompletedWithError);
        ++reads;
        if (mode == Unreadable) return NULL;
    }
    return bytes;
}
@end

// A single object models the interfaces used before and after commit.
@interface Command : NSObject
@property(copy) MTLCommandBufferHandler done;
@end
@implementation Command
- (id)newCommandQueue { return self; }
- (id)commandBuffer { return self; }
- (id)blitCommandEncoder { return self; }
- (Buffer *)newBufferWithLength:(NSUInteger)n options:(MTLResourceOptions)options {
    assert(n == 32768 && options == MTLResourceStorageModeShared && allocated < 2);
    Buffer *b = [Buffer new];
    b.destination = allocated++ == 1;
    return b;
}
- (void)copyFromBuffer:(Buffer *)in sourceOffset:(NSUInteger)x toBuffer:(Buffer *)out
     destinationOffset:(NSUInteger)y size:(NSUInteger)n {
    assert(!x && !y && n == 32768 && !in.destination && out.destination);
    for (unsigned i=0; i<n; ++i) {
        assert(in->bytes[i] == (uint8_t)((i * 29u) ^ (i >> 8) ^ 0xA5u));
        assert(out->bytes[i] == (uint8_t)~in->bytes[i]);
    }
    if (mode != Unchanged) memcpy(out->bytes, in->bytes, n);
    if (mode == Mismatch) {
        out->bytes[0] ^= 1; out->bytes[n/2] ^= 2; out->bytes[n-1] ^= 4;
    }
}
- (void)endEncoding {}
- (void)addCompletedHandler:(MTLCommandBufferHandler)handler {
    assert(handler && !hooks && !commits);
    ++hooks;
    self.done = handler;
    if (mode == StopBeforeCommit) active = NO;
}
- (void)commit {
    assert(active && !commits);
    ++commits;
    if (mode == StopWhileWaiting) {
        delayed = self.done;
        pendingCommand = self;
    } else if (mode != Late && mode != Missing && mode != Timeout && self.done) {
        self.done((id)self);
    }
}
- (MTLCommandBufferStatus)status {
    assert(commits && active);
    ++polls;
    if (mode == StopWhileWaiting || mode == Timeout) return MTLCommandBufferStatusCommitted;
    if ((mode == Missing || mode == Late || mode == Early) && polls == 1)
        return MTLCommandBufferStatusScheduled;
    if (mode == Early && polls == 2) return MTLCommandBufferStatusCommitted;
    if (mode == Error || mode == ErrorNoCode) return MTLCommandBufferStatusError;
    if (mode == CancelAtStatus) active = NO;
    return MTLCommandBufferStatusCompleted;
}
- (NSError *)error {
    return mode == Error || mode == CompletedWithError
        ? [NSError errorWithDomain:@"local" code:-9 userInfo:nil] : nil;
}
@end

static id<MTLDevice> local(void) { return (id)[Command new]; }
static __attribute__((unused)) dispatch_semaphore_t createWake(long n) {
    assert(n == 0 && !commits);
    if (mode == InitFails) return nil;
    dispatch_semaphore_t sem = dispatch_semaphore_create(n);
    if (mode == StopWhileWaiting) oldWake = sem;
    return sem;
}
static __attribute__((unused)) dispatch_time_t slice(dispatch_time_t now, int64_t dt) {
    assert(now == DISPATCH_TIME_NOW && dt == 2 * NSEC_PER_MSEC);
    return dispatch_time(now, dt);
}
static __attribute__((unused)) long sleepUntil(dispatch_semaphore_t sem, dispatch_time_t until) {
    assert(commits && hooks && until != DISPATCH_TIME_FOREVER);
    ++waits;
    if (mode == Late) {
        assert(!pendingCommand && delayed && oldWake && oldWake != sem);
        delayed((id)[Command new]);
        delayed = nil;
    }
    long expired = dispatch_semaphore_wait(sem, until);
    if (!expired) ++notified;
    if (mode == StopWhileWaiting) active = NO;
    return expired;
}
#define MTLCreateSystemDefaultDevice local
#define dispatch_semaphore_create createWake
#define dispatch_time slice
#define dispatch_semaphore_wait sleepUntil
#import "Checks.m"
void CheckVideo(unsigned row, BOOL hevc, CheckAllowed allowed, CheckResult result) {
    (void)row; (void)hevc; (void)allowed; (void)result; abort();
}
static void run(int scenario, NSString *expected, unsigned expectedReads) {
    @autoreleasepool {
        mode = scenario;
        active = YES;
        hooks = commits = waits = notified = reads = polls = allocated = 0;
        deadline = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) + CheckSeconds * NSEC_PER_SEC;
#ifndef FULL_TIMEOUT
        if (mode == Timeout) deadline = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) + 100 * NSEC_PER_MSEC;
#endif
        NSString *answer = copyOnce(^BOOL{
            return active && clock_gettime_nsec_np(CLOCK_UPTIME_RAW) < deadline;
        });
        if (mode == Normal && !hooks) {
            fputs("RED no command completion registered\n",stderr);
            exit(7);
        }
        assert(expected ? [expected isEqualToString:answer] : !answer);
        assert(hooks == (mode != InitFails));
        assert(commits == (mode != InitFails && mode != StopBeforeCommit));
        assert(reads == expectedReads);
    }
}
int main(void) {
    run(Normal,nil,1); assert(!waits);
    run(InitFails,@"等待初始化失败",0);
    run(StopBeforeCommit,@"未提交",0);
    run(StopWhileWaiting,@"已停止等待",0); assert(waits == 1 && !notified);
    run(Late,nil,1); assert(waits == 1 && !notified && !delayed && !oldWake);
    run(Missing,nil,1); assert(waits == 1 && !notified);
    run(Early,nil,1); assert(waits == 2 && notified == 1);
    run(Error,@"命令失败  -9",0);
    run(ErrorNoCode,@"命令失败  0",0);
    run(CompletedWithError,@"命令失败  -9",0);
    run(CancelAtStatus,@"已停止等待",0);
    run(Unreadable,@"无法读回",1);
    run(Mismatch,@"3 字节不符",1);
    run(Unchanged,@"32768 字节不符",1);
    run(Timeout,@"已停止等待",0); assert(waits && !notified);
#ifdef FULL_TIMEOUT
    uint64_t when = clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
    assert(when >= deadline);
    printf("4 s deadline, %u waits, %llu us past deadline, %u reads\n",
           waits, (when-deadline)/1000, reads);
#endif
    puts("15 notification cases passed");
    return 0;
}
"""


def exercise(folder, work, sanitize=False, full=False):
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    output = work / "notify"
    subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fmodules",
                    "-fmodules-cache-path=" + str(work / "Modules"), "-Wall", "-Wextra", "-Werror",
                    "-O2", *(["-fsanitize=address,undefined"] if sanitize else []),
                    *(["-DFULL_TIMEOUT=1"] if full else []),
                    "-I", folder, "-x", "objective-c", "-", "-o", output],
                   input=MODEL, text=True, check=True, env=env, timeout=90)
    subprocess.run([output], check=True, timeout=10, env=env)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Mac SDK")
class Check27Notification(unittest.TestCase):
    def test_timeout_signal_isolation_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            exercise(HERE, Path(tmp))


if __name__ == "__main__":
    unittest.main()
