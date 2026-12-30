#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent Check27-HD worker checks. No app, device, screen or audio required."""
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/tb321fu-check27'
SW = ROOT / 'tools/tb321fu-swdecode27'
CACHE = ROOT.parent / 'runtime_capture/round25/ffmpeg-lab/decoder-macosx-neon'

HOST = r'''
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#include <libavcodec/avcodec.h>
#include <zlib.h>
#include <stdio.h>

#define REQUIRE(x) do { if (!(x)) { fprintf(stderr,"line %d\n",__LINE__); exit(1); } } while (0)
enum Test { OK, Cancel, Expired, Hot, LateEOF, FailOpen, FailSend, FailReceive, BadCRC,
            BadFormat, BadPTS, EarlyEOF, NoEOF, Extra, BadThumb };
static enum Test mode;
static int sent, drained, progressCount, trigger;
static BOOL aborted, expired, hot;
static double now(void) { return CACurrentMediaTime() + (expired ? 7 : 0); }
@interface Thermal : NSObject
+ (Thermal *)processInfo;
@property(readonly) NSProcessInfoThermalState thermalState;
@end
@implementation Thermal
+ (Thermal *)processInfo { return [Thermal new]; }
- (NSProcessInfoThermalState)thermalState {
    return hot ? NSProcessInfoThermalStateSerious : NSProcessInfo.processInfo.thermalState;
}
@end
static int testOpen(AVCodecContext *c,const AVCodec *codec,AVDictionary **opts) {
    REQUIRE(c->thread_count==1 && !c->thread_type && c->max_pixels==1920*1152);
    return mode==FailOpen ? AVERROR(ENOMEM) : avcodec_open2(c,codec,opts);
}
static int testSend(AVCodecContext *c,const AVPacket *p) {
    if (p) ++sent; else ++drained;
    return mode==FailSend ? AVERROR(EINVAL) : avcodec_send_packet(c,p);
}
static int testReceive(AVCodecContext *c,AVFrame *f) {
    if (mode==FailReceive) return AVERROR_INVALIDDATA;
    if (mode==EarlyEOF) return AVERROR_EOF;
    if (drained && mode==NoEOF) return AVERROR(EAGAIN);
    if (drained && mode==Extra) return 0;
    int rc=avcodec_receive_frame(c,f);
    if (rc==AVERROR_EOF && mode==LateEOF) expired=YES;
    if (!rc && mode==BadFormat) f->width-=2;
    if (!rc && mode==BadPTS) f->pts++;
    if (!rc && mode==BadCRC && f->pts==1) {
        REQUIRE(av_frame_make_writable(f)==0);
        f->data[0][0]^=1;
    }
    return rc;
}
static uLong testCRC(uLong crc,const Bytef *bytes,uInt size) {
    uLong result=crc32(crc,bytes,size);
    return mode==BadThumb && size==320*180*4 ? result ^ 1 : result;
}
#define avcodec_open2 testOpen
#define avcodec_send_packet testSend
#define avcodec_receive_frame testReceive
#define crc32 testCRC
#define CACurrentMediaTime now
#define NSProcessInfo Thermal
#include "PreviewHD.m"
#undef NSProcessInfo
#undef CACurrentMediaTime
#undef crc32

static void attempt(BOOL hevc, enum Test test, int after, PreviewHDStatus expected, NSString *phrase) {
    @autoreleasepool {
        mode=test;
        trigger=after;
        sent=drained=progressCount=0;
        aborted=hot=expired=NO;
        NSString *detail=nil;
        NSData *image=[NSData data];
        double deadline=CACurrentMediaTime()+HDSeconds;
        PreviewHDStatus status=RunPreviewHDUntil(hevc,deadline,^BOOL { return !aborted; },
            ^(NSString *text) {
                REQUIRE(text.length && !expired && !aborted && !hot);
                if (++progressCount==trigger) {
                    aborted=mode==Cancel;
                    hot=mode==Hot;
                    expired=mode==Expired;
                }
            },&detail,&image);
        REQUIRE(status==expected && [detail containsString:phrase]);
        if (status==PreviewHDOK) {
            REQUIRE(sent==30 && drained==1 && progressCount==7 && image.length==HDStillBytes);
            REQUIRE([detail containsString:@"30/30"] && [detail containsString:@"进程 CPU"]);
            REQUIRE(crc32(0,image.bytes,HDStillBytes)==(hevc?4178257236u:3136768712u));
        } else REQUIRE(image==nil);
        if (test==Cancel || test==Expired || test==Hot) {
            REQUIRE(progressCount==trigger && !drained);
            if (trigger<=3) REQUIRE(!sent);
        }
        if (test==LateEOF) REQUIRE(drained==1);
    }
}

int main(void) {
    @autoreleasepool {
        struct Clip bad=clips[0];
        REQUIRE(pinned(&bad,NO));
        bad.offsets[4]++;
        REQUIRE(!pinned(&bad,NO));
        bad=clips[1]; bad.length--;
        REQUIRE(!pinned(&bad,YES));
        NSString *detail=nil;
        NSData *still=[NSData data];
        for (unsigned i=0;i<3;++i) {
            double d=i==0?NAN:CACurrentMediaTime()+(i==1?-1:7);
            REQUIRE(RunPreviewHDUntil(NO,d,^BOOL {return YES;},nil,&detail,&still)==PreviewHDStopped);
            REQUIRE(!still && detail.length);
        }
        attempt(NO,OK,0,PreviewHDOK,@"C23D2372");
        attempt(YES,OK,0,PreviewHDOK,@"77217939");
        for (int i=1;i<=7;++i) attempt(NO,Cancel,i,PreviewHDStopped,@"取消");
        attempt(YES,Expired,4,PreviewHDStopped,@"超过");
        attempt(NO,Hot,4,PreviewHDStopped,@"温度");
        attempt(NO,LateEOF,0,PreviewHDStopped,@"超过");
        attempt(NO,FailOpen,0,PreviewHDFailed,@"打开");
        attempt(YES,FailSend,0,PreviewHDFailed,@"送包");
        attempt(NO,FailReceive,0,PreviewHDFailed,@"收图");
        attempt(YES,BadCRC,0,PreviewHDFailed,@"逐帧");
        attempt(NO,BadFormat,0,PreviewHDFailed,@"布局");
        attempt(NO,BadPTS,0,PreviewHDFailed,@"顺序");
        attempt(NO,EarlyEOF,0,PreviewHDFailed,@"收图");
        attempt(YES,NoEOF,0,PreviewHDFailed,@"流结束");
        attempt(NO,Extra,0,PreviewHDFailed,@"多余");
        attempt(NO,BadThumb,0,PreviewHDFailed,@"缩略图");
        attempt(NO,OK,0,PreviewHDOK,@"C23D2372");
    }
    return 0;
}
'''


