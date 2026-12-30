# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay v12 with in-memory synthetic calls only. TB_SW_MAP113_SANITIZE=1 enables ASan/UBSan."""
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch


V11 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_map_safety113.py")))
ROOT = V11["ROOT"]
PROTOCOL = runpy.run_path(str(ROOT / "protocol.py"))

# Compile for the host. Synthetic qualification values exercise the iPadOS
# parser (including thermal); no iOS transport or real system samples.
IO = r'''
#define TB_SWDECODE_PIXEL_HEVC118 1
#define TB_SWDECODE_ALLOC 1
#define TB_SWDECODE_FOOTPRINT 1
#define PLATFORM "ipados"
#include <stdarg.h>
#include <errno.h>
static uint64_t ns;
#undef clock_gettime_nsec_np
#define clock_gettime_nsec_np(id) ns
static char bytes[4096];
static unsigned used;
static bool capture(const char *line, size_t n, unsigned marker) {
    if (IS(drop) && marker == position) return false;
    REQUIRE(n && line[n-1] == '\n' && n <= sizeof bytes - used);
    if (n > 12 && !memcmp(line,"{\"platform\"",11)) {
        REQUIRE(current == original && relative == offset && n < 1200);
        terminal = "sealed";
    }
    memcpy(bytes+used, line, n);
    used += n;
    return true;
}
'''

