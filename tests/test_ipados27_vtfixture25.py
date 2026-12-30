# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drive the diagnostic VtHost with RAM-backed IOKit stubs and software-decoded NV12."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "scripts/tb321fu_ipados27_vtfixture.py"
GEN = runpy.run_path(str(GENERATOR))
DELIVERY = runpy.run_path(str(ROOT / "tests/test_ipados27_delivery25.py"))
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

# Reuse only the transport stubs. QBUF succeeds unless explicitly failed.
STUBS = DELIVERY["HARNESS"].split("static Client client{};")[0].replace(
    'bool PE_parse_boot_argn(const char *, void *, int) { return false; }',
    '''static int mode = 2, qerror;
bool PE_parse_boot_argn(const char *name, void *out, int n) {
    if (strcmp(name, "vt-direct") || n != sizeof mode) return false;
    memcpy(out, &mode, n);
    return true;
}''').replace("IOMemoryDescriptor *) { abort(); }", "IOMemoryDescriptor *) { return qerror; }")

TEST = r"""
// Exercise the same receive segment as workerMain without launching a thread.
static void receive(Session *s, const V4l2Buffer &b) {
    uint8_t note[8 + sizeof b];
    uint32_t kind = MediaEvtDqbuf;
    memcpy(note, &kind, 4);
    memcpy(note + 4, &s->v4l2, 4);
    memcpy(note + 8, &b, sizeof b);
    mediaSink(reinterpret_cast<void *>(uintptr_t(s->device)), note, sizeof note);
    assert(s->eventTail + 1 == s->eventHead);
    IOLockLock(s->lock);
    #include "receive.inc"
}

static uint32_t expected[8];
static void verify() {
    uint32_t words[8];
    memset(words, 0xff, sizeof words);
    tb321fu_vt_fixture(words);
    assert(!memcmp(words, expected, sizeof words));
}

static void trial(bool hevc, const char *which, int result) {
    auto test = [which](const char *name) { return !strcmp(which, name); };
    const uint32_t base = hevc ? 4 : 0;
    const int64_t id = 0x1234567800000001LL;
    Session s{};
    s.lock = IOLockAlloc();
    gTable[0] = &s;
    s.open = s.outputStreaming = s.decodeOrder = true;
    s.device = 1;
    s.v4l2 = 31;
    s.codec = hevc ? cc("hvc1") : cc("avc1");
    s.width = 1280;
    s.height = 720;
    ImageDescription d{s.codec, s.width, s.height};
    if (test("wrong_size")) d.height--;
    if (test("codec")) d.codec = cc("vp09");
    if (test("tenbit")) s.tenBit = true;
    vtfixture::start(&s, d, !test("resume"));
    if (test("repeat_session")) {
        assert(s.fixture.slot);
        tb321fu_vt_fixture_enable();
        vtfixture::start(&s, d, true);
    }
    std::vector<uint8_t> annex(2048);
    FILE *file = fopen(hevc ? "hevc.bin" : "avc.bin", "rb");
    assert(file);
    annex.resize(fread(annex.data(), 1, annex.size(), file));
    fclose(file);
    uint32_t prefix = 0;
    for (unsigned i = 0; i + 4 < annex.size(); ++i)
        if (be32(&annex[i]) == 1) prefix = i;
    assert(prefix > 0);
    if (test("wrong_prefix")) annex[5] ^= 1;
    if (test("wrong_end")) annex.back() ^= 1;
    if (test("extra")) annex.push_back(0);
    if (test("short")) annex.pop_back();
    s.parameterSets = static_cast<uint8_t *>(IOMalloc(prefix));
    s.parameterSetsCapacity = s.parameterSetsSize = prefix;
    memcpy(s.parameterSets, annex.data(), prefix);

    uint8_t buf[4096] = {};
    Writer w(buf, sizeof buf);
    w.header(cc("dfrm"), FlagRequest, s.uuid, 812);
    if (!test("missing_id")) w.s64(cc(",frm"), id);
    assert(w.ok());
    uint32_t n = w.size(), sample = uint32_t(annex.size()) - prefix;
    uint32_t fields[] = {32 + sample, cc("para"), cc(",sbf"), cc("=sbf"),
                         16 + sample, cc("sbuf"), 8 + sample, cc("sdat"), sample - 4};
    for (uint32_t word : fields) { put32(buf + n, word); n += 4; }
    memcpy(buf + n, &annex[prefix + 4], sample - 4);
    assert(queueFrameAnswered(&s, buf, n + sample - 4, 812, true) == Deferred);
    uint8_t output[2048];
    IOBufferMemoryDescriptor out;
    Mapped &o = s.output[0];
    o.buffer = &out;
    o.bytes = out.backing = output;
    o.length = out.length = test("truncated") ? annex.size() - 1 : sizeof output;
    if (test("foreign_input")) o.memory = &out;
    if (test("bad_qbuf")) qerror = -1;
    if (test("other_input")) ++s.inputs[0].frame;
    IOLockLock(s.lock);
    assert(feedInput(&s));
    IOLockUnlock(s.lock);
    assert(!memcmp(o.bytes, annex.data(), std::min(size_t(o.length), annex.size())));
    if (result) expected[base] = 1;
    verify();

    constexpr unsigned Y = 1280 * 720, UV = 1280 * 736, needed = UV + Y / 2;
    std::vector<uint8_t> data(1280 * (736 + 384), 0xa5);
    file = fopen(hevc ? "hevc.nv12" : "avc.nv12", "rb");
    assert(file);
    assert(fread(data.data(), 1, Y, file) == Y);
    assert(fread(data.data() + UV, 1, Y / 2, file) == Y / 2);
    fclose(file);
    if (test("y")) data[Y - 1] ^= 1;
    if (test("uv")) data[needed - 1] ^= 1;
    s.captureWidth = s.captureStride = 1280;
    s.captureHeight = 736;
    s.captureCount = 1;
    s.fixture.nv12 = true;
    IOBufferMemoryDescriptor cap;
    Mapped &m = s.capture[0];
    m.buffer = &cap;
    m.queued = true;
    m.bytes = cap.backing = data.data();
    m.length = cap.length = data.size();
    V4l2Buffer b{};
    b.type = TypeCaptureMplane;
    b.sec = id;
    b.length = 1;
    b.memory = MemoryUserPtr;
    b.plane.bytesused = needed;
    b.plane.length = data.size();
    b.plane.m = uintptr_t(m.bytes);
    const V4l2Buffer original = b;
    if (test("other_frame")) b.sec ^= 1LL << 32;
    if (test("duplicate_input")) vtfixture::request(&s, true, id);
    if (test("forgotten")) forgetFrame(&s, id);
    if (test("device_error")) b.flags = BufFlagError;
    if (test("direct")) s.direct = true;
    if (test("foreign")) m.memory = &cap;
    if (test("stale")) m.queued = false;
    if (test("index")) b.index = MaxCaptureBuffers;
    if (test("planes")) b.length++;
    if (test("offset")) b.plane.data_offset = 16;
    if (test("wrong_user")) b.plane.m++;
    if (test("overrun")) b.plane.bytesused = data.size() + 1;
    if (test("underrun")) b.plane.bytesused--;
    if (test("length")) b.plane.length--;
    if (test("allocation")) cap.length--;
    if (test("pointer")) cap.backing++;
    if (test("stride")) s.captureStride++;
    if (test("scanlines")) s.captureHeight--;
    if (test("format")) s.fixture.nv12 = false;
    if (test("p010")) s.captureP010 = true;
    if (test("flush_failed")) flushError = 1;
    if (!result || result == vtfixture::Invalid)
        __asan_poison_memory_region(data.data(), data.size());
    receive(&s, b);
    if (result) expected[base + result] = 1;
    verify();
    // No retry on a later, well-formed event with the anticipated frame ID.
    receive(&s, original);
    verify();
    __asan_unpoison_memory_region(data.data(), data.size());
    unsigned reads = result == vtfixture::Passed || result == vtfixture::Mismatch || flushError;
    assert(cap.flushes == reads && cap.flushed == uint64_t(reads) * needed);
    assert(!vtfixture::take(&s, {}));
    gTable[0] = nullptr;
    clearReplay(&s);
    IOLockFree(s.lock);
}

int main(int argc, char **argv) {
    assert(argc == 3);
    gTableLock = IOLockAlloc();
    if (strcmp(argv[1], "disabled")) tb321fu_vt_fixture_enable();
    if (!strcmp(argv[1], "mode1")) mode = 1;
    if (!strcmp(argv[1], "mode0")) mode = 0;
    verify();
    trial(false, argv[1], atoi(argv[2]));
    trial(true, argv[1], atoi(argv[2]));
    IOLockFree(gTableLock);
}
"""


