#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host ASan+UBSan & mutation tests for Tb321fuOrient27.h and IOAudio2Bindings_ipad24A446.S."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
PKG_DIR = REPO / "package"
WORKSPACE = REPO.parent
IPHONE_IOA2_ASM = (WORKSPACE / "refs/UniXNU/drivers/NativeIOA2Audio/abi/ios27-24A446/IOAudio2Bindings.S" if (WORKSPACE / "refs/UniXNU/drivers/NativeIOA2Audio/abi/ios27-24A446/IOAudio2Bindings.S").is_file() else WORKSPACE / "refs-ipados27/UniXNU/drivers/NativeIOA2Audio/abi/ios27-24A446/IOAudio2Bindings.S")
IPAD_KC_DECOMP = (WORKSPACE / "refs/UniXNU/out/ipsw/24A446/kernelcache.decompressed" if (WORKSPACE / "refs/UniXNU/out/ipsw/24A446/kernelcache.decompressed").is_file() else WORKSPACE / "refs-ipados27/UniXNU/out/ipsw/24A446/kernelcache.decompressed")
EXPECTED_KC_SHA256 = "38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a"
COLLECTION_SLIDE = 0x1F000000000
BTI_C_INSN = 0xD503245F

ORIENT_HARNESS_CPP = r"""
#include <assert.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include "Tb321fuOrient27.h"

using namespace tb321fu_orient27;

int main(void) {
    // 1. SEE milli-m/s^2 reaction -> Apple iOS gravity (-reaction) in Q16 g (+1g = 65536).
    assert(seeAccelMilliToIosGravityQ16(0) == 0);
    assert(seeAccelMilliToIosGravityQ16(9807) == -65536);   // upright Portrait: y_see=+9807 -> gy=-1.0g
    assert(seeAccelMilliToIosGravityQ16(-9807) == 65536);   // Upside-Down: y_see=-9807 -> gy=+1.0g
    assert(seeAccelMilliToIosGravityQ16(4903) == -32764);   // ~0.5g
    // Saturation & INT32_MIN negation safety (no signed overflow under UBSan!)
    assert(seeAccelMilliToIosGravityQ16(INT32_MAX) == static_cast<int32_t>(-0x80000000LL));
    assert(seeAccelMilliToIosGravityQ16(INT32_MIN) == 0x7fffffff);

    // 2. Q16 g -> HID UnitExponent -4 (10^-4 g): +-65536 -> +-10000.
    assert(q16ToHidE4(0) == 0);
    assert(q16ToHidE4(65536) == 10000);
    assert(q16ToHidE4(-65536) == -10000);
    assert(q16ToHidE4(8 * 65536) == 80000);
    assert(q16ToHidE4(-8 * 65536) == -80000);
    assert(q16ToHidE4(INT32_MAX) == 327679999);
    assert(q16ToHidE4(INT32_MIN) == -327680000);

    // 3. Gyro SEE milli-rad/s -> HID UnitExponent -4 deg/s (1000 mrad/s = 1 rad/s = 572958 * 10^-4 deg/s).
    assert(seeGyroMilliRadToHidDegE4(0) == 0);
    assert(seeGyroMilliRadToHidDegE4(1000) == 572958);
    assert(seeGyroMilliRadToHidDegE4(-1000) == -572958);
    assert(seeGyroMilliRadToHidDegE4(INT32_MAX) == 0x7fffffff);
    assert(seeGyroMilliRadToHidDegE4(INT32_MIN) == static_cast<int32_t>(-0x80000000LL));

    // 4. Magnetometer SEE milli-uT -> HID UnitExponent -4 uT (* 10, saturating cleanly).
    assert(seeMagMilliUtToHidUtE4(0) == 0);
    assert(seeMagMilliUtToHidUtE4(45200) == 452000);   // 45.2 uT Earth field
    assert(seeMagMilliUtToHidUtE4(-45200) == -452000);
    assert(seeMagMilliUtToHidDegCheck: true);
    assert(seeMagMilliUtToHidUtE4(300000000) == 0x7fffffff);
    assert(seeMagMilliUtToHidUtE4(-300000000) == static_cast<int32_t>(-0x80000000LL));
    assert(seeMagMilliUtToHidUtE4(INT32_MAX) == 0x7fffffff);
    assert(seeMagMilliUtToHidUtE4(INT32_MIN) == static_cast<int32_t>(-0x80000000LL));

    // 5. 6-state iOS orientation state machine (`snoUpdate`) with 250 ms hold hysteresis,
    //    deadzone/magnitude rejection, and cross-axis 1.3x dominance hysteresis.
    SnoState s{};
    snoInit(s);
    assert(s.state == kOrientUnknown && s.candidate == kOrientUnknown && s.sinceMs == 0ULL);

    const int32_t G = 65536;
    struct Pose {
        int32_t gx, gy, gz;
        int expected;
    };
    const Pose poses[6] = {
        {  0, -G,  0, kOrientPortrait },        // 1: upright Portrait (y_see=+9807 -> gy=-1g)
        {  0, +G,  0, kOrientUpsideDown },      // 2: Upside-Down (gy=+1g)
        { -G,  0,  0, kOrientLandscapeLeft },   // 3: Landscape-Left (gx=-1g)
        { +G,  0,  0, kOrientLandscapeRight },  // 4: Landscape-Right (gx=+1g)
        {  0,  0, -G, kOrientFaceUp },          // 5: Face-Up (z_see=+9807 -> gz=-1g)
        {  0,  0, +G, kOrientFaceDown },        // 6: Face-Down (gz=+1g)
    };

    uint64_t t = 1000ULL;
    for (unsigned i = 0; i < 6u; ++i) {
        const Pose &p = poses[i];
        // First sample arms candidate at t, returns -1
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t) == -1);
        // Holding for 249 ms (< 250 ms) still returns -1!
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t + 100ULL) == -1);
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t + 249ULL) == -1);
        // Backwards timestamp (< sinceMs) returns -1 without committing prematurely
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t - 1ULL) == -1);
        // Exact 250 ms hold commits the new orientation!
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t + 250ULL) == p.expected);
        assert(s.state == p.expected);
        // Subsequent samples in the same orientation return -1 (no duplicate spam)
        assert(snoUpdate(s, p.gx, p.gy, p.gz, t + 300ULL) == -1);
        t += 1000ULL;
    }

    // 5b. Magnitude / shock / free-fall / diagonal deadzone rejection:
    snoInit(s);
    assert(snoUpdate(s, 0, -G, 0, 1000ULL) == -1);
    assert(snoUpdate(s, 0, -G, 0, 1250ULL) == kOrientPortrait);

    // Free-fall (< 0.6g -> length < 0.36 g^2) keeps Portrait
    assert(snoUpdate(s, -G / 4, 0, 0, 2000ULL) == -1);
    assert(snoUpdate(s, -G / 4, 0, 0, 2300ULL) == -1);
    assert(s.state == kOrientPortrait);

    // Heavy shock (> 1.4g -> length > 1.96 g^2, and > 8g clamp) keeps Portrait
    assert(snoUpdate(s, -2 * G, 0, 0, 3000ULL) == -1);
    assert(snoUpdate(s, -2 * G, 0, 0, 3300ULL) == -1);
    assert(snoUpdate(s, -9 * G, 0, 0, 3600ULL) == -1);
    assert(s.state == kOrientPortrait);

    // 45-degree diagonal tilt between Portrait and LandscapeLeft (ax = 0.72g, ay = 0.68g:
    // ax/ay = 1.058 < 1.3 dominance ratio) MUST NOT flip out of Portrait!
    const int32_t ax45 = -47185; // -0.72g
    const int32_t ay45 = -44564; // -0.68g
    assert(snoUpdate(s, ax45, ay45, 0, 4000ULL) == -1);
    assert(snoUpdate(s, ax45, ay45, 0, 4500ULL) == -1);
    assert(s.state == kOrientPortrait);

    // Transient bounce < 250 ms resets candidate timer without committing
    assert(snoUpdate(s, -G, 0, 0, 5000ULL) == -1);
    assert(snoUpdate(s, -G, 0, 0, 5200ULL) == -1); // 200 ms LandscapeLeft
    assert(snoUpdate(s, 0, -G, 0, 5210ULL) == -1); // bounce back to Portrait
    assert(snoUpdate(s, -G, 0, 0, 5300ULL) == -1); // restarts 250 ms timer at 5300!
    assert(snoUpdate(s, -G, 0, 0, 5549ULL) == -1); // 249 ms since 5300 -> still holding
    assert(snoUpdate(s, -G, 0, 0, 5550ULL) == kOrientLandscapeLeft); // 250 ms -> commits!

    // Near-flat grey zone between FaceUp (az^2 < 0.72*len) and xy (< 0.16*len) holds state:
    //Wait: az^2 + ax^2 + ay^2 == len, so az^2/len + (ax^2+ay^2)/len == 1.0; check z-tilt at 0.80g, x=-0.60g:
    // az^2/len = 0.64 < 0.72, (ax^2+ay^2)/len = 0.36 >= 0.16 -> stays LandscapeLeft!
    assert(snoUpdate(s, -39321, 0, -52428, 6000ULL) == -1);
    assert(snoUpdate(s, -39321, 0, -52428, 6300ULL) == -1);
    assert(s.state == kOrientLandscapeLeft);

    // 6. Hall magnetic cover state machine (`hallCoverShouldTogglePower`):
    //    - Boot sample (`prevClosed < 0`) seeds `prevClosed` and NEVER toggles power.
    //    - Invalid values (`!= 0 && != 1`) are rejected without mutating `prevClosed`.
    //    - `0 -> 1` (cover CLOSED) toggles power ONLY when `!panelOff` (screen awake -> lock/sleep).
    //    - `1 -> 0` (cover OPEN) toggles power ONLY when `panelOff` (screen asleep -> wake).
    {
        int prev = -1;
        assert(!hallCoverShouldTogglePower(prev, 2, false));
        assert(prev == -1);
        assert(!hallCoverShouldTogglePower(prev, -1, false));
        assert(prev == -1);

        // Boot with cover OPEN (0): seeds prev=0, returns false regardless of panelOff
        assert(!hallCoverShouldTogglePower(prev, 0, false));
        assert(prev == 0);
        assert(!hallCoverShouldTogglePower(prev, 0, false)); // duplicate 0 -> no toggle
        assert(!hallCoverShouldTogglePower(prev, 0, true));

        // Close cover while screen is AWAKE (panelOff=false) -> MUST toggle power to sleep!
        assert(hallCoverShouldTogglePower(prev, 1, /*panelOff=*/false));
        assert(prev == 1);
        assert(!hallCoverShouldTogglePower(prev, 1, /*panelOff=*/true)); // duplicate 1 -> false

        // Open cover while screen is ASLEEP (panelOff=true) -> MUST toggle power to wake!
        assert(hallCoverShouldTogglePower(prev, 0, /*panelOff=*/true));
        assert(prev == 0);

        // Close cover when screen is ALREADY asleep (panelOff=true) -> MUST NOT wake screen!
        assert(!hallCoverShouldTogglePower(prev, 1, /*panelOff=*/true));
        assert(prev == 1);

        // Open cover when screen is ALREADY awake (panelOff=false) -> MUST NOT sleep screen!
        assert(!hallCoverShouldTogglePower(prev, 0, /*panelOff=*/false));
        assert(prev == 0);

        // Boot with cover ALREADY CLOSED (1): seeds prev=1 without toggling power!
        int prevBootClosed = -1;
        assert(!hallCoverShouldTogglePower(prevBootClosed, 1, /*panelOff=*/false));
        assert(prevBootClosed == 1);
        assert(hallCoverShouldTogglePower(prevBootClosed, 0, /*panelOff=*/true));
        assert(prevBootClosed == 0);
    }

    printf("ORIENT27_OK\n");
    return 0;
}
""".replace("assert(seeMagMilliUtToHidDegCheck: true);\n    ", "")


