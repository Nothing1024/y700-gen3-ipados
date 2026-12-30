// SPDX-License-Identifier: BSD-2-Clause-Patent
// Pure-integer Qualcomm SEE -> iPadOS 27.0.1 (24A446) orientation, IMU unit scaling,
// and Hall magnetic cover state machines for TB321FU (Kirby / SM8650P).
// Zero XNU/IOKit dependencies so host ASan+UBSan unit tests exercise the exact kernel logic.
#ifndef TB321FU_ORIENT27_H
#define TB321FU_ORIENT27_H

#include <stdbool.h>
#include <stdint.h>

namespace tb321fu_orient27 {

enum OrientState : int {
    kOrientUnknown        = -1,
    kOrientPortrait       = 1,
    kOrientUpsideDown     = 2,
    kOrientLandscapeLeft  = 3,
    kOrientLandscapeRight = 4,
    kOrientFaceUp         = 5,
    kOrientFaceDown       = 6,
};

constexpr uint64_t kOrientHoldMs = 250ULL;
constexpr int64_t kOneGQ16 = (1LL << 16);
constexpr int64_t kMaxGQ16 = 8LL * kOneGQ16;

struct SnoState {
    int state;
    int candidate;
    uint64_t sinceMs;
};

static inline void snoInit(SnoState &s) {
    s.state = kOrientUnknown;
    s.candidate = kOrientUnknown;
    s.sinceMs = 0ULL;
}

static inline int64_t abs64(int64_t v) {
    return v < 0 ? -v : v;
}

// TB321FU SEE applies lanai_{lsm6dso,icm4x6xx}_kirby.json `.orient = {-y, -x, -z}`,
// emitting standard Android ENU reaction force in milli-m/s^2 (upright Portrait: y_see = +9807,
// flat Face-Up: z_see = +9807). Apple iOS HID & CoreMotion expect gravity (-reaction) in Q16 g.
static inline int32_t seeAccelMilliToIosGravityQ16(int32_t milliMs2) {
    const int64_t neg = -static_cast<int64_t>(milliMs2);
    const int64_t scaled = (neg * 65536LL) / 9807LL;
    if (scaled > 0x7fffffffLL) return 0x7fffffff;
    if (scaled < -0x80000000LL) return static_cast<int32_t>(-0x80000000LL);
    return static_cast<int32_t>(scaled);
}

// HID descriptor UnitExponent = -4 (10^-4 units):
// - Accel: Q16 g -> 10^-4 g
static inline int32_t q16ToHidE4(int32_t q16) {
    const int64_t scaled = (static_cast<int64_t>(q16) * 10000LL) / 65536LL;
    if (scaled > 0x7fffffffLL) return 0x7fffffff;
    if (scaled < -0x80000000LL) return static_cast<int32_t>(-0x80000000LL);
    return static_cast<int32_t>(scaled);
}

// - Gyro: SEE emits milli-rad/s -> HID UnitExponent -4 deg/s (1 rad = 57.2957795 deg;
//   mrad/s * 572.957795 = mrad/s * 572958 / 1000).
static inline int32_t seeGyroMilliRadToHidDegE4(int32_t milliRadPerSec) {
    const int64_t scaled = (static_cast<int64_t>(milliRadPerSec) * 572958LL) / 1000LL;
    if (scaled > 0x7fffffffLL) return 0x7fffffff;
    if (scaled < -0x80000000LL) return static_cast<int32_t>(-0x80000000LL);
    return static_cast<int32_t>(scaled);
}

// - Mag: SEE emits milli-uT -> HID UnitExponent -4 uT (milli-uT * 10).
static inline int32_t seeMagMilliUtToHidUtE4(int32_t milliUt) {
    const int64_t scaled = static_cast<int64_t>(milliUt) * 10LL;
    if (scaled > 0x7fffffffLL) return 0x7fffffff;
    if (scaled < -0x80000000LL) return static_cast<int32_t>(-0x80000000LL);
    return static_cast<int32_t>(scaled);
}

static inline int classifyGravityQ16(const SnoState &s, int64_t x, int64_t y, int64_t z) {
    const int64_t ax = abs64(x), ay = abs64(y), az = abs64(z);
    if (ax > kMaxGQ16 || ay > kMaxGQ16 || az > kMaxGQ16) return s.state;
    const int64_t length = x * x + y * y + z * z;
    if (length * 100LL < 36LL * (kOneGQ16 * kOneGQ16) ||
        length * 100LL > 196LL * (kOneGQ16 * kOneGQ16)) {
        return s.state;
    }
    if (az * az * 100LL >= 72LL * length) {
        return z < 0 ? kOrientFaceUp : kOrientFaceDown;
    }
    if ((ax * ax + ay * ay) * 100LL < 16LL * length) {
        return s.state;
    }
    const int portrait = y < 0 ? kOrientPortrait : kOrientUpsideDown;
    const int landscape = x < 0 ? kOrientLandscapeLeft : kOrientLandscapeRight;
    const int leading = ay >= ax ? portrait : landscape;
    if (leading == s.state || (ay >= ax ? ay * 10LL >= ax * 13LL : ax * 10LL >= ay * 13LL)) {
        return leading;
    }
    return s.state;
}

// Returns newly committed OrientState (1..6) after 250 ms hold, or -1 if unchanged / holding.
static inline int snoUpdate(SnoState &s, int32_t gxQ16, int32_t gyQ16, int32_t gzQ16, uint64_t nowMs) {
    const int shown = classifyGravityQ16(s, gxQ16, gyQ16, gzQ16);
    if (shown == s.state) {
        s.candidate = shown;
        return -1;
    }
    if (shown != s.candidate) {
        s.candidate = shown;
        s.sinceMs = nowMs;
        return -1;
    }
    if (nowMs < s.sinceMs || (nowMs - s.sinceMs) < kOrientHoldMs) {
        return -1;
    }
    s.state = shown;
    return shown;
}

// Hall cover transition policy (`bu52053nvx`):
// - First boot sample (`prevClosed < 0`) seeds `prevClosed = newClosed` and NEVER toggles power.
// - `0 (OPEN) -> 1 (CLOSED)`: toggle power ONLY if `!panelOff` (locks & sleeps awake display).
// - `1 (CLOSED) -> 0 (OPEN)`: toggle power ONLY if `panelOff` (wakes sleeping display).
static inline bool hallCoverShouldTogglePower(int &prevClosed, int newClosed, bool panelOff) {
    if (newClosed != 0 && newClosed != 1) return false;
    if (prevClosed < 0) {
        prevClosed = newClosed;
        return false;
    }
    if (newClosed == prevClosed) return false;
    prevClosed = newClosed;
    if (newClosed == 1) return !panelOff;
    return panelOff;
}

} // namespace tb321fu_orient27

#endif // TB321FU_ORIENT27_H
