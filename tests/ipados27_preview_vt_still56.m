// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only, fixed in-memory probes of VideoToolbox and the last verified receipt.
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#import <CoreGraphics/CoreGraphics.h>
#include <assert.h>
#include <unistd.h>
#include <zlib.h>

enum Case { Native, Tagged709, Tagged601, Untagged, Other, Soft, Unknown, InputError,
    BadFinal, BadTotal, BadInitial, BadStride, BadTime, Dropped, Duplicate, NoOutput,
    Async, BadUnlock, NoMemory, CancelInLock, CancelAfterRows, End };
static enum Case mode;
static unsigned sent, allocations, active, checks;
static BOOL gotReference;
static uint8_t pixels[VTStillBytes];
static VTDecompressionOutputHandler late;

static OSStatus hardware(VTSessionRef session, CFStringRef key, CFAllocatorRef alloc, void *out) {
    if (mode == Native) return VTSessionCopyProperty(session,key,alloc,out);
    if (mode == Unknown) return -655;
    *(CFTypeRef *)out = CFRetain(mode == Soft ? kCFBooleanFalse : kCFBooleanTrue);
    return 0;
}
static CFTypeRef attachedMatrix(CVBufferRef b,CFStringRef key,CVAttachmentMode *how) {
    if (mode == Native || sent != 60) return CVBufferCopyAttachment(b,key,how);
    if (mode == Untagged) return NULL;
    return CFRetain(mode == Tagged601 ? kCVImageBufferYCbCrMatrix_ITU_R_601_4 :
                    mode == Other ? kCVImageBufferYCbCrMatrix_ITU_R_2020 :
                                    kCVImageBufferYCbCrMatrix_ITU_R_709_2);
}
static void reference(CVPixelBufferRef b) {
    assert(b && CVPixelBufferGetWidth(b)==1280 && CVPixelBufferGetHeight(b)==720);
    CFTypeRef value=attachedMatrix(b,kCVImageBufferYCbCrMatrixKey,NULL);
    BOOL use601=value && CFEqual(value,kCVImageBufferYCbCrMatrix_ITU_R_601_4);
    if (value) CFRelease(value);
    assert(CVPixelBufferLockBaseAddress(b,kCVPixelBufferLock_ReadOnly)==0);
    const uint8_t *y=CVPixelBufferGetBaseAddressOfPlane(b,0),*uv=CVPixelBufferGetBaseAddressOfPlane(b,1);
    size_t ys=CVPixelBufferGetBytesPerRowOfPlane(b,0), uvs=CVPixelBufferGetBytesPerRowOfPlane(b,1);
    const int m[2][3][3]={{{298,0,459},{298,-55,-136},{298,541,0}},
                           {{298,0,409},{298,-100,-208},{298,516,0}}};
    for (unsigned i=0;i<640*360;i++) {
        size_t r=i/640, col=i%640, p=(r*ys+col)*2, q=r*uvs+2*col;
        int v[3]={((y[p]+y[p+1]+y[p+ys]+y[p+ys+1]+2)>>2)-16,uv[q]-128,uv[q+1]-128};
        for (int c=0;c<3;c++) {
            int z=128;
            for (int k=0;k<3;k++) z+=m[!!use601][c][k]*v[k];
            pixels[i*4+c]=(uint8_t)MIN(255,MAX(0,z/256));
        }
        pixels[i*4+3]=255;
    }
    assert(CVPixelBufferUnlockBaseAddress(b,kCVPixelBufferLock_ReadOnly)==0);
    gotReference=YES;
}
static OSStatus decode(VTDecompressionSessionRef s,CMSampleBufferRef sample,VTDecodeFrameFlags f,
                       VTDecodeInfoFlags *info,VTDecompressionOutputHandler block) {
    assert(!f);
    if (++sent != 60) return VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,f,info,block);
    if (mode==NoOutput) { late=[block copy]; return 0; }
    if (mode==InputError) return -89;
    return VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,f,info,
        ^(OSStatus rc,VTDecodeInfoFlags flags,CVImageBufferRef b,CMTime pts,CMTime duration) {
            assert(!rc && b);
            if (mode<=Unknown) reference(b);
            if (mode==Dropped) flags|=kVTDecodeInfo_FrameDropped;
            if (mode==Async) flags|=kVTDecodeInfo_Asynchronous;
            if (mode==BadTime) pts=kCMTimeInvalid;
            block(rc,flags,b,pts,duration);
            if (mode==Duplicate) block(rc,flags,b,pts,duration);
        });
}
static size_t testStride(CVPixelBufferRef b,size_t p) {
    return mode==BadStride && sent==60 && p ? 1279 : CVPixelBufferGetBytesPerRowOfPlane(b,p);
}
static CVReturn unlock(CVPixelBufferRef b,CVPixelBufferLockFlags flags) {
    assert(flags==kCVPixelBufferLock_ReadOnly);
    active=0;
    CVReturn rc=CVPixelBufferUnlockBaseAddress(b,flags);
    return mode==BadUnlock && sent==60 ? -337 : rc;
}
static void *allocate(size_t size) {
    assert(size==VTStillBytes && !allocations && sent==60);
    ++allocations; active=1;
    return mode==NoMemory ? NULL : malloc(size);
}
#define CVBufferCopyAttachment attachedMatrix
#define VTSessionCopyProperty hardware
#define VTDecompressionSessionDecodeFrameWithOutputHandler decode
#define CVPixelBufferGetBytesPerRowOfPlane testStride
#define CVPixelBufferUnlockBaseAddress unlock
#define malloc allocate
#import "PreviewVT.m"
#undef malloc

