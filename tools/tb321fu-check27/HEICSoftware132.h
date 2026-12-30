// SPDX-License-Identifier: BSD-2-Clause-Patent
// One explicitly selected foreground action, no ImageIO call or fallback.
#pragma once
#if !CHECK27_MEDIA || !CHECK27_HEIC_SOFTWARE
#error Expected the optional Check27Media software comparison
#endif
#include "Check27Images.h"
#include <CommonCrypto/CommonDigest.h>
#include <libavcodec/avcodec.h>
#include <pthread.h>
#include <zlib.h>

enum { Packet132 = 148, Width132 = 128, Height132 = 64 };
_Static_assert(sizeof tb69HEIC == 432 && App69Max == 32768, "fixed HEIC only");

// The digest covers the entire single-item file, including the item extents,
// the hvcC parameter sets, the nclx 1/13/1 limited-range tag and the one IDR.
static bool packet132(uint8_t *dst)
{
    static const uint8_t digest[CC_SHA256_DIGEST_LENGTH] = {
        0x99,0x0f,0x4b,0x8c,0x22,0xb5,0xff,0x49,0xdb,0x16,0xa9,0x3e,0x4a,0x44,0x14,0xc1,
        0x83,0xb4,0x50,0x51,0x7c,0x04,0x46,0x62,0x9d,0xd5,0x2a,0x38,0x01,0xf8,0xf5,0xd2
    };
    static const unsigned spans[][3] = {{200,24,32},{229,43,33},{277,6,34},{373,59,20}};
    uint8_t hash[CC_SHA256_DIGEST_LENGTH];
    if (!CC_SHA256(tb69HEIC,sizeof tb69HEIC,hash) || memcmp(hash,digest,sizeof hash)) return false;
    unsigned pos=0;
    for (unsigned i=0;i<4;++i) {
        const unsigned at=spans[i][0], n=spans[i][1];
        if (at+n>sizeof tb69HEIC || pos+4+n>Packet132 ||
            tb69HEIC[at]!=2*spans[i][2] || tb69HEIC[at+1]!=1) return false;
        memcpy(dst+pos,"\0\0\0\1",4);
        memcpy(dst+pos+4,tb69HEIC+at,n);
        pos+=4+n;
    }
    return pos==Packet132 && crc32(0,dst,pos)==0x402d73a7;
}

static bool layout132(const AVFrame *f)
{
    if (!f || f->format!=AV_PIX_FMT_YUV420P || f->width!=Width132 || f->height!=Height132 ||
        f->pts!=0 || f->pict_type!=AV_PICTURE_TYPE_I || !(f->flags&AV_FRAME_FLAG_KEY) ||
        (f->flags&(AV_FRAME_FLAG_CORRUPT|AV_FRAME_FLAG_DISCARD|AV_FRAME_FLAG_INTERLACED)) ||
        f->decode_error_flags || f->crop_left || f->crop_right || f->crop_top || f->crop_bottom)
        return false;
    for (int p=0;p<3;++p) {
        int cols=p?64:128, rows=p?32:64;
        if (!f->data[p] || f->linesize[p]<cols || f->linesize[p]>16384) return false;
        const AVBufferRef *buf=av_frame_get_plane_buffer(f,p);
        if (!buf || !buf->data || (uintptr_t)f->data[p]<(uintptr_t)buf->data) return false;
        size_t offset=(uintptr_t)f->data[p]-(uintptr_t)buf->data;
        size_t span=(size_t)(rows-1)*f->linesize[p]+cols;
        if (offset>buf->size || span>buf->size-offset) return false;
    }
    return true;
}

// The independent reference is never used to synthesize displayed pixels.
// Reuse the receipt's difference array until the drawing has been verified.
static const char *convert132(ImageReceipt *out, const AVFrame *f, ImageAllowed live)
{
    static const uint8_t luma[8]={45,186,72,210,133,55,160,102};
    if (!layout132(f)) return "layout";
    if (f->color_range!=AVCOL_RANGE_MPEG || f->colorspace!=AVCOL_SPC_BT709 ||
        f->color_primaries!=AVCOL_PRI_BT709 || f->color_trc!=AVCOL_TRC_IEC61966_2_1)
        return "color";
    for (int p=0;p<3;++p) {
        for (int y=0;y<(p?32:64);++y) {
            if (!(y%8) && !live()) return "stopped";
            const uint8_t *row=f->data[p]+y*f->linesize[p];
            for (int x=0;x<(p?64:128);++x)
                if (row[x]!=(p?(p==1?116:136):luma[(y/32)*4+x/32])) return "yuv";
        }
    }
    uint8_t *rgba=out->difference;
    for (int y=0;y<64;++y) {
        if (!(y%8) && !live()) return "stopped";
        for (int x=0;x<128;++x,rgba+=4) {
            int c=76309*(f->data[0][y*f->linesize[0]+x]-16);
            int d=f->data[1][(y/2)*f->linesize[1]+x/2]-128;
            int e=f->data[2][(y/2)*f->linesize[2]+x/2]-128;
            // Every channel of the validated pattern lies strictly inside 0..255.
            rgba[0]=(uint8_t)((c+117489*e+32768)/65536);
            rgba[1]=(uint8_t)((c-13975*d-34925*e+32768)/65536);
            rgba[2]=(uint8_t)((c+138438*d+32768)/65536);
            rgba[3]=255; // This fixture has no alpha plane.
        }
    }
    if (memcmp(out->difference,out->expected,App69Max) ||
        crc32(0,out->difference,App69Max)!=0x15129d34) return "rgba";
    return NULL;
}

