# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the two pinned AVAssetReader MP4s through the optional 30-picture diagnostic."""
import json
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = runpy.run_path(str(ROOT / "tests/test_ipados27_vtfixture25.py"))
DELIVERY, ENV = FIXTURE["DELIVERY"], FIXTURE["ENV"]
GEN, GENERATOR = FIXTURE["GEN"], FIXTURE["GENERATOR"]
MP4 = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-mp4.py"))
RECEIVE = FIXTURE["TEST"].split("static uint32_t expected")[0]

HARNESS = r"""
static const char *scenario;
static bool test(const char *name) { return !strcmp(scenario, name); }
static uint32_t expected[8];

static void verify() {
    uint32_t got[8];
    tb321fu_vt_fixture(got);
    for (unsigned n : got) assert(n == 0);
    tb321fu_vt_sequence(got);
    for (unsigned i = 0; i < 8; ++i) {
        if (got[i] != expected[i])
            fprintf(stderr, "%s word %u: got %u expected %u\n", scenario, i, got[i], expected[i]);
        assert(got[i] == expected[i]);
    }
}

static constexpr int64_t frameId(unsigned i) { return 0x1234567800000000LL + i; }

static void submit(Session &s, unsigned i, std::vector<uint8_t> sample) {
    const bool bad = i == 2;
    const int64_t frame = frameId(bad && test("dup_frame") ? 0 : i);
    const uint64_t request = 1000 + (bad && test("dup_request") ? 0 : i);
    uint8_t msg[2048] = {};
    Writer w(msg, sizeof msg);
    w.header(cc("dfrm"), FlagRequest, s.uuid, request);
    w.s32(cc(",dfl"), 1);
    if (!bad || !test("missing")) w.s64(cc(",frm"), frame);
    if (bad && test("two_ids")) w.s64(cc(",frm"), frame);
    assert(w.ok());
    uint32_t n = w.size(), bytes = sample.size();
    if (bad && test("unknown")) sample.back() ^= 1;
    const uint32_t atoms[] = {32 + bytes, cc("para"), cc(",sbf"), cc("=sbf"),
                              16 + bytes, cc("sbuf"), 8 + bytes, cc("sdat")};
    for (unsigned j = 0; j < (bad && test("two_samples") ? 2u : 1u); ++j) {
        for (uint32_t v : atoms) { put32(msg + n, v); n += 4; }
        memcpy(msg + n, sample.data(), bytes);
        n += bytes;
    }
    if (bad && test("trailing")) ++n;
    assert(queueFrameAnswered(&s, msg, n, request, false) == 0);
}

static void trial(bool hevc) {
    auto *words = expected + (hevc ? 4 : 0);
    Session s{};
    s.lock = IOLockAlloc();
    gTable[0] = &s;
    s.open = s.outputStreaming = true;
    s.device = 1;
    s.v4l2 = 31;
    s.codec = hevc ? cc("hvc1") : cc("avc1");
    s.width = 1280;
    s.height = 720;
    ImageDescription d{s.codec, s.width, s.height};
    if (test("other_size")) d.height = 1080;
    if (test("prior")) s.eventHead++;
    vtfixture::start(&s, d, !test("resume"));
    if (test("prior")) s.eventTail++;
    if (test("second_session")) {
        tb321fu_vt_sequence_enable();
        vtfixture::start(&s, d, true);
    }
    const unsigned prefix = hevc ? vtfixture::prefix265 : vtfixture::prefix264;
    const uint8_t *stream = hevc ? vtfixture::stream265 : vtfixture::stream264;
    s.parameterSets = static_cast<uint8_t *>(IOMalloc(prefix));
    s.parameterSetsSize = s.parameterSetsCapacity = prefix;
    memcpy(s.parameterSets, stream, prefix);
    if (test("prefix")) s.parameterSets[5] ^= 1;
    FILE *packets = fopen(hevc ? "hevc.mp4samples" : "avc.mp4samples", "rb");
    FILE *frames = fopen(hevc ? "hevc.nv12" : "avc.nv12", "rb");
    assert(packets && frames);
    std::vector<uint8_t> samples[30];
    for (auto &sample : samples) {
        uint8_t size[4];
        assert(fread(size, 1, 4, packets) == 4 && be32(size) < 800);
        sample.resize(be32(size));
        assert(fread(sample.data(), 1, sample.size(), packets) == sample.size());
    }
    fclose(packets);
    if (!hevc && test("stripped")) samples[0].erase(samples[0].begin(), samples[0].begin() + prefix);
    if (test("extra_set")) samples[0].insert(samples[0].begin(), {0, 0, 0, 1, 7});
    if (test("prefix_packet")) samples[0][5] ^= 1;

    IOBufferMemoryDescriptor out, cap;
    Mapped &o = s.output[0], &m = s.capture[0];
    uint8_t encoded[2048];
    o.buffer = &out;
    o.bytes = out.backing = encoded;
    o.length = out.length = sizeof encoded;
    constexpr unsigned y = 1280 * 720, uv = 1280 * 736, need = uv + y / 2;
    std::vector<uint8_t> data(1280 * (736 + 384), 0x77);
    s.captureCount = 1;
    s.captureStreaming = true;
    s.captureStride = s.captureWidth = 1280;
    s.captureHeight = 736;
    s.fixture.nv12 = true;
    m.buffer = &cap;
    m.bytes = cap.backing = data.data();
    m.length = cap.length = data.size();
    m.queued = true;
    V4l2Buffer b{};
    b.type = TypeCaptureMplane;
    b.length = 1;
    b.memory = MemoryUserPtr;
    b.plane.bytesused = need;
    b.plane.length = data.size();
    b.plane.m = uintptr_t(m.bytes);
    auto feed = [&](unsigned i) {
        IOLockLock(s.lock);
        if (i == 2 && test("qfail")) qerror = -1;
        if (i == 2 && test("truncated")) o.length = 16;
        if (i == 2 && test("foreign_input")) o.memory = &out;
        auto &input = s.inputs[s.inputTail % MaxInputs];
        if (i == 2 && test("changed")) input.bytes[input.size - 1] ^= 1;
        if (i == 2 && test("input_id")) input.frame = frameId(1);
        assert(feedInput(&s));
        o.queued = false;
        qerror = 0;
        IOLockUnlock(s.lock);
    };
    auto load = [&] {
        assert(fread(data.data(), 1, y, frames) == y);
        assert(fread(data.data() + uv, 1, y / 2, frames) == y / 2);
    };
    flushError = 0;
    const bool full = test("valid") || test("stripped") || test("mismatch") || test("serial");
    if (full) {
        // Test all 30 outstanding, mixed six-frame batches, or one at a time.
        const unsigned batch = test("serial") ? 1 : test("valid") ? 30 : 6;
        for (unsigned first = 0; first < 30; first += batch) {
            for (unsigned i = first; i < first + batch; ++i) submit(s, i, samples[i]);
            for (unsigned i = first; i < first + batch; ++i) { feed(i); words[0]++; verify(); }
            for (unsigned i = first; i < first + batch; ++i) {
                load();
                bool mismatch = test("mismatch") && (i == 1 || i == 29);
                if (mismatch) data[i == 1 ? y - 1 : need - 1] ^= 1;
                b.sec = frameId(i);
                receive(&s, b);
                forgetFrame(&s, b.sec);
                words[mismatch ? 2 : 1]++;
                verify();
            }
        }
        assert(cap.flushes == 30 && cap.flushed == 30 * need);
        tb321fu_vt_sequence_enable(); // Cannot renew the per-codec budget.
        submit(s, 30, samples[0]);
        feed(30);
        b.sec = frameId(30);
        __asan_poison_memory_region(data.data(), data.size());
        receive(&s, b);
        __asan_unpoison_memory_region(data.data(), data.size());
        verify();
    } else {
        bool off = test("disabled") || test("mode1") || test("resume") || test("prior") ||
                   test("other_size") || test("second_session") || test("prefix") ||
                   test("prefix_packet") || test("extra_set");
        const bool inputFault = test("dup_frame") || test("dup_request") || test("missing") ||
                                test("two_ids") || test("two_samples") || test("unknown") ||
                                test("replay") || test("trailing") || test("changed") ||
                                test("input_id") || test("qfail") || test("truncated") || test("foreign_input");
        unsigned count = test("over_budget") ? 31 : 4;
        for (unsigned i = 0; i < count; ++i) {
            submit(s, i, samples[i == 2 && test("replay") ? 1 : i % 30]);
            feed(i);
        }
        words[0] = off ? 0 : inputFault ? 2 : test("over_budget") ? 30 : 4;
        b.sec = frameId(0);
        if (test("duplicate_output")) {
            load();
            receive(&s, b);
            words[1] = 1;
        }
        if (test("forgotten")) forgetFrame(&s, b.sec);
        if (test("ambiguous")) s.outstanding[s.outstandingCount++] = b.sec;
        if (test("offset")) b.plane.data_offset = 1;
        if (test("reordered")) b.sec = frameId(1);
        if (test("wrong_id")) b.sec ^= 1LL << 32;
        if (test("bad_capture")) b.flags = BufFlagError;
        if (test("direct")) s.direct = true;
        if (test("foreign")) m.memory = &cap;
        if (test("lost")) m.queued = false;
        if (test("memory_id")) b.plane.m++;
        if (test("length")) b.plane.length++;
        if (test("short")) b.plane.bytesused--;
        if (test("oversize")) b.plane.bytesused = data.size() + 1;
        if (test("format")) s.fixture.nv12 = false;
        if (test("index")) b.index = MaxCaptureBuffers;
        if (test("stride")) s.captureStride++;
        if (test("allocation")) cap.length--;
        if (test("flush")) flushError = 1;
        __asan_poison_memory_region(data.data(), data.size());
        receive(&s, b);
        words[3] = words[0] - words[1];
        verify();
        for (unsigned i = 0; i < 4; ++i) {
            b.sec = frameId(i);
            receive(&s, b);
            verify();
        }
        __asan_unpoison_memory_region(data.data(), data.size());
        assert(cap.flushes == words[1] + unsigned(flushError));
    }
    fclose(frames);
    gTable[0] = nullptr;
    clearReplay(&s);
    IOLockFree(s.lock);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    scenario = argv[1];
    gTableLock = IOLockAlloc();
    if (test("mode1")) mode = 1;
    if (!test("disabled")) tb321fu_vt_sequence_enable();
    verify();
    trial(false);
    trial(true);
    IOLockFree(gTableLock);
}
"""


