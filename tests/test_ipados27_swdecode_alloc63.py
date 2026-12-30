# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One AVC buffer request, no added deadline or larger wire format."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

old = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_progress61.py")))
BASE, SW, CLI, WIRE = (old[k] for k in ("BASE", "SW", "CLI", "WIRE"))
parse, raw = old["parse"], old["raw"]
flags = [*old["FLAGS"], "--swdecode-alloc"]


def marks():
    rows = old["marks"]()
    rows[0]["step"] = "init"
    rows[4:4] = [dict(rows[3], step=step, us=150000+i) for i, step in enumerate(("buffer", "ready", "sent"))]
    return rows


class FirstBuffer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_only_progress_mode_and_exact_image(self):
        args = [*CLI["BASE"], "--swdecode-probe", *flags]
        for name in ("--swdecode-progress", "--swdecode-hd", "--swdecode-neon",
                     "--swdecode-probe", "--muted", "--live-only"):
            self.gates.reject([s for s in args if s != name])
        build, report, opts = self.gates.simulate(*flags, kind="swdecode")
        self.assertEqual(build, dict(neon=True, hd=True, progress=True, alloc=True))
        self.assertIs(opts["swdecode_alloc"], True)
        older, previous, legacy = self.gates.simulate(*old["FLAGS"], kind="swdecode")
        self.assertNotIn("swdecode_alloc", previous)
        self.assertNotIn("alloc", older)
        self.assertEqual(report["variants"], previous["variants"])
        for ch in [dict(swdecode_progress=False), *(dict(swdecode_alloc=x) for x in (0, 1, {}, None, "1"))]:
            with self.assertRaises(ValueError):
                self.gates.options(report | ch)
        for n in range(1, 22):
            buf = raw(marks()[:n])
            s = self.live.parse_probe("swdecode", buf, opts)
            self.assertFalse(s["ok"])
            self.assertEqual((s["status"], s["clips"]), ("interrupted", []))
            self.live.check_probe_mode("swdecode", s, opts)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("swdecode", s, legacy)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode("swdecode", parse(old["full"]()), opts)

    def test_success_and_damaged_prefixes(self):
        seq, terminal = marks(), BASE["packet"]()
        self.assertEqual(parse(raw([*seq, terminal])), dict(terminal, progress=seq))
        for i in range(21):
            with self.assertRaises(ValueError):
                parse(raw([*seq[:i], *seq[i+1:], terminal]))
            with self.assertRaises(ValueError):
                parse(raw([*seq[:i+1], *seq[i:], terminal]))
        for i in (4, 5, 6):
            for ch in (dict(n=1, crc32=WIRE["HD_PREFIX"][0][1]), dict(cpu_mc=55444), dict(codec=265),
                       dict(us=110000), dict(n=False), dict(step="done"), dict(crc32=123),
                       dict(step="receive"), dict(step="reject"), dict(step="denied")):
                with self.assertRaises(ValueError, msg=(i, ch)):
                    parse(raw([*seq[:i], seq[i] | ch, *seq[i+1:], terminal]))
        for c in ("start", "sent", "ready"):
            with self.assertRaises(ValueError):
                parse(raw([dict(seq[0], step=c), *seq[1:]]))
        first = raw(seq[:1]).rstrip(b"\n")
        with self.assertRaises(ValueError):
            parse(first.ljust(119, b" ") + b"\n")

    def test_rejection_and_untouched_hevc(self):
        seq = marks()
        for steps in (("reject",), ("buffer", "denied", "reject"), ("buffer", "ready", "reject")):
            head = seq[:4] + [dict(seq[3], step=x) for x in steps]
            head += [dict(seq[12], n=0, crc32=0), *seq[13:]]
            terminal = BASE["packet"](status="decode", ok=False)
            BASE["prefix"](terminal["clips"][0], 0, "send")
            terminal["clips"][0]["error"] = -12
            r = parse(raw([*head, terminal]))
            self.assertEqual(r["clips"][1]["frames"], 30)
            self.assertFalse(r["ok"])
            for field, value in (("error", 0), ("error", 1), ("stage", "receive")):
                first = terminal["clips"][0] | {field: value}
                with self.assertRaises(ValueError):
                    parse(raw([*head, terminal | {"clips": [first, terminal["clips"][1]]}]))
        with self.assertRaises(ValueError):
            parse(raw([*seq[:15], dict(seq[14], step="buffer")]))

    def test_fragmented_reader_and_eof(self):
        data = raw([*marks(), BASE["packet"]()])
        self.assertLessEqual(len(data), 4096)
        options = old["OPT"] | dict(swdecode_alloc=True)
        monitor = self.live.FrameProgress(options, "swdecode")
        stream, receipt, output = Mock(), {}, StringIO()
        stream.recv.side_effect = [*(data[i:i+31] for i in range(0, len(data), 31)), b""]
        with redirect_stdout(output):
            result = self.live.read_probe(stream, "swdecode", receipt, monitor)
            monitor.flush()
        self.assertEqual(data, result)
        self.assertEqual(receipt["end"], "eof")
        self.assertEqual(output.getvalue().count("Software progress "), 21)
        self.assertTrue(parse(result)["ok"])

    def test_host_decoder_and_device_build(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        build = SW["BUILD"]["build_executable"]
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            for args in [dict(alloc=True), dict(alloc=1, progress=True)]:
                with self.assertRaises(ValueError):
                    build(dest/"bad", neon=True, hd=True, **args)
            opts = dict(neon=True, hd=True, progress=True, alloc=True)
            mac = build(dest/"control", host=True, **opts)
            data = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            rows = data.splitlines(keepends=True)
            self.assertEqual(len(rows), 22)
            self.assertLessEqual(len(data), 4096)
            self.assertLess(max(map(len, rows[:-1])), 120)
            r = WIRE["_validate_progress"](data, host=True)
            self.assertEqual([m["step"] for m in r["progress"]], [m["step"] for m in marks()])
            self.assertTrue(r["ok"])
            self.assertEqual([c["checked"] for c in r["clips"]], [93312000, 93312000])
            with self.assertRaises(ValueError):
                parse(data)
            code = build(dest/"device", **opts).read_bytes()
            for tag in (b"ready", b"denied", b"sent", b"reject"):
                self.assertIn(b"\0"+tag+b"\0", code)

    def test_callback_lifetime_and_write_failures(self):
        source = (Path(__file__).resolve().parents[1]/"tools/tb321fu-swdecode27/TbSwDecode27.c").read_text()
        header = (Path(__file__).resolve().parents[1]/"tools/tb321fu-swdecode27/Progress27.h").read_text()
        pos = header.index("#if TB_SWDECODE_HEVC_FIRST")
        selector = header[pos:header.index("#endif", pos) + len("#endif")]
        begin = source.index("struct FirstAllocation {")
        code = source[begin:source.index("\n#endif\n\nstatic const char *decode(", begin)]
        harness = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#define AVERROR_INVALIDDATA (-101)
struct Gate { unsigned t, cpu; };
struct Result { int error; };
typedef unsigned AVFrame;
typedef unsigned AVPacket;
typedef struct AVCodecContext {
    void *opaque;
    int (*get_buffer2)(struct AVCodecContext *, AVFrame *, int);
} AVCodecContext;
static int calls, outputs, count, alloc_rc, send_rc, fail, saved;
static const char *marks[3];
static int avcodec_default_get_buffer2(AVCodecContext *ctx, AVFrame *f, int flags) {
    assert(flags == 17 && ctx->opaque != &saved && *f == 23);
    ++calls;
    return alloc_rc;
}
static int avcodec_send_packet(AVCodecContext *ctx, const AVPacket *pkt) {
    assert(*pkt == 123 && ctx->opaque != &saved && ctx->get_buffer2 != avcodec_default_get_buffer2);
    AVFrame f = 23;
    for (int i = 0; i < count; ++i) assert(ctx->get_buffer2(ctx, &f, 17) == alloc_rc);
    return send_rc;
}
static bool step(const char *s, const struct Gate *g, unsigned codec, const struct Result *r) {
    assert(g->t == 45 && g->cpu == 70000 && codec == EXPECTED_CODEC && outputs < 3);
    assert((r != NULL) == (!strcmp(s, "sent") || !strcmp(s, "reject")));
    marks[outputs++] = s;
    return fail != outputs;
}
""" + selector + "\n" + code + r"""
int main(void) {
    const struct Gate gate = {45,70000};
    AVCodecContext ctx = {&saved, avcodec_default_get_buffer2};
    const AVPacket pkt = 123;
    for (count=0; count<=2; ++count)
    for (alloc_rc=0; alloc_rc>=-12; alloc_rc-=12)
    for (send_rc=0; send_rc>=-48; send_rc-=48)
    for (fail=0; fail<=3; ++fail) {
        struct Result r = {0};
        calls = outputs = 0;
        int total = count ? 3 : 1;
        bool ok = observe_send(&ctx,&pkt,&gate,&r);
        assert(ctx.opaque == &saved && ctx.get_buffer2 == avcodec_default_get_buffer2);
        assert(ok == (fail == 0 || fail > total));
        assert(calls == count && outputs == (ok ? total : fail));
        int expected = send_rc ? send_rc : count && !alloc_rc ? 0 : AVERROR_INVALIDDATA;
        assert(r.error == expected);
        if (count) {
            assert(!strcmp(marks[0],"buffer"));
            if (outputs >= 2) assert(!strcmp(marks[1],alloc_rc ? "denied" : "ready"));
        }
        if (outputs == total) assert(!strcmp(marks[outputs-1],expected ? "reject" : "sent"));
    }
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/"observe"
            for reverse, expected in ((0, 264), (1, 265)):
                with self.subTest(hevc_first=bool(reverse)):
                    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                    f"-DTB_SWDECODE_HEVC_FIRST={reverse}", f"-DEXPECTED_CODEC={expected}",
                                    "-x", "c", "-", "-o", exe],
                                   input=harness, text=True, check=True, timeout=30)
                    subprocess.run([exe], check=True, timeout=5)
