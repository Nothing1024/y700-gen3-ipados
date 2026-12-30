// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included once by the timed iPadOS build. Counts are per boot, not per client.
// No memory contents, return codes, addresses, timestamps, or identifiers.
#include "Tb321fuVtSync271.h"

namespace tb_sync271 {
#include "Tb321fuHevcMain143.inc"

constexpr unsigned Words = 12;
static_assert(Sent * 3u + Absent + 1u == Words);
static uint32_t enabled;
#if defined(TB321FU_VT_FORMAT305)
constexpr unsigned FormatWords305 = Words + 6u;
static uint32_t counts[FormatWords305];
#else
static uint32_t counts[Words];
#endif

static bool arm() {
    if (!tb321fu_hevc_main_lab()) return false;
    __atomic_store_n(&enabled, 1u, __ATOMIC_RELEASE);
    return true;
}

void note(Site site, Result result) {
    if (site > Sent || result > Absent || !__atomic_load_n(&enabled, __ATOMIC_ACQUIRE)) return;
    __atomic_fetch_add(&counts[site * 3u + result], 1u, __ATOMIC_RELAXED);
}

#if defined(TB321FU_VT_FORMAT305)
// Separate per-boot marginals for taken slots and direct notifications.
// 420v, 420f, all remaining cases (including detached slots and P010).
void noteFormat305(Site site, Pixel305 format) {
    if ((site != Pool && site != Sent) || !__atomic_load_n(&enabled, __ATOMIC_ACQUIRE)) return;
    const unsigned base = Words + (site == Pool ? 0u : 3u);
    const unsigned index = format == Video305 ? 0u : format == Full305 ? 1u : 2u;
    __atomic_fetch_add(&counts[base + index], 1u, __ATOMIC_RELAXED);
}
#endif
} // namespace tb_sync271

static struct sysctl_oid tb321fu_vtsync_oid;
static int sysctl_tb321fu_vtsync SYSCTL_HANDLER_ARGS
{
    (void)oidp;
    (void)arg1;
    (void)arg2;
    if (req->newptr) return EPERM;
    static uint32_t gate[192];
    if (!__atomic_load_n(&tb_sync271::enabled, __ATOMIC_ACQUIRE) ||
        !tb321fu_ipados27_snapshot(gate)) return ENOENT;
    // The counters and the older delivery snapshot may straddle a notification.
    // An inconsistent pair is unusable. It must not trigger polling or a retry.
#if defined(TB321FU_VT_FORMAT305)
    // Existing readers and length queries retain the original 12-word ABI.
    // Extended clients request exactly 18 words and check the returned size.
    uint32_t out[tb_sync271::FormatWords305];
    const unsigned n = req->oldptr && req->oldlen == sizeof(out) && !req->oldidx
                     ? tb_sync271::FormatWords305 : tb_sync271::Words;
    for (unsigned i = 0; i < n; ++i)
        out[i] = __atomic_load_n(&tb_sync271::counts[i], __ATOMIC_RELAXED);
    return SYSCTL_OUT(req, out, n * sizeof(out[0]));
#else
    uint32_t out[tb_sync271::Words];
    for (unsigned i = 0; i < tb_sync271::Words; ++i)
        out[i] = __atomic_load_n(&tb_sync271::counts[i], __ATOMIC_RELAXED);
    return SYSCTL_OUT(req, out, sizeof(out));
#endif
}
