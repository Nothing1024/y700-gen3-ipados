// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included once by the staged copy of IrisMedia.cpp. Existing upstream
// counters and callback results are untouched. No payload, PID or logging.
#include <stdint.h>

extern "C" {
extern volatile int32_t opd2404_video_stats[24];
extern volatile uint32_t opd2404_video_smmu_fault;
extern volatile int opd2404_vtpv_attach_rc;
extern volatile uint32_t vt_paravirt_stage, vt_paravirt_dropped;
extern volatile uint32_t vt_host_sessions, vt_host_errors;
void tb321fu_ipados27_iris_begin(unsigned trace, unsigned seconds);
bool tb321fu_ipados27_iris_stats(uint32_t out[24]);
}

namespace tb_iris27 {
static uint32_t enabled;
enum Field : unsigned {
    InputQueued, OutputQueued, PayloadOk, EmptyOk, OutputError, EmptyLastOk, Fields
};
static_assert(Fields == 6, "iris diagnostic layout");
static uint32_t counts[2][Fields];

static inline void add(bool encoder, Field field) {
    if (__atomic_load_n(&enabled, __ATOMIC_ACQUIRE))
        __atomic_fetch_add(&counts[encoder ? 1 : 0][field], 1u, __ATOMIC_RELAXED);
}

static inline void done(bool encoder, uint32_t bytes, bool error, bool last) {
    // Four disjoint output categories. Last with valid data counts as payload.
    // An error, even with bytes, is never also a payload or an empty marker.
    add(encoder, error ? OutputError : bytes ? PayloadOk : last ? EmptyLastOk : EmptyOk);
}
} // namespace tb_iris27

// Called only by the probe's single start winner, before creating the worker.
extern "C" void tb321fu_ipados27_iris_begin(unsigned trace, unsigned seconds) {
    const bool active = trace == 2 && seconds >= 20 && seconds <= 180 && seconds % 5 == 0;
    __atomic_store_n(&tb_iris27::enabled, active ? 1u : 0u, __ATOMIC_RELEASE);
}

// The words are sampled separately. This does not synchronize the firmware,
// acquire a device lock, issue queue requests or certify delivery to an app.
// [0..4] signed platform stage, signed errno, signed FW rc, SMMU fault, signed attach
// [5..7] VT service stage, VT sessions created (both directions), VT host errors
// [8..11] media ring drops, failed sessions, last failed ioctl, VT transport drops
// [12..17] decoder and [18..23] encoder, each in tb_iris27::Field order.
extern "C" bool tb321fu_ipados27_iris_stats(uint32_t out[24]) {
    if (!out) return false;
    if (!__atomic_load_n(&tb_iris27::enabled, __ATOMIC_ACQUIRE)) {
        for (unsigned i = 0; i < 24; ++i) out[i] = 0;
        return false;
    }
    out[0] = static_cast<uint32_t>(__atomic_load_n(&opd2404_video_stats[0], __ATOMIC_ACQUIRE));
    out[1] = static_cast<uint32_t>(__atomic_load_n(&opd2404_video_stats[1], __ATOMIC_RELAXED));
    out[2] = static_cast<uint32_t>(__atomic_load_n(&opd2404_video_stats[10], __ATOMIC_RELAXED));
    out[3] = __atomic_load_n(&opd2404_video_smmu_fault, __ATOMIC_ACQUIRE);
    out[4] = static_cast<uint32_t>(__atomic_load_n(&opd2404_vtpv_attach_rc, __ATOMIC_RELAXED));
    out[5] = __atomic_load_n(&vt_paravirt_stage, __ATOMIC_RELAXED);
    out[6] = __atomic_load_n(&vt_host_sessions, __ATOMIC_RELAXED);
    out[7] = __atomic_load_n(&vt_host_errors, __ATOMIC_RELAXED);
    out[8] = __atomic_load_n(&iris_media_stats[6], __ATOMIC_RELAXED);
    out[9] = __atomic_load_n(&iris_media_stats[4], __ATOMIC_RELAXED);
    out[10] = __atomic_load_n(&iris_media_stats[13], __ATOMIC_RELAXED);
    out[11] = __atomic_load_n(&vt_paravirt_dropped, __ATOMIC_RELAXED);
    for (unsigned d = 0; d < 2; ++d)
        for (unsigned i = 0; i < tb_iris27::Fields; ++i)
            out[12 + d * tb_iris27::Fields + i] =
                __atomic_load_n(&tb_iris27::counts[d][i], __ATOMIC_RELAXED);
    return true;
}
