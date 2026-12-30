# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare complete VtHost delivery with and without the opt-in sync observations."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

D = runpy.run_path(str(Path(__file__).with_name("test_ipados27_delivery25.py")))
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

# Keep the complete delivery25 test as a separate replay. Its send() records
# every outbound message, including unsuccessful attempts, in order on stdout.
HARNESS = D["HARNESS"].replace("int main() {", "static void legacy() {") + r"""
static unsigned observed[4][3], expected[4][3], calls;
static uint64_t wanted;
static int injected;

int operation271(int op, uint64_t offset, uint64_t bytes) {
    assert(op == kIOMemoryIncoherentIOFlush && !offset && bytes == wanted);
    ++calls;
    return injected;
}

#ifdef TB321FU_VT_SYNC271
static_assert(tb_sync271::Pool == 1 && tb_sync271::Sent == 3);
static_assert(tb_sync271::Ok == 0 && tb_sync271::Error == 1 && tb_sync271::Absent == 2);
void tb_sync271::note(Site site, Result result) {
    assert((site == Pool || site == Sent) && result <= Absent);
    if (site == Sent) {
        uint32_t d[24];
        tb321fu_vt_delivery(d);
        // Sent must follow this very DirectSent increment, even on a guest error.
        assert(d[7] == 1 + observed[Sent][Ok] + observed[Sent][Error] + observed[Sent][Absent]);
    }
    ++observed[site][result];
}
#endif

static void snapshot() {
    uint32_t d[24], r[8];
    tb321fu_vt_delivery(d);
    tb321fu_vt_raster(r);
    const unsigned shared[] = {7,8,9,10,18,5};
    for (unsigned i = 0; i < 6; ++i) assert(r[i] == d[shared[i]]);
    // Interleave both complete existing reports with the original send log.
    assert(fwrite(d, sizeof d, 1, stdout) == 1);
    assert(fwrite(r, sizeof r, 1, stdout) == 1);
#ifdef TB321FU_VT_SYNC271
    assert(!memcmp(expected, observed, sizeof observed));
#else
    for (auto &row : observed) for (auto n : row) assert(!n);
#endif
}

enum Mode { Direct, ZeroLength, NoDescriptor, Copy };
enum Send { Accept, GuestError, Refuse };
static constexpr unsigned Slot = 4096;
alignas(4096) static uint8_t dest[Slot];
static unsigned serial;

static void one(Mode mode, bool async, Send transport, int poolCode, int sendCode) {
    Mapped &m = session.capture[0];
    const unsigned oldCalls = calls, oldDemts = demts, oldReplies = frameReplies;
    const int64_t frame = (int64_t(1) << 32) + ++serial;
    const bool pool = mode == Direct || mode == ZeroLength;
    const bool direct = mode != Copy;
    const bool sent = transport != Refuse;
    session.direct = direct;
    session.decodeOrder = true;
    m.length = Slot;
    guestError = transport == GuestError ? -12911 : 0;
    wanted = Slot;
    injected = poolCode;
    if (pool) {
        assert(takeSurface(&session, 0));
        assert(m.memory && m.memory->flushes == 1 && m.memory->flushed == Slot);
        ++expected[1][poolCode != 0];
    }
    assert(calls == oldCalls + unsigned(pool));
    snapshot();

    uint8_t source[6] = {};
    IOBufferMemoryDescriptor copy;
    if (!direct) { m.buffer = &copy; m.bytes = source; }
    // Force the original descriptor-present, zero-length call at the direct
    // site only. This boundary case is not a claim about HW buffer layouts.
    if (mode == ZeroLength) m.length = 0;
    wanted = direct ? m.length : sizeof source;
    injected = sendCode;
    submit(frame, async);
    assert(frameReplies == oldReplies + unsigned(async));
    rejectSend = !sent;
    assert(emitFrame(&session, 0, frame, sizeof source) == direct);
    rejectSend = false;
    assert(calls == oldCalls + (pool ? 2u : unsigned(!direct)));
    assert(demts == oldDemts + unsigned(sent));
    assert(frameReplies == oldReplies + unsigned(async || sent));
    if (pool) assert(m.memory->flushes == 2 && m.memory->flushed == Slot + m.length);
    if (!direct) assert(copy.flushes == 1 && copy.flushed == sizeof source);
    if (direct && sent) ++expected[3][pool ? unsigned(sendCode != 0) : 2u];
    snapshot();

    // A failed synchronous send left the request pending. Finish it only
    // after the snapshot, so it cannot affect the failed-send assertion.
    if (!async && !sent) answerFrame(&session, frame, 0);
    assert(!session.syncReplyCount && frameReplies == oldReplies + 1);
    forgetFrame(&session, frame);
    discardInputs(&session, nullptr, 0);
    clearReplay(&session);
    dropSurface(m);
    m.buffer = nullptr;
}

int main(int argc, char **) {
    if (argc == 1) {
        legacy();
        ++expected[3][2]; // original guest error, direct without a descriptor
        snapshot();
        return 0;
    }
    client.lock = IOLockAlloc();
    client.listLock = IOLockAlloc();
    client.send = send;
    client.sessions = &session;
    session.client = &client;
    session.lock = IOLockAlloc();
    session.surfaceLock = IOLockAlloc();
    session.codec = cc("avc1"); // delivery25's minimal synthetic submission
    session.parametersSent = session.outputStreaming = true;
    session.captureWidth = session.captureHeight = session.captureStride = 2;
    session.knownCount = 1;
    session.known[0] = {surface, {uintptr_t(dest), Slot, surface, cc("420v"), 2,
                                 {{2, 2, 0, 2}, {1, 1, 4, 2}}}};
    vt_host_sessions = 1;
    // A rejected Dbuf request never reaches the pool operation.
    rejectSend = true;
    session.capture[0].length = Slot;
    assert(!takeSurface(&session, 0) && !calls);
    rejectSend = false;
    snapshot();
    for (unsigned a = 0; a < 2; ++a) {
        for (unsigned t = 0; t < 3; ++t) {
            for (unsigned p = 0; p < 2; ++p)
                for (unsigned s = 0; s < 2; ++s)
                    one(Direct, a, Send(t), p ? -7 : 0, s ? -9 : 0);
            one(NoDescriptor, a, Send(t), 0, 0);
        }
        one(ZeroLength, a, Accept, -5, 0);
        one(ZeroLength, a, GuestError, 0, -4);
        one(Copy, a, Accept, 0, -11);
    }
    assert(serial == 36 && calls == 58 && demts == 26 && frameReplies == 36);
    check({1, 36, 26, 0, 0, 1, 0, 24, 2, 26, 12, uint32_t(-12911), 30, 0, 0,
           18, 18, 36, 0, 0, 18, 18, 18, 0});
    uint32_t raster[8];
    tb321fu_vt_raster(raster);
    assert(!raster[6] && raster[7] == 2);
    assert(expected[1][0] == 14 && expected[1][1] == 14 && expected[1][2] == 0);
    assert(expected[3][0] == 10 && expected[3][1] == 10 && expected[3][2] == 4);
    snapshot();
    IOLockFree(session.surfaceLock);
    IOLockFree(session.lock);
    IOLockFree(client.listLock);
    IOLockFree(client.lock);
}
"""


