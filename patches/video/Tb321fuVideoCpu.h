// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timing-only experiment. VideoToolbox returns exactly one retained image
// per synchronous decode. The clock stops before either plane is read.
#pragma once
#include "Tb321fuVideoAutoNv12.h"
#include "Tb321fuVideoQ13Nv12.h"
#include <sys/resource.h>
#include <stdlib.h>

struct tb_video_cpu_bench {
    CVPixelBufferRef image;
    uint8_t *storage;
    unsigned compared, wins, cpu_wins;
    uint32_t total[2], cpu[2], elapsed[2][TB_HD_COUNT];
};

static uint64_t tb_vcpu_process_time(void) {
    struct rusage usage;
    if (getrusage(RUSAGE_SELF, &usage)) return UINT64_MAX;
    return ((uint64_t)usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) * 1000000u +
           usage.ru_utime.tv_usec + usage.ru_stime.tv_usec;
}

static void tb_vcpu_retain(struct tb_hd_run *hd, CVPixelBufferRef image) {
    struct tb_video_run *run = &hd->common;
    if (hd->bench->image) {
        tb_video_fail(run, 10, 0);
        return;
    }
    hd->bench->image = (CVPixelBufferRef)CFRetain(image);
    if (!hd->bench->image) tb_video_fail(run, 10, 0);
    else run->frames++;
}

static void tb_vcpu_pair(struct tb_hd_run *hd) {
    struct tb_video_cpu_bench *b = hd->bench;
    struct tb_video_run *run = &hd->common;
    const size_t w = hd->clip->w, h = hd->clip->h;
    const size_t area = w*h, bytes = area*3/2, span = area*4;
    const unsigned idx = b->compared;
    if (idx >= TB_HD_COUNT || idx+1 != run->frames ||
        !tb_cpu_nv12_eligible(w,h) || !b->storage) {
        tb_video_fail(run, 19, 0);
        return;
    }
    uint8_t *data = b->storage;
    uint8_t *dst[2] = {data+bytes, data+bytes+span};
    // Vary both implementation order and destination. Touch both outputs
    // outside the timed calls. Never convert directly from a locked surface.
    memset(dst[0], 0x15, span);
    memset(dst[1], 0xba, span);
    unsigned cpu[2] = {0};
    for (unsigned pass = 0; pass < 2; ++pass) {
        const unsigned kind = pass ^ (idx & 1u);
        uint8_t *out = dst[kind ^ ((idx>>1) & 1u)];
        const uint64_t before_cpu = tb_vcpu_process_time();
        const uint64_t before = tb_video_clock();
        const int ok = (kind ? tb_vcpu_q13_to_bgra : tb_vcpu_auto_to_bgra)(
            TB_AUTO_420V, w, h, data, bytes, data, w, data+area, w, out, w*4, span);
        const uint32_t us = tb_video_us(before);
        const uint64_t after_cpu = tb_vcpu_process_time();
        if (!ok) {
            tb_video_fail(run, 19, 0);
            return;
        }
        if (!us || us > 1000000 || after_cpu == UINT64_MAX ||
            before_cpu == UINT64_MAX || after_cpu < before_cpu || after_cpu-before_cpu > 8000000) {
            tb_video_fail(run, 21, 0);
            return;
        }
        cpu[kind] = (unsigned)(after_cpu-before_cpu);
        b->elapsed[kind][idx] = us;
        b->total[kind] += us;
        b->cpu[kind] += cpu[kind];
    }
    if (memcmp(dst[0], dst[1], span)) {
        tb_video_fail(run, 20, 0);
        return;
    }
    b->wins += b->elapsed[1][idx] < b->elapsed[0][idx];
    b->cpu_wins += cpu[1] < cpu[0];
    b->compared++;
}

// Called after the API returned and after tb_video_submit stopped its timer.
// Compare only private frame copies. Capped at 19,699,200 bytes for 1080p.
static void tb_vcpu_consume(struct tb_hd_run *hd) {
    struct tb_video_cpu_bench *b = hd->bench;
    struct tb_video_run *run = &hd->common;
    const struct tb_video_api *a = run->a;
    CVPixelBufferRef image = b->image;
    b->image = NULL;
    if (!image || run->stage || !run->frames || run->frames > TB_HD_COUNT) {
        tb_video_fail(run, 10, 0);
        if (image) CFRelease(image);
        return;
    }
    const size_t w = hd->clip->w, h = hd->clip->h, area = w*h;
    if (!b->storage) {
        b->storage = malloc(area*19/2);
        if (!b->storage) {
            tb_video_fail(run, 17, 0);
            CFRelease(image);
            return;
        }
    }
    const uint64_t start = tb_video_clock();
    CVReturn rc = a->CVPixelBufferLockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    if (rc) {
        tb_video_fail(run, 12, rc);
        CFRelease(image);
        return;
    }
    const int ok = tb_hd_pixels(hd, image);
    if (ok == 1) {
        for (unsigned p = 0; p < 2; ++p) {
            const uint8_t *plane = a->CVPixelBufferGetBaseAddressOfPlane(image,p);
            const size_t pitch = a->CVPixelBufferGetBytesPerRowOfPlane(image,p);
            if (!plane || pitch < w || pitch > 16384) {
                tb_video_fail(run, 18, 0);
                break;
            }
            uint8_t *copy = b->storage + (p ? area : 0);
            for (size_t y = 0; y < (h >> p); ++y)
                memcpy(copy+w*y, plane+pitch*y, w);
        }
    } else tb_video_fail(run, ok ? 15 : 13, 0);
    rc = a->CVPixelBufferUnlockBaseAddress(image, kCVPixelBufferLock_ReadOnly);
    CFRelease(image);
    const uint32_t us = tb_video_us(start);
    if (rc) tb_video_fail(run, 13, rc);
    if (!us || UINT32_MAX - hd->callback_us < us) tb_video_fail(run, 14, 0);
    else hd->callback_us += us;
    if (!run->stage) tb_vcpu_pair(hd);
}

static void tb_vcpu_report(struct tb_hd_run *hd, void (*emit)(void *, const char *), void *ctx) {
    struct tb_video_cpu_bench *b = hd->bench;
    if (b->image) CFRelease(b->image);
    free(b->storage);
    for (unsigned k = 0; k < 2; ++k) {
        for (unsigned i = 1; i < TB_HD_COUNT; ++i) {
            const uint32_t value = b->elapsed[k][i];
            unsigned j = i;
            while (j && b->elapsed[k][j-1] > value) {
                b->elapsed[k][j] = b->elapsed[k][j-1];
                --j;
            }
            b->elapsed[k][j] = value;
        }
    }
    char line[116];
    int n = snprintf(line, sizeof line, "M2A_TVC %u %u %u %u %u %u %u %u %u %u %u %u %u",
                     hd->common.codec, hd->clip->w, b->compared, b->wins, b->cpu_wins,
                     b->total[0], b->total[1], b->cpu[0], b->cpu[1],
                     b->elapsed[0][14], b->elapsed[1][14], b->elapsed[0][28], b->elapsed[1][28]);
    if (n > 0 && (size_t)n < sizeof line) emit(ctx, line);
}
