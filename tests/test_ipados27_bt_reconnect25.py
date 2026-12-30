#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the worker's session transitions against the real QBT queues."""
import ast
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
QBT = ROOT / ".cache/QcaBluetooth-work"


def section(source, first, end):
    start = source.index(first)
    return source[start:source.index(end, start)]


def harness():
    script = ROOT / "scripts/build-tb321fu-ipados27.py"
    stage, = [f for f in ast.parse(script.read_text()).body
              if isinstance(f, ast.FunctionDef) and f.name == "stage_bt_transport"]
    ns = {}
    exec(compile(ast.Module(body=[stage], type_ignores=[]), str(script), "exec"), ns)
    transport = ns["stage_bt_transport"]((QBT / "src/qbt_transport.c").read_text())
    board = (ROOT / "package/Tb321fuBluetooth.cpp").read_text()
    return r"""
#include <cassert>
#include <cstdlib>
#include <cstring>
#include "qbt_internal.h"
#include "Tb321fuBtProto.h"
#include "Tb321fuBluetoothDiscovery.h"
#define BT_SK_FIFO 8192u
#define MIN(a,b) ((a)<(b)?(a):(b))
#define GET(t) 1u
static qbt q, *controller = &q;
static int bt_sk_lock;
static struct {
    bool connected, closing;
    int boot;
    void *rxring, *txring, *nexus;
    uint32_t rx_dropped, rx_head, rx_len, tx_head, tx_len;
    uint8_t rx[BT_SK_FIFO], tx[BT_SK_FIFO];
} bt_sk;
static void lck_mtx_lock(int *lock) { assert(!*lock); *lock = 1; }
static void lck_mtx_unlock(int *lock) { assert(*lock); *lock = 0; }
static void bt_sk_notify(void *) { lck_mtx_unlock(&bt_sk_lock); }
""" + section(board, "static bool ipadClientStep;", "#endif") + section(
        board, 'extern "C" void tb321fu_bt_slot_drop(', 'extern "C" void tb321fu_ipados27_bt_discovery('
    ) + section(transport, "static void bt_sk_fifo_put", "/* Ring notification") + section(
        transport, "uint32_t qbt_transport_receive(", "/* Kernel pipe provider"
    ) + r"""
static void disconnect() {
    lck_mtx_lock(&bt_sk_lock);
""" + section(transport, "    bt_sk.connected=bt_sk.closing=false;", "    bt_sk.spec[0]=2064;") + r"""
    lck_mtx_unlock(&bt_sk_lock);
}
static const uint8_t oldCmd[]{1, 1, 0x10, 0}, newCmd[]{1, 2, 0x10, 0};
static const uint8_t event[]{4, 0x0e, 4, 1, 0x42, 0x20, 0};
static void connect(bool fresh) {
    bt_sk.connected = true;
    bt_sk.rxring = &bt_sk.rx;
    bt_sk.txring = &bt_sk.tx;
    if (fresh) bt_sk_fifo_put(bt_sk.tx, bt_sk.tx_head, &bt_sk.tx_len, newCmd, sizeof(newCmd));
}
static bool duringSample, duringPump;
// Run the real disconnect cleanup only outside bt_sk_lock. The next worker
// iteration sees the very same connected=true as before the interleaving.
static int inject;
static void interleave(int when) {
    if (inject != when) return;
    assert(!bt_sk_lock);
    inject = 0;
    disconnect();
    connect(true);
}
static uint32_t take(uint8_t *data, uint32_t n) {
    interleave(7);
    const uint32_t taken = qbt_transport_tx_take(data, n);
    interleave(8);
    return taken;
}
#define qbt_transport_tx_take take
static unsigned closes, samples;
static bool sample() {
    ++samples;
    const bool result = qbt_transport_active();
    if (duringSample) { duringSample = false; disconnect(); connect(true); }
    return result;
}
static void pump(void *) {
    if (duringPump) { duringPump = false; disconnect(); connect(true); }
}
static size_t sent, remaining;
static uint8_t wire[16];
static bool drained(void *) { return true; }
static uint64_t now(void *) { return 1000; }
// Compile the actual UART callback with a mock GENI FIFO. Replay stops
// before any hardware write and records the individual bytes in memory.
static unsigned uart[1], depth = 4;
static bool ready = true;
constexpr unsigned G_M_IRQ = 0, G_M_CLEAR = 1, G_TX_LEN = 2, G_M_CMD = 3, txDone = 1, txFaults = 2;
static void wake(void *) { abort(); }
static bool idleTx(void *) { return true; }
static void writeReg(unsigned *, unsigned reg, unsigned word) {
    assert(!bt_sk_lock);
    if (reg == G_TX_LEN) remaining = word;
    if (reg == 0x700) {
        for (unsigned i = 0; i < 4 && remaining; ++i, --remaining, word >>= 8) {
            assert(sent < sizeof(wire));
            wire[sent++] = uint8_t(word);
        }
    }
}
#define ADD(k,v) ((void)(v))
""" + section(board, "size_t uartWrite(", "void setRxPaused(") + r"""
static size_t transmit(void *, const uint8_t *p, size_t n) {
    interleave(10);
    return uartWrite(nullptr, p, n);
}
static size_t acceptRx(void *, const uint8_t *p, size_t n) {
    interleave(9);
    return qbt_transport_receive(p, n);
}
static void closeNativeStats() { ++closes; }
int qbt_shutdown(qbt *) { abort(); }
static void btFlushShimRx() {}
static void stopUart() { abort(); }
static void qbt_transport_power_result(bool, int, const char *, unsigned) { abort(); }
static unsigned request;
static int nativeTxStream, nativeRxStream, nativeCommands;
static void padHciCount(int, int, const uint8_t *, size_t) {}
static struct { void resetSession() {} void resetController() { abort(); } } vscShim;
static Tb321fuBtTxGuard txGuard{};
#define qbt_transport_active sample
""" + section(board, "void btPumpHostTx(", "void worker(") + r"""
int main(int argc, char **argv) {
    assert(argc == 2);
    const int mode = std::atoi(argv[1]);
    q.info.state = 2;
    q.clock_on = true;
    q.ops.receive = acceptRx;
    q.ops.uart_write = transmit;
    q.ops.now_ns = now;
    q.ops.uart_drained = drained;
    unsigned curMs = 1;
""" + section(board, "    bool active = false;", "    tb321fu_bt_txguard_init(") + r"""
    auto tick = [&] {
        // Bound retries to catch failure to converge after a generation change.
        for (unsigned tries = 0; tries < 8; ++tries) {
""" + section(board, "        uint64_t deadline = UINT64_MAX;", "            const uint32_t curTxBytes") + r"""
                return;
            }
        }
        abort();
    };
    if (mode == 6) ipadRxGeneration = UINT32_MAX;
    connect(false);
    tick();
    assert(q.service && samples == 1);
    if (mode == 11) {
        // Boot/shutdown commands and idle IBS traffic are not client writes.
        disconnect();
        assert(uartWrite(nullptr, oldCmd, sizeof(oldCmd)) == sizeof(oldCmd));
        return 0;
    }
    if (mode == 5) {
        // Half-written H4 commands require the normal cancellation and recovery.
        assert(!qbt_transmit(&q, oldCmd, 2));
        qbt_step(&q);
        assert(sent == 2 && q.tx_frame.type);
        disconnect(); connect(true); tick();
        assert(q.info.state == 3 && q.info.error == -ECANCELED && sent == 2);
        assert(bt_sk.tx_len == sizeof(newCmd));
        return 0;
    }
    if (mode == 6) {
        // Empty SK FIFO on disconnect, partial event still in the QBT parser.
        assert(qbt_receive(&q, event, 3) == 3);
    } else {
        bt_sk.rx_len = BT_SK_FIFO - 3;
        assert(qbt_receive(&q, event, sizeof(event)) == sizeof(event));
        assert(q.forward_length == 7 && q.forward_offset == 3);
    }
    assert(!qbt_transmit(&q, oldCmd, sizeof(oldCmd)));
    if (mode == 0) bt_sk.rx_len = 0;
    else if (mode == 3) duringSample = true;
    else if (mode == 4) duringPump = true;
    else if (mode >= 7) {
        inject = mode;
        if (mode == 8) bt_sk_fifo_put(bt_sk.tx, bt_sk.tx_head, &bt_sk.tx_len, oldCmd, sizeof(oldCmd));
    }
    else {
        disconnect();
        if (mode == 1) tick();
        connect(true);
    }
    tick();
    if (mode >= 7) {
        assert(!inject);
        tick();
    }
    if (mode == 0) {
        assert(!closes && bt_sk.rx_len == 4 && !memcmp(bt_sk.rx, event + 3, 4));
        assert(sent == sizeof(oldCmd) && !memcmp(wire, oldCmd, sent));
        return 0;
    }
    if (mode == 6) assert(qbt_receive(&q, event + 3, 4) == 4);
    assert(!bt_sk.rx_len && !q.forward_length && q.service && closes == 1);
    assert(sent == sizeof(newCmd) && !memcmp(wire, newCmd, sent));
    // Submitting new data after the transition must not trigger a second reset.
    assert(qbt_receive(&q, event, sizeof(event)) == sizeof(event));
    tick();
    assert(bt_sk.rx_len == sizeof(event) && !memcmp(bt_sk.rx, event, sizeof(event)));
    assert(closes == 1 && sent == sizeof(newCmd) && !bt_sk_lock);
}
"""


