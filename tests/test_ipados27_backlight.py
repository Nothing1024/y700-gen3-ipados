# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the iPadOS backlight request used by the real worker on the host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
SOURCE = r"""
#include "Tb321fuBacklightRequest.h"
#include <assert.h>
#include <thread>
using namespace tb321fu_bl27;

int main() {
    uint64_t target = 0;
    auto read = [&]() { return __atomic_load_n(&target, __ATOMIC_ACQUIRE); };
    setSleep(&target, false);
    assert(read() == 0);
    setLevel(&target, 2047, 5000);
    uint64_t last = read();
    assert(!asleep(last) && level(last, 123) == 2047 && ((last >> 16) & 0xffff) == 5000);
    // The worker tests target != last before each fade step, even with
    // the maximum 313-step fade. The next step sees the sleep request.
    setSleep(&target, true);
    assert(read() != last && asleep(read()) && level(read(), 235) == 235);
    setSleep(&target, false);
    assert(read() != last && !asleep(read()) && (read() & 0xffff) == 0);
    assert(level(read(), 235) == 235);

    setSleep(&target, true);
    setLevel(&target, 170, 120);
    setLevel(&target, 151, 5000);
    last = read();
    assert(asleep(last) && level(last, 235) == 151);
    setSleep(&target, true);
    assert(read() == last);
    setSleep(&target, false);
    last = read();
    assert(!asleep(last) && level(last, 235) == 151 && (last & 0x7fff0000) == 0);
    // A new request while restoring the lamp must be visible next tick.
    setLevel(&target, 141, 50);
    assert(read() != last && level(read(), 151) == 141);
    last = read();
    setLevel(&target, 141, 50);
    assert(read() != last);

    // Either linearization of setLevel and wake must converge on that goal.
    for (int i = 0; i < 128; ++i) {
        setSleep(&target, true);
        setLevel(&target, 700, 0);
        std::thread setter([&] { setLevel(&target, 64, 1500); });
        setSleep(&target, false);
        setter.join();
        assert(!asleep(read()) && level(read(), 700) == 64);
    }
    target = 0xffffffff00000000ULL;
    setSleep(&target, true);
    assert(read() == sleepBit);
    setSleep(&target, false);
    assert(!asleep(read()) && level(read(), 120) == 120);

    // CoreBrightness lock (nits <= 0 -> setSleep(true)) followed by wake (nits > 0 -> setAwakeLevel)
    // must atomically clear sleepBit and publish the new wake goal without losing slider responsiveness.
    setSleep(&target, true);
    assert(asleep(read()));
    setAwakeLevel(&target, 1380, 0);
    last = read();
    assert(!asleep(last) && level(last, 64) == 1380 && ((last >> 16) & 0xffff) == 0);
    setAwakeLevel(&target, 920, 250);
    assert(read() != last && !asleep(read()) && level(read(), 1380) == 920 && ((read() >> 16) & 0xffff) == 250);
}
"""

