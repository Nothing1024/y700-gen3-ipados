# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Execute the v4 C worker against deterministic memory, clocks and codec stubs only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-swdecode27'
FEATURES = ('NEON', 'HD', 'PROGRESS', 'ALLOC', 'FOOTPRINT', 'PARTS', 'EARLY_ASSET', 'COST94')


def materialize(td):
    # Keep generated or untracked fixtures outside the include search path.
    for name in ('TbSwDecode27.c','Cost94.h','Progress27.h','EarlyAsset85.h'):
        Path(td,name).write_bytes((TOOL/name).read_bytes())
    for path, text in {
        'libavcodec/avcodec.h': STUB,
        'libavutil/log.h': '',
        'libavutil/cpu.h': '',
        'Fixtures.h': 'static const uint8_t zero[30];\n'
                      '#define FIX {.data=zero,.length=30,.offsets={' +
                      ','.join(map(str, range(31)))+'}}\n'
                      'static const struct Clip clips[2]={FIX,FIX};\n',
        'worker.c': DRIVER,
    }.items():
        dest = Path(td, path)
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(text)


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'needs arm64 macOS')
class CostWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.td = Path(tmp.name)
        cls.env = dict(os.environ, TMPDIR=tmp.name, HOME=tmp.name, CLANG_MODULE_CACHE_PATH=tmp.name+'/modules')
        cls.env.pop('SDKROOT', None)
        materialize(cls.td)
        cls.exe = cls.td/'worker'
        cls.compile = ['xcrun','--sdk','macosx','clang','-std=c17','-Wall','-Wextra','-Werror',
                       '-fno-modules','-mcpu=generic','-march=armv8-a+nolse','-O2',
                       '-I',tmp.name,'worker.c']
        cls.flags = ['-DTB_SWDECODE_'+name+'=1' for name in FEATURES]
        subprocess.run([*cls.compile,*cls.flags,'-o',cls.exe],check=True,timeout=20,cwd=cls.td,env=cls.env)
        imports = subprocess.check_output(['nm','-u',cls.exe],text=True,timeout=5,cwd=cls.td,env=cls.env)
        for symbol in ('_avcodec_', '_task_info', '_sysctl', '_clock_gettime', '_socket', '_alarm', '_crc32'):
            if symbol in imports:
                raise AssertionError('unexpected import '+symbol)

    def packet(self, mode, status='ok'):
        raw = subprocess.check_output([self.exe, str(mode)], timeout=5,cwd=self.td,env=self.env)
        self.assertLessEqual(len(raw),4096)
        records = raw.splitlines(keepends=True)
        self.assertEqual(json.loads(records[0])['step'],'cost')
        rows = list(map(json.loads,records))
        if status is None:
            self.assertFalse(any('platform' in m for m in rows))
            return rows
        self.assertLess(len(records[-1]),1200)
        r = rows.pop()
        self.assertEqual((r['version'],r['status'],r['ok']),(4,status,status=='ok'))
        self.assertEqual(r['prep_us'], {8:None, 10:1500000}.get(mode,3111))
        for c in r['clips']:
            self.assertEqual(c['stage']=='skipped',c['cost_us'] is None)
            self.assertEqual(c['frames']<16,c['prefix16_us'] is None)
            for key, n in (('cost_us', c['elapsed_us']),('prefix16_us', (c['frame_end_us']+[0]*16)[15])):
                v = c[key]
                if v is not None:
                    self.assertEqual(len(v),4)
                    self.assertLessEqual(sum(v[:3]),n)
                    if v[3] is not None:
                        self.assertLessEqual(v[3],n)
        return rows, *r['clips']

    def test_two_cost_windows(self):
        rows, a, b = self.packet(0)
        self.assertEqual(len(rows),23)
        self.assertEqual([m['step'] for m in rows[:10]],
                         'cost gate open send buffer ready slice mark sent receive'.split())
        for c in (a,b):
            # 31 sends incl. drain, 30 frames + 30 EAGAIN + one EOF.
            self.assertEqual(c['cost_us'][:3],[31*1501//1000,61*2701//1000,30*3901//1000])
            self.assertEqual(c['prefix16_us'][:3],[16*1501//1000,31*2701//1000,16*3901//1000])
            self.assertEqual(c['frame_end_us'],[
                (13000+n*(5000+1501+2000+3901)+(2*n-1)*2701+(n-1)*7000)//1000
                for n in range(1,31)])
            self.assertEqual(c['cost_us'][3],c['elapsed_us']//2)
            self.assertEqual(c['prefix16_us'][3],c['frame_end_us'][15]//2)
            self.assertEqual(c['checked'],93312000)

    def test_independent_cpu_failures(self):
        for mode, expected in ((1,(True,False)),(2,(False,True)),(3,(True,True)),(4,(False,True)),
                               (5,(True,False)),(6,(True,False)),(7,(False,True))):
            with self.subTest(mode=mode):
                _,a,b=self.packet(mode)
                self.assertEqual((a['prefix16_us'][3] is None,a['cost_us'][3] is None),expected)
                self.assertTrue(all(c[3] is not None for c in (b['prefix16_us'],b['cost_us'])))

    def test_gate_and_pre_send_deadline(self):
        for mode,status in ((8,'library'),(9,'asset_error'),(10,'timeout')):
            rows,a,b=self.packet(mode,status)
            self.assertEqual(len(rows),2)
            self.assertIsNone(a['cost_us'])
            self.assertIsNone(b['cost_us'])
        for mode,n in ((11,0),(12,15),(13,16),(14,30)):
            rows,a,b=self.packet(mode,'timeout')
            self.assertEqual((a['stage'],a['frames']),('timeout',n))
            self.assertEqual(a['cost_us'][0],n*1501//1000)
            self.assertEqual(a['cost_us'][1],n*2*2701//1000)
            self.assertIsNone(b['cost_us'])
            if not n:
                self.assertEqual([m['step'] for m in rows],['cost','gate','open','done'])
                self.assertEqual(a['cost_us'][:3],[0,0,0])

    def test_failed_calls_and_terminal_cap(self):
        for mode, stage, cost in ((15,'send',[1,0,0]),(16,'receive',[1,2,0]),(17,'crc',[1,2,3])):
            rows,a,_=self.packet(mode,'decode')
            self.assertEqual((a['stage'],a['frames'],a['cost_us'][:3]),(stage,0,cost))
            self.assertEqual(any(m['step']=='reject' for m in rows),mode==15)
        self.packet(18,None)
        raw = subprocess.check_output([self.exe,'19'],timeout=5,cwd=self.td,env=self.env)
        self.assertLess(len(raw),1200)
        self.assertEqual(len(json.loads(raw)['clips'][1]['frame_end_us']),30)
        self.assertLessEqual(len(raw)+8*155+15*107,4096)

    def test_cost_requires_asset(self):
        out = subprocess.run([*self.compile,*[x for x in self.flags if 'EARLY_ASSET' not in x],
                              '-fsyntax-only'],cwd=self.td,env=self.env,capture_output=True,timeout=15)
        self.assertNotEqual(out.returncode,0)
        self.assertIn(b'early asset control',out.stderr)


STUB = r"""
#include <assert.h>
#include <errno.h>
#include <mach/mach.h>
#include <stdarg.h>
#include <stdlib.h>
#define alarm(s) ((void)0)
#define task_info(...) KERN_FAILURE
static int mode, cpu_calls, flush_wait;
static uint64_t tick=10000000000ULL, origin;
#define LIMIT 11500000000ULL
static uint64_t wall(clockid_t id) {
    assert(id==CLOCK_MONOTONIC_RAW);
    uint64_t t=tick;
    if (flush_wait && !--flush_wait) tick=LIMIT;
    return t;
}
static int thread_clock(clockid_t id,struct timespec *out) {
    assert(id==CLOCK_THREAD_CPUTIME_ID);
    int i=++cpu_calls;
    if ((mode==1 && i==2)||(mode==2 && i==3)||(mode==3 && i==1)) return -1;
    if (i==1) origin=tick;
    uint64_t ns=tick/2;
    if (mode==4 && i==3) ns=origin/2+1;
    if ((mode==5 && i==2)||(mode==7 && i==3)) ns=origin/2+(tick-origin)+1;
    *out=(struct timespec){(time_t)(ns/1000000000), (long)(ns%1000000000)};
    if(mode==6 && i==2) out->tv_nsec=1000000000;
    return 0;
}
#define clock_gettime_nsec_np wall
#define clock_gettime thread_clock
#define AVERROR(x) (-(x))
enum {AV_CPU_FLAG_ARMV8=1,AV_CPU_FLAG_NEON=2, AV_CODEC_ID_H264, AV_CODEC_ID_HEVC,
      AV_LOG_DEBUG,AV_LOG_QUIET,FF_DEBUG_PICT_INFO,FF_DEBUG_MMCO,
      AV_PIX_FMT_YUV420P, AV_FRAME_FLAG_CORRUPT, AVERROR_INVALIDDATA=-10, AVERROR_EOF=-8};
typedef struct { const char *name; } AVCodec;
typedef struct { int pts,dts; uint8_t *data; } AVPacket;
typedef struct { unsigned pts; int format,width,height,decode_error_flags,flags,linesize[3]; uint8_t *data[3]; } AVFrame;
typedef struct AVCodecContext {
    int thread_count,thread_type,max_pixels,debug;
    void *opaque;
    int (*get_buffer2)(struct AVCodecContext *,AVFrame *,int);
    int pending,drain;
    unsigned n;
} AVCodecContext;
static AVCodecContext ctx;
static AVFrame frame;
static AVPacket pkt;
static uint8_t packet_byte, pixels[1920*1080];
static int av_get_cpu_flags(void) {return 3;}
static void av_force_cpu_flags(int x) {assert(x==3);}
static const char *avcodec_configuration(void) {return "--enable-neon";}
static const char *av_version_info(void) {return mode==8?"bad":"9.0.2";}
static const char *avcodec_license(void) {return "LGPL version 2.1 or later";}
static void av_log_set_level(int level) {assert(level==AV_LOG_QUIET);}
static void (*trace)(void*,int,const char*,va_list);
#define av_log_default_callback NULL
#define av_log_set_callback(fn) (trace=(fn))
static void event(const char *format,...) {
    va_list args;
    va_start(args,format);
    trace(&ctx,AV_LOG_DEBUG,format,args);
    va_end(args);
}
static const AVCodec *avcodec_find_decoder(int id) {
    static const AVCodec list[]={{"h264"},{"hevc"}};
    return &list[id==AV_CODEC_ID_HEVC];
}
static AVCodecContext *avcodec_alloc_context3(const AVCodec *codec) {
    assert(codec); ctx=(AVCodecContext){0}; return &ctx;
}
static AVPacket *av_packet_alloc(void) {pkt.data=&packet_byte; return &pkt;}
static AVFrame *av_frame_alloc(void) {return &frame;}
static int avcodec_open2(AVCodecContext *c,const AVCodec *codec,void *opt) {
    assert(c->thread_count==1 && !c->thread_type && codec && !opt);
    tick+=13000; return 0;
}
static int av_new_packet(AVPacket *p,int size) {
    assert(p && size==1);
    tick+=5000;
    if ((mode==11 && !ctx.n)||(mode==12 && ctx.n==15)||(mode==13 && ctx.n==16)) tick=LIMIT;
    return 0;
}
static int avcodec_default_get_buffer2(AVCodecContext *c,AVFrame *f,int flags) {
    assert(c && f && !flags); return 0;
}
static int avcodec_send_packet(AVCodecContext *c,const AVPacket *p) {
    assert(tick<LIMIT);
    if (mode==18) tick-=1000; else tick+=1501;
    if (mode==15) return -55;
    if (c->get_buffer2) {
        assert(trace && c->get_buffer2(c,&frame,0)==0);
        event("slice:"); event("no mmco here\n");
    }
    c->drain=!p; c->pending=!!p;
    return 0;
}
static int avcodec_receive_frame(AVCodecContext *c,AVFrame *f) {
    tick+=2701;
    if (mode==16) return -56;
    if (c->drain) return AVERROR_EOF;
    if (!c->pending) {
        if(mode==14 && c->n==30) flush_wait=2;
        return AVERROR(EAGAIN);
    }
    c->pending=0;
    *f=(AVFrame){.pts=c->n++, .width=1920,.height=1080,.format=AV_PIX_FMT_YUV420P,
                 .linesize={1920,960,960},.data={pixels,pixels,pixels}};
    return 0;
}
static uLong fake_crc(uLong prior,const Bytef *p,uInt length) {
    assert(p);
    if(length==1920*1080) tick+=3901;
    return mode==17 ? 1 : prior;
}
#define crc32 fake_crc
#define crc32_combine(prior,crc,n) ((prior)^(crc))
#define av_packet_unref(x) (tick+=2000)
#define av_frame_unref(x) (tick+=7000)
#define av_packet_free(x) ((void)(x))
#define av_frame_free(x) ((void)(x))
#define avcodec_free_context(x) (tick+=4000)
"""

DRIVER = r"""
#define main worker94
#include "TbSwDecode27.c"
#undef main
bool tb_sw_early_asset85(bool (*allowed)(void *),void *context,uint64_t until) {
    assert(allowed(context) && until==LIMIT);
    tick=mode==10 ? LIMIT : tick+3111999;
    return mode!=9;
}
int main(int argc,char **argv) {
    assert(argc==2);
    mode=atoi(argv[1]);
    if (mode==19) {
        struct Result r[2]={0};
        for (unsigned i=0;i<2;i++) {
            r[i].stage="snapshot"; r[i].frames=30; r[i].us=39999999;
            r[i].error=INT32_MIN; r[i].crc=UINT32_MAX;
            for(unsigned j=0;j<30;j++) r[i].frame_end_us[j]=39999999;
            const uint64_t ns=39999999000ULL;
            r[i].cost.total=r[i].cost.prefix=(struct SWWindow94){ns,ns,ns,ns};
        }
        return !report((struct Gate){55,150000},"asset_error",r,39999999000ULL);
    }
    char *args[]={"worker","--host-test"};
    int rc=worker94(2,args);
    assert(rc==(mode>=8));
    if (mode<8) assert(cpu_calls==6);
    return 0;
}
"""

if __name__=='__main__':
    unittest.main()
