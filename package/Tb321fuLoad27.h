// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional, boot-local CPU accounting for the timed progress thread.
#pragma once

#include <stdint.h>
#include "Tb321fuGovWindow27.h"

enum { TB_LOAD_CORES = 8, TB_LOAD_SERVICES = 6, TB_LOAD_WORDS = 48, TB_LOAD_ROWS = 18 };
enum { TB_STARTUP_WORDS = 32, TB_GOV_WORDS = 16, TB_PEAK_WORDS = 15, TB_PEAK_GROUPS = 8,
       TB_IDLE_WORDS = 16, TB_RUN_COUNTERS = 10, TB_RUN_WORDS = 17,
       TB_LOAD_ARCHIVE_WORDS = TB_LOAD_ROWS * (TB_LOAD_WORDS + TB_STARTUP_WORDS + TB_GOV_WORDS + TB_PEAK_WORDS +
                                              TB_IDLE_WORDS + TB_RUN_WORDS),
       TB_BT_WORDS = 10, TB_LOAD_BT_ARCHIVE_WORDS = TB_LOAD_ARCHIVE_WORDS + TB_LOAD_ROWS * TB_BT_WORDS,
       TB_BT2_WORDS = 11, TB_LOAD_BT2_ARCHIVE_WORDS = TB_LOAD_ARCHIVE_WORDS + TB_LOAD_ROWS * TB_BT2_WORDS,
       TB_BT3_WORDS = 12, TB_LOAD_BT3_ARCHIVE_WORDS = TB_LOAD_ARCHIVE_WORDS + TB_LOAD_ROWS * TB_BT3_WORDS,
       TB_FENCE_WORDS = 7, TB_LOAD_FENCE_ARCHIVE_WORDS = TB_LOAD_BT3_ARCHIVE_WORDS + TB_FENCE_WORDS };

enum { TB_FN_MISSING = 0, TB_FN_UNOPENED = 1, TB_FN_UNPUBLISHED = 2, TB_FN_BUSY = 3,
       TB_FN_UNKNOWN = 4, TB_FN_VALID = 5, TB_FN_REVERSED = 6, TB_FN_INVALID = 7 };

struct tb_peak_sample {
    uint32_t samples;
    int32_t mc[TB_PEAK_GROUPS];
    uint32_t runs[TB_RUN_COUNTERS];
};

struct tb_load_history {
    uint32_t rows[TB_LOAD_ROWS][TB_LOAD_WORDS];
    uint32_t startup[TB_LOAD_ROWS][TB_STARTUP_WORDS];
    uint32_t governor[TB_LOAD_ROWS][TB_GOV_WORDS];
    uint32_t peaks[TB_LOAD_ROWS][TB_PEAK_WORDS];
    uint32_t idle[TB_LOAD_ROWS][TB_IDLE_WORDS];
    uint32_t runs[TB_LOAD_ROWS][TB_RUN_WORDS];
    unsigned startup_enabled;
    unsigned governor_enabled; // 0 disabled, 1 GOV1, 2 GOV2
    unsigned peaks_enabled;
    unsigned idle_enabled; // 0 disabled, 1 IDL1, 2 IDL2
    unsigned runs_enabled;
    unsigned published;
    unsigned bt_enabled; // 0 none, 1 BTT1, 2 BTT2, 3 BTT3. Fixed before publication.
    uint32_t bt_latched[6]; // First times followed by the flags for this format.
    uint32_t bt[TB_LOAD_ROWS][TB_BT3_WORDS]; // One archive shared by all three formats.
    // The progress thread owns pending. Commit one byte per row, never
    // update a packed word containing a previously published status.
    uint8_t fence_enabled, fence_pending, fence_status[TB_LOAD_ROWS];
};

