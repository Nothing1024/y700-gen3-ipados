// SPDX-License-Identifier: BSD-2-Clause-Patent
// macOS only. Not a member of the iPad target.
#import "Checks.h"
#import <assert.h>
#import <math.h>
#import <stdio.h>

int main(void) {
    @autoreleasepool {
        Frames f = {0};
        double times[] = {42., 42.010, 42.010, 42., 42.035};
        for (size_t i = 0; i < sizeof times / sizeof *times; ++i) addFrame(&f, times[i]);
        assert(f.intervals == 2 && f.over20 == 1);
        assert(fabs(f.totalMs - 35.) < 1e-6 && fabs(f.maxMs - 25.) < 1e-6);
        static const unsigned order[] = {0, 1, 2, 3, 4, 8, 9, 5, 6, 7};
        _Static_assert(sizeof order / sizeof *order == CheckCount, "Missing host check");
        __block unsigned seen = 0, passed = 0;
        CheckResult capture = ^(unsigned i, NSString *text, BOOL ok) {
            assert(seen < CheckCount && i == order[seen]);
            ++seen;
            if (ok) ++passed;
            printf("macOS %u %s  %s\n", i, ok ? "PASS" : "FAIL", text.UTF8String);
        };
        RunChecks(^BOOL{ return NO; }, capture);
        assert(!seen);
        NSProcessInfo *process = NSProcessInfo.processInfo;
        double until = process.systemUptime + CheckSeconds;
        RunChecks(^BOOL{ return process.systemUptime < until &&
                          process.thermalState < NSProcessInfoThermalStateSerious; }, capture);
        if (seen != CheckCount || passed != CheckCount) return 1;
    }
    return 0;
}
