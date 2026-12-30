# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run all three touch reset paths with a host-only Novatek transport."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "package"
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
CXX = ["clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", PACKAGE, "-x", "c++"]

SOURCE = r"""
#include "Tb321fuTouchBoard.h"
extern "C" {
#include "Tb321fuNvtProtocol.h"
int printf(const char *, ...);
void *memset(void *, int, size_t);
void publishContacts(const tb_nvt_pt_state &, unsigned, unsigned *, int *, int *);
void tb321fu_touch_screen_cancel() __attribute__((weak));
extern unsigned tb321fu_screen_ready __attribute__((weak));
}
struct Session {
    uint8_t frame[TB_NVT_POINT_FRAME_LEN];
    unsigned orient;
    tb_nvt_chip chip;
    tb_nvt_fw fw;
    tb_nvt_bus bus;
};
static unsigned native_touch_irq_stats[4], native_touch_split_spi;
static tb_nvt_pt_state ptState;
static tb_nvt_pt_changes ptChanges;
static unsigned staleTimeoutCount, spiErrCount, esdCount;
// HELPER
extern "C" void receive(Session *s, int readStatus, bool fromTimeout) {
    do {
        // BRANCH
    } while (false);
}
"""

HOST = r"""
#include <cassert>
#include <initializer_list>
static unsigned lifts, reloads, pages, cancels, liftsAtFirstReload, cancelsAtFirstReload;
static bool fail;
static tb_nvt_map registers;
unsigned tb321fu_screen_ready;
void tb321fu_touch_screen_cancel() { ++cancels; }
void publishContacts(const tb_nvt_pt_state &state, unsigned orient, unsigned *, int *, int *) {
    assert(orient == 3 && !state.mask);
    for (auto slot : state.slots) assert(!slot.x && !slot.y);
    ++lifts;
}
int tb_nvt_set_page(tb_nvt_chip *, uint32_t) { ++pages; return 0; }
int tb_nvt_download_firmware(tb_nvt_chip *, const tb_nvt_fw *) {
    if (!reloads++) {
        liftsAtFirstReload = lifts;
        cancelsAtFirstReload = cancels;
    }
    return fail ? TB_NVT_ERR_TIMEOUT : 0;
}
enum Cause { ESD, ReadFailure, BadChecksum };
static void run(Cause cause, bool failed, bool active, bool screen) {
    Session device = {};
    device.chip.map = &registers;
    device.orient = 3;
    device.bus.xfer_split = [](void *, const uint8_t *, size_t, uint8_t *, size_t) { return 0; };
    native_touch_split_spi = 1;
    tb321fu_screen_ready = screen;
    fail = failed;
    lifts = reloads = pages = cancels = staleTimeoutCount = spiErrCount = esdCount = 0;
    native_touch_irq_stats[2] = 0;
    const unsigned mask = active ? 0x104 : 0;
    ptState = {};
    ptState.mask = mask;
    if (active) ptState.slots[2].x = 125;
    const unsigned threshold = cause == ESD ? 11 : 26;
    auto error = [&](unsigned i) {
        if (cause == ESD) memset(device.frame + 1, i % 2 ? 0xfd : 0xfe, 6);
        if (cause == BadChecksum) device.frame[65] = 1;
        receive(&device, cause == ReadFailure ? TB_NVT_ERR_BUS : 0, cause == ESD);
    };
    for (unsigned i = 1; i < threshold; ++i) error(i);
    assert(!reloads && !lifts && !cancels && ptState.mask == mask);
    error(threshold);
    assert(reloads == 1 && !cancelsAtFirstReload);
    assert(pages == (cause == ESD ? 0 : threshold) + unsigned(!failed));
    assert(native_touch_irq_stats[2] == (cause == BadChecksum ? threshold : 0));
    assert(native_touch_split_spi == unsigned(cause == ESD));
    assert(bool(device.bus.xfer_split) == (cause == ESD));
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    assert(liftsAtFirstReload == unsigned(active) && !cancels && !ptState.mask);
    for (unsigned i = threshold; i < 6 * threshold; ++i) error(i);
    assert(reloads == 6 && lifts == unsigned(active) && !ptState.mask);
    // After recovery the same two IDs must start new contacts.
    memset(device.frame, 0, sizeof(device.frame));
    device.frame[1] = (3 << 3) | 1;
    device.frame[7] = (9 << 3) | 1;
    device.frame[65] = uint8_t(-device.frame[1] - device.frame[7]);
    receive(&device, 0, false);
    assert(ptState.mask == 0x104 && ptChanges.down == 0x104 && !ptChanges.up);
#else
    const bool cancel = cause == BadChecksum && screen;
    assert(!liftsAtFirstReload);
    assert(lifts == unsigned(active && !failed && !cancel));
    assert(cancels == unsigned(active && !failed && cancel));
    assert(ptState.mask == (failed ? mask : 0));
#endif
}
int main() {
    for (Cause cause : {ESD, ReadFailure, BadChecksum})
        for (bool failed : {false, true})
            for (bool active : {false, true})
                for (bool screen : {false, true})
                    run(cause, failed, active, screen);
}
"""