static const char *decode132(ImageReceipt *out, ImageAllowed live)
{
    if (!live()) return "stopped";
    if (strcmp(av_version_info(),"9.0.2") ||
        strcmp(avcodec_license(),"LGPL version 2.1 or later")) return "library";
    const AVCodec *codec=avcodec_find_decoder(AV_CODEC_ID_HEVC);
    if (!codec || strcmp(codec->name,"hevc")) return "library";
    if (!live()) return "stopped";
    AVCodecContext *ctx=avcodec_alloc_context3(codec);
    AVPacket *pkt=av_packet_alloc();
    AVFrame *frame=av_frame_alloc();
    @try {
        if (!ctx || !pkt || !frame || av_new_packet(pkt,Packet132)<0) return "open";
        if (!packet132(pkt->data)) return "fixture";
        pkt->pts=pkt->dts=0;
        ctx->thread_count=1;
        ctx->thread_type=0;
        ctx->max_pixels=256*128; // Allow decoder alignment; the output must still be 128 x 64.
        if (!live()) return "stopped";
        if (avcodec_open2(ctx,codec,NULL)<0) return "open";
        unsigned frames=0;
        for (unsigned drain=0;drain<2;++drain) {
            if (!live()) return "stopped";
            if (avcodec_send_packet(ctx,drain?NULL:pkt)<0) return drain?"drain":"send";
            // One output in total, either before or during drain. No retry loop.
            for (unsigned i=0;i<2;++i) {
                if (!live()) return "stopped";
                int rc=avcodec_receive_frame(ctx,frame);
                if (!live()) return "stopped";
                if (!drain && rc==AVERROR(EAGAIN)) break;
                if (drain && rc==AVERROR_EOF) return frames==1?NULL:"receive";
                if (rc<0) return drain?"drain":"receive";
                if (frames++) return "receive";
                const char *error=convert132(out,frame,live);
                av_frame_unref(frame);
                if (error) return error;
            }
        }
        return "drain";
    } @finally {
        av_frame_free(&frame);
        av_packet_free(&pkt);
        avcodec_free_context(&ctx);
    }
}

static const char *draw132(ImageReceipt *out, ImageAllowed live)
{
    if (!live()) return "stopped";
    uint8_t *dst=out->storage+App69Guard;
    memset(out->storage,0xa5,sizeof out->storage);
    CFDataRef data=CFDataCreate(NULL,out->difference,App69Max);
    CGDataProviderRef provider=NULL;
    CGColorSpaceRef space=NULL;
    CGImageRef image=NULL;
    CGContextRef ctx=NULL;
    const CGBitmapInfo info=kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big;
    @try {
        if (!data || !live()) return "context";
        provider=CGDataProviderCreateWithCFData(data);
        if (!provider || !live()) return "context";
        space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (!space || !live()) return "context";
        image=CGImageCreate(128,64,8,32,512,space,info,provider,NULL,false,kCGRenderingIntentDefault);
        if (!image || !live()) return "context";
        ctx=CGBitmapContextCreate(dst,128,64,8,512,space,info);
        if (!ctx || !live()) return "context";
        CGContextSetBlendMode(ctx,kCGBlendModeCopy);
        CGContextSetInterpolationQuality(ctx,kCGInterpolationNone);
        if (!live()) return "stopped";
        CGContextDrawImage(ctx,CGRectMake(0,0,128,64),image);
    } @finally {
        if (ctx) CGContextRelease(ctx);
        if (image) CGImageRelease(image);
        if (space) CGColorSpaceRelease(space);
        if (provider) CGDataProviderRelease(provider);
        if (data) CFRelease(data);
    }
    if (!live()) return "stopped";
    for (unsigned i=0;i<App69Guard;++i)
        if (out->storage[i]!=0xa5 || dst[App69Max+i]!=0xa5) return "guard";
    app69_check_pixels(App69HEIC,dst,&out->check);
    if (out->check.checked!=8192 || out->check.changed || memcmp(dst,out->difference,App69Max))
        return "draw";
    imageDifference(out);
    return "softwareOK";
}

// Fresh caller-owned receipt. Use the original button timestamp and the same
// cancellation/thermal gate as the other image modes. Never publish on a late exit.
static void imageSoftware132(ImageReceipt *out, uint64_t start, ImageAllowed allowed)
{
    if (!out) return;
    memset(out,0,sizeof *out);
    struct AppImage69 *r=&out->check;
    r->stage="stopped";
    if (!allowed || !start || pthread_main_np()) return;
    uint64_t begin=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    __block uint64_t last=begin;
    __block bool stopped=!imageWithin(start,begin);
    ImageAllowed live=^bool{
        if (stopped) return false;
        if (!allowed()) { stopped=true; return false; }
        uint64_t now=clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (now<last || !imageWithin(start,now)) stopped=true;
        last=now;
        return !stopped;
    };
    @try {
        if (!live()) return;
        out->reference=imageReference(out,App69HEIC);
        const char *stage=out->reference?decode132(out,live):"reference";
        if (!stage) stage=draw132(out,live);
        if (!live() || !strcmp(stage,"stopped")) return;
        r->stage=stage;
        r->elapsed_us=(unsigned)((last-begin+999)/1000);
        out->measured=!strcmp(stage,"softwareOK");
    } @catch (id exception) {
        (void)exception;
        stopped=true;
    } @finally {
        if (!out->measured) {
            memset(out->difference,0,sizeof out->difference);
            memset(out->storage,0,sizeof out->storage);
        }
        if (stopped) {
            memset(out,0,sizeof *out);
            out->check.stage="stopped";
        }
    }
}
