// SPDX-License-Identifier: BSD-2-Clause-Patent
// Isolated timed diagnostic, scheduled once off the render queue.
#pragma once
#include "Tb321fuVideoProbe.h"
#ifdef TB_USB9_ID
#include "Tb321fuUsbRound9.h"
#endif

struct tb_video_sink {
    struct m2a_device *core;
#ifdef TB_USB9_ID
    tb_usb9_buffer usb;
#endif
};

static void tb_video_log(void *ctx, const char *line) {
    struct tb_video_sink *sink = ctx;
    m2a_device_send_log_note(sink->core, line);
#ifdef TB_USB9_ID
    (void)tb_usb9_append(&sink->usb, line);
#endif
}

static void tb_video_start(id<MTLDevice> device) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 35000000000LL),
                       dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
            @autoreleasepool {
                struct m2a_plugin_device_state *state = m2a_plugin_device_state_for(device);
                if (!state || !state->core_dev || !state->init_hw_emitted) return;
                struct tb_video_sink sink = {.core = state->core_dev};
                tb_video_probe(tb_video_log, &sink);
#ifdef TB_USB9_ID
                int status = tb_usb9_publish(&sink.usb);
                char result[64];
                int n = snprintf(result, sizeof result, "M2A_TVU %u %d", (unsigned)TB_USB9_ID, status);
                if (n > 0 && (size_t)n < sizeof result) m2a_device_send_log_note(sink.core, result);
#endif
            }
        });
    });
}
