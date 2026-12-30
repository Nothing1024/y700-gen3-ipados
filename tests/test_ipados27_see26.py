# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drive the SEE session, controller callbacks and retry worker against a simulated GLINK."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
HOST = r"""
#include "Tb321fuSensorsProto.h"
#include "Tb321fuOrient27.h"
#include <cassert>
#include <initializer_list>
#include <mutex>
#include <atomic>
#include <thread>
using ShengAdspChannel = int;
using IOLock = int;
using IOSimpleLock = std::mutex;
using event_t = void *;
enum { SHENG_ADSP_MAX_MESSAGE = 4096 };
static void IOSimpleLockLock(std::mutex *m) { m->lock(); }
static void IOSimpleLockUnlock(std::mutex *m) { m->unlock(); }
static void thread_wakeup(event_t) {}
static void (*tb321fu_als_hid_update)(int32_t);
static void (*tb321fu_hid27_sensor_sample)(unsigned, int32_t, int32_t, int32_t);
static void (*tb321fu_hid27_inject_power_tap)();
static volatile uint32_t *panelOffPtr, *panelShownPtr;
#define native_legacy_panel_off (*panelOffPtr)
#define tb321fu_bl_shown_live (*panelShownPtr)
static unsigned rotations;
static int direction;
static void (*tb321fu_hid27_set_orientation)(int) = [](int d) { ++rotations; direction = d; };
static int (*tb321fu_fastrpc_stage)();
static volatile int32_t native_qrtr_stats[16];
static char native_qrtr_text[96];
static uint64_t now;
static uint64_t nowMs() { return now; }
static unsigned prevUp, prevDown, queries, calls, lastId, sent, resumes, sleeps;
static bool fail;
static void IOSleep(unsigned ms) { assert(ms == 5); ++sleeps; }
static int sheng_adsp_send(int *, const void *, unsigned);
// DRIVER
static int sheng_adsp_send(int *, const void *raw, unsigned length) {
    const auto *pkt = static_cast<const uint8_t *>(raw);
    assert(length >= kQrtrHeader);
    if (le32(pkt + 4) == kQrtrResumeTx) ++resumes;
    if (le32(pkt + 4) != kQrtrData || le32(pkt + 12) != kSscClientPort) return 0;
    const auto *q = pkt + kQrtrHeader;
    assert(length >= kQrtrHeader + 37 && q[12] == 10 && q[13] == 18 && q[32] == 21);
    const uint32_t id = le32(q + 33);
    if (id == 512) { ++queries; return 0; }
    assert(le32(pkt + 24) == gSens.sscNode && le32(pkt + 28) == gSens.sscPort);
    ++calls;
    lastId = id;
    if (fail) return -1;
    ++sent;
    return 0;
}
static void pump() {
    for (;;) {
        // WORKER
        // PUBLISH
        return;
    }
}
static void enqueue(unsigned type, unsigned port, unsigned node = 7) {
    uint8_t pkt[52]{};
    put32(pkt, 1); put32(pkt+4, type); put32(pkt+8, node); put32(pkt+12, port);
    auto *data = pkt + kQrtrHeader;
    if (type == kQrtrData) {
        put32(pkt+16, 1); put32(pkt+20, 7); put32(pkt+28, kSscClientPort);
        data[0] = 2; put16(data+3, kSscMsgReq);
    } else {
        put32(pkt+20, 20); put32(data, type); put32(data+4, kSscService);
        put32(data+8, 1); put32(data+12, node); put32(data+16, port);
    }
    onQrtrRx(nullptr, pkt, sizeof(pkt));
}
static void advertise(unsigned idx, uint64_t lo, uint64_t hi = 3) {
    uint8_t id[24]{}, msg[72]{};
    PbWriter inner{id, 0, sizeof(id), false};
    inner.putVarint(9); inner.putFixed64(lo);
    inner.putVarint(17); inner.putFixed64(hi);
    PbWriter outer{msg, 0, sizeof(msg), false};
    outer.putBytes(1, kSensorNames[idx], strlen(kSensorNames[idx]));
    outer.putBytes(2, id, inner.pos);
    assert(!inner.err && !outer.err);
    decodeSuidEvent(msg, outer.pos);
}
static void reset() {
    static std::mutex lock;
    static int channel;
    static RxSlot ring[kRxRingSlots];
    gSens = {};
    gSens.rxLock = &lock;
    gSens.rxRing = ring;
    gSens.channel = &channel;
    now = 1000; fail = false;
    prevUp = prevDown = queries = calls = sent = lastId = resumes = sleeps = 0;
    enqueue(kQrtrNewServer, 55); pump();
    assert(queries == 7 && gSens.sscFound);
}
static void checkpoint() {
    uint32_t out[12] = {77};
    assert(!tb321fu_sensors_checkpoint27(nullptr));
    assert(!tb321fu_sensors_checkpoint27(out));
    for (unsigned word : out) assert(!word);
    reset();
    for (unsigned i = 0; i < kSensCount; ++i) {
        gSens.sens[i].events = 10 + i;
        advertise(i, 4000 + i);
        pump();
        assert(tb321fu_sensors_checkpoint27(out) && out[i] == 10 + i);
        assert(out[5] == (2u << i) - 1 && out[6] == out[5]);
    }
    gSens.sscRespErrs = 57;
    fail = true; advertise(kSensHall, 77);
    for (unsigned i = 0; i <= kRxRingSlots; ++i) enqueue(kQrtrNewServer, 55);
    pump(); assert(tb321fu_sensors_checkpoint27(out));
    assert(out[5] == 31 && out[6] == 15 && !out[7] && out[8] == 1);
    assert(out[9] == 57 && out[10] == 1 && !out[11]);
    fail = false; now += 1000; pump();
    assert(tb321fu_sensors_checkpoint27(out) && out[6] == 31 && out[11] == 1);
    onQrtrState(nullptr, 0); pump();
    assert(tb321fu_sensors_checkpoint27(out) && !out[5] && !out[6] && out[7] == 1);
    for (unsigned i = 0; i < kSensCount; ++i) assert(out[i] == 10 + i);
    now += 2000; assert(tb321fu_sensors_checkpoint27(out));
    ++now; assert(!tb321fu_sensors_checkpoint27(out));
    for (unsigned word : out) assert(!word);
    now = 1; assert(!tb321fu_sensors_checkpoint27(out));
    now = 5000;
    gSensorCheckpoint.seq = UINT32_MAX;
    assert(!tb321fu_sensors_checkpoint27(out));
    gSensorCheckpoint.seq = UINT32_MAX - 1;
    pump();
    assert(tb321fu_sensors_checkpoint27(out));

    auto publish = [](uint32_t n) {
        for (unsigned i = 0; i < kSensCount; ++i) {
            auto &slot = gSens.sens[i];
            slot.events = n + i;
            slot.hasSuid = (n >> i) & 1;
            slot.subSent = slot.hasSuid && (i & 1);
        }
        gSens.qrtrTxFail = n + 8; gSens.sscRespErrs = n + 9; gSens.subRetries = n + 11;
        publishSensorCheckpoint(n + 7);
    };
    publish(1);
    std::atomic<unsigned> ready{0};
    std::atomic<bool> done{false};
    auto read = [&] {
        uint32_t words[12]{};
        ++ready;
        do {
            if (tb321fu_sensors_checkpoint27(words)) {
                const uint32_t n = words[0];
                for (unsigned i = 1; i < 5; ++i) assert(words[i] == n + i);
                assert(words[5] == (n & 31) && words[6] == (n & 10));
                for (unsigned i : {7, 8, 9, 11}) assert(words[i] == n + i);
            } else {
                for (unsigned w : words) assert(!w);
            }
        } while (!done);
    };
    std::thread a(read), b(read), rx([&] {
        ++ready;
        while (!done) enqueue(kQrtrNewServer, 55);
    });
    while (ready != 3) std::this_thread::yield();
    for (unsigned i = 2; i <= 50000; ++i) publish(i);
    done = true;
    a.join(); b.join(); rx.join();
    assert(tb321fu_sensors_checkpoint27(out) && out[0] == 50000);
}
static void orientationHold() {
    using namespace tb321fu_orient27;
    auto accel = [](unsigned axis) {
        uint8_t event[14]{10, 12}; // packed xyz, one axis at +9.807 m/s²
        put32(event + 2 + 4 * axis, 0x411ce979);
        decodeStdSensorEvent(kSensAccel, event, sizeof(event));
    };
    enum Gap { DisplayOff, NewAccelerometer, NewSession };
    for (Gap gap : {DisplayOff, NewAccelerometer, NewSession}) {
        reset(); advertise(kSensAccel, 41);
        rotations = 0;
        accel(1); now += 250; accel(1);
        assert(rotations == 1 && direction == kOrientPortrait);
        now += 20; accel(0); // pending landscape, no commit
        if (gap == DisplayOff) {
            gSens.wantDisplayOff = 1; pump();
            now += 200; accel(1); // portrait while off, no visible update
            now += 200; gSens.wantDisplayOff = 0; pump();
        } else if (gap == NewAccelerometer) {
            now += 400; advertise(kSensAccel, 42);
        } else {
            enqueue(kQrtrDelServer, 55); pump();
            now += 400; enqueue(kQrtrNewServer, 55); pump(); advertise(kSensAccel, 41);
        }
        assert(gSens.orient.state == kOrientPortrait);
        accel(0); // first fresh sample must not borrow the old hold
        assert(rotations == 1 && direction == kOrientPortrait);
        now += 249; accel(0);
        assert(rotations == 1);
        advertise(kSensAccel, gap == NewAccelerometer ? 42 : 41); // same source
        advertise(kSensGyro, 99); // unrelated sensor
        now += 1; accel(0);
        assert(rotations == 2 && direction == kOrientLandscapeLeft);
    }
}
int main() {
    checkpoint();
    orientationHold();
    for (unsigned idx = 0; idx < kSensCount; ++idx) {
        reset();
        auto &s = gSens.sens[idx];
        s.events = 9; s.seq = 18;
        advertise(idx, 41);
        const unsigned expected = (idx == kSensHall || idx == kSensAls) ? 514 : 513;
        assert(calls == 1 && sent == 1 && lastId == expected);
        ++s.events;
        for (unsigned i = 0; i < 40; ++i) {
            now += 500; enqueue(kQrtrNewServer, 55); pump(); advertise(idx, 41);
        }
        assert(calls == 1 && queries == 7);
        advertise(idx, 41, 4); advertise(idx, 42, 4); advertise(idx, 42, 4);
        assert(sent == 3 && lastId == expected);
        for (unsigned loss : {kQrtrDelServer, kQrtrBye}) {
            gSens.prevCoverClosed = 1;
            enqueue(loss, 55); pump();
            assert(!gSens.sscFound && !s.subSent && !s.hasSuid && gSens.prevCoverClosed == -1);
            enqueue(kQrtrNewServer, 55); pump(); advertise(idx, 42, 4);
        }
        assert(queries == 21 && sent == 5 && s.events == 10 && s.seq == 18);
        enqueue(kQrtrNewServer, 56); enqueue(kQrtrDelServer, 55); pump();
        advertise(idx, 42, 4);
        enqueue(kQrtrData, 55); enqueue(kQrtrData, 56, 8); enqueue(kQrtrData, 56); pump();
        assert(queries == 28 && sent == 6 && resumes == 3 && gSens.sscResps == 1);
        for (unsigned n = 0; n < kRxRingSlots; ++n) enqueue(kQrtrData, 56);
        onQrtrState(nullptr, 0); onQrtrState(nullptr, 1);
        enqueue(kQrtrNewServer, 56); pump(); advertise(idx, 42, 4);
        assert(queries == 35 && sent == 7 && gSens.sscResps == 1 && resumes == 3);

        reset(); fail = true; advertise(idx, 41);
        assert(!s.subSent && sleeps == 80 && calls == 80 && !sent);
        fail = false;
        for (now = 1000; now < 2000; ++now) { advertise(idx, 41); pump(); }
        assert(!sent);
        pump(); pump(); advertise(idx, 41);
        assert(sent == 1 && s.subSent && lastId == expected && calls == 81);

        reset(); fail = true; advertise(idx, 41);
        for (now = 1000; now < 15000; ++now) {
            advertise(idx, 41); pump();
            assert(calls == 80u + (now >= 2000) + (now >= 4000) + (now >= 8000));
        }
        assert(sleeps == 80 && !sent && !s.subSent);
        fail = false;
        advertise(idx, 42);
        assert(sent == 1 && lastId == expected && s.subSent);
    }
    reset(); advertise(kSensAls, 5);
    now += 3001; fail = true; pump();
    assert(lastId == 513 && sent == 1);
    fail = false; now += 1000; pump(); advertise(kSensAls, 5); pump();
    assert(lastId == 513 && sent == 2);
    reset(); advertise(kSensAls, 5); ++gSens.sens[kSensAls].events;
    now += 10000; advertise(kSensAls, 6); pump();
    assert(sent == 2 && lastId == 514);
    fail = true; now += 3001; pump();
    assert(lastId == 513 && sent == 2);
    ++gSens.sens[kSensAls].events;
    now += 1000; fail = false; pump();
    assert(sent == 2 && gSens.sens[kSensAls].subSent);
    reset(); fail = true;
    for (unsigned i = 0; i < kSensCount; ++i) advertise(i, i + 1);
    fail = false;
    for (now = 2000; now < 3000; ++now) {
        pump(); assert(sent == 1 + (now - 2000) / 200);
    }
    reset(); fail = true; advertise(kSensHall, 5);
    enqueue(kQrtrDelServer, 55); pump(); now += 1000; fail = false;
    enqueue(kQrtrNewServer, 55); pump(); assert(sent == 0);
}
"""


class See26(unittest.TestCase):
    def test_subscriptions(self):
        sensor = (PACKAGE / "Tb321fuSensors.cpp").read_text()

        def part(start, stop):
            first = sensor.index(start)
            return sensor[first:sensor.index(stop, first)]

        driver = (part("using tb321fusens::PbReader;", "uint64_t nowMs()") +
                  part("struct RxSlot {", "void sensorsThread(") +
                  part('extern "C" int tb321fu_sensors_checkpoint27(', "#endif"))
        worker = part("const uint32_t up = __atomic_load_n(&gSens.linkUpEvent", "// Prime Tb321fuAlsHid")
        publish = part("publishSensorCheckpoint(down);", "#endif")
        src = HOST.replace("// DRIVER", driver).replace("// WORKER", worker).replace("// PUBLISH", publish)
        env = {key: val for key, val in os.environ.items() if key != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "see"
            subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-pthread", "-Wno-unused-const-variable", "-I", str(PACKAGE),
                            "-DTB321FU_IPADOS27=1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(exe)],
                           input=src, text=True, env=env, timeout=30, check=True)
            subprocess.run([str(exe)], env=env, cwd=tmp, timeout=10, check=True)


if __name__ == "__main__":
    unittest.main()
