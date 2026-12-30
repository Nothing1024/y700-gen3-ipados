# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Memory-only 1080p first images and synthetic failure paths for Color104.h."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


SW = Path(__file__).resolve().parents[1] / 'tools/tb321fu-swdecode27'
FRAMEWORKS = ['-framework', 'CoreGraphics', '-framework', 'CoreFoundation']
FLAGS = ['-std=c17', '-fno-modules', '-Wall', '-Wextra', '-Werror', '-O2']


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'Apple arm64 SDKs')
class FirstImage104(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, TMPDIR=tmp.name, HOME=tmp.name, CFFIXED_USER_HOME=tmp.name,
                        CLANG_MODULE_CACHE_PATH=tmp.name+'/modules', xcrun_nocache='1')
        self.env.pop('SDKROOT', None)

    def command(self, args):
        return subprocess.check_output(args, cwd=self.root, env=self.env, timeout=35)

    def test_fixed_first_images(self):
        b = runpy.run_path(str(SW/'build.py'))
        if not all((b['LAB']/f'decoder-{sdk}-neon/receipt.json').is_file()
                   for sdk in ('macosx', 'iphoneos')):
            self.skipTest('No local NEON caches')
        hd = runpy.run_path(str(SW/'hd.py'))
        (self.root/'Fixtures.h').write_text(hd['sw_header']())
        (self.root/'real.c').write_text(REAL)
        for host, sdk in ((True, 'macosx'), (False, 'iphoneos')):
            cache = b['LAB']/('decoder-'+sdk+'-neon')
            b['verify_config'](cache, neon=True)
            self.assertEqual(json.loads((cache/'receipt.json').read_bytes()),
                             b['receipt'](cache, neon=True, host=host))
            exe = self.root/sdk
            self.command(['xcrun', '--sdk', sdk, 'clang', *b['target_flags'](host, True),
                          *FLAGS, '-DTB_SWDECODE_HD=1', '-DTB_SWDECODE_NEON=1',
                          '-Wl,-dead_strip', '-I', SW, '-I', self.root, '-I', cache,
                          '-I', cache/b['RELEASE'], 'real.c',
                          *(cache/p for p in b['ARCHIVES']), *FRAMEWORKS, '-lz', '-o', exe])
            b['audit_neon'](exe, host)
            if host:
                self.assertEqual(self.command([exe]), b'96f3bfd6 39f46def\n')

    def test_faults_and_cancellation(self):
        (self.root/'fake.c').write_text(FAKE)
        self.command(['xcrun','--sdk','macosx','clang',*FLAGS,'-mcpu=generic','-march=armv8-a+nolse',
                      '-fsanitize=address,undefined','-fno-sanitize-recover=all',
                      '-I',SW,'fake.c',*FRAMEWORKS,'-o','probe'])
        self.assertEqual(self.command([self.root/'probe']), b'guards gates cleanup\n')


STRUCT = r"""
struct SWColor104 { const char *stage; unsigned crc, us; int kib; };
"""


