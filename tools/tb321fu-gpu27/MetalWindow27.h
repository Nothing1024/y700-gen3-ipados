// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include "Thermal27.h"

// Used only by the two one-shot offscreen probes. The existing system limits
// and the five-second sampling cadence are independent of this extra check.
struct TbMetalReading {
    struct TbSample sample;
    uint32_t crc[3];
    bool cool;
};

struct TbMetalGate {
    struct TbMetalReading reading;
    uint64_t observed_us;
};

static uint64_t now_us(void);

static bool tb_metal_read(struct TbMetalReading *out)
{
    uint32_t words[3][64];
    size_t size = sizeof words;
    struct TbSample s;
    if (sysctlbyname("kern.tb321fu.snapshot27", words, &size, NULL, 0) ||
        !tb_sample(words, size, &s) || s.elapsed < 1000 * s.t ||
        s.elapsed - 1000 * s.t > 6000) return false;
    const uint32_t *p = words[0], *aux = words[1];
    // Match the application and frame checks. Without the battery validity
    // bit the same word is used for display history.
    const bool cool = tb_cool(s) && s.gpu > 0 &&
        (p[34] & 1) && p[35] && p[35] < 80000 && !aux[50] && aux[52] == 100 &&
        (!(p[34] & 4) || (p[37] && p[37] < 43000));
    *out = (struct TbMetalReading){s, {p[63], aux[63], words[2][63]}, cool};
    return true;
}

static bool tb_metal_adjacent(struct TbSample prev, struct TbSample next)
{
    return tb_fresh(prev, next) && next.t == prev.t + 5 &&
           next.elapsed - prev.elapsed <= 7000;
}

static const char *tb_metal_missing(struct TbMetalGate *g)
{
    *g = (struct TbMetalGate){0};
    return "snapshot";
}

// Observe a transition in the kernel clock. Take the first eligible new
// sample. A repeated read never extends the lifetime of the accepted batch.
static const char *tb_metal_qualify(struct TbMetalGate *g, unsigned first,
                                    uint64_t budget_us)
{
    const uint64_t start = now_us();
    struct TbMetalReading prev = {0};
    uint64_t polled = 0;
    while (now_us() - start < budget_us) {
        struct TbMetalReading next;
        if (tb_metal_read(&next)) {
            const uint64_t now = now_us();
            if (now - start >= budget_us) break;
            if (next.sample.t > 55 || next.sample.t < prev.sample.t ||
                (next.sample.t == prev.sample.t && memcmp(next.crc, prev.crc, sizeof next.crc)))
                return tb_metal_missing(g);
            if (next.sample.t >= first && tb_metal_adjacent(prev.sample, next.sample) &&
                now - polled <= 1000000) {
                *g = (struct TbMetalGate){next, now};
                if (next.cool) return NULL;
                if (next.sample.t == 55) return "thermal";
            }
            prev = next;
            polled = now;
        } else {
            prev = (struct TbMetalReading){0};
        }
        usleep(prev.sample.t && prev.sample.t < first - 5 ? 750000 : 250000);
    }
    return g->reading.sample.t ? "thermal" : tb_metal_missing(g);
}

// A supervised worker starts with no in-process state. Only its initial
// check, after the parent has qualified and rechecked, can use this entry.
static const char *tb_metal_recheck(struct TbMetalGate *g, unsigned first, bool worker_start)
{
    struct TbMetalReading next;
    if (!tb_metal_read(&next) || next.sample.t < first || next.sample.t > 55)
        return tb_metal_missing(g);
    const uint64_t now = now_us();
    const struct TbSample prev = g->reading.sample;
    if (!prev.t) {
        if (!worker_start) return tb_metal_missing(g);
    } else {
        if (now - g->observed_us > 5000000) return tb_metal_missing(g);
        if (next.sample.t == prev.t) {
            if (memcmp(next.crc, g->reading.crc, sizeof next.crc)) return tb_metal_missing(g);
            return next.cool ? NULL : "thermal";
        }
        if (!tb_metal_adjacent(prev, next.sample)) return tb_metal_missing(g);
    }
    *g = (struct TbMetalGate){next, now};
    return next.cool ? NULL : "thermal";
}
