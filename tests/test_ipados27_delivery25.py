# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay VtHost delivery, including a guest rejection after a successful Demt."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IRIS = ROOT / ".cache/QcomIris-work"
SOURCE = IRIS / "kernel/VtHost.cpp"
PATCHES = ROOT / "package/iris33"
STUBS = next((p for p in (IRIS / "tests/vt-stub",
                          (ROOT.parent / "refs/QcomIris/tests/vt-stub" if (ROOT.parent / "refs/QcomIris/tests/vt-stub").is_dir() else ROOT.parent / "refs-ipados27/QcomIris/tests/vt-stub"))
              if (p / "IOKit/IOService.h").is_file()), None)

# Use the entire patched host with QcomIris's memory-only IOKit stand-ins.
# The transport returns each reply through the normal vt_host_message parser.
HARNESS = r"""
#include <cassert>
#include <cstdio>
#include "VtHost.cpp"

task_t kernel_task = nullptr;
task_t current_task() { return nullptr; }
extern "C" ipc_space_t get_task_ipcspace(task_t) { return nullptr; }
extern "C" kern_return_t mach_port_deallocate(ipc_space_t, mach_port_name_t) { return 0; }
bool PE_parse_boot_argn(const char *, void *, int) { return false; }
OSDictionary *IOService::serviceMatching(const char *) { abort(); }
IOService *IOService::waitForMatchingService(OSDictionary *, uint64_t) { abort(); }
unsigned iris_media_devices() { return 0; }
bool iris_media_is_up(unsigned) { return false; }
const char *iris_media_card(unsigned) { return ""; }
void iris_media_set_sink(unsigned, void (*)(void *, const uint8_t *, uint32_t), void *) { abort(); }
int iris_media_open(unsigned, uint32_t *) { abort(); }
int iris_media_close(unsigned, uint32_t) { abort(); }
int iris_media_ioctl(unsigned, uint32_t, uint32_t, void *, uint32_t, uint32_t) { abort(); }
int iris_media_qbuf(unsigned, uint32_t, void *, IOMemoryDescriptor *) { abort(); }

static Client client{};
static Session session{};
static uint32_t surface = 7;
static int32_t guestError;
static bool rejectSend;
static unsigned frameReplies, demts;

static void reply(uint32_t type, uint64_t request, int32_t status, bool withSurface = false,
                  bool valid = true, bool matching = true) {
    uint8_t bytes[128] = {}, uuid[16] = {};
    if (!matching) uuid[0] = 1;
    Writer w(bytes, sizeof bytes);
    w.header(type, FlagGuestReply, uuid, request);
    if (valid) w.s32(cc(",err"), status);
    else w.s64(cc(",err"), status); // Not a valid s32 or u32. The wire parser leaves error zero.
    if (withSurface) w.uuid(cc(",uui"), uuid);
    assert(w.ok());
    assert(vt_host_message(&client, bytes, w.size(), withSurface ? &surface : nullptr, withSurface) == 0);
}

static bool send(void *, const uint8_t *bytes, uint32_t size) {
    // Capture every synthetic message, including failed sends, for comparison.
    assert(fwrite(&size, sizeof size, 1, stdout) == 1);
    assert(fwrite(bytes, 1, size, stdout) == size);
    Header h;
    assert(header(bytes, size, h));
    if (rejectSend) return false;
    if (h.type == cc("Dbuf")) {
        assert(h.flags == FlagHostRequest);
        reply(h.type, h.request, 0, true);
        return true;
    }
    int32_t error, info;
    assert(paramS32(bytes, size, cc(",err"), error) && !error);
    assert(paramS32(bytes, size, cc(",inf"), info));
    if (h.type == cc("Demt")) {
        assert(h.flags == FlagHostRequest);
        ++demts;
        reply(h.type, h.request, guestError);
    } else {
        assert(h.type == cc("dfrm") && h.flags == FlagReply);
        // Even when a synchronous Demt is rejected, the original dfrm answer is zero.
        if (h.request == 1) assert(demts == 1 && info == 0);
        if (h.request == 2) assert(demts == 1 && info == 1);
        ++frameReplies;
    }
    return true;
}

static void submit(uint64_t id, bool async) {
    uint8_t buf[192] = {};
    Writer w(buf, sizeof buf);
    w.header(cc("dfrm"), FlagRequest, session.uuid, id);
    if (async) w.s32(cc(",dfl"), 1);
    w.s64(cc(",frm"), id);
    assert(w.ok());
    // Minimal length-prefixed AVC sample in a ,sbf parameter.
    uint32_t n = w.size();
    const uint32_t fields[] = {37, cc("para"), cc(",sbf"), cc("=sbf"),
                               21, cc("sbuf"), 13, cc("sdat"), 1};
    for (uint32_t field : fields) { put32(buf + n, field); n += 4; }
    buf[n++] = 0x65;
    assert(vt_host_message(&client, buf, n, nullptr, 0) == 0);
}

static void check(const uint32_t (&expected)[24]) {
#if WITH_DELIVERY
    uint32_t out[24];
    memset(out, 0xff, sizeof out);
    tb321fu_vt_delivery(out);
    for (unsigned i = 0; i < 24; ++i) {
        if (out[i] != expected[i])
            fprintf(stderr, "word %u: got %u, expected %u\n", i, out[i], expected[i]);
        assert(out[i] == expected[i]);
    }
#else
    (void)expected;
#endif
}

int main() {
    check({});
    client.lock = IOLockAlloc();
    client.listLock = IOLockAlloc();
    client.send = send;
    client.sessions = &session;
    session.client = &client;
    session.lock = IOLockAlloc();
    session.surfaceLock = IOLockAlloc();
    session.codec = cc("avc1");
    session.parametersSent = session.outputStreaming = true;
    vt_host_sessions = 1;

    session.direct = session.decodeOrder = true;
    submit(1, false);
    assert(!frameReplies);
    guestError = -12911;
    assert(emitFrame(&session, 0, 1, 6));
    assert(frameReplies == 1 && !session.syncReplyCount);
    check({1, 1, 1, 0, 0, 0, 0, 1, 0, 1, 1, uint32_t(-12911), 0, 0, 0,
           1, 0, 1, 0, 0, 1, 1, 0, 0});

    uint8_t pixels[] = {1, 2, 3, 4, 5, 6}, dest[6] = {};
    session.direct = session.decodeOrder = false;
    session.captureWidth = session.captureHeight = session.captureStride = 2;
    session.capture[0].bytes = pixels;
    session.knownCount = 1;
    session.known[0] = {surface, {uintptr_t(dest), sizeof dest, surface, cc("420v"), 2,
                                  {{2, 2, 0, 2}, {1, 1, 4, 2}}}};
    guestError = 0;
    submit(2, true);
    assert(frameReplies == 2);
    assert(!emitFrame(&session, 0, 2, 6));
    assert(!memcmp(pixels, dest, sizeof dest));

    // Failed sends, dropped frames, unrelated messages and stale session IDs must
    // never inflate the number of delivered images or matched guest replies.
    rejectSend = true;
    session.direct = true;
    submit(3, false);
    assert(emitFrame(&session, 0, 3, 6));
    rejectSend = false;
    handOverDropped(&session, 3);
    reply(cc("Demt"), 400, -1, false, true, false);
    reply(cc("Eemt"), 401, -1);
    reply(cc("Demt"), 402, -1, false, false);
    reply(cc("Dbuf"), 403, -12904);
    reply(cc("Dbuf"), 404, 0);
    reply(cc("Dbuf"), 405, 0, true, false);
    vt_host_frames_skipped = 4;
    vt_host_errors = 5;
    vt_host_unknown = 6;
    const uint32_t expected[24] = {
        1, 3, 2, 1, 4, 5, 6, 1, 1, 4, 1, uint32_t(-12911), 4, 1, uint32_t(-12904),
        2, 1, 1, 1, 1, 1, 1, 1, 1
    };
    check(expected);
    check(expected);
    discardInputs(&session, nullptr, 0);
    clearReplay(&session);
    IOLockFree(session.surfaceLock);
    IOLockFree(session.lock);
    IOLockFree(client.listLock);
    IOLockFree(client.lock);
}
"""


