// SPDX-License-Identifier: BSD-2-Clause-Patent
// The observer on this board reads only. One connection and no new port.
#pragma once

#if !TB_SWDECODE_HD || !TB_SWDECODE_NEON
#error "Progress applies only to the 1080p NEON control"
#endif
#if TARGET_OS_IOS
#include <errno.h>
static int stream_listener = -1, stream_client = -1;
#endif

#if TB_SWDECODE_HEVC_FIRST
enum { SW_FIRST_CODEC = 265 };
#else
enum { SW_FIRST_CODEC = 264 };
#endif
static uint64_t stream_start_ns;
static unsigned stream_size, stream_markers;
#if TB_SWDECODE_FOOTPRINT
#if !TB_SWDECODE_ALLOC
#error "Footprint observation requires the allocation stream"
#endif
#include <mach/mach.h>
#if TB_SWDECODE_PARTS
enum { SWStreamBytes = 4096, SWMarkBytes = 156, SWMarkers = 23, SWPlainBytes = 108, SWFootMarks = 8,
       SWFinalBytes = 1200 };
static unsigned write_retry;
#if TARGET_OS_IOS
#include "LocalWrite70.h"
static uint64_t work_until_ns;
#endif
#if TB_SWDECODE_CORES95 && (TB_SWDECODE_CORES95 != 1 || TB_SWDECODE_COST94 != 1)
#error "CPU checkpoints require software timing"
#endif
#if TB_SWDECODE_PIXELS110
#if TB_SWDECODE_PIXEL_HEVC118
// SW_FIRST_CODEC selects the instrumented first packet, independent of pass order.
_Static_assert(SW_FIRST_CODEC == 264, "AVC-only allocation and slice checkpoints");
#if TB_SWDECODE_SAMPLE420_133
#define SW_INITIAL_STEP "px420v"
#elif TB_SWDECODE_PIXEL_PREP121
#define SW_INITIAL_STEP "pxprep"
#else
#define SW_INITIAL_STEP "pxhevc"
#endif
#elif TB_SWDECODE_PIXEL_MAP113 && TB_SWDECODE_PIXEL_USER112
#define SW_INITIAL_STEP "pxmove"
#elif TB_SWDECODE_PIXEL_MAP113
#define SW_INITIAL_STEP "pxstay"
#elif TB_SWDECODE_PIXEL_USER112
#define SW_INITIAL_STEP "pxuser"
#elif TB_SWDECODE_PIXEL_QOS112
#define SW_INITIAL_STEP "pxkeep"
#elif TB_SWDECODE_ASSET_PIXELS111
#define SW_INITIAL_STEP "pxasset"
#else
#define SW_INITIAL_STEP "pixels"
#endif
#elif TB_SWDECODE_COST94
#if TB_SWDECODE_COST94 != 1 || TB_SWDECODE_EARLY_ASSET != 1 || TB_SWDECODE_LOCAL_URL
#error "Software timing requires the early AVC asset"
#endif
#if TB_SWDECODE_SPANS106
#define SW_INITIAL_STEP "spans"
#elif TB_SWDECODE_COLOR104
#define SW_INITIAL_STEP "color"
#elif TB_SWDECODE_CORES95
#define SW_INITIAL_STEP "cores"
#else
#define SW_INITIAL_STEP "cost"
#endif
#elif TB_SWDECODE_EARLY_ASSET
#define SW_INITIAL_STEP "asset"
#elif TB_SWDECODE_LOCAL_URL
#define SW_INITIAL_STEP "url"
#else
#define SW_INITIAL_STEP "parts"
#endif
#else
enum { SWStreamBytes = 4096, SWMarkBytes = 144, SWMarkers = 21, SWPlainBytes = 108, SWFootMarks = 6,
       SWFinalBytes = 1536 };
#if TB_SWDECODE_HEVC_FIRST
#define SW_INITIAL_STEP "hevc1"
#elif TB_SWDECODE_BASE_DISPATCH
#define SW_INITIAL_STEP "base8"
#else
#define SW_INITIAL_STEP "memory"
#endif
#endif
_Static_assert(SWMarkBytes * SWFootMarks + SWPlainBytes * (SWMarkers-SWFootMarks) + SWFinalBytes <= SWStreamBytes,
               "Room for all milestones and the final report");
