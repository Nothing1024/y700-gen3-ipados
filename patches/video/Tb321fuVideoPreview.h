// SPDX-License-Identifier: BSD-2-Clause-Patent
// Downsample the visible bytes of one locked 420v picture. The output is a
// tightly packed, video-range NV12 thumbnail with the same color description.
// Its owner must keep the corresponding color information separately.
#pragma once
#include "Tb321fuVideoLinear.h"

enum {
    TB_PREVIEW_W=160, TB_PREVIEW_H=90, TB_PREVIEW_Y=TB_PREVIEW_W*TB_PREVIEW_H,
    TB_PREVIEW_SIZE=TB_PREVIEW_Y*3/2
};

struct tb_preview_source {
    uint32_t format;
    unsigned width,height;
    const uint8_t *plane[2];
    size_t stride[2],capacity[2];
};

static inline bool tb_preview_shrink(const struct tb_preview_source *input,
                                     uint8_t *output,size_t size) {
    if (!input || size<TB_PREVIEW_SIZE ||
        !tb_video_separate(input,sizeof *input,output,TB_PREVIEW_SIZE)) return false;
    const struct tb_preview_source s=*input;
    if (s.format!=TB_VIDEO_420V || !((s.width==1280 && s.height==720) ||
                                     (s.width==1920 && s.height==1080))) return false;
    size_t used[2];
    for (unsigned p=0;p<2;++p) {
        if (s.stride[p]<s.width || s.stride[p]>16384) return false;
        used[p]=((s.height>>p)-1)*s.stride[p]+s.width;
        if (used[p]>s.capacity[p] ||
            !tb_video_separate(s.plane[p],used[p],output,TB_PREVIEW_SIZE)) return false;
    }
    if (!tb_video_separate(s.plane[0],used[0],s.plane[1],used[1])) return false;
    const unsigned scale=s.width/TB_PREVIEW_W;
    const unsigned area=scale*scale;
    // 12 * 255 fits in a column sum and 12 * 12 * 255 in the block sum.
    // Process Cb and Cr independently. Padding bytes never enter a box.
    for (unsigned p=0;p<2;++p) {
        uint8_t *dest=output+(p?TB_PREVIEW_Y:0);
        const unsigned components=1u<<p;
        for (unsigned y=0;y<(TB_PREVIEW_H>>p);++y) {
            uint16_t columns[1920];
            memset(columns,0,s.width*sizeof *columns);
            for (unsigned j=0;j<scale;++j) {
                const uint8_t *row=s.plane[p]+(y*scale+j)*s.stride[p];
                for (unsigned i=0;i<s.width;++i) columns[i]+=row[i];
            }
            for (unsigned x=0;x<TB_PREVIEW_W;x+=components) {
                for (unsigned c=0;c<components;++c) {
                    unsigned sum=area/2;
                    for (unsigned i=0;i<scale;++i) sum+=columns[x*scale+i*components+c];
                    dest[y*TB_PREVIEW_W+x+c]=(uint8_t)(sum/area);
                }
            }
        }
    }
    return true;
}
