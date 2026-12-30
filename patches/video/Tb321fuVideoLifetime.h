// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional, process-owned public framework handles. The worker may return
// without unloading media libraries. Every decompression session and all
// image and sample references still follow the original per-call lifetime.
#pragma once
#include <pthread.h>

static struct tb_video_api tb_video_libraries;
static int tb_video_load_result;
static pthread_once_t tb_video_load_once = PTHREAD_ONCE_INIT;

static void tb_video_load_libraries(void) {
    tb_video_load_result = tb_video_open(&tb_video_libraries);
}

static int tb_video_cached_api(struct tb_video_api *api) {
    if (pthread_once(&tb_video_load_once, tb_video_load_libraries)) return 1;
    *api = tb_video_libraries;
    return tb_video_load_result;
}