class SyncDeliveryTest(unittest.TestCase):
    @unittest.skipUnless(D["SOURCE"].is_file() and D["STUBS"], "requires staged QcomIris and vt-stub")
    def test_sync_delivery_unchanged(self):
        stage_host = runpy.run_path(str(D["ROOT"] / "scripts/tb321fu_ipados27_vtsync.py"))["stage_host"]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            source = work / "VtHost.cpp"
            source.write_bytes(D["SOURCE"].read_bytes())
            for patch in ("Tb321fuAv1Order.patch", "Tb321fuVtDelivery.patch"):
                subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", D["PATCHES"] / patch, source],
                               cwd=work, env=ENV, check=True)
            # Shadow just this header inside the temporary directory.
            name = Path("IOKit/IOMemoryDescriptor.h")
            stub = (D["STUBS"] / name).read_text()
            old = "int performOperation(int, uint64_t, uint64_t bytes) { ++flushes; flushed += bytes; return 0; }"
            self.assertEqual(stub.count(old), 1)
            (work / name).parent.mkdir()
            (work / name).write_text(stub.replace(old, """int performOperation(int op, uint64_t off, uint64_t bytes) {
                extern int operation271(int, uint64_t, uint64_t);
                ++flushes; flushed += bytes; return operation271(op, off, bytes);
            }"""))
            harness = work / "test.cpp"
            harness.write_text(HARNESS)
            exe = work / "test"
            runs = []
            for enabled in (False, True):
                extra = []
                if enabled:
                    source.write_text(stage_host(source.read_text()))
                    extra = ["-DTB321FU_VT_SYNC271=1"]
                subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror",
                                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                "-DWITH_DELIVERY=1", *extra, "-I", work, "-I", D["STUBS"],
                                "-I", D["PATCHES"], "-I", D["IRIS"] / "kernel", harness, "-o", exe],
                               cwd=work, env=ENV, check=True)
                runs.append([subprocess.check_output([exe, *args], cwd=work, env=ENV, timeout=10)
                             for args in ([], ["extended"])])
            self.assertTrue(all(runs[0]))
            self.assertEqual(runs[0], runs[1])


if __name__ == "__main__":
    unittest.main()
