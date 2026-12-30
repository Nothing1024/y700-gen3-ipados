# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the real point decoder and touch-thread recovery branch with no hardware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
PREFIX = r"""
#include <cstdint>
#include <cstring>
#include <cstdio>
#include "Tb321fuTouchBoard.h"
#include "Tb321fuNvtProtocol.h"

static unsigned publications, reloads, pages;
static void publishContacts(const tb_nvt_pt_state &state, unsigned, unsigned *, int *, int *) {
    if (state.mask) __builtin_trap();
    ++publications;
}
int tb_nvt_set_page(tb_nvt_chip *, uint32_t) { ++pages; return 0; }
int tb_nvt_download_firmware(tb_nvt_chip *, const tb_nvt_fw *) { ++reloads; return 0; }
static void tb321fu_touch_screen_cancel() { __builtin_trap(); }
extern unsigned tb321fu_screen_ready __attribute__((weak));
static unsigned native_touch_irq_stats[4], native_touch_split_spi;
struct Session {
    uint8_t frame[TB_NVT_POINT_FRAME_LEN];
    unsigned orient;
    tb_nvt_chip chip;
    tb_nvt_fw fw;
    tb_nvt_bus bus;
};
static Session device;
static tb_nvt_map registers;
static tb_nvt_pt_state ptState;
static tb_nvt_pt_changes ptChanges;
static unsigned staleTimeoutCount, spiErrCount, esdCount;
static void receive(bool fromTimeout, unsigned marker) {
    auto *s = &device;
    memset(s->frame, 0, sizeof(s->frame));
    if (marker) {
        memset(s->frame + 1, marker, 6);
    } else {
        s->frame[1] = (3 << 3) | 1;
        s->frame[7] = (9 << 3) | 1;
        s->frame[65] = uint8_t(-s->frame[1] - s->frame[7]);
    }
    do {
"""
CASES = r"""
    } while (false);
}
unsigned tb321fu_screen_ready;
int main() {
    device.chip.map = &registers;
    constexpr unsigned both = (1 << 2) | (1 << 8);
    receive(false, 0);
    if (ptState.mask != both || ptChanges.down != both) return 1;
    for (unsigned round = 0; round < 2; ++round) {
        for (unsigned i = 0; i < 7; ++i) {
            for (unsigned j = 0; j < 256; ++j) receive(false, 0x77);
            if (ptState.mask != both || publications || reloads || pages || spiErrCount) return 2;
            receive(true, 0x77);
            if (ptState.mask != both || publications) return 3;
        }
        if (!round) {
            receive(false, 0);  // A real sample restarts the grace period.
            if (staleTimeoutCount || ptState.mask != both || ptChanges.down) return 4;
        }
    }
    receive(true, 0x77);
    if (ptState.mask || publications != 1 || staleTimeoutCount) return 5;
    for (unsigned i = 0; i < 256; ++i) receive(false, 0x77);
    if (publications != 1 || reloads || pages || native_touch_irq_stats[2]) return 6;
    receive(false, 0);  // Same IDs after cancellation must start fresh.
    if (ptChanges.down != both) return 7;
    for (unsigned i = 0; i < 10; ++i) receive(i % 2, i % 2 ? 0xfd : 0xfe);
    if (publications != 1 || reloads || pages || ptState.mask != both) return 8;
    receive(true, 0xfe);
    if (publications != 2 || reloads != 1 || pages != 1 || ptState.mask) return 9;
    return 0;
}
"""


class TouchTimeoutTest(unittest.TestCase):
    def test_handshake_and_recovery(self):
        driver = (PACKAGE / "Tb321fuTouchProbe.cpp").read_text()
        protocol = (PACKAGE / "Tb321fuNvtProtocol.c").read_text()
        start = driver.index("const int st = tb_nvt_decode_point_109(")
        end = driver.index("native_touch_frames = native_touch_frames + 1;", start)
        decode = protocol[protocol.index("int tb_nvt_decode_point_109("):]
        decode = decode[:decode.index("\n}") + 2]
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as workdir:
            exe = Path(workdir) / "touch-timeout"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                           input=PREFIX + driver[start:end] + CASES + decode,
                           text=True, check=True, env=env)
            subprocess.run([str(exe)], cwd=workdir, env=env, timeout=15, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
