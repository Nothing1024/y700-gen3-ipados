// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host-only deterministic faults in this test translation unit.
#include <CoreVideo/CoreVideo.h>
#include <VideoToolbox/VideoToolbox.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "TbPixelTransfer27.h"
#include "../tb321fu-gpu27/Thermal27.h"

enum Event { BadDirect, BadPool, BadStride, SessionError, TransferError, WriteNothing, BadLastUV,
             BadSource, BadRGB, BadAlpha, UnlockError, Good, Missing, Thermal, MidThermal, MidSnapshot, Timeout, Fresh,
             NoCRC, Changed, Drift, Reverse, NoCooling, LateReady, MidLock, Speed, Critical, Battery, GPU,
             Attributes, NewPool, NullDirect, NullSource, BadSourceLayout, SourceLock, SourceUnlock,
             BadDestinationLayout, WriteLock, WriteUnlock, Matrix, NullSession, ReadLock,
             StopAfterFive, StopBeforeFirst, ShortSnapshot, TimedStart, End };
static enum Event event;
static unsigned direct,pooled,sessionCalls,transferCalls,inLock,unlocked,locked,attempts;
static uint64_t clockNs;
static CVReturn create(CFAllocatorRef a, size_t w,size_t h,OSType fmt,CFDictionaryRef attrs,CVPixelBufferRef *out) {
    assert(!a && w==1280 && h==720 && !attrs);
    if (++direct==1 && event==BadDirect) return kCVReturnAllocationFailed;
    if ((direct==1 && event==NullDirect) || (direct==4 && event==NullSource)) return 0;
    return CVPixelBufferCreate(a,w,h,fmt,attrs,out);
}
static CFDictionaryRef testProperties(CFAllocatorRef a,const void **keys,const void **values,CFIndex count,
                         const CFDictionaryKeyCallBacks *k,const CFDictionaryValueCallBacks *v) {
    if (++attempts==1 && event==Attributes) return NULL;
    return CFDictionaryCreate(a,keys,values,count,k,v);
}
static CVReturn testPool(CFAllocatorRef a,CFDictionaryRef options,CFDictionaryRef attrs,CVPixelBufferPoolRef *pool) {
    assert(!options && CFDictionaryGetCount(attrs)==3);
    assert(CFDictionaryContainsKey(attrs,kCVPixelBufferWidthKey));
    assert(CFDictionaryContainsKey(attrs,kCVPixelBufferHeightKey));
    assert(CFDictionaryContainsKey(attrs,kCVPixelBufferPixelFormatTypeKey));
    assert(!CFDictionaryContainsKey(attrs,kCVPixelBufferIOSurfacePropertiesKey));
    if (attempts==1 && event==NewPool) return kCVReturnAllocationFailed;
    return CVPixelBufferPoolCreate(a,options,attrs,pool);
}
static CVReturn fromPool(CFAllocatorRef a,CVPixelBufferPoolRef pool,CVPixelBufferRef *p) {
    if (++pooled==1 && event==BadPool) return kCVReturnAllocationFailed;
    return CVPixelBufferPoolCreatePixelBuffer(a,pool,p);
}
static size_t bytesPerPlane(CVPixelBufferRef p,size_t i) {
    if (direct==1 && !pooled && event==BadStride && i==1) return 1279;
    if (direct==4 && !inLock && i==1 &&
        ((!locked && event==BadSourceLayout) || (locked==1 && event==BadDestinationLayout))) return 1279;
    return CVPixelBufferGetBytesPerRowOfPlane(p,i);
}
static CFTypeRef testMatrix(CVBufferRef b,CFStringRef k,CVAttachmentMode *m) {
    if (event==Matrix && direct==4) return NULL;
    return CVBufferCopyAttachment(b,k,m);
}
static OSStatus setup(CFAllocatorRef a,VTPixelTransferSessionRef *s) {
    if (++sessionCalls==1 && event==SessionError) return kVTPixelTransferNotSupportedErr;
    if (sessionCalls==1 && event==NullSession) return 0;
    return VTPixelTransferSessionCreate(a,s);
}
static CVReturn testLock(CVPixelBufferRef p,CVPixelBufferLockFlags f) {
    assert(!inLock);
    if (direct==4 && ((!locked && event==SourceLock) || (locked==1 && event==WriteLock) ||
                      (locked==2 && event==ReadLock))) return kCVReturnError;
    CVReturn rc=CVPixelBufferLockBaseAddress(p,f);
    if (!rc) { ++inLock; ++locked; }
    return rc;
}
static CVReturn testUnlock(CVPixelBufferRef p,CVPixelBufferLockFlags f) {
    assert(inLock==1);
    ++unlocked; --inLock;
    CVReturn rc=CVPixelBufferUnlockBaseAddress(p,f);
    if (event==UnlockError && transferCalls==1 && unlocked==3) return kCVReturnError;
    if ((event==SourceUnlock && unlocked==1) || (event==WriteUnlock && unlocked==2)) return kCVReturnError;
    return rc;
}
static OSStatus transfer(VTPixelTransferSessionRef s,CVPixelBufferRef src,CVPixelBufferRef dst) {
    assert(src && dst && src!=dst && !inLock);
    assert(CVPixelBufferGetPixelFormatType(src)==kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
    if (++transferCalls==1 && event==TransferError) return kVTPixelTransferNotSupportedErr;
    if (transferCalls==1 && event==WriteNothing) return 0;
    OSStatus rc=VTPixelTransferSessionTransferImage(s,src,dst);
    assert(!rc);
    if (event==Timeout) clockNs+=1010000000;
    if (transferCalls==1 && (event==BadLastUV || event==BadSource)) {
        CVPixelBufferRef p=event==BadSource?src:dst;
        assert(!CVPixelBufferLockBaseAddress(p,0));
        uint8_t *b=CVPixelBufferGetBaseAddressOfPlane(p,1);
        b[359*CVPixelBufferGetBytesPerRowOfPlane(p,1)+1279]^=1;
        assert(!CVPixelBufferUnlockBaseAddress(p,0));
    }
    if (transferCalls==2 && (event==BadAlpha || event==BadRGB)) {
        assert(!CVPixelBufferLockBaseAddress(dst,0));
        uint8_t *b=CVPixelBufferGetBaseAddress(dst);
        b[719*CVPixelBufferGetBytesPerRow(dst)+1279*4+(event==BadAlpha ? 3 : 2)]^=event==BadAlpha ? 1 : 128;
        assert(!CVPixelBufferUnlockBaseAddress(dst,0));
    }
    return rc;
}
#define CVPixelBufferCreate create
#define CFDictionaryCreate testProperties
#define CVBufferCopyAttachment testMatrix
#define CVPixelBufferPoolCreate testPool
#define CVPixelBufferPoolCreatePixelBuffer fromPool
#define CVPixelBufferGetBytesPerRowOfPlane bytesPerPlane
#define VTPixelTransferSessionCreate setup
#define CVPixelBufferLockBaseAddress testLock
#define CVPixelBufferUnlockBaseAddress testUnlock
#define VTPixelTransferSessionTransferImage transfer
static unsigned packets,published;
static uint64_t tick(void) {
    clockNs+=5000;
    return clockNs;
}
static unsigned launchSecond;
static unsigned waitWarm(unsigned s) {
    assert(s==1 || s==35);
    if (event==TimedStart) clockNs+=(uint64_t)s*1000000000ull;
    else if (s==1) clockNs+=1000000000ull;
    return 0;
}
static int wait250(unsigned us) { assert(us==250000); clockNs+=250000000; return 0; }

static int readSynthetic(const char *key,void *dest,size_t *size,void *value,size_t length) {
    assert(!strcmp(key,"kern.tb321fu.snapshot27") && *size==768 && !value && !length);
    ++packets;
    if (event==Missing) return -1;
    if (event==StopAfterFive && transferCalls==2) return -1;
    if (event==StopBeforeFirst && packets==3) return -1;
    if (event==ShortSnapshot && direct) { *size=767; return 0; }
    bool hot=event==Thermal || event==NoCooling || event==Speed || event==Critical ||
             event==Battery || event==GPU;
    unsigned t=packets==1 ? (hot?50:40) : (hot?55:45);
    // The original fixed 35s wait is measured from process start. Model the
    // distinct boot clock even when the task starts near the 30s publication.
    if (event==TimedStart) {
        unsigned observed=launchSecond+(unsigned)(clockNs/1000000000ull);
        t=observed/5*5;
        if (!t) return -1;
    }
    if (event==MidSnapshot && pooled==2) return -1;
    if (event==MidLock && inLock) return -1;
    if (transferCalls && (event==Fresh || event==MidThermal || event==Drift)) t=50;
    if (event==Reverse && direct>=2) t=40;
    if (event==LateReady && packets==2) clockNs+=27000000000ull;
    uint32_t (*w)[64]=dest;
    memset(dest,0,*size);
    memcpy(w[0],"TBG2SUM4",8);
    memcpy(w[1],"TBG2AUX5",8);
    memcpy(w[2],"TBG2RAD1",8);
    w[0][5]=t/5;
    w[0][34]=7;
    w[0][35]=(event==Thermal || (event==MidThermal && transferCalls)) ? 80000 : 57000;
    w[0][36]=event==GPU ? 80000 : 46500;
    w[0][37]=event==Battery ? 43000 : 29000;
    w[1][48]=2; w[1][49]=t*10; w[1][50]=event==NoCooling;
    w[1][51]=event==Critical; w[1][52]=event==Speed ? 99 : 100;
    if (event==Changed && pooled) ++w[2][24];
    for (unsigned i=0;i<3;++i) {
        w[i][2]=t;
        w[i][3]=t*1000+((event==Drift && t==50)?2001:0);
        if (i) w[i][62]=w[0][63];
        w[i][63]=(uint32_t)crc32(0,(const Bytef *)w[i],252);
    }
    if (event==NoCRC) w[2][63]^=1;
    return 0;
}
static bool publish(const char *line,size_t length) {
    assert(!published++ && !inLock && length==strlen(line) && length<4096 && line[length-1]=='\n');
    assert(fwrite(line,1,length,stdout)==length);
    return true;
}
// Only the adapters for the external clock, snapshot and transport are
// replaced. No real sysctl call, network setup or iOS execution.
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define PLATFORM "ipados"
#define sysctlbyname readSynthetic
#define usleep wait250
#define sleep waitWarm
#define clock_gettime_nsec_np(clock) tick()
#include "TbPixelTransfer27.c"
#include "TransferProbe27.h"

int main(void) {
    alarm(10);
    for (event=0;event<TimedStart;++event) {
        direct=pooled=sessionCalls=transferCalls=inLock=unlocked=locked=attempts=packets=published=0;
        clockNs=0;
        int rc=transfer_probe();
        assert(published==1 && !inLock && unlocked==locked);
        assert(rc==(event==Good || event==Fresh ? 0 : 1));
        if(event>=Missing && event<=GPU && event!=Fresh && event!=MidThermal && event!=MidSnapshot &&
           event!=Timeout && event!=Changed && event!=Drift && event!=Reverse && event!=MidLock)
            assert(!direct && !pooled && !transferCalls);
    }

    event=TimedStart;
    static const unsigned launches[]={0, 12, 25, 29, 30, 34, 36, 40, 44, 45, 49, 50, 54, 55, 60};
    for (unsigned i=0;i<sizeof launches/sizeof launches[0];++i) {
        launchSecond=launches[i];
        direct=pooled=sessionCalls=transferCalls=inLock=unlocked=locked=attempts=packets=published=0;
        clockNs=0;
        int rc=transfer_probe();
        assert(published==1 && !inLock && unlocked==locked && clockNs<63000000000ull);
        if (rc) assert(!direct && !pooled && !transferCalls);
    }
}