@unittest.skipUnless((QBT / "src/qbt_core.c").is_file(), "QcaBluetooth not staged")
class BluetoothReconnect25(unittest.TestCase):
    def test_sessions(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        flags = [
            "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-but-set-variable",
            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer",
            "-I", str(QBT / "include"), "-I", str(QBT / "src"), "-I", str(ROOT / "package"),
        ]
        with tempfile.TemporaryDirectory(prefix="tb321fu-bt-reconnect-") as td:
            work = Path(td)
            (work / "worker.cpp").write_text(harness())
            subprocess.run(["clang", "-std=c11", *flags, "-c", str(QBT / "src/qbt_core.c"),
                            "-o", "core.o"], check=True, cwd=work, env=env)
            subprocess.run(["clang++", "-std=c++17", *flags, "-DTB321FU_IPADOS27=1",
                            "worker.cpp", "core.o", "-o", "worker"], check=True, cwd=work, env=env)
            for mode, name in enumerate(("same", "separate", "coalesced", "during sample",
                                         "during pump", "partial TX", "partial RX and wrap",
                                         "before TX take", "after TX take", "RX flush", "UART handoff",
                                         "controller traffic after detach")):
                with self.subTest(name=name):
                    subprocess.run(["./worker", str(mode)], check=True, cwd=work, env=env)


if __name__ == "__main__":
    unittest.main()
