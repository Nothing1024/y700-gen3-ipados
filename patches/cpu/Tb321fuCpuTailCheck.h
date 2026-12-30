// SPDX-License-Identifier: MIT
// Timed bundle only. Check the private padded layout before any timings.
#pragma once
#include "Tb321fuNv12Bench.h"

static inline unsigned tb_cpu_tail_check(unsigned *elapsed) {
    enum { W=520, YS=528, DS=2304, SRC=411840, DST=2097152 };
    TbNvTime start=tb_nv_time();
    *elapsed=0;
    uint8_t *mem=malloc(SRC+2*DST);
    if(!mem)return 1;
    uint8_t *a=mem+SRC,*b=a+DST;
    for(unsigned i=0;i<SRC;++i)mem[i]=(uint8_t)(i*13u+(i>>9));
    memset(a,0xa5,2*DST);
    unsigned error=0;
    if(!tb_ref_nv12_to_bgra(M2A_420F,W,W,mem,SRC,mem,YS,mem+YS*W,YS,a,DS,DST) ||
       !m2a_nv12_to_bgra(M2A_420F,W,W,mem,SRC,mem,YS,mem+YS*W,YS,b,DS,DST))error=2;
    else if(memcmp(a,b,DST))error=3;
    free(mem);
    *elapsed=tb_nv_us(start,tb_nv_time());
    if(!error && (!*elapsed || *elapsed>TB_NV_LIMIT_US))error=4;
    return error;
}