class FixtureTest(unittest.TestCase):
    def test_reject_changed_clips(self):
        with mock.patch.object(Path, "read_bytes", return_value=b"[]"):
            with self.assertRaisesRegex(ValueError, "Changed video clips"):
                GEN["reference"](264)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
    def test_pinned_references(self):
        for codec in GEN["PINS"]:
            annex, nv12 = GEN["reference"](codec)
            self.assertTrue(annex.startswith(b"\x00\x00\x00\x01"))
            runs, rows = GEN["row_runs"](nv12)
            self.assertEqual(len(rows), 1080)
            for y, r in enumerate(rows):
                row = bytearray()
                while len(row) < 1280:
                    pairs, a, b = runs[r]
                    row.extend(bytes((a, b)) * pairs)
                    r += 1
                self.assertEqual(row, nv12[y * 1280:(y + 1) * 1280])

    @unittest.skipUnless(DELIVERY["SOURCE"].is_file() and DELIVERY["STUBS"] and
                         shutil.which("ffmpeg"), "requires QcomIris, vt-stub and ffmpeg")
    def test_vthost_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for codec, name in ((264, "avc"), (265, "hevc")):
                annex, frame = GEN["reference"](codec)
                (work / (name + ".bin")).write_bytes(annex)
                (work / (name + ".nv12")).write_bytes(frame)
            subprocess.run([sys.executable, "-B", GENERATOR, "--output", work / "Tb321fuVtFixtureData.h"],
                           cwd=work, env=ENV, check=True)
            source = work / "VtHost.cpp"
            source.write_bytes(DELIVERY["SOURCE"].read_bytes())
            for patch in ("Tb321fuAv1Order.patch", "Tb321fuVtDelivery.patch", "Tb321fuVtFixture.patch"):
                subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", DELIVERY["PATCHES"] / patch, source],
                               cwd=work, env=ENV, check=True)
            src = source.read_text()
            start = src.index("        const Event e = s->events[s->eventTail++ % 64];")
            end = src.index("        if (e.kind == MediaEvtEvent", start)
            (work / "receive.inc").write_text(src[start:end])
            stubs = DELIVERY["STUBS"]
            memory = Path("IOKit/IOMemoryDescriptor.h")
            (work / "IOKit").mkdir()
            (work / memory).write_text((stubs / memory).read_text().replace(
                "flushed += bytes; return 0;", "flushed += bytes; return flushError;"))
            harness = work / "test.cpp"
            harness.write_text("#include <vector>\n#include <sanitizer/asan_interface.h>\n"
                               "static int flushError;\n" + STUBS + TEST)
            exe = work / "test"
            subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", work, "-I", stubs, "-I", DELIVERY["IRIS"] / "kernel",
                            "-I", DELIVERY["PATCHES"], harness, "-o", exe],
                           cwd=work, env=ENV, check=True)
            groups = [
                "disabled mode1 mode0 wrong_size codec tenbit resume repeat_session wrong_prefix "
                "wrong_end extra short truncated foreign_input bad_qbuf other_input missing_id",
                "valid", "y uv",
                "other_frame duplicate_input forgotten device_error direct foreign stale index planes "
                "offset wrong_user overrun underrun length allocation pointer stride scanlines format "
                "p010 flush_failed",
            ]
            for result, cases in enumerate(groups):
                for case in cases.split():
                    with self.subTest(case=case):
                        subprocess.run([exe, case, str(result)], cwd=work, env=ENV,
                                       check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
