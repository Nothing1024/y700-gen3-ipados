// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb321fu_idle27 {
// The XNU helper reserves UINT64_MAX for an unavailable processor. An
// unchanged real counter, including zero, can mean a fully busy core.
using Reader = uint64_t (*)(int);
constexpr uint64_t unavailable = UINT64_MAX;

template<unsigned Cpus>
inline void prime(Reader read, uint64_t (&last)[Cpus]) {
    for (unsigned c = 0; c < Cpus; ++c)
        last[c] = read ? read(static_cast<int>(c)) : unavailable;
}

// A stable subset of online CPUs is sufficient. For a topology change or
// counter reset, keep using the other cores for control, but discard this
// domain's reporting window. The returning CPU needs a new baseline.
template<unsigned Cpus, unsigned Domains>
inline uint32_t sample(Reader read, const unsigned (&domain)[Cpus], uint64_t (&last)[Cpus],
                       uint64_t dt, uint64_t (&busy)[Domains], uint64_t &pBusy) {
    static_assert(Domains <= 32, "domain mask width");
    if (!dt) return 0;
    uint32_t measured = 0, changed = 0;
    for (unsigned c = 0; c < Cpus; ++c) {
        const uint64_t before = last[c];
        const uint64_t now = read ? read(static_cast<int>(c)) : unavailable;
        last[c] = now;
        const unsigned d = domain[c];
        const uint32_t bit = 1u << d;
        if (before == unavailable || now == unavailable || now < before) {
            if (before != now) changed |= bit;
            continue;
        }
        const uint64_t di = now - before;
        const uint64_t load = di >= dt ? 0 : (dt - di) * 1000 / dt;
        if (load > busy[d]) busy[d] = load;
        if (d > 0) pBusy += load;
        measured |= bit;
    }
    return measured & ~changed;
}
} // namespace tb321fu_idle27
