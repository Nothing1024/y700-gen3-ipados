// SPDX-License-Identifier: BSD-2-Clause-Patent
// Portable memory-only adapter for ordinary H.264/HEVC access units and
// linear, video-range 4:2:0 output. No I/O, ownership transfer, or device API.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

enum {
    TB_VIDEO_NV12 = 0x3231564e, TB_VIDEO_P010 = 0x30313050, // V4L2 fourcc
    TB_VIDEO_420V = 0x34323076, TB_VIDEO_X420 = 0x78343230  // Core Video OSType
};

struct tb_linear_picture {
    const uint8_t *base;
    size_t capacity;
    uint32_t format;
    bool video_range;
    uint32_t stride, luma_rows, chroma_rows;
    uint32_t coded_width, coded_height;
    uint32_t x,y,width,height;
};

struct tb_linear_output {
    uint32_t type,width,height;
    uint8_t *plane[2];
    size_t stride[2], capacity[2];
};

static inline bool tb_video_separate(const void *p,size_t n,const void *q,size_t m) {
    uintptr_t a=(uintptr_t)p, b=(uintptr_t)q;
    return p && q && n && m && n<=UINTPTR_MAX-a && m<=UINTPTR_MAX-b && (a+n<=b || b+m<=a);
}

// One access unit or parameter-set list. All NAL sizes are big endian and
// include only the unit itself. Validate the entire list before publishing.
static inline bool tb_video_annex_b(unsigned codec,unsigned length_size,
                                   const uint8_t *input,size_t size,
                                   uint8_t *output,size_t capacity,size_t *written) {
    if (!written || (codec!=264 && codec!=265) ||
        (length_size!=1 && length_size!=2 && length_size!=4) ||
        !tb_video_separate(input,size,output,capacity) ||
        !tb_video_separate(input,size,written,sizeof *written) ||
        !tb_video_separate(output,capacity,written,sizeof *written)) return false;
    for (unsigned pass=0;pass<2;++pass) {
        size_t at=0, used=0;
        while (at<size) {
            if (size-at<length_size) return false;
            uint32_t n=0;
            for (unsigned k=0;k<length_size;++k) n=(n<<8)|input[at++];
            if (n<(codec==265?2u:1u) || n>size-at || capacity-used<4 || n>capacity-used-4)
                return false;
            if (pass) {
                output[used]=output[used+1]=output[used+2]=0;
                output[used+3]=1;
                memcpy(output+used+4,input+at,n);
            }
            used+=4u+(size_t)n;
            at+=n;
        }
        if (pass) *written=used;
    }
    return true;
}

// base describes a CPU-readable *linear* buffer after the producer has
// completed. UV starts after all allocated Y rows, including bottom padding.
// Never treat a compressed reference picture or an unknown format as NV12.
static inline bool tb_video_export_linear(const struct tb_linear_picture *in,
                                         const struct tb_linear_output *out) {
    if (!in || !out) return false;
    const struct tb_linear_picture s=*in;
    const struct tb_linear_output d=*out;
    if (!s.video_range || !((s.format==TB_VIDEO_NV12 && d.type==TB_VIDEO_420V) ||
                           (s.format==TB_VIDEO_P010 && d.type==TB_VIDEO_X420)) ||
        !s.width || !s.height || s.width!=d.width || s.height!=d.height ||
        ((s.x|s.y|s.width|s.height|s.coded_width|s.coded_height)&1u) ||
        s.coded_width>16384 || s.coded_height>16384 ||
        s.x>s.coded_width || s.y>s.coded_height ||
        s.width>s.coded_width-s.x || s.height>s.coded_height-s.y ||
        s.luma_rows<s.coded_height || s.chroma_rows<s.coded_height/2 ||
        s.luma_rows>16384 || s.chroma_rows>16384 || s.stride>65536) return false;
    const size_t bytes=s.format==TB_VIDEO_P010?2u:1u;
    const size_t active=s.width*bytes;
    if (s.stride<s.coded_width*bytes || s.stride%bytes ||
        s.capacity<(size_t)s.stride*(s.luma_rows+s.chroma_rows) ||
        !tb_video_separate(d.plane[0],d.capacity[0],d.plane[1],d.capacity[1])) return false;
    for (unsigned p=0;p<2;++p) {
        const size_t rows=s.height>>p;
        if (d.stride[p]<active || d.stride[p]>65536 || d.stride[p]%bytes ||
            d.capacity[p]<(rows-1)*d.stride[p]+active ||
            !tb_video_separate(s.base,s.capacity,d.plane[p],d.capacity[p])) return false;
    }
    for (unsigned p=0;p<2;++p) {
        const size_t top=(p?s.luma_rows:0)+(s.y>>p);
        const uint8_t *start=s.base+top*s.stride+s.x*bytes;
        for (size_t row=0;row<(s.height>>p);++row)
            memcpy(d.plane[p]+row*d.stride[p],start+row*s.stride,active);
    }
    return true;
}