// Single producer, no reuse during a boot. Missing 5 s ticks stay zero.
static inline uint32_t *tb_load_begin(struct tb_load_history *h, const uint32_t *sum,
                                      int precise)
{
    const unsigned t = sum[2];
    if (t == 0 || t > 5u * TB_LOAD_ROWS || t % 5 || !sum[3] ||
        t / 5 <= __atomic_load_n(&h->published, __ATOMIC_RELAXED)) return 0;
    uint32_t *r = h->rows[t / 5 - 1];
    r[0] = 0x32474254; // TBG2CPU1
    r[1] = 0x31555043;
    r[2] = t;
    r[3] = sum[3];
    r[5] = precise ? 1u : 0u;
    r[46] = sum[63];
    return r;
}

static inline void tb_load_core(uint32_t *r, unsigned cpu, uint64_t user_us,
                                uint64_t system_us, uint64_t idle_us, uint64_t entries)
{
    if (cpu >= TB_LOAD_CORES || (user_us | system_us | idle_us | entries) > UINT32_MAX) return;
    r[8 + 3 * cpu] = (uint32_t)user_us;
    r[9 + 3 * cpu] = (uint32_t)system_us;
    r[10 + 3 * cpu] = (uint32_t)idle_us;
    r[32 + cpu] = (uint32_t)entries;
    r[4] |= 1u << cpu;
}

// CPU2 reuses the reserved word. Zero denotes no reading, not zero work.
static inline void tb_load_kernel_task(uint32_t *r, uint64_t us)
{
    r[1] = 0x32555043; // TBG2CPU2
    r[7] = us < UINT32_MAX ? (uint32_t)us + 1u : 0u;
}

// The optional tail has the same slot index as the CPU record. The sole
// producer initializes it before publishing the two records together.
static inline uint32_t *tb_startup_begin(struct tb_load_history *h, const uint32_t *cpu)
{
    uint32_t *r = h->startup[cpu[2] / 5 - 1];
    r[0] = 0x32474254; // TBG2SYS1
    r[1] = 0x31535953;
    r[2] = cpu[2];
    r[3] = cpu[3];
    r[30] = cpu[46];
    return r;
}

// Publish an entire counter group or leave it absent. TASK_EVENTS_INFO
// saturates signed fields at INT32_MAX. Treat that limit as unavailable.
static inline void tb_startup_group(uint32_t *row, unsigned group, const uint64_t *values, unsigned count)
{
    static const uint8_t offset[] = {5, 13, 15, 21, 23, 30};
    if (group >= 5 || offset[group + 1] != offset[group] + count || (row[4] & (1u << group))) return;
    const uint64_t max = group == 0 ? INT32_MAX - 1u : UINT32_MAX;
    for (unsigned i = 0; i < count; ++i) if (values[i] > max) return;
    for (unsigned i = 0; i < count; ++i) row[offset[group] + i] = (uint32_t)values[i];
    row[4] |= 1u << group;
}

