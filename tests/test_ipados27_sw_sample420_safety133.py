# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real 420v wrapper with one fixed padded frame and scripted stops."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess
import sys
import unittest

WORKER = Path(__file__).resolve().parents[1]/'tools/tb321fu-swdecode27'

HARNESS = r'''
#include <CoreVideo/CoreVideo.h>
#include <CoreMedia/CoreMedia.h>
#include <arm_neon.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

enum { W=1920, H=1080, Frames=30, Active=3110400, YStride=W+7, UStride=W/2+2, VStride=W/2+11 };
typedef struct { unsigned pts; uint8_t *data[3]; int linesize[3]; } AVFrame;
static uint8_t y[H*YStride], u[H/2*UStride], v[H/2*VStride];
static AVFrame src={0,{y,u,v},{YStride,UStride,VStride}};
struct Gate { int active; };
struct Result {
    unsigned frames, buf_frames, buf_crc, crc;
    uint64_t start, last_ns;
    unsigned frame_end_us[Frames], buf_end_us[Frames];
};
static struct { unsigned crc[Frames]; } clips[2];
static int mode, stops, calls, freed, unlocked, unrefs, locks;
static const char *reason;
static uint8_t *allocation;
static const char *gate110(const struct Gate *g, uint64_t end, struct Result *r) {
    assert(g->active && end==1500);
    r->last_ns+=1000;
    if (++calls==stops) return reason;
    return NULL;
}
static bool input110(AVFrame *f,unsigned n) { return f==&src && n==0; }
static void av_frame_unref(AVFrame *f) { assert(f==&src); ++unrefs; }
static void *get_store(size_t bytes) {
    assert(!allocation);
    if (mode==1) return NULL;
    allocation=malloc(bytes);
    assert(allocation);
    return allocation;
}
static void put_store(void *p) {
    if (!p) return;
    assert(p==allocation && !freed && locks==unlocked);
    ++freed;
    free(p);
    allocation=NULL;
}
static CVReturn lock_image(CVPixelBufferRef image,CVPixelBufferLockFlags flags) {
    assert(flags==kCVPixelBufferLock_ReadOnly);
    if (mode==2) return kCVReturnError;
    CVReturn status=CVPixelBufferLockBaseAddress(image,flags);
    if (!status) ++locks;
    return status;
}
static CVReturn unlock_image(CVPixelBufferRef image,CVPixelBufferLockFlags flags) {
    assert(flags==kCVPixelBufferLock_ReadOnly && ++unlocked==locks);
    CVReturn status=CVPixelBufferUnlockBaseAddress(image,flags);
    if (mode==3) return kCVReturnError;
    return status;
}
static void tag(CVPixelBufferRef b, CFStringRef key, CFTypeRef value, CVAttachmentMode propagation) {
    if (mode==4 && CFEqual(key,kCVImageBufferTransferFunctionKey)) return;
    if (mode==5 && CFEqual(key,kCVImageBufferYCbCrMatrixKey)) value=kCVImageBufferYCbCrMatrix_ITU_R_601_4;
    CVBufferSetAttachment(b,key,value,propagation);
}
static size_t width(CVPixelBufferRef b,size_t p) {
    return CVPixelBufferGetWidthOfPlane(b,p)+(mode==6 && p==1);
}
static unsigned char *plane(CVPixelBufferRef b,size_t p) {
    unsigned char *ptr=CVPixelBufferGetBaseAddressOfPlane(b,p);
    return (mode==7 && p==1) ? NULL : ptr;
}
static OSStatus pack(CFAllocatorRef a,CVImageBufferRef b,CMVideoFormatDescriptionRef d,
                     const CMSampleTimingInfo *in,CMSampleBufferRef *out) {
    if (mode==8) return -1;
    CMSampleTimingInfo t=*in;
    if (mode==9) t.presentationTimeStamp=CMTimeMake(1,30);
    if (mode==10) t.duration=CMTimeMake(1,60);
    return CMSampleBufferCreateReadyWithImageBuffer(a,b,d,&t,out);
}
#define malloc get_store
#define free put_store
#define CVBufferSetAttachment tag
#define CVPixelBufferGetWidthOfPlane width
#define CVPixelBufferGetBaseAddressOfPlane plane
#define CVPixelBufferLockBaseAddress lock_image
#define CVPixelBufferUnlockBaseAddress unlock_image
#define CMSampleBufferCreateReadyWithImageBuffer pack
#include "Sample420133.h"
#undef malloc
#undef free

static unsigned expected(void) {
    unsigned char row[W];
    uLong crc=0;
    memset(y,17,sizeof y); memset(u,92,sizeof u); memset(v,148,sizeof v);
    for (unsigned j=0;j<H;++j) {
        for (unsigned x=0;x<W;++x) row[x]=y[j*YStride+x]=(x+3*j+11)%219+16;
        crc=crc32(crc,row,W);
    }
    for (unsigned j=0;j<H/2;++j) {
        for (unsigned x=0;x<W/2;++x) {
            row[x*2]=u[j*UStride+x]=(7*x+5*j+29)%224+16;
            row[x*2+1]=v[j*VStride+x]=(2*x+7*j+13)%224+16;
        }
        crc=crc32(crc,row,W);
    }
    return (unsigned)crc;
}

static int one(int fault,int stop,const char *want) {
    const struct Gate gate={1};
    struct Result r={.frames=1,.start=1000,.last_ns=5000,.frame_end_us={4}};
    mode=fault; calls=locks=unlocked=freed=unrefs=0;
    stops=stop; reason=want; src.pts=fault==11;
    r.crc=clips[0].crc[0]=expected();
    if (fault==12) r.crc^=1;
    if (fault==13) y[H*YStride-8]^=1;
    if (fault==14) u[(H/2-1)*UStride+W/2-1]^=1;
    if (fault==15) v[0]^=1;
    if (fault==16) r.frame_end_us[0]=1000000;
    const char *got=sample420_133(&src,0,&gate,1500,&r);
    assert(!allocation && locks==unlocked && unrefs==1);
    assert(freed==(fault!=1 && fault!=11 && stop!=1));
    if (want) {
        assert(got && !strcmp(got,want));
        assert(!r.buf_frames && !r.buf_crc && !r.buf_end_us[0]);
    } else {
        assert(!got && locks==1 && r.buf_frames==1 && r.buf_crc==r.crc &&
               r.buf_end_us[0]>r.frame_end_us[0]);
    }
    if (stop) assert(calls==stop);
    return calls;
}

int main(void) {
    const int total=one(0,0,NULL);
    assert(total>=27);
    const char *failures[]={"timeout","snapshot","thermal","transport"};
    for (int k=1;k<=total;++k)
        for(unsigned j=0;j<4;++j) one(0,k,failures[j]);
    for (int k=1;k<=16;++k) one(k,0,k==16 ? "transport":"sbuf");
    unsigned char *area=malloc(Bytes133);
    assert(area);
    memset(area,0xa5,Bytes133);
    unsigned positions[]={0,Fence133-1,Fence133+Luma133,2*Fence133+Luma133-1,
                          Bytes133-Fence133,Bytes133-1};
    for (unsigned j=0;j<6;++j) {
        area[positions[j]]^=1;
        assert(!guards133(area));
        area[positions[j]]^=1;
        assert(guards133(area));
    }
    free(area);
    printf("%d gates, 16 faults, 6 guard endpoints\n", total);
}
'''


@unittest.skipUnless(sys.platform=='darwin' and os.uname().machine=='arm64', 'Requires Apple silicon')
class Sample420Safety(unittest.TestCase):
    def test_padded_planes_and_each_stop(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'fixture.c'
            source.write_text(HARNESS)
            outputs = []
            for flags in (['-O2'], ['-Os','-fsanitize=address,undefined','-fno-sanitize-recover=all']):
                with self.subTest(flags=flags):
                    exe = root/'test'
                    subprocess.run(['xcrun','--sdk','macosx','clang','-std=c17','-Wall','-Wextra','-Werror',
                                    *flags,'-I',WORKER,source,'-framework','CoreFoundation','-framework','CoreVideo',
                                    '-framework','CoreMedia','-lz','-o',exe],check=True,timeout=25)
                    result = subprocess.run([exe],capture_output=True,cwd=root,timeout=20)
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertRegex(result.stdout,rb'^\d+ gates, 16 faults, 6 guard endpoints\n$')
                    outputs.append(result.stdout)
            self.assertEqual(outputs[0],outputs[1])


if __name__ == '__main__':
    unittest.main()
