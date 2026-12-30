// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone foreground use of the same fixed images and reference checker.
#pragma once
#define TB_APP_IMAGE_EAGER 1
#include "AppImage69.h"
#include <math.h>

enum ImageMode { ImageWebP, ImageHEIC, ImageEager, ImageRGB };
typedef struct {
    struct AppImage69 check;
    unsigned w, h;
    bool reference, measured;
    uint8_t expected[App69Max], storage[App69Max + 2 * App69Guard], difference[App69Max];
    bool rgbOnly, calibrated;
    unsigned copy_us;
} ImageReceipt;
typedef bool (^ImageAllowed)(void);

static bool imageWithin(uint64_t start, uint64_t now)
{
    return now >= start && now - start < 6000000000ull;
}

// Compute reference pixels from the original uncompressed patterns. Neither
// the reference nor the difference can ever be used as the draw destination.
static bool imageReference(ImageReceipt *out, enum AppImage69Kind kind)
{
    static const uint8_t colors[8][4] = {
        {3,129,255,255}, {183,96,51,170}, {240,36,195,85}, {0,0,0,0},
        {132,228,12,170}, {72,12,201,255}, {9,207,111,85}, {255,204,27,255}
    };
    static const uint8_t brightness[] = {45,186,72,210,133,55,160,102};
    uint8_t tiles[8][4];
    for (unsigned i=0; i<8; ++i) {
        if (kind==App69WebP) {
            for (unsigned c=0; c<3; ++c) tiles[i][c] = colors[i][c]*colors[i][3]/255;
            tiles[i][3] = colors[i][3];
        } else {
            double y=(brightness[i]-16)*255./219.;
            double red=y+1.5748*8.*255./224., blue=y-1.8556*12.*255./224.;
            tiles[i][0]=(uint8_t)lround(red);
            tiles[i][1]=(uint8_t)lround((y-.2126*red-.0722*blue)/.7152);
            tiles[i][2]=(uint8_t)lround(blue);
            tiles[i][3]=255;
        }
    }
    const unsigned tile=kind==App69WebP?8:32;
    out->w=tile*4;
    out->h=tile*2;
    for (unsigned y=0; y<out->h; ++y)
        for (unsigned x=0; x<out->w; ++x)
            memcpy(out->expected+4*(y*out->w+x),tiles[(y/tile)*4+x/tile],4);
    struct AppImage69 reference={0};
    app69_check_pixels(kind,out->expected,&reference);
    return reference.checked==out->w*out->h && !reference.changed;
}

static void imageDifference(ImageReceipt *out)
{
    for (unsigned i=0; i<out->w*out->h; ++i) {
        const uint8_t *a=out->storage+App69Guard+i*4, *b=out->expected+i*4;
        uint8_t *d=out->difference+i*4;
        int gap=0;
        for (unsigned c=0; c<3; ++c) {
            int delta=abs((int)a[c]-b[c]);
            if (delta>gap) gap=delta;
        }
        uint8_t value=gap>7?255:(uint8_t)(gap*32);
        bool alpha=!out->rgbOnly && a[3]!=b[3];
        d[0]=d[2]=alpha?255:value;
        d[1]=alpha?0:value;
        d[3]=255;
    }
}

static void imageDraw(CGContextRef ctx, CGImageRef image, unsigned w, unsigned h)
{
    CGContextDrawImage(ctx,CGRectMake(0,0,w,h),image);
}

// The independent calibration below covers only this RGBX interpretation.
static bool imageRGBX(CGImageRef image, unsigned w, unsigned h)
{
    if (!image || CGImageIsMask(image) || CGImageGetDecode(image) ||
        CGImageGetWidth(image)!=w || CGImageGetHeight(image)!=h ||
        CGImageGetBitsPerComponent(image)!=8 || CGImageGetBitsPerPixel(image)!=32 ||
        CGImageGetBytesPerRow(image)!=w*4 ||
        CGImageGetBitmapInfo(image)!=(kCGImageByteOrderDefault|kCGImageAlphaNoneSkipLast))
        return false;
    CGColorSpaceRef space=CGImageGetColorSpace(image);
    CFStringRef name=space?CGColorSpaceGetName(space):NULL;
    return name && CFEqual(name,kCGColorSpaceSRGB) &&
           CGColorSpaceGetModel(space)==kCGColorSpaceModelRGB &&
           CGColorSpaceGetNumberOfComponents(space)==3;
}