#if TB_SWDECODE_PIXEL_PREP121
// One extended open row, in addition to all eight possible memory rows.
// Every snprintf size includes its terminating NUL, never sent on the wire.
_Static_assert((SWFootMarks+1)*(SWMarkBytes-1) + (SWMarkers-SWFootMarks-1)*(SWPlainBytes-1) +
               SWFinalBytes-1 <= SWStreamBytes, "Reserve every progress row and the terminal");
static struct SWPrep121 prep121; // main thread only, one pair per process
static int emit_prep121(char *line, size_t cap, const struct SWPrep121 *p, uint64_t now) {
    const struct SWAsset121 *a = &p->asset;
    if (!p->gate || p->start < p->gate || a->submitted < p->start ||
        a->entered < a->submitted || a->verified < a->entered || a->begin < a->verified ||
        a->end < a->begin || a->drained < a->end || p->finish < a->drained ||
        now < p->finish || p->finish - p->start >= 1500000000ULL) return -1;
    char cpu[8] = "null";
    if (a->cpu_begin != UINT64_MAX && a->cpu_end != UINT64_MAX &&
        a->cpu_end >= a->cpu_begin && a->cpu_end - a->cpu_begin <= a->end - a->begin) {
        int n = snprintf(cpu, sizeof cpu, "%u", (unsigned)((a->cpu_end - a->cpu_begin)/1000));
        if (n <= 0 || (size_t)n >= sizeof cpu) return -1;
    }
    return snprintf(line, cap, ",\"prep\":[%u,%u,%u,%u,%u,%s]}\n",
                    (unsigned)((p->finish - p->start)/1000),
                    (unsigned)((a->entered - a->submitted)/1000),
                    (unsigned)((a->verified - a->entered)/1000),
                    (unsigned)((a->end - a->begin)/1000),
                    (unsigned)((a->drained - a->end)/1000), cpu);
}
#endif
static unsigned measured;
static int kib_value(uint64_t bytes) {
    // Whole KiB only. In particular a non-app process may report no allowance.
    uint64_t kib = bytes / 1024;
    return kib && kib <= INT32_MAX ? (int)kib : -1;
}

static void self_kib(int *footprint, int *remaining) {
    *footprint = *remaining = -1;
    task_vm_info_data_t vm = {0};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &count) != KERN_SUCCESS) return;
    if (count >= TASK_VM_INFO_REV1_COUNT) *footprint = kib_value(vm.phys_footprint);
    if (count >= TASK_VM_INFO_REV4_COUNT) *remaining = kib_value(vm.limit_bytes_remaining);
}
#elif TB_SWDECODE_ALLOC
enum { SWStreamBytes = 4096, SWMarkBytes = 120, SWMarkers = 21 };
#define SW_INITIAL_STEP "init"
#else
enum { SWStreamBytes = 4096, SWMarkBytes = 128, SWMarkers = 18 };
#define SW_INITIAL_STEP "start"
#endif
#if !TB_SWDECODE_FOOTPRINT
_Static_assert(SWMarkBytes * SWMarkers + 1536 <= SWStreamBytes, "Reserve space for the final report");
#endif

static bool stream_send(const char *line, size_t length) {
    if (length > SWStreamBytes - stream_size) return false;
    stream_size += (unsigned)length;
#if TARGET_OS_IOS
    if (stream_client < 0) return false;
#if TB_SWDECODE_PARTS
    // Only progress writes inside the existing work window may use the
    // single shared retry. Never hold up the gate wait or final report.
    if (work_until_ns && clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) < work_until_ns)
        return sw_write70(stream_client, line, length, work_until_ns, &write_retry);
#endif
    while (length) {
        ssize_t sent = send(stream_client, line, length, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (sent <= 0) return false;
        line += sent;
        length -= (size_t)sent;
    }
    return true;
#else
    return fwrite(line, 1, length, stdout) == length && !fflush(stdout);
#endif
}

static bool step(const char *stage, const struct Gate *gate, unsigned codec, const struct Result *r) {
    if (stream_markers >= SWMarkers) return false;
#if TB_SWDECODE_PIXEL_PREP121
    const uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    if (now < stream_start_ns) return false;
    if (!strcmp(stage, "gate")) prep121.gate = now;
    const uint64_t us = (now - stream_start_ns) / 1000;
#else
    const uint64_t us = (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) - stream_start_ns) / 1000;
