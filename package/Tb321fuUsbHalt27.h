// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>

namespace tb_usb27 {
// The bootloader may still be releasing the device controller. Stop it at
// most once, then only read it. Never switch CB4 during RUN or soft reset.
struct Halt {
    enum : uint32_t {
        BadId = 1u, SawRun = 2u, SawReset = 4u, Requested = 8u,
        Extended = 16u, Stopped = 32u, Rechecked = 64u
    };
    enum : int32_t {
        Ready = 0, NotHalted = -3, InvalidId = -12, ClockLost = -13,
        Busy = -14, StateLost = -15
    };
    static constexpr unsigned fast = 500, slow = 90;
    static constexpr uint32_t run = 1u << 31, reset = 1u << 30, halted = 1u << 22;
    uint32_t flags = 0, id = 0;

    template<class Io> int32_t sample(Io &io, bool mayStop) {
        if (!io.clocked()) return ClockLost;
        const uint32_t now = io.get(0x120);
        const uint32_t family = now >> 16;
        if ((family != 0x3331u && family != 0x3332u && family != 0x5533u) ||
            (id && now != id)) {
            flags |= BadId;
            return InvalidId;
        }
        id = now;
        const uint32_t ctl = io.get(0x704);
        if (ctl & run) flags |= SawRun;
        if (ctl & reset) flags |= SawReset;
        if (ctl & reset) return Busy;
        if (ctl & run) {
            if (mayStop && !(flags & Requested)) {
                io.stop(ctl & ~run);
                flags |= Requested;
            }
            return Busy;
        }
        const uint32_t status = io.get(0x70c);
        if (status == ~0u || !(status & halted)) return NotHalted;
        return (io.get(0x704) & (run | reset)) ? Busy : Ready;
    }

    template<class Io> int32_t wait(Io &io) {
        // Original 50 ms poll window, then up to 90 scheduler sleeps of 5 ms.
        for (unsigned i = 0; ; ++i) {
            const int32_t result = sample(io, true);
            if (result == Ready) flags |= Stopped;
            if (result == Ready || result == ClockLost || i == fast + slow) return result;
            if (i >= fast) flags |= Extended;
            io.pause(i >= fast);
        }
    }

    template<class Io> bool recheck(Io &io) {
        // Allocation and table preparation can sleep. Validate again immediately
        // before the first CB4 write, without issuing another stop request.
        if (!(flags & Stopped) || sample(io, false) != Ready) return false;
        flags |= Rechecked;
        return true;
    }
};
} // namespace tb_usb27