class HDCore(unittest.TestCase):
    def test_original_pixel_checker(self):
        def validator(path):
            text=path.read_text()
            body=text[text.index('static bool verify('):].split('\n}',1)[0]
            return body.split('\n#if TB_SWDECODE_HD',1)[0].split('\n    ++r->frames;',1)[0]
        self.assertEqual(validator(SW/'TbSwDecode27.c'),validator(TOOL/'PreviewHD.m'))
        fixtures=runpy.run_path(str(SW/'hd.py'))['clips']()
        self.assertEqual([(r['length'],len(r['crc']),r['all']) for r in fixtures],
                         [(115302,30,3258786674),(91649,30,1998682425)])

    @unittest.skipUnless(sys.platform=='darwin','requires macOS')
    def test_serial_worker(self):
        if not (CACHE/'receipt.json').is_file():
            self.skipTest('requires the existing offline macOS FFmpeg NEON cache')
        lib=runpy.run_path(str(SW/'build.py'))
        receipt=json.loads((CACHE/'receipt.json').read_bytes())
        self.assertEqual(receipt['source'],lib['SOURCE_SHA'])
        lib['verify_config'](CACHE,neon=True)
        for name in lib['ARCHIVES']:
            self.assertEqual(sha256((CACHE/name).read_bytes()).hexdigest(),receipt['files'][name])
        with tempfile.TemporaryDirectory() as tmp:
            local=Path(tmp)
            env=dict(os.environ,TMPDIR=tmp+'/',CLANG_MODULE_CACHE_PATH=str(local/'cache'))
            env.pop('SDKROOT',None)
            (local/'HDClips.h').write_text(runpy.run_path(str(SW/'hd.py'))['sw_header']())
            (local/'host.m').write_text(HOST)
            binary=local/'host'
            subprocess.run(['clang','-O2','-Wall','-Wextra','-Werror','-fobjc-arc','-fblocks',
                            '-DCHECK27_PREVIEW_HD=1','-I',TOOL,'-I',local,'-I',CACHE,'-I',CACHE/lib['RELEASE'],
                            local/'host.m',*(CACHE/name for name in lib['ARCHIVES']),'-lz',
                            '-framework','Foundation','-framework','QuartzCore','-o',binary],check=True,env=env)
            subprocess.run([binary],check=True,timeout=15,env=env)


if __name__=='__main__':
    unittest.main()