#endif
    if (us >= 40000000) return false;
    char line[SWMarkBytes];
    const int n = snprintf(line, sizeof line, "{\"p\":\"" PLATFORM "\",\"step\":\"%s\","
        "\"t\":%u,\"cpu_mc\":%u,\"codec\":%u,\"n\":%u,\"crc32\":%u,\"us\":%u}\n",
        stage, gate ? gate->t : 0, gate ? gate->cpu : 0, codec, r ? r->frames : 0, r ? r->crc : 0,
        (unsigned)us);
#if TB_SWDECODE_FOOTPRINT
    if (n <= 2 || n >= SWPlainBytes) return false;
    // Sampling is synchronous and bounded. Do not inspect any other task.
    size_t total = (size_t)n;
#if TB_SWDECODE_PIXEL_PREP121
    if (codec == 265 && !strcmp(stage, "open")) {
        if (stream_markers != 2) return false;
        total -= 2;
        int more = emit_prep121(line + total, sizeof line - total, &prep121, now);
        if (more <= 0 || (size_t)more >= sizeof line - total) return false;
        total += (size_t)more;
    }
#endif
    if (!strcmp(stage, "done") || (codec == SW_FIRST_CODEC && (!strcmp(stage, "send") ||
#if TB_SWDECODE_PARTS
            !strcmp(stage, "slice") || !strcmp(stage, "mark") ||
#endif
            !strcmp(stage, "buffer") || !strcmp(stage, "ready") || !strcmp(stage, "denied") ||
            !strcmp(stage, "sent") || !strcmp(stage, "reject")))) {
        if (measured >= SWFootMarks) return false;
        int used, available;
        self_kib(&used, &available);
        total -= 2; // Replace the closing brace and newline only.
#if TB_SWDECODE_PARTS
        // As with the timestamp, the count is observed before sending this line.
        int more = snprintf(line + total, sizeof line - total, ",\"kib\":[%d,%d],\"retry\":%u}\n",
                            used, available, write_retry);
#else
        int more = snprintf(line + total, sizeof line - total, ",\"kib\":[%d,%d]}\n", used, available);
#endif
        if (more <= 0 || (size_t)more >= sizeof line - total) return false;
        total += (size_t)more;
        ++measured;
    }
    if (!stream_send(line, total)) return false;
#else
    if (n <= 0 || (size_t)n >= sizeof line || !stream_send(line, (size_t)n)) return false;
#endif
    ++stream_markers;
    return true;
}

static void stream_close(void) {
#if TARGET_OS_IOS
    if (stream_client >= 0) close(stream_client);
    if (stream_listener >= 0) close(stream_listener);
    stream_client = stream_listener = -1;
#endif
}

static bool stream_open(void) {
    stream_start_ns = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
#if TARGET_OS_IOS
    const struct sockaddr_in address = {.sin_len = sizeof address, .sin_family = AF_INET,
        .sin_port = htons(43280), .sin_addr = {.s_addr = htonl(INADDR_LOOPBACK)}};
    stream_listener = socket(AF_INET, SOCK_STREAM, 0);
    if (stream_listener < 0 || fcntl(stream_listener, F_SETFL, O_NONBLOCK) ||
        bind(stream_listener, (const struct sockaddr *)&address, sizeof address) || listen(stream_listener, 1)) {
        stream_close();
        return false;
    }
    return true;
#else
    return step(SW_INITIAL_STEP, NULL, 0, NULL);
#endif
}

#if TARGET_OS_IOS
// No blocking accept and no extra waiting loop. Reuse the original qualification poll.
static bool stream_accept(void) {
    if (stream_client >= 0) return true;
    struct sockaddr_in peer = {0};
    socklen_t length = sizeof peer;
    stream_client = accept(stream_listener, (struct sockaddr *)&peer, &length);
    if (stream_client < 0) return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR;
    close(stream_listener);
    stream_listener = -1;
    if (length != sizeof peer || peer.sin_family != AF_INET ||
        peer.sin_addr.s_addr != htonl(INADDR_LOOPBACK) || !step(SW_INITIAL_STEP, NULL, 0, NULL)) {
        stream_close();
        return false;
    }
    return true;
}
#endif