FF = r'''
#include "PixelMap113.h"
enum { W = 1920, PaddedRows = 1152, BudgetMs = 1500,
       AV_CODEC_ID_H264 = 0, AV_CODEC_ID_HEVC = 1, AV_LOG_DEBUG = 2,
       FF_DEBUG_PICT_INFO = 4, FF_DEBUG_MMCO = 8 };
#define AVERROR(x) (-(x))
#define AVERROR_EOF (-1000)
#define AVERROR_INVALIDDATA (-1001)
typedef struct { const char *name; } AVCodec;
typedef struct { unsigned pts; } AVFrame;
typedef struct { unsigned pts,dts; unsigned char data[1]; } AVPacket;
typedef struct AVCodecContext {
    int thread_count, thread_type, max_pixels, debug;
    void *opaque;
    int (*get_buffer2)(struct AVCodecContext *, AVFrame *, int);
    int state;
    unsigned index, pts;
} AVCodecContext;
static struct Clip { unsigned offsets[Frames+1], length, all; unsigned char data[Frames]; } entries[2];
static AVCodecContext context;
static AVPacket packet_storage;
static AVFrame frame_storage;
static void (*log_cb)(void *,int,const char *,va_list);
#define av_log_set_callback(fn) (log_cb=(fn))
#define av_log_default_callback NULL
static void part(const char *fmt, ...) {
    va_list a;
    va_start(a,fmt);
    log_cb(&context,AV_LOG_DEBUG,fmt,a);
    va_end(a);
}
static const AVCodec *avcodec_find_decoder(unsigned i) {
    static const AVCodec names[] = {{"h264"},{"hevc"}};
    REQUIRE(asset && reads == 2 && current == 25 && !relative && !pending);
    REQUIRE(clips < 2 && (int)i == 1-clips && clocks == 2*clips+1 && cores == clocks);
    ++clips;
    ns += 1000000;
    context = (AVCodecContext){.index=i};
    return &names[i];
}
#define avcodec_alloc_context3(codec) (&context)
#define av_packet_alloc() (&packet_storage)
#define av_frame_alloc() (&frame_storage)
#define avcodec_open2(ctx,c,d) (IS(avc_open) && !(ctx)->index ? -17 : 0)
#define avcodec_default_get_buffer2(ctx,f,flags) ((void)(f),(void)(flags),IS(denied) ? -2 : 0)
#define av_new_packet(p,n) (IS(avc_packet) && !context.index ? -3 : 0)
#define av_packet_unref(p) ((void)0)
#define av_packet_free(p) ((void)0)
#define av_frame_free(f) ((void)0)
#define avcodec_free_context(c) REQUIRE(!log_cb && !context.opaque && !context.get_buffer2 && !context.debug)
static int avcodec_send_packet(AVCodecContext *ctx, const AVPacket *p) {
    REQUIRE(!pending && !ctx->state);
    if (!p) { ctx->state = 2; return 0; }
    REQUIRE((ctx->get_buffer2 != NULL) == (!ctx->index && !p->pts));
    if (!p->pts && ctx->index && IS(hevc_send)) return -4;
    if (ctx->get_buffer2) {
        REQUIRE(log_cb && ctx->debug && ctx->opaque);
        if (IS(reject)) return -5;
        if (ctx->get_buffer2(ctx,&frame_storage,0) < 0 || IS(ready)) return -6;
        part("slice:");
        if (IS(slice)) return -7;
        if (!IS(no_mark)) part("no mmco here\n");
        if (IS(mark)) return -8;
    }
    ctx->pts = p->pts;
    ctx->state = 1;
    return 0;
}
static int avcodec_receive_frame(AVCodecContext *ctx, AVFrame *f) {
    if (ctx->state == 2) return AVERROR_EOF;
    if (!ctx->state) return AVERROR(EAGAIN);
    if (!ctx->index && IS(avc_receive)) return -9;
    f->pts = ctx->pts;
    ctx->state = 0;
    return 0;
}
static const char *between(void) {
    if (clips == 1 && IS(rewind)) --ns;  // after HEVC done, before AVC starts
    if (clips == 1 && IS(expire)) ns = 2500000000ULL;
    return clips == 1 && IS(pause) ? "thermal" : NULL;
}
#define stream_open() (initial.t=45,initial.cpu=71000,step(SW_INITIAL_STEP,NULL,0,NULL))
#define stream_close() (++closed)
#define now_ms() (ns/1000000ULL)
#define check(g,e) between()
#define tick110(r) ((r)->last_ns=ns,!IS(no_tick))
#define gate110(g,e,r) (now_ms()>=(e) ? "timeout" : NULL)
#define input110(f,n) true
#define clips entries
// Model already checked pixels with the two pinned prefix sequences. No images.
typedef unsigned long uLong;
#define crc32_combine(old,one,len) nv[index][n+1]
static bool accept_pixels118(unsigned index, struct Result *r) {
    ns += 20000;
    r->frame_end_us[r->frames++] = (unsigned)((ns-r->start)/1000);
    r->crc = nv[index][r->frames];
    return true;
}
#define verify(clip,f,r) accept_pixels118(index,r)
#define pixels110(f,i,g,e,r) convert(i,r)
#define main diagnostic
'''

LOOP = r'''
#undef main
#undef clips
int main(void) {
    for (unsigned i=0;i<2;++i) {
        for (unsigned n=0;n<=Frames;++n) entries[i].offsets[n]=n;
        entries[i].length=Frames;
        entries[i].all=nv[i][Frames];
    }
    char *argv[]={"worker","--host-test",NULL}, scenario[40];
    while (scanf("%39s%u",scenario,&position)==2) {
        fault=scenario;
        original=current=17;
        offset=relative=-3;
        reads=writes=clocks=cores=clips=closed=0;
        asset=false;
        terminal=NULL;
        pending=samples=used=stream_markers=stream_size=measured=write_retry=0;
        stream_start_ns=ns=1000000000;
        int rc=diagnostic(2,argv);
        REQUIRE(!pending && closed==1 && clocks==cores && current==original && relative==offset);
        printf("{\"rc\":%d,\"clips\":%d,\"samples\":%u,\"writes\":%d,\"wire\":\"",rc,clips,samples,writes);
        for (unsigned j=0;j<used;++j) printf("%02x",(unsigned char)bytes[j]);
        puts("\"}");
    }
    return 0;
}
'''


