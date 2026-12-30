// SPDX-License-Identifier: MIT
// Private, generated buffers only. Run on the existing delayed utility queue.
#pragma once
#include "Tb321fuNv12Bench.h"

// Across each format's four pairs both implementations use both buffers
// once per execution order. first is the offset within the eight pairs.
static inline unsigned tb_cpu_destination(unsigned first, unsigned pair, unsigned implementation) {
    return implementation ^ ((first+pair)/4u & 1u);
}

// Check every 8-bit Y/Cb/Cr triple on this OS build and architecture.
// Success is a prerequisite to the timing groups. One 512x512 image and
// two temporary outputs suffice. Recheck a 250 ms budget every 4 images.
static inline unsigned tb_cpu_compare_all(unsigned *elapsed) {
    enum { W=512, AREA=W*W, SRC=AREA*3/2, DST=AREA*4 };
    uint8_t *mem=malloc(SRC+2*DST);
    *elapsed=0;
    if(!mem)return 1;
    uint8_t *a=mem+SRC, *b=a+DST;
    for (unsigned c=0; c<65536; ++c) {
        mem[AREA+2*c]=(uint8_t)c;
        mem[AREA+2*c+1]=(uint8_t)(c>>8);
    }
    unsigned err=0;
    TbNvTime group=tb_nv_time();
    for(unsigned k=0; k<128 && !err; ++k) {
        const uint32_t format=k>=64?M2A_420V:M2A_420F;
        const unsigned base=(k%64u)*4u;
        // Four luma values per 2x2 block, one chroma pair per block.
        for (unsigned y=0; y<W; ++y)
            for (unsigned x=0; x<W; ++x)
                mem[y*W+x]=(uint8_t)(base+2u*(y&1u)+(x&1u));
        memset(a,0x15,DST);
        memset(b,0xba,DST);
        if(!tb_ref_nv12_to_bgra(format,W,W,mem,SRC,mem,W,mem+AREA,W,a,4*W,DST) ||
           !m2a_nv12_to_bgra(format,W,W,mem,SRC,mem,W,mem+AREA,W,b,4*W,DST))err=2;
        else if(memcmp(a,b,DST))err=3;
        TbNvTime end=tb_nv_time();
        *elapsed=tb_nv_us(group,end);
        if(!*elapsed || *elapsed>TB_NV_LIMIT_US)err=4;
        if((k&3u)==3u)group=end;
    }
    free(mem);
    return err;
}