REAL = r"""
#define main swdecode_original_main
#include "TbSwDecode27.c"
#undef main
#include <assert.h>
static uint64_t wall94(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW); }
static void self_kib(int *used, int *remaining) { *used=1234; *remaining=-1; }
""" + STRUCT + r"""
#include "Color104.h"
static unsigned first(unsigned index, uint64_t end) {
    const AVCodec *codec=avcodec_find_decoder(index ? AV_CODEC_ID_HEVC : AV_CODEC_ID_H264);
    assert(codec);
    AVCodecContext *ctx=avcodec_alloc_context3(codec);
    AVPacket *p=av_packet_alloc();
    AVFrame *f=av_frame_alloc();
    assert(ctx && p && f);
    ctx->thread_count=1;
    ctx->thread_type=0;
    ctx->max_pixels=W*PaddedRows;
    assert(!avcodec_open2(ctx,codec,NULL));
    const struct Clip *clip=&clips[index];
    assert(!clip->offsets[0] && clip->offsets[1] && clip->offsets[1]<clip->length);
    assert(!av_new_packet(p,(int)clip->offsets[1]));
    memcpy(p->data,clip->data,clip->offsets[1]);
    p->pts=p->dts=0;
    struct Gate gate={0};
    assert(!check(&gate,end) && !avcodec_send_packet(ctx,p));
    av_packet_unref(p);
    assert(!avcodec_receive_frame(ctx,f));
    struct Result before={.start=wall94()};
    assert(verify(clip,f,&before));
    const struct SWColor104 result=color104(f,index,&gate,end);
    assert(!strcmp(result.stage,"ok") && result.kib==1234 && result.us && result.us<40000000);
    struct Result after={.start=wall94()};
    assert(verify(clip,f,&after) && after.crc==before.crc);
    const struct SWColor104 wrong=color104(f,1-index,&gate,end);
    assert(!strcmp(wrong.stage,"pixels") && wrong.crc==result.crc && wrong.kib==-1);
    av_frame_free(&f);
    av_packet_free(&p);
    avcodec_free_context(&ctx);
    return result.crc;
}
#if TARGET_OS_OSX
int main(void) {
    alarm(5);
    uint64_t end=now_ms()+BudgetMs;
    av_log_set_level(AV_LOG_QUIET);
    assert(neon_only());
    unsigned a=first(0,end), b=first(1,end);
    printf("%08x %08x\n",a,b);
    return 0;
}
#else
// Compile and link the same header for the device SDK, never run it.
__attribute__((used)) static unsigned compile_first(unsigned index, uint64_t end) {
    assert(index<2 && neon_only());
    return first(index,end);
}
int main(void) { return 0; }
#endif
"""