def harness():
    src = (ROOT / "TbSwDecode27.c").read_text()
    pg = (ROOT / "Progress27.h").read_text()
    pixels = (ROOT / "Pixels110.h").read_text()
    # Keep the actual decoder loop, first-AVC callbacks, stream limits, step
    # serializer, terminal and main. Substitute only external operations.
    progress = pg[pg.index("#if TB_SWDECODE_HEVC_FIRST"):pg.index("static int kib_value(")]
    progress = progress.replace("#include <mach/mach.h>", "")
    progress += "static void self_kib(int *u,int *v) { *u=*v=INT32_MAX; }\n"
    progress += pg[pg.index("#elif TB_SWDECODE_ALLOC", pg.index("static void self_kib(")):pg.index("static void stream_close(")]
    progress = progress.replace("fwrite(line, 1, length, stdout) == length && !fflush(stdout)",
                                "capture(line,length,stream_markers)")
    base = V11["BASE"]
    pre = base[:base.index("static int fake_core(")].replace("static char wire[180];", "")
    pre += V11["SETUP"] + IO + base[base.index("static int fake_time("):base.index("struct Gate { int t;")]
    pre += src[src.index("#if TB_SWDECODE_PIXELS110\n#if TB_SWDECODE_PIXEL_HEVC118"):src.index("static bool neon_only(")]
    pre += src[src.index("struct Result {"):].split("\n};", 1)[0] + "\n};\n"
    pre += "struct Gate { unsigned t,cpu; };\n" + progress
    pre += base[base.index("#define av_log_set_level"):base.index("#define check(g,end)")]
    for name, table in (("nv", "HD_PREFIX"), ("hdPrefix108", "RGB_PREFIX")):
        values = json.dumps(PROTOCOL[table]).replace("[", "{").replace("]", "}")
        pre += f"static const uint32_t {name}[2][Frames+1] = {values};\n"
    convert = V11["DECODE"].split("static const char *convert", 1)[1].split("    r->rgb_end_us", 1)[0]
    convert = "static const char *convert" + convert + '''
    if (IS(timeout) && frame==position) { ns=2500000000ULL; return "timeout"; }
    ns+=30000;
    r->rgb_end_us[r->rgb_frames++]=(unsigned)((ns-r->start)/1000);
    r->rgb_crc=hdPrefix108[index][r->rgb_frames];
    pending=frame+1;
    return NULL;
}
'''
    return (pre + FF + convert + pixels[pixels.index("static void digits110("):] +
            src[src.index("#if TB_SWDECODE_ALLOC\nstruct FirstAllocation"):] + LOOP)


