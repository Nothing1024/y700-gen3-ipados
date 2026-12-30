// SPDX-License-Identifier: BSD-2-Clause-Patent
// Public CoreVideo storage and VideoToolbox pixel transfer, no decoder session.
#include "TbPixelTransfer27.h"
#include <CoreVideo/CoreVideo.h>
#include <VideoToolbox/VideoToolbox.h>
#include <string.h>
#include <time.h>

enum { W = 1280, H = 720, YUV = kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
       RGB = kCVPixelFormatType_32BGRA, Cb = 96, Cr = 168 };
struct Control { struct TbPixelReport *report; TbPixelStop stop; void *context; };
static bool permit(struct Control *g) {
    if (!g->report->stop) g->report->stop = g->stop(g->context);
    return !g->report->stop;
}
static bool fail(struct TbPixelRow *r, enum TbPixelStage stage, int32_t code) {
    r->stage = stage;
    r->status = code;
    return false;
}

static CFDictionaryRef pool_attrs(OSType format) {
    const int32_t values[3] = {W,H,(int32_t)format};
    const void *keys[3] = {kCVPixelBufferWidthKey,kCVPixelBufferHeightKey,kCVPixelBufferPixelFormatTypeKey};
    const void *numbers[3] = {NULL};
    for (unsigned i=0; i<3; ++i) numbers[i] = CFNumberCreate(NULL, kCFNumberSInt32Type, &values[i]);
    CFDictionaryRef d = NULL;
    if (numbers[0] && numbers[1] && numbers[2])
        d = CFDictionaryCreate(NULL,keys,numbers,3,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
    for (unsigned i=0; i<3; ++i) if (numbers[i]) CFRelease(numbers[i]);
    return d;
}
static bool valid(CVPixelBufferRef p, OSType format) {
    if (CVPixelBufferGetPixelFormatType(p)!=format || CVPixelBufferGetWidth(p)!=W ||
        CVPixelBufferGetHeight(p)!=H) return false;
    if (format==RGB)
        return !CVPixelBufferIsPlanar(p) && CVPixelBufferGetPlaneCount(p)==0 &&
            CVPixelBufferGetBytesPerRow(p)>=4*W && CVPixelBufferGetBytesPerRow(p)<=16384;
    if (!CVPixelBufferIsPlanar(p) || CVPixelBufferGetPlaneCount(p)!=2) return false;
    for (unsigned i=0; i<2; ++i)
        if (CVPixelBufferGetWidthOfPlane(p,i)!=(W>>i) || CVPixelBufferGetHeightOfPlane(p,i)!=(H>>i) ||
            CVPixelBufferGetBytesPerRowOfPlane(p,i)<W || CVPixelBufferGetBytesPerRowOfPlane(p,i)>16384)
            return false;
    return true;
}

// Every legal video-range luma code occurs on each row. Constant asymmetric
// chroma avoids dependence on upsampling filters but detects a U/V swap.
static uint8_t luma(unsigned x, unsigned y) { return (uint8_t)(16 + (x + y*37) % 220); }
static uint8_t channel(double v) { return v<=0 ? 0 : v>=255 ? 255 : (uint8_t)(v+.5); }
static void reference(uint8_t lut[220][4]) {
    const double b=(Cb-128)*255./224., r=(Cr-128)*255./224.;
    const double kr=.2126, kb=.0722, kg=1.-kr-kb;
    for (unsigned i=0; i<220; ++i) {
        double y=i*255./219.;
        lut[i][0]=channel(y + 2.*(1.-kb)*b);
        lut[i][1]=channel(y - 2.*kb*(1.-kb)/kg*b - 2.*kr*(1.-kr)/kg*r);
        lut[i][2]=channel(y + 2.*(1.-kr)*r);
        lut[i][3]=255;
    }
}
static void compare(struct TbPixelRow *r, unsigned a, unsigned b, unsigned tolerance) {
    unsigned d=a>=b ? a-b : b-a;
    ++r->checked;
    r->changed += d!=0;
    r->errors += d>tolerance;
    if (r->maxError<d) r->maxError=d;
}

// Address access is confined to a successful lock. Never read unknown pool
// contents, uninitialised destination bytes or any row padding.
static bool pixels(CVPixelBufferRef p, OSType format, bool source, bool read,
                   struct TbPixelRow *r, struct Control *g) {
    if (!valid(p,format)) return fail(r, source ? TbSourceLayout : TbDestinationLayout, 0);
    CVPixelBufferLockFlags flags=read ? kCVPixelBufferLock_ReadOnly : 0;
    CVReturn rc=CVPixelBufferLockBaseAddress(p,flags);
    if (rc) return fail(r,source ? TbSourceLock : read ? TbReadLock : TbDestinationLock,rc);
    bool ok=valid(p,format), unchanged=true;
    uint8_t lut[220][4];
    if (read && format==RGB) reference(lut);
    for (unsigned i=0; ok && i<(format==RGB ? 1u : 2u); ++i) {
        uint8_t *base=format==RGB ? CVPixelBufferGetBaseAddress(p) : CVPixelBufferGetBaseAddressOfPlane(p,i);
        size_t stride=format==RGB ? CVPixelBufferGetBytesPerRow(p) : CVPixelBufferGetBytesPerRowOfPlane(p,i);
        if (!base || stride<(format==RGB ? W*4 : W) || stride>16384) { ok=false; break; }
        for (unsigned y=0; y<(H>>i); ++y) {
            if (!(y%128) && !permit(g)) { ok=false; break; }
            uint8_t *row=base+y*stride;
            if (!read && !source) { memset(row,0,format==RGB ? W*4 : W); continue; }
            for (unsigned x=0; x<W; ++x) {
                if (format==RGB) {
                    const uint8_t *ref=lut[luma(x,y)-16];
                    for (unsigned j=0; j<4; ++j) compare(r,row[4*x+j],ref[j],j==3 ? 0 : 1);
                } else {
                    uint8_t v=i ? (x&1 ? Cr : Cb) : luma(x,y);
                    if (!read) row[x]=v;
                    else if (source) unchanged &= row[x]==v;
                    else compare(r,row[x],v,0);
                }
            }
        }
    }
    rc=CVPixelBufferUnlockBaseAddress(p,flags);
    if (rc) return fail(r,source ? TbSourceUnlock : read ? TbReadUnlock : TbDestinationUnlock,rc);
    if (!ok) return fail(r,source ? TbSourceLayout : TbDestinationLayout,0);
    return unchanged || fail(r,TbSourceChanged,0);
}

static void run(enum TbPixelCase mode, struct TbPixelRow *r, struct Control *g) {
    const OSType fmt=(mode==TbPlainBGRA || mode==TbPoolBGRA || mode==TbTransferBGRA) ? RGB : YUV;
    CVPixelBufferPoolRef pool=NULL;
    CVPixelBufferRef src=NULL, dst=NULL;
    VTPixelTransferSessionRef s=NULL;
    OSStatus rc=0;
    if (mode==TbPool420 || mode==TbPoolBGRA) {
        CFDictionaryRef attrs=pool_attrs(fmt);
        if (!attrs) { fail(r,TbProperties,0); goto done; }
        rc=CVPixelBufferPoolCreate(NULL,NULL,attrs,&pool);
        CFRelease(attrs);
        if (rc || !pool) { fail(r,TbPool,rc); goto done; }
        if (!permit(g)) goto done;
        rc=CVPixelBufferPoolCreatePixelBuffer(NULL,pool,&dst);
    } else rc=CVPixelBufferCreate(NULL,W,H,fmt,NULL,&dst);
    if (rc || !dst || CFGetTypeID(dst)!=CVPixelBufferGetTypeID()) { fail(r,TbAllocate,rc); goto done; }
    if (!permit(g)) goto done;
    r->destination=true;
    r->dstSurface=CVPixelBufferGetIOSurface(dst)!=NULL;
    if (!valid(dst,fmt)) { fail(r,TbLayout,0); goto done; }
    if (mode<TbTransfer420) { r->stage=TbDone; goto done; }
    if (!permit(g)) goto done;
    rc=CVPixelBufferCreate(NULL,W,H,YUV,NULL,&src);
    if (rc || !src || src==dst || CFGetTypeID(src)!=CVPixelBufferGetTypeID()) { fail(r,TbSource,rc); goto done; }
    if (!permit(g)) goto done;
    r->source=true;
    r->srcSurface=CVPixelBufferGetIOSurface(src)!=NULL;
    if (!pixels(src,YUV,true,false,r,g) || !permit(g)) goto done;
    CVBufferSetAttachment(src,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2,
                          kCVAttachmentMode_ShouldPropagate);
    CFTypeRef tag=CVBufferCopyAttachment(src,kCVImageBufferYCbCrMatrixKey,NULL);
    bool tagged=tag && CFEqual(tag,kCVImageBufferYCbCrMatrix_ITU_R_709_2);
    if (tag) CFRelease(tag);
    if (!tagged) { fail(r,TbMatrix,0); goto done; }
    if (!permit(g) || !pixels(dst,fmt,false,false,r,g) || !permit(g)) goto done;
    rc=VTPixelTransferSessionCreate(NULL,&s);
    if (rc || !s) { fail(r,TbSession,rc); goto done; }
    if (!permit(g)) goto done;
    rc=VTPixelTransferSessionTransferImage(s,src,dst);
    if (rc) { fail(r,TbTransfer,rc); goto done; }
    if (!permit(g) || !pixels(dst,fmt,false,true,r,g) || !permit(g) || !pixels(src,YUV,true,true,r,g)) goto done;
    r->stage=r->errors || r->checked!=(fmt==RGB ? 4*W*H : W*H*3/2) ? TbCompare : TbDone;
done:
    if (s) { VTPixelTransferSessionInvalidate(s); CFRelease(s); }
    if (src) CVPixelBufferRelease(src);
    if (dst) CVPixelBufferRelease(dst);
    if (pool) CVPixelBufferPoolRelease(pool);
}
bool tb_pixel_transfer27(struct TbPixelReport *out, TbPixelStop stop, void *context) {
    if (!out) return false;
    *out=(struct TbPixelReport){0};
    if (!stop) return false;
    bool all=true;
    struct Control g={out,stop,context};
    for (unsigned i=0; i<TbPixelCases; ++i) {
        if (!permit(&g)) return false;
        uint64_t begin=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        struct TbPixelRow *r=&out->rows[i];
        run((enum TbPixelCase)i,r,&g);
        if (!permit(&g)) {
            *r=(struct TbPixelRow){.stage=TbStopped};
            return false;
        }
        if (r->stage!=TbDone && r->stage!=TbCompare)
            r->checked=r->changed=r->maxError=r->errors=0;
        r->elapsed_us=(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-begin)/1000;
        all &= r->stage==TbDone;
    }
    return all;
}
