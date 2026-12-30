// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed CV mode only. Reuse the existing one-shot CV transport and watchdog.
#pragma once
#include "TbPixelTransfer27.h"
#include <stdarg.h>
#include <time.h>

static uint64_t transfer_ns(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }

#if TARGET_OS_IOS
#include <sys/sysctl.h>
#include "../tb321fu-gpu27/Thermal27.h"
struct TransferSample {
    struct TbSample sample;
    uint32_t cpu, checksum[3];
    bool cool;
};

static bool transfer_read(struct TransferSample *r) {
    uint32_t w[3][64];
    size_t bytes = sizeof w;
    if (sysctlbyname("kern.tb321fu.snapshot27", w, &bytes, NULL, 0) || !tb_sample(w, bytes, &r->sample))
        return false;
    const uint32_t *p = w[0], *a = w[1];
    for (unsigned i=0; i<3; ++i) r->checksum[i] = w[i][63];
    r->cpu = (p[34] & 1) && p[35] <= 150000 ? p[35] : 0;
    r->cool = r->cpu && r->cpu < 80000 && r->sample.gpu > 0 && tb_cool(r->sample) &&
              !a[50] && a[52] == 100 && (!(p[34] & 4) || (p[37] && p[37] < 43000));
    return true;
}

static bool transfer_pair(struct TbSample a, struct TbSample b) {
    return tb_fresh(a,b) && b.t == a.t + 5 && b.elapsed-a.elapsed <= 7000;
}
#endif

struct TransferGate {
    unsigned t, cpu;
    int gpu;
    uint64_t end;
#if TARGET_OS_IOS
    struct TransferSample last;
#endif
};

#if TARGET_OS_IOS
static const char *transfer_qualify(struct TransferGate *g) {
    struct TbSample prev = {0};
    // launchd can start us near boot second 30. Use the boot publication
    // to end warm-up. A process-relative 35s sleep can miss all three gates.
    const uint64_t start = transfer_ns();
    uint64_t until = start + 35000000000ull;
    bool warming = true;
    while (transfer_ns() < until) {
        struct TransferSample next;
        if (transfer_read(&next)) {
            const uint64_t now = transfer_ns();
            if (now >= until || next.sample.t > 55 || next.sample.t < prev.t) break;
            // Enter one publication before the warm-up limit. A process
            // starting at boot would otherwise time out just before t=35.
            if (warming && next.sample.t >= 30) {
                warming = false;
                until = now + 27000000000ull;
            }
            if (transfer_pair(prev,next.sample) && next.sample.t >= 45 && (next.cool || next.sample.t == 55)) {
                g->last = next;
                g->t = next.sample.t;
                g->cpu = next.cpu;
                g->gpu = next.sample.gpu;
                return next.cool ? NULL : "thermal";
            }
            prev = next.sample;
        }
        if (warming) sleep(1);
        else usleep(250000);
    }
    return "snapshot";
}
#endif

static const char *transfer_stop(void *context) {
    struct TransferGate *g = context;
    if (transfer_ns() >= g->end) return "timeout";
#if TARGET_OS_IOS
    struct TransferSample current;
    if (!transfer_read(&current)) return "snapshot";
    if (transfer_ns() >= g->end) return "timeout";
    if (current.sample.t > g->t + 5) return "snapshot";
    if (current.sample.t == g->last.sample.t) {
        if (memcmp(current.checksum, g->last.checksum, sizeof current.checksum)) return "snapshot";
    } else if (!transfer_pair(g->last.sample, current.sample)) return "snapshot";
    if (!current.cool) return "thermal";
    g->last = current;
#endif
    return NULL;
}

static bool transfer_append(char *line, size_t *used, const char *format, ...)
    __attribute__((format(printf,3,4)));
static bool transfer_append(char *line, size_t *used, const char *format, ...) {
    va_list args;
    va_start(args, format);
    int n=vsnprintf(line+*used,4096-*used,format,args);
    va_end(args);
    if (n<=0 || (size_t)n>=4096-*used) return false;
    *used += (size_t)n;
    return true;
}

static const char *transfer_flag(bool flag) { return flag ? "true" : "false"; }
static size_t transfer_encode(char line[4096], const struct TransferGate *g, uint64_t elapsed,
                              const struct TbPixelReport *report, bool ok) {
    static const char *const stage[] = {
        NULL,"ok","attributes","pool","allocate","layout","source","source_layout","source_lock",
        "source_unlock","write_lock","write_unlock","matrix","session","transfer","read_lock",
        "read_unlock","pixels","source_changed",NULL,"destination_layout"
    };
    _Static_assert(sizeof stage/sizeof stage[0] == TbDestinationLayout+1, "Incomplete CV status table");
    size_t used=0;
    const char *status=report->stop ? report->stop : ok ? "ok" : "failed";
    if (!transfer_append(line,&used,
        "{\"platform\":\"" PLATFORM "\",\"version\":5,\"probe\":\"transfer\",\"t\":%u,"
        "\"cpu_mc\":%u,\"gpu_mc\":%d,\"status\":\"%s\",\"ok\":%s,\"elapsed_us\":%llu,\"rows\":[",
        g->t,g->cpu,g->gpu,status,transfer_flag(ok),elapsed)) return 0;
    for (unsigned i=0; i<TbPixelCases; ++i) {
        const struct TbPixelRow *r=&report->rows[i];
        const char *sep=i ? "," : "";
        if (r->stage==TbUnused || r->stage==TbStopped) {
            if (!report->stop || !transfer_append(line,&used,"%snull",sep)) return 0;
            continue;
        }
        if ((unsigned)r->stage>TbDestinationLayout || !transfer_append(line,&used,
            "%s{\"stage\":\"%s\",\"rc\":%d,\"dst\":%s,\"dst_surface\":%s,\"src\":%s,"
            "\"src_surface\":%s,\"checked\":%u,\"changed\":%u,\"max_error\":%u,\"errors\":%u,\"us\":%llu}",
            sep,stage[r->stage],r->status,transfer_flag(r->destination),transfer_flag(r->dstSurface),
            transfer_flag(r->source),transfer_flag(r->srcSurface),r->checked,r->changed,
            r->maxError,r->errors,r->elapsed_us)) return 0;
    }
    return transfer_append(line,&used,"]}\n") ? used : 0;
}

static int transfer_probe(void) {
    struct TransferGate gate={0};
    struct TbPixelReport report={0};
    bool ok=false;
    uint64_t elapsed=0;
#if TARGET_OS_IOS
    report.stop=transfer_qualify(&gate);
#endif
    if (!report.stop) {
        const uint64_t start=transfer_ns();
        gate.end=start+1000000000ull;
        ok=tb_pixel_transfer27(&report,transfer_stop,&gate);
        elapsed=(transfer_ns()-start)/1000;
        if (elapsed>=1000000) {
            ok=false;
            report.stop="timeout";
            report.rows[TbPixelCases-1]=(struct TbPixelRow){0};
        }
    }
    char line[4096];
    size_t size=transfer_encode(line,&gate,elapsed,&report,ok);
    if (!size) return 1;
#if TARGET_OS_IOS
    return publish(line,size) && ok ? 0 : 1;
#else
    return fwrite(line,1,size,stdout)==size && ok ? 0 : 1;
#endif
}