@unittest.skipUnless(sys.platform == "darwin", "requires Darwin pthread declarations")
class ReverseSafety(unittest.TestCase):
    def test_swapped_control(self):
        reject = {"reject": [], "denied": ["buffer", "denied"], "ready": ["buffer", "ready"],
                  "slice": ["buffer", "ready", "slice"], "mark": ["buffer", "ready", "slice", "mark"]}
        early = {"rewind", "no_tick", "no_mark", "end", "restore_once", "restore_read", "interrupt", "drop"}
        extra = ["normal", "pause", "expire", "asset_fail", "verify", "hevc_send",
                 "avc_open", "avc_packet", "avc_receive", *reject, *sorted(early - {"drop", "interrupt"})]
        cases = [(f, 0) for f in extra] + [("drop", n) for n in range(1, 24)]
        cases += [(f, n) for f in ("rgba", "halt", "timeout", "interrupt") for n in range(60)]
        replay = V11["PixelMapSafety"].replay
        with patch.dict(replay.__globals__, harness=harness):
            rows = replay(self, True, cases)
        for (fault, pos), row in rows:
            with self.subTest(fault=fault, position=pos):
                data = bytes.fromhex(row["wire"])
                self.assertLessEqual(len(data), 4096)
                result = PROTOCOL["parse_swdecode_stream"](data)
                self.assertEqual((result["version"], result["progress"][0]["step"]), (12, "pxhevc"))
                self.assertEqual(row["rc"], int(fault != "normal"))
                self.assertEqual(result["ok"], fault == "normal")
                before_qos = fault == "asset_fail" or (fault == "drop" and pos == 1)
                self.assertEqual(row["writes"], 0 if before_qos else 3 if fault == "restore_once" else 2)
                marks = result["progress"]
                if fault in early:
                    self.assertEqual(result["status"], "interrupted")
                    self.assertNotIn("qos", result)
                    self.assertNotIn("core", result)
                    if fault == "drop":
                        self.assertEqual(len(marks), pos)
                    if fault == "rewind":
                        self.assertEqual((row["clips"], marks[-1]["codec"], marks[-1]["step"]), (1, 265, "done"))
                    continue
                self.assertLess(len(data.splitlines(keepends=True)[-1]), 1200)
                stopped = fault in ("halt", "timeout")
                no_start = fault in ("verify", "asset_fail")
                one = fault in ("pause", "expire") or stopped and pos >= 30
                self.assertEqual(row["clips"], 0 if no_start else 1 if one else 2)
                self.assertEqual([m["codec"] for m in marks if m["step"] == "open"],
                                 [] if no_start else [265] if one else [265, 264])
                clips = result["clips"]
                self.assertEqual([c["codec"] for c in clips], [264, 265])
                expected = ["ok", "ok"]
                if no_start:
                    expected = ["skipped", "skipped"]
                elif fault == "hevc_send":
                    expected[1] = "send"
                elif fault.startswith("avc_") or fault in reject:
                    expected[0] = fault[4:] if fault.startswith("avc_") else "send"
                elif fault == "rgba" or stopped:
                    expected[pos//30] = "thermal" if fault == "halt" else fault
                if one:
                    expected[0] = "skipped"
                self.assertEqual([c["stage"] for c in clips], expected)
                status = dict(normal="ok", halt="thermal", pause="thermal", expire="timeout",
                              timeout="timeout", asset_fail="asset_error", verify="qos_error")
                self.assertEqual(result["status"], status.get(fault, "decode"))
                counts = [30 if s == "ok" else 0 for s in expected]
                if stopped or fault == "rgba":
                    counts[pos//30] = pos % 30
                self.assertEqual(row["samples"], sum(counts))
                self.assertEqual([len(c["rgb_end_us"]) for c in clips], counts)
                verified = list(counts)
                if stopped or fault == "rgba":
                    verified[pos//30] += 1
                self.assertEqual([c["frames"] for c in clips], verified)
                self.assertEqual([c["checked"] for c in clips], [n*3110400 for n in verified])
                pattern = "01234567???"*6
                self.assertEqual(result["core"], "".join(pattern[i:i+n].ljust(30, ".")
                                                        for i, n in zip((0, 30), counts)))
                self.assertEqual(result["qos"], [-1, 0] + [-1]*8 if no_start else
                                 [17, -3, 25, 17, -1 if one else 0, -1, -1, 9, 0, 7])
                for m in marks:
                    sampled = (m["step"] == "done" or m["codec"] == 264 and
                               m["step"] in ("send", "buffer", "ready", "denied", "slice", "mark", "sent", "reject"))
                    self.assertEqual(("kib" in m, "retry" in m), (sampled, sampled))
                if fault in reject:
                    self.assertEqual([m["step"] for m in marks if m["codec"] == 264],
                                     ["open", "send", *reject[fault], "reject", "done"])
                if fault == "normal":
                    self.assertEqual(len(marks), 23)
                    self.assertEqual(sum("kib" in m for m in marks), 8)
                    self.assertEqual([m["codec"] for m in marks if m["step"] == "done"], [265, 264])
                    self.assertEqual([m["step"] for m in marks if m["codec"] == 264][:8],
                                     ["open", "send", "buffer", "ready", "slice", "mark", "sent", "receive"])


if __name__ == "__main__":
    unittest.main()
