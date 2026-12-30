#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One fixed HEIC through the offline Mac archive, plus synthetic frame/clock faults."""
from fractions import Fraction as F
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from zlib import crc32

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/tb321fu-check27"
APP = ROOT / "tools/tb321fu-app27"
CACHE = ROOT.parent / "runtime_capture/round25/ffmpeg-lab/decoder-macosx-neon"

HOST = r'''
#import <Foundation/Foundation.h>
#include "Check27Images.h"
#include <CommonCrypto/CommonDigest.h>
#include <libavcodec/avcodec.h>
#include <zlib.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line=%d mode=%d\n",__LINE__,mode); exit(1); } } while(0)
enum Trial { Real, Good, Delayed, Digest, Open, Send, Receive, NoPicture, Duplicate, EarlyEOF,
             NoEOF, RefuseDrain, Color, Cropped, Corrupt, ShortRow, ShortBuffer, BadPTS,
             WrongY, WrongU, WrongV, BadRGBA, NoDraw, Alpha, OneLevel, Guard,
             Cancel, Exception, Expired, Backwards, LateCleanup };
static enum Trial mode;
static unsigned sent, drains, received, draws, gates, exits, stopAt;
static uint64_t fakeNow;
static unsigned char *testDigest(const void *data, CC_LONG len, unsigned char *hash) {
    unsigned char *p=CC_SHA256(data,len,hash);
    if (mode==Digest) hash[0]^=1;
    return p;
}
static uLong checkCRC(uLong seed, const Bytef *data, uInt n) {
    return crc32(seed,data,n)^(mode==BadRGBA && n==32768);
}
static int openCodec(AVCodecContext *ctx,const AVCodec *codec,AVDictionary **options) {
    CHECK(ctx->thread_count==1 && !ctx->thread_type && ctx->max_pixels==32768);
    CHECK(codec->id==AV_CODEC_ID_HEVC && options==NULL);
    if (mode==Real) return avcodec_open2(ctx,codec,options);
    return mode==Open?AVERROR(ENOMEM):0;
}
static int sendPacket(AVCodecContext *ctx,const AVPacket *pkt) {
    if (pkt) {
        CHECK(++sent==1 && !drains && pkt->size==148 && !pkt->pts && !pkt->dts);
        CHECK(crc32(0,pkt->data,148)==0x402d73a7);
        for (int i=0;i<AV_INPUT_BUFFER_PADDING_SIZE;++i) CHECK(!pkt->data[pkt->size+i]);
        if (mode==Send) return AVERROR(EINVAL);
    } else {
        CHECK(sent==1 && ++drains==1);
        if (mode==RefuseDrain) return AVERROR(EINVAL);
    }
    return mode==Real?avcodec_send_packet(ctx,pkt):0;
}
static int receiveFrame(AVCodecContext *ctx,AVFrame *f) {
    CHECK(sent==1 && ++received<=3);
    if (mode==Real) return avcodec_receive_frame(ctx,f);
    if (mode==Receive) return AVERROR(EINVAL);
    if (mode==EarlyEOF) return AVERROR_EOF;
    if (drains && mode==NoEOF) return AVERROR(EAGAIN);
    if (mode==NoPicture) return drains?AVERROR_EOF:AVERROR(EAGAIN);
    if (mode==Delayed && !drains) return AVERROR(EAGAIN);
    if (mode!=Duplicate && received>(mode==Delayed?2u:1u))
        return drains?AVERROR_EOF:AVERROR(EAGAIN);
    av_frame_unref(f);
    f->format=AV_PIX_FMT_YUV420P; f->width=128; f->height=64;
    CHECK(!av_frame_get_buffer(f,256)); // row padding must not be interpreted as pixels
    f->pts=mode==BadPTS?1:0; f->pict_type=AV_PICTURE_TYPE_I; f->flags=AV_FRAME_FLAG_KEY;
    f->color_range=AVCOL_RANGE_MPEG; f->colorspace=AVCOL_SPC_BT709;
    f->color_primaries=AVCOL_PRI_BT709;
    f->color_trc=mode==Color?AVCOL_TRC_BT709:AVCOL_TRC_IEC61966_2_1;
    static const uint8_t tile[]={45,186,72,210,133,55,160,102};
    for (int p=0;p<3;++p) {
        int h=p?32:64, w=p?64:128;
        CHECK(f->linesize[p]>w);
        for (int y=0;y<h;++y) {
            uint8_t *row=f->data[p]+y*f->linesize[p];
            memset(row,0xa5,f->linesize[p]);
            for (int x=0;x<w;++x) row[x]=p?(p==1?116:136):tile[(y/32)*4+x/32];
        }
        if ((int)mode==(int)WrongY+p) f->data[p][(h-1)*f->linesize[p]+w-1]^=1;
    }
    if (mode==Cropped) f->crop_bottom=1;
    if (mode==Corrupt) f->flags|=AV_FRAME_FLAG_CORRUPT;
    if (mode==ShortRow) f->linesize[1]=63;
    if (mode==ShortBuffer) av_frame_get_plane_buffer(f,2)->size=16;
    return 0;
}
static void draw(CGContextRef ctx,CGRect rect,CGImageRef image) {
    CHECK(++draws==1 && sent==1 && drains==1 && received==3);
    if (mode==NoDraw) return;
    CGContextDrawImage(ctx,rect,image);
    uint8_t *data=CGBitmapContextGetData(ctx);
    if (mode==Alpha) data[32767]^=1;
    if (mode==OneLevel) data[32766]^=1;
    if (mode==Guard) data[32768]^=1;
}
static void closeCodec(AVCodecContext **ctx) {
    avcodec_free_context(ctx);
    CHECK(++exits==1);
    if (mode==LateCleanup) fakeNow+=6000000000ull;
}
#define CC_SHA256 testDigest
#define crc32 checkCRC
#define avcodec_open2 openCodec
#define avcodec_send_packet sendPacket
#define avcodec_receive_frame receiveFrame
#define avcodec_free_context closeCodec
#define CGContextDrawImage draw
#define clock_gettime_nsec_np(clock) (fakeNow)
#include "HEICSoftware132.h"
#undef clock_gettime_nsec_np

static void attempt(enum Trial m, const char *stage, unsigned at) {
    mode=m; stopAt=at; sent=drains=received=draws=gates=exits=0;
    const uint64_t start=100000;
    fakeNow=start+30;
    if (mode==Expired) fakeNow=start+6000000000ull;
    ImageReceipt *r=malloc(sizeof *r);
    CHECK(r);
    memset(r,0x5a,sizeof *r); // an old successful receipt must not leak into a stopped run
    ImageAllowed live=^bool{
        fakeNow+=100;
        if (++gates==stopAt) {
            if (mode==Backwards) fakeNow=start;
            if (mode==Exception) @throw [NSException exceptionWithName:@"gate" reason:nil userInfo:nil];
            if (mode==Cancel) return false;
        }
        return true;
    };
    imageSoftware132(r,start,live);
    CHECK(!strcmp(r->check.stage,stage));
    CHECK(r->measured==(!strcmp(stage,"softwareOK")));
    if (r->measured) {
        CHECK(r->reference && r->w==128 && r->h==64 && draws==1 && exits==1);
        CHECK(r->check.checked==8192 && !r->check.changed && !r->check.peak_rgb && !r->check.alpha_errors);
        CHECK(crc32(0,r->storage+App69Guard,32768)==0x15129d34);
        CHECK(!memcmp(r->expected,r->storage+App69Guard,32768));
        for (unsigned i=0;i<32768;++i) CHECK(r->difference[i]==(i%4==3?255:0));
    } else {
        for (unsigned i=0;i<sizeof r->storage;++i) CHECK(!r->storage[i]);
        for (unsigned i=0;i<sizeof r->difference;++i) CHECK(!r->difference[i]);
    }
    if (!strcmp(stage,"stopped")) CHECK(!r->check.elapsed_us && !r->reference && !r->check.checked);
    if (mode==Expired) CHECK(!gates && !sent);
    if (mode==LateCleanup) CHECK(!draws && exits==1);
    if (mode==Cancel || mode==Backwards || mode==Exception) CHECK(gates==stopAt);
    if (mode==OneLevel) CHECK(r->check.checked==8192 && r->check.changed==1 && r->check.peak_rgb==1);
    if (mode==Alpha) CHECK(r->check.alpha_errors==1);
    if (mode==NoDraw) CHECK(r->check.changed==8192);
    if (sent) CHECK(exits==1);
    free(r);
}
int main(void) {
    @autoreleasepool {
        (void)imageMeasure;
        attempt(Good,"stopped",0); CHECK(!gates && !sent); // main queue rejected
        NSOperationQueue *q=[NSOperationQueue new];
        [q addOperationWithBlock:^{
            attempt(Real,"softwareOK",0);
            attempt(Delayed,"softwareOK",0);
            attempt(Good,"softwareOK",0);
            const unsigned count=gates;
            for (unsigned i=1;i<=count;++i) {
                attempt(Cancel,"stopped",i);
                attempt(Backwards,"stopped",i);
                attempt(Exception,"stopped",i);
            }
            attempt(Digest,"fixture",0); CHECK(!sent);
            attempt(Open,"open",0); CHECK(!sent);
            attempt(Send,"send",0); CHECK(!drains);
            attempt(Receive,"receive",0);
            attempt(NoPicture,"receive",0);
            attempt(Duplicate,"receive",0);
            attempt(EarlyEOF,"receive",0);
            attempt(NoEOF,"drain",0);
            attempt(RefuseDrain,"drain",0);
            attempt(Color,"color",0);
            for (int i=Cropped;i<=BadPTS;++i) attempt(i,"layout",0);
            for (int i=WrongY;i<=WrongV;++i) attempt(i,"yuv",0);
            attempt(BadRGBA,"rgba",0);
            attempt(NoDraw,"draw",0);
            attempt(Alpha,"draw",0);
            attempt(OneLevel,"draw",0);
            attempt(Guard,"guard",0);
            attempt(Expired,"stopped",0);
            attempt(LateCleanup,"stopped",0);
            printf("real=1 rgba=15129D34 gate_points=%u synthetic_ok=1\n",count);
        }];
        [q waitUntilAllOperationsAreFinished];
    }
}
'''