@unittest.skipUnless(SOURCE.is_file(), "requires staged TB321FU QcomIris")
class DeliveryTest(unittest.TestCase):
    def test_vt_delivery(self):
        env = {key: value for key, value in os.environ.items() if key != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "VtHost.cpp"
            source.write_bytes(SOURCE.read_bytes())
            harness = work / "test.cpp"
            harness.write_text(HARNESS)
            sends = []
            # Replay identical input before and after instrumentation. No
            # change to the bytes or order of the host's responses is allowed.
            for delivery, patch in enumerate(("Tb321fuAv1Order.patch", "Tb321fuVtDelivery.patch")):
                subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", PATCHES / patch, source],
                               cwd=tmp, env=env, check=True)
                if not STUBS:
                    self.skipTest("requires QcomIris tests/vt-stub headers")
                exe = work / "test"
                subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror",
                                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                f"-DWITH_DELIVERY={delivery}", "-I", STUBS, "-I", IRIS / "kernel",
                                harness, "-o", exe], cwd=tmp, env=env, check=True)
                sends.append(subprocess.check_output([exe], cwd=tmp, env=env, timeout=10))
            self.assertTrue(sends[0])
            self.assertEqual(sends[0], sends[1])


if __name__ == "__main__":
    unittest.main()