THUNK_RE = re.compile(
    r"^\s*IOA2_THUNK\s+(\S+)\s*,\s*(0x[0-9a-fA-F]+)\s*,\s*(0x[0-9a-fA-F]+)\s*,\s*(0x[0-9a-fA-F]+)\s*,\s*(0x[0-9a-fA-F]+)\s*$",
    re.M,
)


def parse_ioa2_thunks(asm_text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for sym, lo0_s, lo16_s, lo32_s, lo48_s in THUNK_RE.findall(asm_text):
        lo0 = int(lo0_s, 16)
        lo16 = int(lo16_s, 16)
        lo32 = int(lo32_s, 16)
        lo48 = int(lo48_s, 16)
        va64 = lo0 | (lo16 << 16) | (lo32 << 32) | (lo48 << 48)
        lo32_word = (lo16 << 16) | lo0
        out.append((sym, va64, lo32_word))
    return out


class Ipados27OrientAndIoa2Tests(unittest.TestCase):
    def _compile_and_run_orient(self, inc_dir: Path = PKG_DIR) -> subprocess.CompletedProcess[str]:
        cxx = shutil.which("clang++") or "/usr/bin/clang++"
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory(prefix="tb321fu-orient27-") as td:
            src = Path(td) / "harness.cpp"
            exe = Path(td) / "harness"
            src.write_text(ORIENT_HARNESS_CPP, encoding="utf-8")
            subprocess.run(
                [
                    cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                    "-I", str(inc_dir), str(src), "-o", str(exe),
                ],
                check=True, env=env, capture_output=True, text=True,
            )
            return subprocess.run([str(exe)], check=True, capture_output=True, text=True, env=env)

    def test_orient27_scaling_hysteresis_and_hall_cover_asan_ubsan(self) -> None:
        res = self._compile_and_run_orient()
        self.assertIn("ORIENT27_OK", res.stdout)

    def test_orient27_simulated_regressions_are_caught_red(self) -> None:
        orig = (PKG_DIR / "Tb321fuOrient27.h").read_text(encoding="utf-8")
        mutations = [
            (
                "inverted SEE reaction -> iOS gravity sign",
                "const int64_t neg = -static_cast<int64_t>(milliMs2);",
                "const int64_t neg = static_cast<int64_t>(milliMs2);",
            ),
            (
                "wrong Q16 -> HID 10^-4 g scale",
                "const int64_t scaled = (static_cast<int64_t>(q16) * 10000LL) / 65536LL;",
                "const int64_t scaled = (static_cast<int64_t>(q16) * 1000LL) / 65536LL;",
            ),
            (
                "wrong gyro mrad/s -> HID 10^-4 deg/s factor",
                "const int64_t scaled = (static_cast<int64_t>(milliRadPerSec) * 572958LL) / 1000LL;",
                "const int64_t scaled = (static_cast<int64_t>(milliRadPerSec) * 57295LL) / 1000LL;",
            ),
            (
                "wrong mag milli-uT -> HID 10^-4 uT factor",
                "const int64_t scaled = static_cast<int64_t>(milliUt) * 10LL;",
                "const int64_t scaled = static_cast<int64_t>(milliUt);",
            ),
            (
                "dropped 250ms orientation hold hysteresis",
                "constexpr uint64_t kOrientHoldMs = 250ULL;",
                "constexpr uint64_t kOrientHoldMs = 0ULL;",
            ),
            (
                "swapped Portrait vs UpsideDown sign",
                "const int portrait = y < 0 ? kOrientPortrait : kOrientUpsideDown;",
                "const int portrait = y > 0 ? kOrientPortrait : kOrientUpsideDown;",
            ),
            (
                "hall cover toggles power on first boot sample (prevClosed < 0)",
                "if (prevClosed < 0) {\n        prevClosed = newClosed;\n        return false;\n    }",
                "if (prevClosed < 0) {\n        prevClosed = newClosed;\n        return true;\n    }",
            ),
            (
                "hall cover ignores panelOff state and wakes already-awake or sleeps already-asleep panel",
                "if (newClosed == 1) return !panelOff;\n    return panelOff;",
                "return true;",
            ),
        ]
        for desc, target, broken in mutations:
            with self.subTest(mutation=desc):
                self.assertIn(target, orig)
                with tempfile.TemporaryDirectory(prefix="tb321fu-orient27-red-") as td:
                    inc = Path(td)
                    (inc / "Tb321fuOrient27.h").write_text(orig.replace(target, broken, 1), encoding="utf-8")
                    with self.assertRaises(subprocess.CalledProcessError, msg=f"Mutation passed unexpectedly: {desc}"):
                        self._compile_and_run_orient(inc_dir=inc)

    def _verify_ioa2_bindings_text(
        self,
        asm_text: str,
        ref_thunks: list[tuple[str, int, int]] | None,
        kc_bytes: bytes | None,
        kc_segs: list[tuple[int, int, int]],
    ) -> None:
        thunks = parse_ioa2_thunks(asm_text)
        self.assertEqual(len(thunks), 46, f"Expected 46 IOA2_THUNK entries, got {len(thunks)}")
        syms = [t[0] for t in thunks]
        self.assertEqual(len(set(syms)), 46, "Duplicate IOA2_THUNK symbol names")
        lo32s = [t[2] for t in thunks]
        self.assertEqual(min(lo32s), 0x0A084F70)
        self.assertEqual(max(lo32s), 0x0A086584)
        for sym, va64, lo32_w in thunks:
            self.assertEqual(va64 >> 32, 0xFFFFFFF0, f"{sym}: unexpected upper 32 bits {va64:#x}")
            self.assertEqual(lo32_w & 0x3, 0, f"{sym}: unaligned instruction target {va64:#x}")
            self.assertGreaterEqual(lo32_w, 0x0A084F70, sym)
            self.assertLessEqual(lo32_w, 0x0A086584, sym)

        if ref_thunks is not None:
            self.assertEqual(len(ref_thunks), 46)
            for (ipad_sym, ipad_va, _), (ref_sym, ref_va, _) in zip(thunks, ref_thunks):
                self.assertEqual(ipad_sym, ref_sym)
                self.assertEqual(
                    ipad_va - ref_va,
                    0x0FF380,
                    f"{ipad_sym}: expected +0x0ff380 shift vs reference 24A446 bindings, got {ipad_va - ref_va:#x}",
                )

        if kc_bytes is not None:
            for sym, va64, _ in thunks:
                unslid = va64 - COLLECTION_SLIDE
                foff = next(
                    (fo + (unslid - vm) for vm, fo, fs in kc_segs if vm <= unslid < vm + fs),
                    None,
                )
                self.assertIsNotNone(foff, f"{sym}: unslid VA {unslid:#x} outside kernelcache segments")
                insn = struct.unpack_from("<I", kc_bytes, foff)[0]
                self.assertEqual(
                    insn,
                    BTI_C_INSN,
                    f"{sym} @ {va64:#x} landed on {insn:#010x} instead of BTI c (0xd503245f)",
                )

    def test_ioaudio2_bindings_ipad24a446_thunks_shift_and_bti_c(self) -> None:
        asm_path = PKG_DIR / "IOAudio2Bindings_ipad24A446.S"
        asm_text = asm_path.read_text(encoding="utf-8")
        ref_thunks = parse_ioa2_thunks(IPHONE_IOA2_ASM.read_text(encoding="utf-8")) if IPHONE_IOA2_ASM.is_file() else None

        kc_bytes: bytes | None = None
        kc_segs: list[tuple[int, int, int]] = []
        if IPAD_KC_DECOMP.is_file():
            raw = IPAD_KC_DECOMP.read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), EXPECTED_KC_SHA256)
            kc_bytes = raw
            off = 32
            for _ in range(struct.unpack_from("<I", raw, 16)[0]):
                cid, csz = struct.unpack_from("<II", raw, off)
                if cid == 0x19:
                    vm, _vs, fo, fs = struct.unpack_from("<QQQQ", raw, off + 24)
                    kc_segs.append((vm, fo, fs))
                off += csz

        self.assertTrue(
            ref_thunks is not None or kc_bytes is not None,
            "At least one offline ABI oracle (reference IOAudio2Bindings.S or 24A446 kernelcache) must exist",
        )
        self._verify_ioa2_bindings_text(asm_text, ref_thunks, kc_bytes, kc_segs)

        # Simulated regressions (RED): missing thunk, +4 byte misaligned non-BTI offset, or out-of-range thunk
        for desc, mutated in [
            (
                "dropped one IOA2_THUNK entry (45 instead of 46)",
                "\n".join(line for line in asm_text.splitlines() if "performConfigChange" not in line),
            ),
            (
                "shifted startIOEngine target by +4 bytes off BTI c entry",
                asm_text.replace("0x574c, 0x0a08", "0x5750, 0x0a08", 1),
            ),
            (
                "used unshifted iPhone 24A446 0x09f8 page instead of iPad +0x0ff380 0x0a08 page",
                asm_text.replace("0x4f70, 0x0a08", "0x5bf0, 0x09f8", 1),
            ),
        ]:
            with self.subTest(ioa2_regression=desc):
                with self.assertRaises(AssertionError, msg=f"IOAudio2 regression not caught: {desc}"):
                    self._verify_ioa2_bindings_text(mutated, ref_thunks, kc_bytes, kc_segs)


if __name__ == "__main__":
    unittest.main()