def recovery_source():
    driver = (PACKAGE / "Tb321fuTouchProbe.cpp").read_text()
    helper = driver[driver.rindex("#if defined(TB321FU_IPADOS27)", 0, driver.index("void recoverPointScan(")):
                    driver.index("void touchThread(")]
    branch = driver[driver.index("if (readStatus) {"):driver.index("native_touch_frames = native_touch_frames + 1;")]
    return SOURCE.replace("// HELPER", helper).replace("// BRANCH", branch)


class TouchRecovery(unittest.TestCase):
    def test_success_failure_and_legacy(self):
        protocol = (PACKAGE / "Tb321fuNvtProtocol.c").read_text()
        decoder = protocol[protocol.index("int tb_nvt_decode_point_109("):]
        unit = recovery_source() + HOST + decoder[:decoder.index("\n}") + 2]
        for ipad in (False, True):
            with self.subTest(ipad=ipad), tempfile.TemporaryDirectory() as cwd:
                exe = Path(cwd) / "reset"
                flags = ["-DTB321FU_IPADOS27=1"] if ipad else []
                subprocess.run(CXX + flags + ["-O1", "-fsanitize=address,undefined",
                               "-fno-sanitize-recover=all", "-", "-o", exe], input=unit,
                               cwd=cwd, env=ENV, text=True, check=True, timeout=30)
                subprocess.run([exe], cwd=cwd, env=ENV, check=True, timeout=10, stdout=subprocess.PIPE)

    def test_arm64e_recovery(self):
        build = (ROOT / "scripts/build-tb321fu-ipados27.py").read_text()
        touch = build[build.index("touch_obj = compile_cpp("):build.index("buttons_src =")]
        self.assertIn("-DTB321FU_IPADOS27=1", touch)
        flags = ["-target", "arm64e-apple-ios27.0", "-isysroot", "/", "-ffreestanding",
                 "-Wframe-larger-than=512", "-fno-exceptions", "-fno-rtti", "-fno-stack-protector",
                 "-mgeneral-regs-only", "-Oz", "-DTB321FU_IPADOS27=1", "-S", "-", "-o", "-"]
        with tempfile.TemporaryDirectory() as cwd:
            asm = subprocess.run(CXX + flags, cwd=cwd, env=ENV, input=recovery_source(), text=True,
                                 check=True, timeout=30, stdout=subprocess.PIPE).stdout
        self.assertIn("_tb_nvt_download_firmware", asm)
        self.assertIn("_publishContacts", asm)
        self.assertNotIn("_tb321fu_touch_screen_cancel", asm)


if __name__ == "__main__":
    unittest.main()