// Uncompressed local color swatches only. Verify the provider byte mapping
// and ignored X before touching the HEIC, under the same cancellation gate.
static bool imageCalibrate(ImageAllowed allowed)
{
    static const uint8_t known[]={
        197,13,91,0,  71,201,94,1,   3,83,139,127, 255,64,0,255,
        197,13,91,99, 71,201,94,230, 3,83,139,0,   255,64,0,63
    };
    _Alignas(16) uint8_t storage[sizeof known+2*App69Guard];
    uint8_t *rgba=storage+App69Guard;
    memset(storage,0x5a,sizeof storage);
    CFDataRef data=NULL, copy=NULL;
    CGDataProviderRef provider=NULL;
    CGColorSpaceRef space=NULL;
    CGImageRef image=NULL;
    CGContextRef ctx=NULL;
    bool ok=false;
    if (!allowed()) return false;
    data=CFDataCreateWithBytesNoCopy(NULL,known,sizeof known,kCFAllocatorNull);
    if (!data || !allowed()) goto done;
    provider=CGDataProviderCreateWithCFData(data);
    if (!provider || !allowed()) goto done;
    space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!space || !allowed()) goto done;
    image=CGImageCreate(8,1,8,32,32,space,kCGImageByteOrderDefault|kCGImageAlphaNoneSkipLast,
                        provider,NULL,false,kCGRenderingIntentDefault);
    if (!allowed() || !imageRGBX(image,8,1) || !allowed()) goto done;
    CGDataProviderRef source=CGImageGetDataProvider(image);
    if (!source || !allowed()) goto done;
    copy=CGDataProviderCopyData(source);
    if (!copy || !allowed() || CFDataGetLength(copy)!=sizeof known ||
        !CFDataGetBytePtr(copy) || memcmp(CFDataGetBytePtr(copy),known,sizeof known)) goto done;
    if (!allowed()) goto done;
    ctx=CGBitmapContextCreate(rgba,8,1,8,32,space,kCGImageAlphaPremultipliedLast|kCGImageByteOrder32Big);
    if (!ctx || !allowed()) goto done;
    CGContextSetBlendMode(ctx,kCGBlendModeCopy);
    CGContextSetInterpolationQuality(ctx,kCGInterpolationNone);
    if (!allowed()) goto done;
    imageDraw(ctx,image,8,1);
    CGContextRelease(ctx);
    ctx=NULL;
    if (!allowed()) goto done;
    for (unsigned i=0; i<App69Guard; ++i)
        if (storage[i]!=0x5a || rgba[sizeof known+i]!=0x5a) goto done;
    for (unsigned i=0; i<sizeof known; i+=4)
        if (memcmp(known+i,rgba+i,3) || rgba[i+3]!=255) goto done;
    ok=true;
done:
    if (ctx) CGContextRelease(ctx);
    if (image) CGImageRelease(image);
    if (space) CGColorSpaceRelease(space);
    if (provider) CGDataProviderRelease(provider);
    if (copy) CFRelease(copy);
    if (data) CFRelease(data);
    return ok && allowed();
}

// This one fixture has no alpha. Do not read X, use it in any metric, infer a
// different layout, or draw the source image on a failed or missing copy.
static void imageReadRGB(ImageReceipt *out, CGImageSourceRef src, CGImageRef image,
                         uint64_t start, ImageAllowed allowed)
{
    struct AppImage69 *r=&out->check;
    r->stage="rgbLayout";
    if (!allowed() || !imageRGBX(image,128,64) || !allowed()) return;
    r->stage="provider";
    CGDataProviderRef provider=CGImageGetDataProvider(image);
    if (!provider || !allowed()) return;
    r->stage="copy";
    uint64_t before=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (!imageWithin(start,before)) { r->stage="stopped"; return; }
    CFDataRef copy=CGDataProviderCopyData(provider);
    uint64_t after=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (!allowed() || after<before || !imageWithin(start,after)) {
        r->stage="stopped";
        goto done;
    }
    out->copy_us=(unsigned)((after-before+999)/1000);
    if (!copy || CGImageSourceGetStatusAtIndex(src,0)!=kCGImageStatusComplete || !allowed()) goto done;
    r->stage="length";
    if (CFDataGetLength(copy)!=App69Max) goto done;
    const uint8_t *rgbx=CFDataGetBytePtr(copy);
    if (!rgbx || !allowed()) goto done;
    for (unsigned i=0; i<8192; ++i) {
        unsigned peak=0;
        for (unsigned c=0; c<3; ++c) {
            unsigned gap=(unsigned)abs((int)rgbx[i*4+c]-out->expected[i*4+c]);
            if (gap>peak) peak=gap;
        }
        if (peak>r->peak_rgb) r->peak_rgb=peak;
        ++r->checked;
        r->changed+=peak>0;
        r->errors+=peak>1;
    }
    r->stage="rgbPixels";
    if (r->errors || !allowed()) goto done;
    for (unsigned i=0; i<8192; ++i) {
        uint8_t *dst=out->storage+App69Guard+4*i;
        memcpy(dst,rgbx+4*i,3);
        dst[3]=255; // Opaque presentation only. Not an observed alpha value.
    }
    r->stage="rgbOK";
done:
    if (copy) CFRelease(copy);
}

