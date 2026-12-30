// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <Foundation/Foundation.h>

enum { BaseCheckCount = 8, MetalControlCount = 2,
       CheckCount = BaseCheckCount + MetalControlCount, CheckSeconds = 4 };
typedef BOOL (^CheckAllowed)(void);
typedef void (^CheckResult)(unsigned index, NSString *detail, BOOL ok);
void RunChecks(CheckAllowed allowed, CheckResult result);
void CheckVideo(unsigned row, BOOL hevc, CheckAllowed allowed, CheckResult result);

typedef struct {
    double last, totalMs, maxMs;
    unsigned intervals, over20;
} Frames;

static inline void addFrame(Frames *f, double timestamp) {
    if (timestamp <= f->last) return;
    if (f->last > 0) {
        double ms = (timestamp - f->last) * 1000.;
        ++f->intervals;
        f->totalMs += ms;
        if (ms > f->maxMs) f->maxMs = ms;
        if (ms > 20.) ++f->over20;
    }
    f->last = timestamp;
}
