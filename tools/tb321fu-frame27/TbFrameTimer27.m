// SPDX-License-Identifier: BSD-2-Clause-Patent
// One-shot public timer. Neither the clock level nor the caller's scheduling
// policy is changed. A deadline is a request, never proof of an on-time wake.
#import <dispatch/dispatch.h>
#include <stdatomic.h>
#include <time.h>
#include "TbFrameTimer27.h"

static uint64_t timer_us(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000;
}

bool tb_frame_wait_until(uint64_t dueUs, uint64_t endUs, struct TbFrameWake *result) {
    *result = (struct TbFrameWake){0};
    @autoreleasepool {
        // Keep one independent signal and captured time per wait. A late
        // callback holds no cursor or result pointer into the caller.
        static dispatch_queue_t queue;
        static dispatch_once_t once;
        dispatch_once(&once, ^{
            queue = dispatch_queue_create("org.unixnu.tb321fu.frame-clock", DISPATCH_QUEUE_SERIAL);
        });
        if (!queue) return false;
        dispatch_semaphore_t wake = dispatch_semaphore_create(0);
        if (!wake) return false;
        dispatch_source_t timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0,
                                                         DISPATCH_TIMER_STRICT, queue);
        if (!timer) return false;
        __block _Atomic uint64_t fired = 0;
        dispatch_source_set_event_handler(timer, ^{
            atomic_store_explicit(&fired, timer_us(), memory_order_release);
            dispatch_semaphore_signal(wake);
        });
        const uint64_t start = timer_us();
        // A zero due time requests the full 10 ms in the paired control.
        const uint64_t due = dueUs ? dueUs : start + 10000;
        if (start >= endUs || start >= due || (!dueUs && due >= endUs)) {
            dispatch_activate(timer);
            dispatch_source_cancel(timer);
            return dueUs && start < endUs;
        }
        uint64_t delay = due-start;
        if (delay > 10000) delay = 10000;
        if (delay > endUs-start) delay = endUs-start;
        const uint64_t guard = endUs-start < delay+50000 ? endUs-start : delay+50000;
        const dispatch_time_t now = dispatch_time(DISPATCH_TIME_NOW, 0);
        dispatch_source_set_timer(timer, dispatch_time(now, (int64_t)delay*1000),
                                  DISPATCH_TIME_FOREVER, 0);
        dispatch_activate(timer);
        long failed = dispatch_semaphore_wait(wake, dispatch_time(now, (int64_t)guard*1000));
        const uint64_t resumed = timer_us();
        dispatch_source_cancel(timer);
        if (failed) return false;
        const uint64_t at = atomic_load_explicit(&fired, memory_order_acquire);
        if (!at || at < start || at > resumed || resumed-start > UINT32_MAX) return false;
        *result = (struct TbFrameWake){(unsigned)delay, (unsigned)(at-start), (unsigned)(resumed-start)};
        return true;
    }
}
