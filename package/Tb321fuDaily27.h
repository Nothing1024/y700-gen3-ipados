// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

// The one-time dual-link observation spends about one third of a second
// sleeping between counter reads. Keep that work inside the 5 s interval.
// A long suspension, bad clock or large overrun must never cause a burst.
static inline unsigned tb_daily_next_sleep(uint64_t start, uint64_t finish, uint64_t hz)
{
    if (!hz || hz > UINT32_MAX || finish <= start || finish - start >= hz) return 5000u;
    return 5000u - (unsigned)((finish - start) * 1000u / hz);
}

// One writer, the optional timed progress thread. Keep the last nonzero PID
// across a gap so a missed sample is not counted as a restart on its own.
struct tb_daily_services {
    uint32_t pid[6], ever, missed, changed, samples, last_ms, max_gap;
};

// Text may be lost while the terminal CRC record survives. Store the five
// most recent measured windows only in unused battery words. Never displace
// a valid reading. Each entry holds a 16-bit duration and confirmation count.
struct tb_daily_windows {
    uint32_t ms, confirmed, history[5];
};

static inline void tb_daily_windows_update(struct tb_daily_windows *w, uint32_t out[64],
                                          uint32_t repeats)
{
    uint32_t dt = out[3] - w->ms;
    uint32_t n = out[14] - w->confirmed;
    for (unsigned i = 1; i < 5; ++i) w->history[i - 1] = w->history[i];
    w->history[4] = dt && dt <= 65535u && n <= 65535u ? (dt << 16) | n : 0;
    w->ms = out[3];
    w->confirmed = out[14];
    if (out[34] & 0x7cu) return;
    out[34] |= 0x80000000u;
    // Word 35/36 are CPU/GPU temperatures. Pack the repeat count into the
    // free flag bits, outside the eleven reading validity bits (saturating).
    out[34] |= (repeats > 0xfffffu ? 0xfffffu : repeats) << 11;
    for (unsigned i = 0; i < 5; ++i) out[37 + i] = w->history[i];
}

static inline uint32_t tb_daily_update(struct tb_daily_services *s, const uint32_t pid[6],
                                       uint32_t elapsed_ms)
{
    uint32_t present = 0;
    for (unsigned i = 0; i < 6; ++i) {
        if (!pid[i]) continue;
        uint32_t bit = 1u << i;
        present |= bit;
        if (s->pid[i] && s->pid[i] != pid[i]) s->changed |= bit;
        s->pid[i] = pid[i];
    }
    s->ever |= present;
    s->missed |= s->ever & ~present;
    uint32_t gap = elapsed_ms - s->last_ms;
    if (gap > s->max_gap) s->max_gap = gap > 65535u ? 65535u : gap;
    s->last_ms = elapsed_ms;
    ++s->samples;
    return present | (s->ever << 8) | (s->missed << 16) | (s->changed << 24);
}

// 64 little-endian words. The caller fills the interval counters (20..33),
// passive power snapshot (34..45) and the checksum (63) before publication.
static inline void tb_daily_pack(uint32_t out[64], const uint32_t v3[64],
                                 const uint32_t pid[6], struct tb_daily_services *services,
                                 uint32_t elapsed_ms)
{
    static const uint8_t counters[] = {7, 9, 10, 12, 14, 13, 15, 53, 54, 48, 47, 49, 56, 57};
    static const uint8_t health[] = {11, 18, 21, 22, 23, 24, 25, 27, 29, 32, 34, 35, 37, 55, 58, 61, 16};
    out[0] = v3[0];
    out[1] = 0x344d5553u; // SUM4
    out[2] = v3[2];
    out[3] = elapsed_ms;
    out[4] = tb_daily_update(services, pid, elapsed_ms);
    out[5] = services->samples | (services->max_gap << 16);
    for (unsigned i = 0; i < sizeof(counters); ++i) out[6 + i] = v3[counters[i]];
    for (unsigned i = 0; i < sizeof(health); ++i) out[46 + i] = v3[health[i]];
}