FAKE = r"""
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>

enum { W=1920,H=1080,Frames=30, YStride=W+1,CStride=W/2+3, Bytes=W*H*4,
       AV_PIX_FMT_YUV420P=1,AV_PICTURE_TYPE_I=1,AVCOL_RANGE_MPEG=1,AVCOL_SPC_BT709=1,
       AVCOL_PRI_BT709=1,AVCOL_TRC_BT709=1,AV_FRAME_FLAG_KEY=1,
       AV_FRAME_FLAG_CORRUPT=2,AV_FRAME_FLAG_INTERLACED=4,AV_FRAME_FLAG_DISCARD=8 };
typedef struct { uint8_t *data; size_t size; } AVBufferRef;
typedef struct {
    int width,height,format,pts,pict_type,decode_error_flags,flags;
    int color_range,colorspace,color_primaries,color_trc,linesize[3];
    uint8_t *data[3];
} AVFrame;
struct Gate { int valid; };
static struct Gate gate={1};
static uint8_t y[H*YStride+1],u[H/2*CStride+1],v[H/2*CStride+1];
static AVBufferRef refs[3];
static uint8_t *allocation;
static unsigned attempts,frees,calls,checks,samples,at,pairs;
static uint64_t tick,increment,end_ms;
static const char *reason;
static int reading;
static CGImageRef live;
static CGDataProviderRef delayed;
static enum Fault {Normal,NoMemory,Head,Tail,BadCRC,NoSpace,NoProvider,NoImage,WrongShape,
                   WrongProvider,PostGuard,Delayed,SlowFree,SlowCRC,NoRef,Backwards} fault;
static const AVBufferRef *av_frame_get_plane_buffer(const AVFrame *f,int p) {
    assert(f && p>=0 && p<3);
    return fault==NoRef ? NULL : refs+p;
}
static uint64_t wall94(void) { return tick; }
static const char *check(const struct Gate *g,uint64_t end){
    assert(g==&gate && g->valid && end==end_ms);
    tick+=increment;
    ++calls;
    if (calls==at) {
        if (reason) return reason;
        tick=end*1000000; // A successful snapshot which itself crossed the deadline.
    }
    return NULL;
}
static void *acquire(size_t n) {
    assert(!allocation && !attempts++ && n==Bytes+512);
    if (fault==NoMemory) return NULL;
    allocation=malloc(n);
    assert(allocation);
    return allocation;
}
static void drop(void *data){
    if(!data)return;
    assert(allocation && data==allocation && !frees++);
    free(data); allocation=NULL;
    if (fault==SlowFree)tick=end_ms*1000000;
    if (fault==Backwards)tick=0;
}
static unsigned checksum(unsigned crc,const uint8_t *data,unsigned n){
    assert(!crc && n==Bytes && data==allocation+256 && !checks++);
    // Padded, unaligned source. The 0x80 chroma and 16 luma must give black throughout.
    for(unsigned j=0;j<H;j++) {
        const uint8_t *p=data+4*W*j;
        assert(!memcmp(p,"\0\0\0\377",4) && !memcmp(p+4*(W-1),"\0\0\0\377",4));
    }
    if(fault==SlowCRC)tick=end_ms*1000000;
    return fault==BadCRC ? 0xa123bc00u : 0x96f3bfd6u;
}
static CGColorSpaceRef make_space(CFStringRef name){
    assert(checks==1);
    return fault==NoSpace?NULL:CGColorSpaceCreateWithName(name);
}
static CGDataProviderRef make_provider(void *info,const void *data,size_t n,
                                       CGDataProviderReleaseDataCallback callback){
    assert(info==allocation && data==allocation+256 && n==Bytes && callback);
    if(fault==NoProvider)return NULL;
    CGDataProviderRef p=CGDataProviderCreateWithData(info,data,n,callback);
    assert(p);
    if(fault==Delayed)delayed=CGDataProviderRetain(p);
    return p;
}
static CGImageRef make_image(size_t w,size_t h,size_t bits,size_t pixel,size_t stride,
                             CGColorSpaceRef color,CGBitmapInfo layout,CGDataProviderRef p,
                             const CGFloat *decode,bool interpolate,CGColorRenderingIntent intent){
    assert(!live && allocation && p && color && !decode && !interpolate);
    assert(w==W && h==H && bits==8 && pixel==32 && stride==W*4);
    if(fault==NoImage)return NULL;
    live=CGImageCreate(w,h,bits,pixel,stride,color,layout,p,decode,interpolate,intent);
    assert(live);
    return live;
}
static void release_image(CGImageRef f) {
    assert(f==live && allocation);
    CGImageRelease(f); live=NULL;
    if(fault==PostGuard)allocation[Bytes+511]^=1;
}
static void self_kib(int *kib,int *left){
    assert(live && allocation && !samples++);
    *kib=reading; *left=543;
}
#include "../tb321fu-check27/TbColor720.h"
static void convert(const uint8_t *a,const uint8_t *b,const uint8_t *cb,const uint8_t *cr,
                    uint8_t *x,uint8_t *z,unsigned width){
    assert(allocation && width==W && z==x+4*W);
    assert(x==allocation+256+pairs*W*8 && pairs<H/2);
    ++pairs;
    tb_color720_row_pair(a,b,cb,cr,x,z,width);
    if (x==allocation+256 && fault==Head) x[-1]^=1;
    if (z+4*W==allocation+256+Bytes && fault==Tail) z[4*W]^=1;
}
#define tb_color720_row_pair convert
#define malloc acquire
#define free drop
#define crc32 checksum
#define CGColorSpaceCreateWithName make_space
#define CGDataProviderCreateWithData make_provider
#define CGImageCreate make_image
#define CGImageGetWidth(im) (fault==WrongShape ? 1 : CGImageGetWidth(im))
#define CGImageGetDataProvider(im) (fault==WrongProvider ? NULL : CGImageGetDataProvider(im))
#define CGImageRelease release_image
""" + STRUCT + r"""
#include "Color104.h"
static void reset(enum Fault f) {
    assert(!allocation && !live && !delayed);
    fault=f;
    reading=6789;
    calls=attempts=frees=checks=samples=at=pairs=0;
    reason=NULL;tick=100000;increment=1701;end_ms=1500;
}
static void run(const AVFrame *f,unsigned index,const char *stage,unsigned crc,int kib) {
    struct SWColor104 r=color104(f,index,&gate,end_ms);
    assert(!strcmp(r.stage,stage) && r.crc==crc && r.kib==kib);
    if(!strcmp(stage,"thermal") || !strcmp(stage,"snapshot") || !strcmp(stage,"timeout")) {
        assert(!r.us && !r.crc && r.kib==-1);
    } else {
        assert(r.us==(tick-100000)/1000 && r.us<40000000);
        if(!strcmp(stage,"ok"))assert(r.us>0 && samples==1 && pairs==H/2 && checks==1);
    }
    assert(!live);
    if(fault==Delayed && delayed){
        assert(allocation && !frees);
        CGDataProviderRelease(delayed);
        delayed=NULL;
    }
    assert(!allocation && frees==(attempts && fault!=NoMemory));
}
int main(void) {
    const AVFrame f={W,H,1,0,1,0,1,1,1,1,1,{YStride,CStride,CStride},{y+1,u+1,v+1}};
    for(unsigned j=0;j<H;j++)memset(y+1+j*YStride,16,W);
    for(unsigned j=0;j<H/2;j++) {
        memset(u+1+j*CStride,128,W/2);
        memset(v+1+j*CStride,128,W/2);
    }
    for(int p=0;p<3;p++){
        size_t span=(size_t)((p?H/2:H)-1)*f.linesize[p]+(p?W/2:W);
        refs[p]=(AVBufferRef){f.data[p]-1,span+1};
    }
    const unsigned good=0x96f3bfd6u;
    reset(Normal);run(&f,0,"ok",good,6789);
    unsigned gates=calls;
    assert(gates>=16);
    reset(Delayed);run(&f,0,"ok",good,6789);
    reset(Normal);reading=0;run(&f,0,"ok",good,-1);
    reset(Normal);reading=INT32_MAX;run(&f,0,"ok",good,INT32_MAX);
    reset(Normal);reading=-2;run(&f,0,"ok",good,-1);
    reset(Normal);run(NULL,0,"input",0,-1);assert(!attempts);
    reset(Normal);run(&f,2,"input",0,-1);assert(!attempts);
    reset(NoRef);run(&f,0,"input",0,-1);
#define INVALID(field,value) do { AVFrame bad=f; bad.field=(value); reset(Normal); \
    run(&bad,0,"input",0,-1); assert(!attempts); } while(0)
    INVALID(width,W-1);INVALID(height,H+1);INVALID(format,0);INVALID(pts,1);
    INVALID(flags,0);INVALID(flags,3);INVALID(flags,5);INVALID(flags,9);
    INVALID(color_range,0);INVALID(colorspace,0);INVALID(color_primaries,0);INVALID(color_trc,0);
    INVALID(pict_type,0);INVALID(decode_error_flags,1);
    for(int p=0;p<3;p++){
        INVALID(linesize[p],-1);INVALID(linesize[p],16385);
        INVALID(linesize[p],(p?W/2:W)-1);INVALID(data[p],NULL);
        --refs[p].size;reset(Normal);run(&f,0,"input",0,-1);++refs[p].size;
    }
    reset(NoMemory);run(&f,0,"alloc",0,-1);
    reset(Head);run(&f,0,"guard",0,-1);assert(!checks);
    reset(Tail);run(&f,0,"guard",0,-1);assert(!checks);
    reset(PostGuard);run(&f,0,"guard",0,-1);assert(samples);
    reset(BadCRC);run(&f,0,"pixels",0xa123bc00u,-1);
    for(int i=NoSpace;i<=WrongProvider;i++){
        reset((enum Fault)i);run(&f,0,"image",good,-1);assert(!samples);
    }
    reset(SlowFree);run(&f,0,"timeout",0,-1);
    reset(SlowCRC);run(&f,0,"timeout",0,-1);assert(!samples);
    reset(Backwards);run(&f,0,"timeout",0,-1);
    reset(Normal);increment=0;run(&f,0,"timeout",0,-1);
    reset(Normal);increment=0;run(NULL,0,"input",0,-1);
    reset(Normal);end_ms=90000;increment=40000000000ULL/gates+1;run(&f,0,"timeout",0,-1);
    const char *stops[]={"thermal","snapshot","timeout",NULL};
    for(unsigned i=0;i<4;i++)for(unsigned k=1;k<=gates;k++){
        reset(Normal);at=k;reason=stops[i];
        run(&f,0,reason?reason:"timeout",0,-1);
        if(k<=2)assert(!attempts);
        if(k<=3)assert(!pairs);
        if(k<=9)assert(!checks);
        if(k<=14)assert(!samples);
        assert(calls==k+(k!=gates));
    }
    puts("guards gates cleanup");
}
"""


if __name__=='__main__':
    unittest.main()