RUNTIME_BUS_SOURCE = r"""
#include "Tb321fuBacklightBus.h"
#include <assert.h>
#include <string.h>

typedef struct {
    uint32_t reg[1024];
    uint8_t ktz[256];
    uint8_t sel;
    int failNextWrite;
} FakeBus;

static void delay_us(unsigned us) { (void)us; }

static uint32_t rd(void *ctx, uint32_t off) {
    FakeBus *f = static_cast<FakeBus *>(ctx);
    if (off == GENI_RX_FIFO) {
        f->reg[GENI_RX_FIFO_STATUS / 4] = 0;
        return f->ktz[f->sel];
    }
    return f->reg[off / 4];
}

static void wr(void *ctx, uint32_t off, uint32_t val) {
    FakeBus *f = static_cast<FakeBus *>(ctx);
    uint32_t *irq = &f->reg[GENI_M_IRQ_STATUS / 4];
    f->reg[off / 4] = val;
    if (off == GENI_M_IRQ_CLEAR) *irq &= ~val;
    if (off == GENI_M_CMD_CTRL) {
        f->reg[TB_BL_STATUS / 4] &= ~TB_BL_ACTIVE;
        f->reg[GENI_TX_FIFO_STATUS / 4] = 0;
        *irq = (val == GENI_CMD_CTRL_ABORT) ? GENI_M_CMD_ABORT : GENI_M_CMD_CANCEL;
    }
    if (off == GENI_M_CMD0) {
        if ((val >> 27) == GENI_OP_WRITE) {
            if (f->failNextWrite > 0) {
                --f->failNextWrite;
                *irq = GENI_M_CMD_FAILURE | GENI_M_CMD_DONE;
                return;
            }
            *irq = GENI_M_TX_WATERMARK;
        } else {
            f->reg[GENI_RX_FIFO_STATUS / 4] = 1;
            *irq = GENI_M_CMD_DONE;
        }
    }
    if (off == GENI_TX_FIFO) {
        if (f->reg[GENI_TX_LEN / 4] == 2) {
            f->ktz[val & 0xffu] = static_cast<uint8_t>((val >> 8) & 0xffu);
        } else {
            f->sel = static_cast<uint8_t>(val & 0xffu);
        }
        *irq = GENI_M_CMD_DONE;
    }
}

int main() {
    FakeBus f = {};
    f.reg[GENI_FW_REVISION / 4] = GENI_PROTO_I2C << 8;
    f.reg[GENI_CLK_CFG / 4] = 0x21;
    f.reg[GENI_SCL_COUNTERS / 4] = 0x503018;
    f.ktz[TB_BL_ENABLE] = 0x6f; // TB_BL_ON (0x40) + reserved 0x2f
    f.ktz[TB_BL_LO] = 0x38 | 4;
    f.ktz[TB_BL_HI] = 1380 >> 3;
    GeniIo io = {rd, wr, &f};
    TbBlBus bus = {};
    uint8_t en = 0;
    unsigned lvl = 0;
    assert(tb_bl_prepare(&bus, &io, delay_us) == 0);
    assert(tb_bl_initial(&bus, &lvl, &en) == 0);
    assert(lvl == 1380 && bus.lo_base == 0x38 && bus.en_base == 0x2f);

    // Transient NACK during runtime write recovers in place without clearing bus.allowed.
    f.failNextWrite = 1;
    assert(tb_bl_write_runtime(&bus, 900) == 0 && bus.allowed == 1);
    assert(f.ktz[TB_BL_LO] == (0x38 | (900 & 7)) && f.ktz[TB_BL_HI] == (900 >> 3));

    // Even a double NACK leaves bus.allowed == 1 so subsequent slider moves succeed.
    f.failNextWrite = 2;
    assert(tb_bl_write_runtime(&bus, 500) != 0 && bus.allowed == 1);
    assert(tb_bl_write_runtime(&bus, 500) == 0);
    assert(f.ktz[TB_BL_LO] == (0x38 | (500 & 7)) && f.ktz[TB_BL_HI] == (500 >> 3));

    // Lock turns BL_EN bit 6 off; wake restores BL_EN bit 6 and target brightness.
    assert(tb_bl_power_runtime(&bus, 0, 500) == 0);
    assert(f.ktz[TB_BL_ENABLE] == 0x2f && f.ktz[TB_BL_HI] == 0);
    assert(tb_bl_power_runtime(&bus, 1, 1380) == 0);
    assert(f.ktz[TB_BL_ENABLE] == 0x6f && f.ktz[TB_BL_HI] == (1380 >> 3));
}
"""


class BacklightTests(unittest.TestCase):
    def test_power_and_slider(self):
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        geni_dir = PACKAGE.parents[1] / "refs/UniXNU-sheng/package"
        with tempfile.TemporaryDirectory() as workdir:
            exe = Path(workdir) / "backlight"
            subprocess.run(
                [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 "-pthread", "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                input=SOURCE, text=True, check=True, env=env,
            )
            subprocess.run([str(exe)], check=True, env=env, cwd=workdir)

            geni_obj = Path(workdir) / "GeniI2c.o"
            bus_exe = Path(workdir) / "backlight_bus"
            subprocess.run(
                [env.get("CC", "clang"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-I", str(geni_dir), "-c", str(geni_dir / "GeniI2c.c"), "-o", str(geni_obj)],
                check=True, env=env,
            )
            subprocess.run(
                [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 "-I", str(PACKAGE), "-I", str(geni_dir), "-x", "c++", "-", "-x", "none",
                 str(geni_obj), "-o", str(bus_exe)],
                input=RUNTIME_BUS_SOURCE, text=True, check=True, env=env,
            )
            subprocess.run([str(bus_exe)], check=True, env=env, cwd=workdir)


if __name__ == "__main__":
    unittest.main()
