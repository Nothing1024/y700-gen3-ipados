# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drive FastRPC and QRTR worker waits with a virtual XNU clock and separate RX threads."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
HOST = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <mutex>
#include <thread>
using event_t = void *;
enum { THREAD_UNINT, THREAD_WAITING, THREAD_AWAKENED, THREAD_CONTINUE_NULL, kMillisecondScale };
constexpr unsigned kQrtrMaxRxPkt = 4096, kRxRingSlots = 32, kPdNotifyCtx = 0xABCDABCD;
static std::mutex lock;
static void IOSimpleLockLock(std::mutex *m) { m->lock(); }
static void IOSimpleLockUnlock(std::mutex *m) { m->unlock(); }
struct RpcState {
    std::mutex *rxLock;
    PendingCall pending[2];
    uint32_t linkUp, rxPdNotify, rxMsgs, rxUnmatched;
} gRpc;
struct SensorsState {
    std::mutex *rxLock;
    RxSlot *rxRing;
    uint32_t rxCount, rxDrops, rxHead, linkUpEvent, linkDownEvent, wantDisplayOff;
    bool activeDisplayOff;
} gSens;

enum Kind { Reply, AwakeRx, AsleepRx, DisplayWake, Link, BothSlots, OtherSlot, AtDeadline };
enum Phase { BeforeArm, Registering, Registered, Blocking, NoEvent, Failed };
static Kind kind;
static Phase phase;
static event_t waiting;
static uint64_t now, expires;
static unsigned clears, blocks, arms;
static void inject(Phase);
static uint64_t mach_absolute_time() {
    if (kind == AtDeadline && now == 530) inject(Blocking);
    return now;
}
static void clock_interval_to_deadline(unsigned ms, int, uint64_t *out) {
    *out = now + ms;
    if (ms != 530) inject(BeforeArm);
}
static void thread_wakeup(event_t event) {
    if (waiting == event) waiting = nullptr;
}
static int assert_wait_deadline(event_t event, int, uint64_t deadline) {
    assert(!waiting && deadline >= now);
    ++arms;
    if (phase == Failed) { now = deadline; return THREAD_AWAKENED; }
    inject(Registering);
    waiting = event;
    expires = deadline;
    inject(Registered);
    return THREAD_WAITING;
}
static int current_thread() { return 1; }
static void clear_wait(int, int) { ++clears; waiting = nullptr; }
static int thread_block(int) {
    ++blocks;
    if (kind != AtDeadline) inject(Blocking);
    if (waiting) now = expires;
    waiting = nullptr;
    return 0;
}
// CALLBACKS
static void inject(Phase p) {
    if (p != phase) return;
    std::thread([] {
        if (kind == Reply || kind == BothSlots || kind == OtherSlot || kind == AtDeadline) {
            const bool other = kind == OtherSlot || (kind == BothSlots && arms == 1);
            const FastrpcRsp rsp{other ? 456u : 123u, other ? 21 : 42, 0};
            onRx(nullptr, reinterpret_cast<const uint8_t *>(&rsp), sizeof(rsp));
            if (kind == OtherSlot) now += 10;
        } else if (kind == DisplayWake) tb321fu_sensors_set_display_off(false);
        else if (kind == Link) onQrtrState(nullptr, 0);
        else {
            const uint8_t packet[] = {1, 2, 3, 4};
            onQrtrRx(nullptr, packet, sizeof(packet));
        }
    }).join();
}
static unsigned char output;
static int invoke(uint32_t timeoutMs) {
    unsigned slot = 1, inbufs = 0, nscalars = 1;
    unsigned char slotVa[] = {17};
    unsigned argOffs[] = {0};
    struct { void *ptr; unsigned len; } args[] = {{&output, 1}};
    // INVOKE
static void sensors() {
    // GENERATION
    // WAIT
}
static void reset(Kind k, Phase p) {
    static RxSlot ring[kRxRingSlots];
    assert(!waiting);
    kind = k; phase = p;
    output = now = clears = arms = blocks = 0;
    gRpc = {}; gSens = {};
    gRpc.rxLock = gSens.rxLock = &lock;
    gRpc.pending[0] = {true, false, 456, 0};
    gRpc.pending[1] = {true, false, 123, 0};
    gSens.rxRing = ring;
    gSens.activeDisplayOff = k != AwakeRx;
    gSens.wantDisplayOff = gSens.activeDisplayOff;
    gRpcWakeGen = gSensorsWakeGen = UINT32_MAX;
}
int main() {
    for (Kind k : {Reply, AwakeRx, AsleepRx, DisplayWake, Link}) {
        for (Phase p : {BeforeArm, Registering, Registered, Blocking, NoEvent, Failed}) {
            reset(k, p);
            const bool timeout = p == NoEvent || p == Failed;
            if (k == Reply) {
                assert(invoke(530) == (timeout ? -110 : 42));
                assert(output == (timeout ? 0 : 17) && !gRpc.pending[1].active);
                assert(!gRpc.pending[0].done && gRpc.pending[0].active);
                if (timeout) assert(arms == 3); // 200 + 200 + 130
            } else {
                sensors();
                if (k == DisplayWake) assert(gSens.wantDisplayOff == timeout);
                else if (k == Link) assert(gSens.linkDownEvent == unsigned(!timeout));
                else assert(gSens.rxCount == unsigned(!timeout));
            }
            const unsigned bound = k == Reply ? 530 : (k == AwakeRx ? 100 : 500);
            assert(now == (timeout ? bound : 0) && !waiting);
            if (p == BeforeArm || p == Failed) assert(!blocks && !clears);
            if (p == Registering || p == Registered) assert(clears == 1 && !blocks);
        }
    }
    reset(BothSlots, Registering);
    assert(invoke(530) == 42 && now == 0 && arms == 2);
    assert(gRpc.pending[0].active && gRpc.pending[0].done && gRpc.pending[0].retval == 21);
    reset(OtherSlot, Registering);
    assert(invoke(530) == -110 && now == 530 && arms == 53 && !output);
    assert(gRpc.pending[0].done && !gRpc.pending[1].active);
    reset(AtDeadline, Blocking);
    assert(invoke(530) == 42 && now == 530 && arms == 3 && output == 17);
    reset(Reply, Blocking);
    assert(invoke(0) == 42 && expires == 200 && !waiting); // reverse listener
}
"""


class SensorWait26(unittest.TestCase):
    def test_workers_and_deadlines(self):
        rpc = (PACKAGE / "Tb321fuFastRpc.cpp").read_text()
        sensors = (PACKAGE / "Tb321fuSensors.cpp").read_text()

        def part(src, start, stop):
            first = src.index(start)
            return src[first:src.index(stop, first)]

        def signals(src, gen, stop):
            start = src.rindex("#if", 0, src.index("uint32_t " + gen))
            return src[start:src.index(stop, start)]

        structs = (part(rpc, "struct PendingCall {", "struct FastRpcState {") +
                   part(rpc, "struct __attribute__((packed)) FastrpcRsp", "struct FastrpcRemoteBuf") +
                   part(sensors, "struct RxSlot {", "struct RemoteSvc {"))
        callbacks = (signals(rpc, "gRpcWakeGen", "// Program Apps SMMU") +
                     signals(sensors, "gSensorsWakeGen", "int qrtrEmit(") +
                     part(sensors, 'extern "C" void tb321fu_sensors_set_display_off(', 'extern "C" int nt01_sensor_snapshot('))
        invoke = part(rpc, "uint64_t deadline = 0;\n    const bool hasDeadline", "// ---- Virtual filesystem")
        invoke = invoke.replace('__asm__ volatile("dsb sy" ::: "memory");', '__atomic_thread_fence(__ATOMIC_SEQ_CST);')
        generation = part(sensors, "const uint32_t wakeGen =", "#endif")
        wait = part(sensors, "uint64_t deadline = 0;\n        clock_interval_to_deadline(gSens.", "\n    }\n}")
        src = (HOST.replace("struct RpcState {", structs + "struct RpcState {")
               .replace("// CALLBACKS", callbacks).replace("// INVOKE", invoke)
               .replace("// GENERATION", generation).replace("// WAIT", wait))
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "wait"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-DTB321FU_IPADOS27=1",
                            "-O1", "-Wall", "-Wextra", "-Werror", "-pthread",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", str(exe)], input=src, text=True, env=env,
                           timeout=30, check=True)
            subprocess.run([str(exe)], cwd=tmp, env=env, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
