# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic, metadata-only layout probe tests. No session, real pixel buffer or network."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1] / 'tools/tb321fu-video27'
POOL = runpy.run_path(str(HERE / 'pool_order.py'))
BUILD = runpy.run_path(str(HERE / 'build.py'))
PARSE = POOL['parse_layout']


def line(row):
    return (json.dumps(row, separators=(',', ':'))+'\n').encode()


def example():
    return dict(version=1, probe='layout', platform='ipados', mode='none1', codec=264, t=45, us=320000,
                query=None, hardware=True, stage=9, status=-12911, skip=None,
                steps=[[0, 0, 1, -12911, 0, 0, 7, 0, 0]],
                layout=dict(stop=None,us=22000,hw_status=0,shared=[0,2],pool=[0,1],
                            attrs=[2,128,4096,16,1,0],a=[None,-6662,0,0,0,0],
                            b=[0,-6662,0,0,0,0],c=[0,0,2,1280,1280,16]))


class Layout(unittest.TestCase):
    def test_control_not_decode_and_no_observation_on_success(self):
        r = example()
        p, = PARSE(line(r))
        self.assertEqual(p['layout'],r['layout'])
        self.assertFalse(p['ok'] or p['decode_ok'] or p['images'] or p['frames'])
        self.assertEqual((p['expected'],p['callbacks'],p['width'],p['height']),(1,1,1280,720))
        r['layout'] = None
        with self.assertRaises(ValueError):
            PARSE(line(r))
        r.update(stage=0,status=0,steps=[[0,0,1,0,4,1,7,875704438,1]])
        self.assertTrue(PARSE(line(r))[0]['ok'])
        r['layout'] = example()['layout']
        with self.assertRaises(ValueError):
            PARSE(line(r))
        r.update(stage=16,status=0,t=0,steps=[],hardware=None,skip='snapshot',layout=None)
        self.assertFalse(PARSE(line(r))[0]['ok'])

    def test_wire_constraints_and_old_protocol(self):
        raw = line(example())
        for bad in (raw*2,raw[:-1],b' '*4096+raw,raw.replace(b'"t":45',b'"t":45,"t":45'),
                    raw.replace(b'"a":[',b'"a":null,"a":['),b'[]\n'):
            with self.assertRaises(ValueError):
                PARSE(bad)
        for field,bad in (('t',40),('us',1),('version',True),('codec',265),('probe','pool_order'),
                          ('query',[0,1]),('platform','macos'),('mode','read1'),('skip','invalid')):
            with self.assertRaises(ValueError):
                PARSE(line(dict(example(),**{field:bad})))
        r = example()
        r.update(platform='macos',t=0)
        self.assertFalse(PARSE(line(r),platform='macos')[0]['ok'])
        for version in (1,2):
            wire=b''
            for i,(mode,codec) in enumerate(POOL['ORDER']):
                r=example()
                del r['layout']
                r.update(version=version,probe='pool_order',mode=mode,codec=codec,
                         query=[0,1] if mode.startswith('read') else None)
                if version == 2:
                    r['raster']=[0]*8
                    if not i:
                        r['baseline']=[0]*8
                wire+=line(r)
            self.assertEqual(len(POOL['parse_pool_order'](wire)),8)
            with self.assertRaises(ValueError):
                PARSE(wire)

    def test_gate_and_irreversible_denials(self):
        for idx,bad in ((0,-54),(1,1),(2,2),(3,-12910),(4,1),(5,1),(6,3),(7,1),(8,1)):
            r=example()
            r['steps'][0][idx]=bad
            if idx == 3:
                r['status']=bad
            with self.assertRaises(ValueError):
                PARSE(line(r))
        for key,vals in (('hw_status',(-54,None,True)),('shared',([-54,0],[0,0],[0,3])),
                         ('pool',([-54,0],[0,2],None)),('a',([None,-54,0,0,0,0],None)),
                         ('b',([-54,None,0,0,0,0],[0,-54,0,0,0,0]))):
            for value in vals:
                r=example()
                r['layout'][key]=value
                with self.assertRaises(ValueError):
                    PARSE(line(r))
        r=example()
        r['layout'].update(stop='error',a=[None,-54,0,0,0,0],b=None,c=None)
        self.assertEqual(PARSE(line(r))[0]['layout']['stop'],'error')
        r['layout'].update(stop='budget',a=None,us=499999)
        r['us']=600000
        with self.assertRaises(ValueError):
            PARSE(line(r))
        r['layout']['us']=500000
        self.assertFalse(PARSE(line(r))[0]['ok'])

    def test_invalid_layout_domains(self):
        for field,bad in (('shared',[0,True]),('pool',[0,True]),('attrs',[]),('us',True),('stop','thermal'),
                          ('c',[0,-6662,2,1280,1280,16]),('c',[0,0,2,1279,1280,16]),('b',[True,None,0,0,0,0]),
                          ('a',[0,0,2,1280,1280,16]),('c',[0,0,3,1280,1280,16385]),('c',[0,None,0,0,0,0])):
            r=example()
            r['layout'][field]=bad
            with self.assertRaises(ValueError):
                PARSE(line(r))
        for i,bad in ((0,0),(0,True),(1,129),(1,8192),(2,15),(2,32768),(3,33),(4,2),(5,62)):
            r=example()
            r['layout']['attrs'][i]=bad
            with self.assertRaises(ValueError):
                PARSE(line(r))

    def test_build_is_explicit(self):
        build=BUILD['build']
        with patch.dict(build.__globals__, build_executable=lambda output,**k: calls.append(k)):
            calls=[]
            build(Path('.'))
            build(Path('.'),layout=True)
            self.assertNotIn('layout',calls[0])
            self.assertIs(calls[1]['layout'],True)
        for name in ('raster','pool_order','negotiation','colors','compare_software','async_decode'):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None,layout=True,**{name:True})
        for bad in (1,0,None,'true'):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None,layout=bad)

    @unittest.skipUnless(sys.platform=='darwin','requires a macOS SDK')
    def test_real_observer_with_synthetic_metadata(self):
        negotiation=(HERE/'Negotiation27.h').read_text()
        layout=(HERE/'Layout62.h').read_text()
        app=(HERE/'TbVideo27.c').read_text()
        def between(s,a,b):
            return s[s.index(a):s.index(b,s.index(a))]
        unit=(MOCK+between(app,'struct Report {','static int format_black(')
              +between(negotiation,'struct NegotiatedStep {','static bool negotiation_time(')
              +between(negotiation,'static bool negotiation_stop(struct Negotiation *n, struct Gate *gate, uint64_t start) {',
                        'static void negotiate_session(')
              +between(negotiation,'static int negotiation_step_json(', '#if TB_VIDEO_LAYOUT')
              +between(layout,'struct Layout62 {','static bool negotiate_clips(')+DRIVER)
        for forbidden in ('CVPixelBufferLockBaseAddress','CVPixelBufferGetBaseAddress','IOSurfaceGetID',
                          'VTDecompressionSessionCreate','VTDecompressionSessionDecodeFrame','socket('):
            self.assertNotIn(forbidden,unit)
        env={k:v for k,v in os.environ.items() if k!='SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'layout'
            subprocess.run(['xcrun','--sdk','macosx','clang','-x','c','-','-Wall','-Wextra','-Werror','-Os',
                            '-fsanitize=address,undefined','-fno-sanitize-recover=all',
                            '-framework','CoreFoundation','-framework','CoreVideo','-framework','VideoToolbox',
                            '-o',exe],input=unit.encode(),check=True,env=env,timeout=35)
            raw=subprocess.check_output([exe],env=env,timeout=5).splitlines(keepends=True)
        self.assertEqual(len(raw),19)
        for i,packet in enumerate(raw):
            with self.subTest(i=i):
                row,=PARSE(packet)
                self.assertFalse(row['ok'])
                d=row['layout']
                self.assertEqual(d['stop'], (None,None,'error','error','error','error','budget','thermal',
                    'attributes',None,'error','error','error','error','snapshot','deadline','attributes',
                    'error','attributes')[i])
                if i==0:
                    for k in ('shared','pool','attrs','a','b','c'):
                        self.assertEqual(d[k],example()['layout'][k])
                if i==1:
                    self.assertEqual([d[k][2] for k in ('a','b','c')],[3,3,2])
                if i==9:
                    self.assertEqual(d['attrs'],[1,0,0,0,0,1])
                self.assertLess(len(packet),700)


MOCK=r'''
#include <CoreFoundation/CoreFoundation.h>
#include <CoreVideo/CoreVideo.h>
#include <VideoToolbox/VideoToolbox.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define PLATFORM "ipados"
#define TB_VIDEO_LAYOUT 1
#define TB_VIDEO_POOL_ORDER 1
struct tb_video_run {unsigned hw,stage,codec; int32_t status;};
struct tb_hd_run {struct tb_video_run common;};
struct Gate {unsigned tick;};
static unsigned scenario, calls, creates, properties;
static uint64_t now;
static CFMutableDictionaryRef source;
static uint64_t tb_video_clock(void) { return now; }
static uint32_t tb_video_us(uint64_t start) { return (uint32_t)((now-start)/1000); }
static const char *recheck(struct Gate *g) {
    (void)g;
    if (scenario==7 && calls==2) return "thermal";
    if (scenario==14 && calls==1) return "snapshot";
    return NULL;
}
static void tb_video_fail(struct tb_video_run *r,unsigned stage,int32_t rc) {
    (void)r; (void)stage; (void)rc; assert(false);
}
static OSStatus property(VTDecompressionSessionRef s,CFStringRef key,CFAllocatorRef a,CFTypeRef *out) {
    assert(!s && !a && ++properties<=2);
    if(key==kVTDecompressionPropertyKey_PixelBufferPoolIsShared) {
        if (scenario==4) return -54;
        *out=CFRetain(kCFBooleanTrue);
    } else {
        assert(key==kVTDecompressionPropertyKey_PixelBufferPool);
        if (scenario==17) return -54;
        *out=CFRetain(source);
    }
    return 0;
}
static CVReturn create_pool(CFAllocatorRef a,CFDictionaryRef opts,CFDictionaryRef attrs,CVPixelBufferPoolRef *out) {
    assert(!a && !opts && attrs!=source && ++creates<=2);
    assert(!CFDictionaryContainsKey(attrs,CFSTR("ignored")));
    assert(CFDictionaryContainsKey(attrs,kCVPixelBufferIOSurfacePropertiesKey)==(creates==1));
    assert(CFDictionaryGetCount(attrs)==(scenario==9?3:6)+(creates==1));
    if (scenario==3) return -54;
    if (scenario!=11) *out=(CVPixelBufferPoolRef)CFRetain(attrs);
    return 0;
}
static CVReturn fake_allocate(CFAllocatorRef a,CVPixelBufferPoolRef p,CVPixelBufferRef *out) {
    assert(!a && p && ++calls<=3);
    assert((p==(CVPixelBufferPoolRef)source)==(calls==1));
    if (scenario==2) return -54;
    if (scenario==13 && calls==2) return -1234;
    if (scenario==6) now+=500000000;
    if (scenario==15) now+=10000000000ull;
    if (!scenario && calls<3) return -6662;
    *out=(CVPixelBufferRef)CFRetain(kCFBooleanTrue);
    return 0;
}
#define VTSessionCopyProperty property
#define CVPixelBufferPoolGetTypeID CFDictionaryGetTypeID
#define CVPixelBufferPoolGetPixelBufferAttributes(p) ((CFDictionaryRef)(p))
#define CVPixelBufferPoolCreate create_pool
#define CVPixelBufferPoolCreatePixelBuffer fake_allocate
#define CVPixelBufferGetTypeID CFBooleanGetTypeID
#define CVPixelBufferGetWidth(b) (scenario==10 ? 2 : 1280)
#define CVPixelBufferGetHeight(b) 720
#define CVPixelBufferIsPlanar(b) 1
#define CVPixelBufferGetPlaneCount(b) 2
#define CVPixelBufferGetPixelFormatType(b) 875704438u
#define CVPixelBufferGetWidthOfPlane(b,i) (1280u>>(i))
#define CVPixelBufferGetHeightOfPlane(b,i) (720u>>(i))
#define CVPixelBufferGetBytesPerRowOfPlane(b,i) (scenario==12 && calls==3 ? 100 : 1280)
#define CVPixelBufferGetExtendedPixels(b,a,c,d,e) (*(e)=16)
#define CVPixelBufferGetIOSurface(b) (calls<3 ? (void*)1 : NULL)
'''

DRIVER=r'''
static void put(CFStringRef key,int32_t n,bool list) {
    CFTypeRef value=CFNumberCreate(NULL,kCFNumberSInt32Type,&n);
    if(list) {
        CFArrayRef array=CFArrayCreate(NULL,&value,1,&kCFTypeArrayCallBacks);
        CFDictionarySetValue(source,key,array);
        CFRelease(array);
    } else CFDictionarySetValue(source,key,value);
    CFRelease(value);
}
int main(void) {
    // Saturate every numeric field and the entire layout scratch area. This
    // artificial formatting bound is not a measurement and is never emitted.
    _Static_assert(sizeof(((struct Report *)0)->data)==4096,"wire cap changed");
    struct Report bounds={0};
    struct Gate wide_tick={.tick=UINT32_MAX};
    struct Negotiation wide={.submitted=1,.skip="snapshot",
        .verifier.common={.hw=1,.stage=UINT32_MAX,.status=INT32_MIN},
        .steps={{.submit=INT32_MIN,.status=INT32_MIN,.flags=UINT32_MAX,.callbackFlags=UINT32_MAX,
                 .callbacks=UINT32_MAX,.image=UINT32_MAX,.timing=UINT32_MAX,.format=UINT32_MAX,.verified=UINT32_MAX}}};
    memset(wide.layout,'9',sizeof wide.layout-1);
    assert(!layout_report(&bounds,&wide,&wide_tick,UINT32_MAX));
    assert(bounds.lines==1 && bounds.size>sizeof wide.layout && bounds.size<1024);
    for (scenario=0;scenario<19;++scenario) {
        source=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
        put(kCVPixelBufferWidthKey,1280,false);
        put(kCVPixelBufferHeightKey,720,false);
        put(kCVPixelBufferPixelFormatTypeKey,scenario==8 ? 1 : 875704438,scenario!=9);
        if (scenario==9) put(CFSTR("ignored"),123,false);
        else {
            put(kCVPixelBufferBytesPerRowAlignmentKey,scenario==18 ? 77 : 128,false);
            put(kCVPixelBufferPlaneAlignmentKey,4096,false);
            put(kCVPixelBufferExtendedPixelsBottomKey,16,false);
            CFMutableDictionaryRef surface=CFDictionaryCreateMutable(NULL,0,&kCFTypeDictionaryKeyCallBacks,
                                                                      &kCFTypeDictionaryValueCallBacks);
            if (scenario==16) CFDictionarySetValue(surface,CFSTR("extra"),kCFBooleanTrue);
            CFDictionarySetValue(source,kCVPixelBufferIOSurfacePropertiesKey,surface);
            CFRelease(surface);
        }
        calls=creates=properties=0;
        now=30000000;
        struct Negotiation n={.submitted=1,.queriedHardware=true,.hardwareStatus=scenario==5 ? -54:0,
              .verifier.common={.codec=264,.hw=scenario==5 ? 0u:2u,.stage=9,.status=-12911},
              .steps={{.callbacks=1,.status=-12911,.timing=7}}};
        struct Gate gate={.tick=45};
        for(unsigned j=0;j<7;++j) {
            struct Negotiation other=n;
            switch(j) {
                case 0:other.steps[0].image=1;break;
                case 1:other.steps[0].submit=-54;break;
                case 2:other.steps[0].callbacks=2;break;
                case 3:other.steps[0].timing=3;break;
                case 4:other.steps[0].flags=1;break;
                case 5:other.steps[0].callbackFlags=2;break;
                case 6:other.verifier.common.codec=265;break;
            }
            layout_after(&other,NULL,&gate,0);
            assert(!*other.layout && !calls && !properties);
        }
        layout_after(&n,NULL,&gate,0);
        const unsigned expected[]={3,3,1,1,0,0,1,2,0,3,1,1,3,2,1,1,0,0,0};
        assert(calls==expected[scenario] && !n.layoutOverflow && *n.layout);
        if (scenario==2 || scenario==6 || scenario==14 || scenario==15) assert(!creates);
        if (scenario==3 || scenario==7 || scenario==13) assert(creates==1);
        if (scenario==5) assert(!properties);
        struct Report report={0};
        assert(!layout_report(&report,&n,&gate,tb_video_us(0)));
        assert(report.lines==1 && report.size && report.size<4096);
        assert(!layout_report(&report,&n,&gate,tb_video_us(0)));
        fwrite(report.data,1,report.size,stdout);
        CFRelease(source);
    }
}
'''

if __name__ == '__main__':
    unittest.main()