class TestHEICSoftware(unittest.TestCase):
    def test_fixed_primary_and_color(self):
        raw = (APP / "AppImageFixtures69.h").read_text().split("tb69HEIC[] = {")[1].split("};")[0]
        heic = bytes(int(v,16) for v in re.findall(r"0x([a-f0-9]{2})", raw))
        self.assertEqual(len(heic),432)
        self.assertEqual(sha256(heic).hexdigest(), "990f4b8c22b5ff49db16a93e4a4414c183b450517c0446629dd52a3801f8f5d2")
        self.assertEqual(heic[327:338], b"nclx"+bytes.fromhex("0001 000d 0001 00"))
        units = [heic[i:i+n] for i,n in [(200,24),(229,43),(277,6),(373,59)]]
        self.assertEqual([v[0]>>1 for v in units], [32,33,34,20])
        annex = b"".join(b"\x00\x00\x00\x01"+u for u in units)
        self.assertEqual(sha256(annex).hexdigest(), "32f3cec57e81934ffe7212fa98ae6aee3d7969e1d5f3c91c8ba4af45b797c13d")
        table = []
        for v in (45,186,72,210,133,55,160,102):
            y = F((v-16)*255,219)
            kr,kb = F(2126,10000),F(722,10000)
            r,b = y+2*(1-kr)*F(8*255,224), y-2*(1-kb)*F(12*255,224)
            g = (y-kr*r-kb*b)/(1-kr-kb)
            table.append(bytes((round(r),round(g),round(b),255)))
        rgba = b"".join(table[y//32*4+x//32] for y in range(64) for x in range(128))
        self.assertEqual(crc32(rgba), 0x15129d34)
        self.assertEqual(sha256(rgba).hexdigest(),"1c403f4cf0d91aae33e6985aced60f7aeeb2e115bdd171ba161aebf6eda2ba98")

    @unittest.skipUnless(sys.platform == "darwin","requires macOS")
    def test_fixed_software_and_faults(self):
        if not (CACHE/"receipt.json").is_file():
            self.skipTest("requires the existing offline FFmpeg macOS NEON cache")
        lib = runpy.run_path(str(ROOT/"tools/tb321fu-swdecode27/build.py"))
        receipt = json.loads((CACHE/"receipt.json").read_bytes())
        self.assertEqual(receipt["source"],lib["SOURCE_SHA"])
        lib["verify_config"](CACHE,neon=True)
        for name in lib["ARCHIVES"]:
            self.assertEqual(sha256((CACHE/name).read_bytes()).hexdigest(),receipt["files"][name])
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp)
            (local/"worker.m").write_text(HOST)
            env=dict(os.environ,TMPDIR=tmp+"/",CLANG_MODULE_CACHE_PATH=str(local/"cache"))
            env.pop("SDKROOT",None)
            binary=local/"worker"
            subprocess.run(["xcrun","--sdk","macosx","clang","-Os","-Wall","-Wextra","-Werror",
                            "-fobjc-arc","-fblocks","-fno-modules","-DCHECK27_MEDIA=1",
                            "-DCHECK27_HEIC_SOFTWARE=1","-I",TOOL,"-I",APP,"-I",CACHE,
                            "-I",CACHE/lib["RELEASE"],local/"worker.m",*(CACHE/n for n in lib["ARCHIVES"]),
                            "-lz","-framework","Foundation","-framework","CoreGraphics",
                            "-framework","CoreFoundation","-o",binary],check=True,env=env,timeout=60)
            subprocess.run([binary],check=True,env=env,timeout=15)


if __name__ == "__main__":
    unittest.main()