static inline void tb_load_checksum(uint32_t *r, unsigned words)
{
    uint32_t crc = ~0u;
    for (unsigned i = 0; i < (words - 1u) * sizeof(*r); ++i) {
        crc ^= ((const uint8_t *)r)[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    r[words - 1] = ~crc;
}

// The CPU row owns the time and primary anchor. Leave the entire window
// empty until the first publication or when the nonblocking read races.
static inline void tb_governor_record(struct tb_load_history *h, const uint32_t *cpu,
                                      const struct tb_gov_window *w, uint64_t age_us)
{
    const uint32_t t = cpu[2], ms = cpu[3], anchor = cpu[46], slot = t / 5 - 1;
    uint32_t *r = h->governor[slot];
    r[0] = 0x32474254; // TBG2GOV1
    static const char gov2_magic[] __attribute__((used)) = "TBG2GOV2";
    const int gov2 = h->governor_enabled == 2;
    r[1] = gov2 ? 0x32564f47 : 0x31564f47;
    r[2] = t;
    r[3] = ms;
    r[14] = anchor;
    // Both rows have the same producer, publication and validity. They
    // either describe the same window or both have sequence zero.
    const int valid = w && w->seq && age_us <= UINT32_MAX;
    if (h->peaks_enabled && h->idle_enabled) {
        uint32_t *d = h->idle[slot];
        static const char idl2_magic[] __attribute__((used)) = "TBG2IDL2";
        if (h->idle_enabled == 2) {
            __builtin_memcpy(d, idl2_magic, 8);
        } else {
            d[0] = 0x32474254; // TBG2IDL1
            d[1] = 0x314c4449;
        }
        d[2] = t;
        d[3] = ms;
        d[14] = anchor;
        if (valid) {
            d[4] = w->seq;
            d[5] = w->unavailable_mask;
            d[6] = w->regressed_mask;
            d[7] = w->first_incomplete;
            d[8] = w->max_regressed_us;
            d[9] = w->excess_mask;
            d[10] = w->max_excess_us;
            d[11] = w->outside_ticks;
            d[12] = w->outside_mask;
            d[13] = w->max_outside_us;
            if (h->idle_enabled == 2) {
                // Byte 0 retains the IDL1 mask. Byte 1 carries regression
                // then excess, the reverse order, and their bounded subsets.
                // The upper halfword stays reserved.
                const uint32_t pairs = w->idle_pairs;
                d[5]  = (d[5]  & 0xffu) | ((pairs & 0xffu) << 8);
                d[6]  = (d[6]  & 0xffu) | (pairs & 0xff00u);
                d[9]  = (d[9]  & 0xffu) | ((pairs >> 8) & 0xff00u);
                d[12] = (d[12] & 0xffu) | ((pairs >> 16) & 0xff00u);
            }
        }
    }
    if (!valid) return;
    r[4] = w->seq;
    r[5] = (uint32_t)age_us;
    r[6] = w->window_us;
    r[7] = w->ticks;
    r[8] = w->max_span_us;
    r[9] = w->excess_ticks;
    r[10] = w->paired_ticks;
    r[11] = w->max_lower_us;
    r[12] = w->max_lower_permille;
    r[13] = w->incomplete_ticks;
    if (gov2) {
        // All three event counts are bounded by ticks. Keep an oversized
        // window in full as a single GOV1 row, without a vote sample.
        if (w->ticks > UINT16_MAX) { r[1] = 0x31564f47; return; }
        const uint64_t votes = w->ddr_votes;
        r[7] |= (uint32_t)(votes << 16);
        r[9] |= (uint32_t)votes & 0xffff0000u;
        r[10] |= (uint32_t)(votes >> 16) & 0xffff0000u;
        r[13] |= (uint32_t)(votes >> 32) & 0xffff0000u;
    }
}

// TSENS high-water marks since startup, not maxima in the last five seconds.
// Each slot is written once. A missing coherent read leaves words 4..12 zero.
static inline void tb_peaks_record(struct tb_load_history *h, const uint32_t *cpu,
                                   const struct tb_peak_sample *sample)
{
    uint32_t *r = h->peaks[cpu[2] / 5 - 1];
    r[0] = 0x32474254; // TBG2TMP1
    r[1] = 0x31504d54;
    r[2] = cpu[2];
    r[3] = cpu[3];
    r[13] = cpu[46];
    // Both rows use the same successful sequence check. If unavailable,
    // leave both sample counts and payloads zero in this write-once slot.
    if (h->idle_enabled && h->runs_enabled) {
        uint32_t *d = h->runs[cpu[2] / 5 - 1];
        d[0] = 0x32474254; // TBG2THR1
        d[1] = 0x31524854;
        d[2] = cpu[2];
        d[3] = cpu[3];
        d[15] = cpu[46];
        if (sample && sample->samples) {
            d[4] = sample->samples;
            for (unsigned i = 0; i < TB_RUN_COUNTERS; ++i) d[5 + i] = sample->runs[i];
        }
    }
    if (!sample || !sample->samples) return;
    r[4] = sample->samples;
    for (unsigned g = 0; g < TB_PEAK_GROUPS; ++g) r[5 + g] = (uint32_t)sample->mc[g];
}

static inline unsigned tb_bt_words(unsigned mode)
{
    return mode == 3 ? TB_BT3_WORDS : mode == 2 ? TB_BT2_WORDS : TB_BT_WORDS;
}

// All formats use the physical clock, start and exact cut used by SUM4.
// Measurements made during publication after that cut belong to a later row.
static inline void tb_bt_record(struct tb_load_history *h, const uint32_t *cpu, const uint64_t *ticks,
                                uint64_t start, uint64_t cut, uint64_t hz)
{
    static const char btt2_magic[] __attribute__((used)) = "TBG2BTT2";
    static const char btt3_magic[] __attribute__((used)) = "TBG2BTT3";
    const unsigned count = tb_bt_words(h->bt_enabled) - 7u; // Header, flags, SUM4 anchor, CRC.
    uint32_t *row = h->bt[cpu[2] / 5 - 1];
    if (count == 5) __builtin_memcpy(row, btt3_magic, 8);
    else if (count == 4) __builtin_memcpy(row, btt2_magic, 8);
    else {
        row[0] = 0x32474254;
        row[1] = 0x31545442;
    }
    row[2] = cpu[2];
    row[3] = cpu[3];
    row[5 + count] = cpu[46];
    uint32_t *first = h->bt_latched;
    for (unsigned i = 0; i < count; ++i) {
        const uint32_t bit = 1u << i;
        if (first[i] || (first[count] & bit)) continue;
        if (i == 4) {
            // Pair the batch with the first acceptance at this cut. Never
            // borrow a later batch if attribution was missing or ambiguous.
            if ((!first[3] && !(first[5] & 8u)) || (first[5] & 0x20u)) continue;
            if (ticks[3] == UINT64_MAX || !ticks[4] || ticks[4] == UINT64_MAX - 1 ||
                (ticks[4] != UINT64_MAX && ticks[4] > ticks[3])) {
                first[5] |= 0x20u;
                continue;
            }
        }
        if (!ticks[i]) continue;
        if (ticks[i] == UINT64_MAX || ticks[i] < start) {
            first[count] |= bit;
            continue;
        }
        if (!hz || ticks[i] > cut || ticks[i] - start > UINT64_MAX / 1000000u) continue;
        const uint64_t us = (ticks[i] - start) * 1000000u / hz;
        if (us <= UINT32_MAX && us / 1000u <= cpu[3])
            first[i] = us ? (uint32_t)us : 1u; // Keep zero for an unseen or pre-start event.
    }
    for (unsigned i = 0; i <= count; ++i) row[4 + i] = first[i];
}

static inline void tb_load_commit(struct tb_load_history *h, uint32_t *r)
{
    const unsigned n = r[2] / 5u;
    if (h->startup_enabled && h->governor_enabled) {
        if (h->peaks_enabled) {
            if (h->idle_enabled) {
                if (h->runs_enabled) {
                    if (h->bt_enabled)
                        tb_load_checksum(h->bt[n - 1], tb_bt_words(h->bt_enabled));
                    tb_load_checksum(h->runs[n - 1], TB_RUN_WORDS);
                }
                tb_load_checksum(h->idle[n - 1], TB_IDLE_WORDS);
            }
            tb_load_checksum(h->peaks[n - 1], TB_PEAK_WORDS);
        }
        tb_load_checksum(h->governor[n - 1], TB_GOV_WORDS);
    }
    if (h->startup_enabled) tb_load_checksum(h->startup[n - 1], TB_STARTUP_WORDS);
    tb_load_checksum(r, TB_LOAD_WORDS);
    __atomic_store_n(&h->published, n, __ATOMIC_RELEASE);
}

// Copy only the immutable prefix. The remaining slots are output zeros,
// never reads of rows the producer may still be filling.
static __attribute__((noinline)) void tb_load_copy(uint32_t *out, const void *rows, unsigned n, unsigned stride)
{
    __builtin_memcpy(out, rows, n * stride);
    __builtin_memset((uint8_t *)out + n * stride, 0, (TB_LOAD_ROWS - n) * stride);
}

static inline unsigned tb_load_prefix(const struct tb_load_history *h, uint32_t *out)
{
    const unsigned n = __atomic_load_n(&h->published, __ATOMIC_ACQUIRE);
    if (!n || n > TB_LOAD_ROWS) return 0;
    tb_load_copy(out, h->rows, n, sizeof(h->rows[0]));
    return n;
}

// Use the same acquire and slot count for every array even if the next
// sample is ready during the copy. Keep the original caller's upper bound.
static inline unsigned tb_load_archive_sized(const struct tb_load_history *h, uint32_t *out,
                                             unsigned words)
{
    if (words < TB_LOAD_ARCHIVE_WORDS) return 0;
    const unsigned n = tb_load_prefix(h, out);
    if (!n) return 0;
    if (!h->startup_enabled) return sizeof(h->rows);
    uint32_t *tail = out + TB_LOAD_ROWS * TB_LOAD_WORDS;
    tb_load_copy(tail, h->startup, n, sizeof(h->startup[0]));
    const unsigned prefix = sizeof(h->rows) + sizeof(h->startup);
    if (!h->governor_enabled) return prefix;
    uint32_t *gov = out + prefix / sizeof(*out);
    tb_load_copy(gov, h->governor, n, sizeof(h->governor[0]));
    const unsigned with_gov = prefix + sizeof(h->governor);
    if (!h->peaks_enabled) return with_gov;
    uint32_t *peak = out + with_gov / sizeof(*out);
    tb_load_copy(peak, h->peaks, n, sizeof(h->peaks[0]));
    const unsigned with_peaks = with_gov + sizeof(h->peaks);
    if (!h->idle_enabled) return with_peaks;
    uint32_t *detail = out + with_peaks / sizeof(*out);
    tb_load_copy(detail, h->idle, n, sizeof(h->idle[0]));
    const unsigned with_idle = with_peaks + sizeof(h->idle);
    if (!h->runs_enabled) return with_idle;
    uint32_t *runs = out + with_idle / sizeof(*out);
    tb_load_copy(runs, h->runs, n, sizeof(h->runs[0]));
    const unsigned with_runs = with_idle + sizeof(h->runs);
    const unsigned stride = tb_bt_words(h->bt_enabled);
    if (!h->bt_enabled || words < TB_LOAD_ARCHIVE_WORDS + TB_LOAD_ROWS * stride) return with_runs;
    uint32_t *bt = out + with_runs / sizeof(*out);
    // Shorter formats have no padding on the wire. Never copy a partial or uncommitted row.
    for (unsigned i = 0; i < n; ++i)
        __builtin_memcpy(bt + i * stride, h->bt[i], stride * sizeof(*bt));
    __builtin_memset(bt + n * stride, 0, (TB_LOAD_ROWS - n) * stride * sizeof(*bt));
    const unsigned with_bt = with_runs + TB_LOAD_ROWS * stride * sizeof(*bt);
    if (!h->fence_enabled || h->bt_enabled != 3 || words < TB_LOAD_FENCE_ARCHIVE_WORDS) return with_bt;
    // Pack in the reader's private output with the SAME acquired prefix n.
    // An absent earlier slot stays zero. The count is a high-water mark.
    static const char magic[] __attribute__((used)) = "TBG2FNS1";
    uint32_t *f = out + TB_LOAD_BT3_ARCHIVE_WORDS;
    __builtin_memcpy(f, magic, 8);
    f[2] = f[3] = 0;
    f[4] = n << 8;
    for (unsigned i = 0; i < n; ++i)
        f[2 + i / 8] |= (uint32_t)h->fence_status[i] << (4 * (i % 8));
    f[5] = h->rows[n - 1][46]; // CRC of the last published SUM4.
    tb_load_checksum(f, TB_FENCE_WORDS);
    return with_bt + TB_FENCE_WORDS * sizeof(*f);
}

static inline unsigned tb_load_archive(const struct tb_load_history *h, uint32_t *out)
{
    return tb_load_archive_sized(h, out, TB_LOAD_ARCHIVE_WORDS);
}