static void exercise(enum Case k) {
    mode=k;
    sent=allocations=active=checks=0;
    gotReference=NO;
    __block unsigned rows=0, stills=0;
    BOOL stopped=k==CancelInLock || k==CancelAfterRows;
    BOOL success=k<=Unknown || k==Async || k==NoMemory;
    BOOL publish=k<=Unknown && k!=Other;
    if (k==BadInitial) clips[0].all^=1;
    if (k==BadTotal) clips[1].all^=1;
    if (k==BadFinal) clips[1].crc[29]^=1;
    PreviewVTStatus outcome=RunPreviewVTStill(^BOOL {
        if (k==CancelInLock && active && ++checks==4) return NO;
        if (k==CancelAfterRows && rows==2) return NO;
        return YES;
    }, ^(unsigned i,NSString *report,BOOL ok) {
        assert(i==rows++ && i<2 && report.length);
        if(!i) assert(ok==(k!=BadInitial));
        if(i && success) assert(ok);
        if(i && k==BadInitial) assert(ok);
    }, ^(NSData *rgba,NSString *caption) {
        assert(!NSThread.isMainThread && !active && gotReference && rows==2 && publish && !stills++);
        assert(rgba.length==sizeof pixels && !memcmp(rgba.bytes,pixels,sizeof pixels));
        assert([caption hasPrefix:@"HEVC 末帧"]);
        if (k==Soft) assert([caption containsString:@"报告软解"]);
        if (k==Unknown) assert([caption containsString:@"硬解未知 -655"]);
        if (k==Untagged) assert([caption containsString:@"矩阵未标"]);
        if (k==Tagged601) assert([caption containsString:@"601"]);
        if (k==Tagged709) assert([caption containsString:@"709"]);
        printf("%s RGBA %08x\n",caption.UTF8String,(unsigned)crc32(0,rgba.bytes,(uInt)rgba.length));
    });
    if (k==BadInitial) clips[0].all^=1;
    if (k==BadTotal) clips[1].all^=1;
    if (k==BadFinal) clips[1].crc[29]^=1;
    if(late) { late(0,0,NULL,kCMTimeZero,kCMTimeZero); late=nil; }
    assert(!active && stills==publish && rows==2 && sent==60);
    assert(outcome==(stopped ? PreviewVTStopped : success ? PreviewVTOK : PreviewVTFailed));
    assert(allocations==(publish || k==NoMemory || k==BadUnlock || k==BadTotal || stopped));
    printf("case %u outcome %u stills %u allocations %u\n",k,outcome,stills,allocations);
}
int main(void) {
    alarm(35);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        for (unsigned n=0;n<End;n++) @autoreleasepool {
            assert(NSProcessInfo.processInfo.thermalState<NSProcessInfoThermalStateSerious);
            exercise(n);
        }
        exit(0);
    });
    dispatch_main();
}
