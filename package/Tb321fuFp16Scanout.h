// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include "Tb321fuScanout.h"

namespace tb_fp16 {
// Offsets relative to the MDP mapping at 0x0ae01000, not the MDSS base.
constexpr unsigned kCtl0 = 0x15000, kFlush = kCtl0 + 0x18;
constexpr unsigned kVig0 = 0x4000, kVigStep = 0x2000;
constexpr unsigned kAddr = 0x14, kStride = 0x24, kFormat = 0x30, kUnpack = 0x34;
constexpr unsigned kGc = 0x200, kCsc10 = 0x1a00;

struct Encoding {
    uint32_t stride, format, unpack, gc;
};
constexpr Encoding bgra = {tb_scan::pitch, 0x237ff, 0x03020001, 0};
constexpr Encoding rgba16f = {12800, 0x337ff, 0x03010002, 0x10};
static_assert(tb_scan::height == 2560 && tb_scan::pitch == 6400 &&
              rgba16f.stride * tb_scan::height == 32768000 &&
              32768000 <= tb_scan::slotSize, "TB321FU scanout layout");

inline bool layout(uint64_t w, uint64_t h, uint64_t stride, uint64_t allocation) {
    return w == 1600 && h == tb_scan::height && stride == rgba16f.stride &&
           allocation == rgba16f.stride * tb_scan::height;
}

inline bool slot(uint32_t iova) {
    const uint32_t delta = iova - tb_scan::window;
    return delta < tb_scan::slots * tb_scan::slotSize && !(delta % tb_scan::slotSize);
}

inline bool allowed(uint32_t iova, bool fp16) {
    return (!fp16 && iova == tb_scan::boot) || slot(iova);
}

template<class Io> static inline bool matches(Io &io, uint32_t iova, bool fp16,
                                              uint32_t bootCsc=0, uint32_t fp16Gc=rgba16f.gc) {
    if ((fp16Gc != 0u && fp16Gc != rgba16f.gc) || !allowed(iova, fp16) || io.get(kFlush) ||
        io.get(kCtl0 + 0xf4) != 6 || io.get(kCtl0 + 0xfc) != 0x30000)
        return false;
    const Encoding &e = fp16 ? rgba16f : bgra;
    const uint32_t wantGc = fp16 ? fp16Gc : bgra.gc;
    for (unsigned i = 0; i < 2; ++i) {
        const unsigned p = kVig0 + i * kVigStep;
        if (io.get(p + 0x70) || io.get(p + 0x38) != 0x80000000 ||
            io.get(p) != 0x0a000320 || io.get(p + 8) != i * 800 ||
            io.get(p + 12) != 0x0a000320 || io.get(p + 16) != i * 800 ||
            io.get(p + kAddr) != iova || io.get(p + kStride) != e.stride ||
            io.get(p + kFormat) != e.format || io.get(p + kUnpack) != e.unpack ||
            io.get(p + kGc) != wantGc || bootCsc>3 ||
            (io.get(p + kCsc10) & (bootCsc ? ~0u : 3u)) != (fp16 ? 0u : bootCsc))
            return false;
    }
    return !io.get(kFlush);
}

// The caller owns both pipes, verifies the mapped range and keeps both frames
// pinned. Success means the flush was issued. Wait for latch and call matches()
// on the new state before retiring a buffer or submitting a reverse transition.
template<class Io> static inline bool submit(Io &io, uint32_t from, bool oldFp16,
                                      uint32_t to, bool newFp16, uint32_t bootCsc=0,
                                      uint32_t fp16Gc=rgba16f.gc) {
    if (!allowed(to, newFp16) || !matches(io, from, oldFp16, bootCsc, fp16Gc))
        return false;
    const Encoding &e = newFp16 ? rgba16f : bgra;
    const uint32_t wantGc = newFp16 ? fp16Gc : bgra.gc;
    for (unsigned i = 0; i < 2; ++i) {
        const unsigned p = kVig0 + i * kVigStep;
        if (oldFp16 != newFp16) {
            io.set(p + kStride, e.stride);
            io.set(p + kFormat, e.format);
            io.set(p + kUnpack, e.unpack);
            io.set(p + kGc, wantGc);
            // Pineapple _sspp_setup_csc10_opmode clears EN and SRC_DATAFMT
            // for RGB. Restore the exact firmware word on the reverse path.
            if (bootCsc) io.set(p + kCsc10, newFp16 ? 0u : bootCsc);
        }
        io.set(p + kAddr, to);
    }
    io.barrier();
    io.set(kFlush, 3);
    io.barrier();
    return true;
}
} // namespace tb_fp16