class SequenceTest(unittest.TestCase):
    def test_pins(self):
        with mock.patch.object(Path, "read_bytes", return_value=b"[]"):
            with self.assertRaisesRegex(ValueError, "Changed video clips"):
                GEN["sequence"](264)
        with mock.patch.object(subprocess, "check_output", return_value=b""):
            with self.assertRaisesRegex(ValueError, "Unverified software decode"):
                GEN["sequence"](265)

    @unittest.skipUnless(DELIVERY["SOURCE"].is_file() and DELIVERY["STUBS"] and
                         shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "requires staged QcomIris, vt-stub, ffmpeg and ffprobe")
    def test_sequence(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for i, name in enumerate(("avc", "hevc")):
                entry = json.loads(GEN["CLIPS"].read_bytes())[i]
                mp4 = MP4["make"](entry, MP4["EXPECTED"][i])
                info = subprocess.check_output(["ffprobe", "-v", "quiet", "-of", "json", "-show_entries",
                                                "packet=pos,size", "-"], input=mp4, env=ENV, timeout=10)
                packets = json.loads(info)["packets"]
                self.assertEqual(len(packets), 30)
                with (work / (name + ".mp4samples")).open("wb") as samples:
                    for packet in packets:
                        pos, size = int(packet["pos"]), int(packet["size"])
                        samples.write(struct.pack(">I", size))
                        samples.write(mp4[pos:pos + size])
                (work / (name + ".nv12")).write_bytes(GEN["sequence"](entry["codec"])[2])
            subprocess.run([sys.executable, "-B", GENERATOR, "--sequence",
                            "--output", work / "Tb321fuVtFixtureData.h"], cwd=work, env=ENV, check=True)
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
                               "static int flushError;\n" + FIXTURE["STUBS"] + RECEIVE + HARNESS)
            exe = work / "test"
            subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror",
                            "-DTB321FU_VT_SEQUENCE=1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", work, "-I", stubs,
                            "-I", DELIVERY["IRIS"] / "kernel", "-I", DELIVERY["PATCHES"],
                            harness, "-o", exe], cwd=work, env=ENV, check=True)
            cases = ("valid stripped serial mismatch disabled mode1 resume prior other_size second_session "
                     "prefix prefix_packet extra_set dup_frame dup_request missing two_ids two_samples "
                     "unknown replay trailing changed input_id qfail truncated foreign_input over_budget "
                     "duplicate_output forgotten ambiguous offset reordered wrong_id bad_capture direct "
                     "foreign lost memory_id length short oversize format index stride allocation flush")
            for case in cases.split():
                with self.subTest(case=case):
                    subprocess.run([exe, case], cwd=work, env=ENV, check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
