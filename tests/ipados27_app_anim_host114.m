// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone macOS image-only control. No device protocol or playback.
#import "AppAnimWorker114.h"
#include <stdio.h>

int main(void)
{
    @autoreleasepool {
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        struct AppAnim114 r = app_anim114(now, now + App114LimitNS, ^bool(void) { return true; });
        printf("host %s frames=%u delay_us=%d,%d,%d copy_errors=%u over_errors=%u elapsed_us=%u late=%d\n",
               r.stage, r.frames, r.delay_us[0], r.delay_us[1], r.delay_us[2],
               r.copy_errors, r.over_errors, r.elapsed_us, r.late);
        return strcmp(r.stage, "ok") != 0;
    }
}
