// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb321fu_hid27 {
// Published frames have even sequence numbers, including zero after rollover.
constexpr uint32_t noRetry = 1;

// The digitizer work loop serializes submissions and the existing timer.
// Diagnostics may sample the counters concurrently, without reading contacts.
struct Delivery {
    uint32_t submitted, failed, releases, multi, peak, bottom;
    uint32_t pendingRelease;

    uint32_t takeRetry() {
        const uint32_t seq = pendingRelease;
        pendingRelease = noRetry;
        return seq;
    }

    static bool matchesRetry(uint32_t retrySeq, uint32_t seq, unsigned down) {
        return retrySeq == noRetry || (retrySeq == seq && down == 0);
    }

    template <unsigned N>
    void complete(bool success, bool retry, uint32_t seq, uint32_t &lastSeq,
                  int (&prevIds)[N], int (&prevX)[N], int (&prevY)[N],
                  const int (&ids)[N], const int (&xs)[N], const int (&ys)[N],
                  unsigned down, unsigned slots) {
        // Only retry a failed final lift, once, while its mailbox is unchanged.
        pendingRelease = noRetry;
        if (!success) {
            if (!retry && !down && slots) pendingRelease = seq;
            __atomic_fetch_add(&failed, 1u, __ATOMIC_RELAXED);
            return;
        }

        // Same 48-panel-pixel band as the edge classifier, in HID coordinates.
        // A continuing contact can change slots or move into this band.
        unsigned starts = 0;
        for (unsigned i = 0; i < down; ++i) {
            if (ys[i] * 2560 <= 32767 * (2560 - 48)) continue;
            bool seen = false;
            for (unsigned j = 0; j < N && !seen; ++j)
                seen = prevIds[j] >= 0 && (prevIds[j] & 255) == (ids[i] & 255);
            if (!seen) ++starts;
        }
        for (unsigned j = 0; j < N; ++j) {
            prevIds[j] = j < down ? ids[j] : -1;
            if (j < down) { prevX[j] = xs[j]; prevY[j] = ys[j]; }
        }
        lastSeq = seq;
        if (starts) __atomic_fetch_add(&bottom, starts, __ATOMIC_RELAXED);
        if (slots > down) __atomic_fetch_add(&releases, slots - down, __ATOMIC_RELAXED);
        if (down >= 2) __atomic_fetch_add(&multi, 1u, __ATOMIC_RELAXED);
        if (down > __atomic_load_n(&peak, __ATOMIC_RELAXED))
            __atomic_store_n(&peak, down, __ATOMIC_RELAXED);
        __atomic_fetch_add(&submitted, 1u, __ATOMIC_RELAXED);
    }

    void snapshot(uint32_t out[8], const volatile uint32_t *edge) const {
        if (!out) return;
        out[0] = __atomic_load_n(&submitted, __ATOMIC_RELAXED);
        out[1] = __atomic_load_n(&failed, __ATOMIC_RELAXED);
        out[2] = __atomic_load_n(&releases, __ATOMIC_RELAXED);
        out[3] = __atomic_load_n(&multi, __ATOMIC_RELAXED);
        out[4] = __atomic_load_n(&peak, __ATOMIC_RELAXED);
        out[5] = edge[0]; // existing installation flag
        out[6] = edge[2]; // existing event-driver starts, any edge
        out[7] = __atomic_load_n(&bottom, __ATOMIC_RELAXED);
    }
};
} // namespace tb321fu_hid27
