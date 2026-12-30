// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#if CHECK27_PREVIEW_RENDERER
#if !CHECK27_PREVIEW
#error This optional check requires the fixed preview fixtures.
#endif
#include <math.h>
#include <stdbool.h>
#include <stdint.h>

enum { Check27CopyLimit = 12 };
typedef struct {
    bool submitted, rendering, ready, paused, returned, matched;
    unsigned reads;
    uint32_t expected, actual;
} Check27Receipt;

typedef enum {
    Check27Abort, Check27Pending, Check27Enqueue, Check27Copy, Check27NoReceipt, Check27Verified
} Check27Action;

// One job in flight. Never accept queue or layer readiness as a pixel receipt.
static inline Check27Action Check27Next(Check27Receipt r, double now, double start, double deadline,
                                       bool active, bool failed, bool busy, bool ready) {
    if (!active || failed || !isfinite(now) || !isfinite(start) || !isfinite(deadline) ||
        now < start || now >= deadline || r.reads > Check27CopyLimit) return Check27Abort;
    if (now >= start + 1.5) {
        if (busy) return Check27Abort;
        return ready && r.ready && r.submitted && r.rendering && r.paused && r.reads && r.returned && r.matched &&
               r.actual == r.expected ? Check27Verified : Check27NoReceipt;
    }
    if (busy) return Check27Pending;
    if (!r.submitted) return Check27Enqueue;
    return ready && !r.returned && r.reads < Check27CopyLimit ? Check27Copy : Check27Pending;
}

#ifdef __OBJC__
#import <UIKit/UIKit.h>
@interface Check27Renderer : NSObject
// Main queue, one instance per manual selection. 0 = raw, 1 = AVC, 2 = HEVC.
- (void)start:(unsigned)source inView:(UIView *)host stopButton:(UIButton *)button
      worker:(dispatch_queue_t)worker jobs:(dispatch_group_t)jobs deadline:(double)deadline
      finish:(void (^)(NSString *))finish;
- (void)stop:(NSString *)reason;
- (void)lostWindow:(UIWindow *)window;
@end
#endif
#endif
