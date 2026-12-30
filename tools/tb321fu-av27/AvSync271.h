// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional v21 and v22. Independent system-wide counts do not identify this frame.
#pragma once
#if defined(TB_AV_PLAYER349)
#if TB_AV_PLAYER349 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || TB_AV_LOCAL != 1 || defined(TB_AV_READER329)
#error "The paused player requires the standalone local HEVC build"
#endif
#elif defined(TB_AV_READER329)
#if TB_AV_READER329 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || TB_AV_LOCAL != 1
#error "The decoded Reader requires the standalone local HEVC build"
#endif
#elif TB_AV_SYNC271 != 1 || TB_AV_RECORD227 != 1 || TB_AV_HANDOFF109 != 1
#error "Sync observations require the timed v20 handoff worker"
#endif

static const char markerSync271[] __attribute__((used)) = "TB321FU_AV_SYNC_271";
enum { SyncWords271 = 12 };
#if defined(TB_AV_FORMAT305) || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
static const char markerFormat305[] __attribute__((used)) = "TB321FU_AV_FORMAT_305";
enum { FormatWords305 = 6, ReadWords271 = SyncWords271 + FormatWords305 };
#else
enum { ReadWords271 = SyncWords271 };
#endif
struct AvSync271 {
    // M705 input, V906 direct slot, M696 new map, V1074 direct notification.
    // Each triple is zero return, nonzero return, no call.
    // v22 appends two triples of 420v, 420f and other. Same read or both absent.
    uint32_t words[ReadWords271];
    bool present;
};

static const char *observeSync271(struct AvSync271 *sample, uint64_t deadline,
                                  uint64_t *last, HD97Gate eligible) {
#if TARGET_OS_IOS
    size_t size = sizeof sample->words;
    const char *stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    int rc = sysctlbyname("kern.tb321fu.vtsync27", sample->words, &size, NULL, 0);
    stop = gate109(deadline, last, eligible);
    if (stop) return stop;
    sample->present = !rc && size == sizeof sample->words;
#else
    (void)sample;
    (void)deadline;
    (void)last;
    (void)eligible;
#endif
    return NULL;
}

static bool consistentSync271(const struct AvSync271 sync[2], const struct AvPoint109 points[2]) {
    // Called only after consistent109. Only V1074 partitions DirectSent.
    for (unsigned p = 0; p < 2; ++p) {
        const uint32_t *v = sync[p].words;
        if (!sync[p].present || (uint64_t)v[9] + v[10] + v[11] != points[p].delivery[7])
            return false;
    }
    for (unsigned i = 0; i < SyncWords271; ++i)
        if (sync[1].words[i] < sync[0].words[i]) return false;
    return true;
}

#if defined(TB_AV_FORMAT305) || defined(TB_AV_READER329) || defined(TB_AV_PLAYER349)
static bool consistentFormat305(const struct AvSync271 sync[2]) {
    // Called only after consistentSync271. These totals refer to independent
    // slot and notification events. No sample association can be inferred.
    for (unsigned p = 0; p < 2; ++p) {
        const uint32_t *v = sync[p].words;
        const uint32_t *f = v + SyncWords271;
        for (unsigned i = 0; i < FormatWords305; i += 3) {
            const unsigned j = i ? 9 : 3;
            const uint64_t total = (uint64_t)f[i] + f[i+1] + f[i+2];
            if (total > UINT32_MAX || total != (uint64_t)v[j] + v[j+1] + v[j+2]) return false;
        }
    }
    for (unsigned i = SyncWords271; i < ReadWords271; ++i)
        if (sync[1].words[i] < sync[0].words[i]) return false;
    return true;
}
#endif