// The caller provides a fresh zeroed receipt. There is no next attempt on a
// failed source, incomplete image, guard failure or interrupted operation.
static void imageMeasure(ImageReceipt *out, enum ImageMode mode, ImageAllowed allowed)
{
    // Do not call the background decoder or wire encoder. We retain our
    // original output buffer so UIKit can present the very pixels checked.
    (void)app_image69;
    (void)append_image69;
    struct AppImage69 *r=&out->check;
    r->stage="stopped";
    if ((unsigned)mode>ImageRGB || !allowed()) return;
    out->rgbOnly=mode==ImageRGB;
    bool webp=mode==ImageWebP, eager=mode==ImageEager;
    enum AppImage69Kind kind=webp?App69WebP:App69HEIC;
    out->reference=imageReference(out,kind);
    if (!out->reference) { r->stage="reference"; return; }
    const unsigned bytes=out->w*out->h*4;
    uint8_t *pixels=out->storage+App69Guard;
    memset(out->storage,0xa5,bytes+2*App69Guard);
    const uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    CFDictionaryRef opts=NULL;
    CFDataRef data=NULL;
    CGImageSourceRef src=NULL;
    CGColorSpaceRef space=NULL;
    CGImageRef image=NULL;
    CGContextRef ctx=NULL;
    if (out->rgbOnly) {
        r->stage="calibration";
        out->calibrated=imageCalibrate(allowed);
        if (!out->calibrated) goto done;
    }
    r->stage="source";
    if (eager) {
        const void *keys[]={kCGImageSourceShouldCache,kCGImageSourceShouldCacheImmediately};
        const void *values[]={kCFBooleanTrue,kCFBooleanTrue};
        opts=CFDictionaryCreate(NULL,keys,values,2,&kCFTypeDictionaryKeyCallBacks,&kCFTypeDictionaryValueCallBacks);
        if (!opts) goto done;
    }
    if (!allowed()) goto done;
    data=CFDataCreateWithBytesNoCopy(NULL,webp?tb69WebP:tb69HEIC,
                                     webp?sizeof tb69WebP:sizeof tb69HEIC,kCFAllocatorNull);
    if (!data || !allowed()) goto done;
    src=CGImageSourceCreateWithData(data,NULL);
    if (!src || !allowed()) goto done;
    r->stage="container";
    CFStringRef type=CGImageSourceGetType(src);
    if (!type || !CFEqual(type,webp?CFSTR("org.webmproject.webp"):CFSTR("public.heic")) ||
        CGImageSourceGetCount(src)!=1 || CGImageSourceGetStatus(src)!=kCGImageStatusComplete ||
        !allowed()) goto done;

    r->stage="decode";
    uint64_t before=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (out->rgbOnly && !imageWithin(start,before)) { r->stage="stopped"; goto done; }
    image=CGImageSourceCreateImageAtIndex(src,0,opts);
    uint64_t after=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (!allowed() || after<before || before<start || !imageWithin(start,after)) goto done;
    r->create_us=(unsigned)((after-before+999)/1000);
    if (!image || ((eager || out->rgbOnly) && CGImageSourceGetStatusAtIndex(src,0)!=kCGImageStatusComplete)) goto done;
    if (out->rgbOnly) {
        imageReadRGB(out,src,image,start,allowed);
        goto done;
    }
    r->stage="layout";
    if (CGImageGetWidth(image)!=out->w || CGImageGetHeight(image)!=out->h || !allowed()) goto done;
    r->stage="context";
    space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!space || !allowed()) goto done;
    ctx=CGBitmapContextCreate(pixels,out->w,out->h,8,out->w*4,space,
                              kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
    if (!ctx || !allowed()) goto done;
    CGContextSetBlendMode(ctx,kCGBlendModeCopy);
    CGContextSetInterpolationQuality(ctx,kCGInterpolationNone);
    if (!webp)
        for (unsigned y=0; y<out->h; ++y) for (unsigned x=0; x<out->w; ++x)
            memset(pixels+(y*out->w+x)*4,app71_fill(x,y),4);
    if (!allowed()) goto done;
    r->stage="render";
    imageDraw(ctx,image,out->w,out->h);
    CGContextRelease(ctx);
    ctx=NULL;
    if (!allowed() || CGImageSourceGetStatusAtIndex(src,0)!=kCGImageStatusComplete || !allowed()) goto done;
    app69_check_pixels(kind,pixels,r);
    r->stage=r->errors?"pixels":"ok";
done:
    if (ctx) CGContextRelease(ctx);
    if (space) CGColorSpaceRelease(space);
    if (image) CGImageRelease(image);
    if (src) CFRelease(src);
    if (data) CFRelease(data);
    if (opts) CFRelease(opts);
    uint64_t end=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    if (!allowed() || !imageWithin(start,end)) { r->stage="stopped"; return; }
    r->elapsed_us=(unsigned)((end-start+999)/1000);
    for (unsigned i=0; i<App69Guard; ++i)
        if (out->storage[i]!=0xa5 || pixels[bytes+i]!=0xa5) { r->stage="guard"; return; }
    if (r->checked==out->w*out->h && (!out->rgbOnly || !strcmp(r->stage,"rgbOK"))) {
        imageDifference(out);
        out->measured=true;
    }
}
