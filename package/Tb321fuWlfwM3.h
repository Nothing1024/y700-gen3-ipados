// SPDX-License-Identifier: BSD-2-Clause-Patent
// WCN7850 WLFW 0x3c M3 information request after BDF.
#pragma once
#include <stdint.h>
extern "C" const unsigned char tb321fu_m3_data[299660];
namespace tb_wlfw::m3 {
constexpr unsigned size=sizeof(tb321fu_m3_data);
constexpr unsigned frameSize=60;
constexpr unsigned txOffset=0;
static_assert(size==299660,"WCN7850 phy_ucode20.elf is the m3.bin payload");
inline void put16(uint8_t *b,unsigned p,unsigned v){b[p]=v;b[p+1]=v>>8;}
inline void put32(uint8_t *b,unsigned p,unsigned v){for(unsigned i=0;i<4;++i)b[p+i]=v>>(8*i);}
inline void put64(uint8_t *b,unsigned p,uint64_t v){for(unsigned i=0;i<8;++i)b[p+i]=v>>(8*i);}
inline void encodeRequest(uint8_t *b,uint64_t addr){
    auto *w=reinterpret_cast<uint32_t *>(b);
    w[0]=1;w[1]=1;w[2]=1;w[3]=0x4000;w[4]=0;w[5]=25;w[6]=7;w[7]=1;
    auto *q=b+32;
    q[0]=0;q[1]=35;q[2]=0;q[3]=0x3c;q[4]=0;q[5]=18;q[6]=0;
    q[7]=1;put16(q,8,8);put64(q,10,addr);
    q[18]=2;put16(q,19,4);put32(q,21,size);
}
inline bool fillRequest(uint32_t *dst,uint64_t addr){
    if(!dst || (uintptr_t(dst)&3))return false;
    auto *b=reinterpret_cast<uint8_t *>(dst);
    for(unsigned i=0;i<4096;++i)b[i]=0;
    encodeRequest(b,addr);
    return true;
}
inline bool matchesRequest(const uint32_t *p,uint64_t addr){
    if(!p || (uintptr_t(p)&3))return false;
    uint32_t want[15]{};
    encodeRequest(reinterpret_cast<uint8_t *>(want),addr);
    auto *a=reinterpret_cast<const uint8_t *>(p);
    auto *b=reinterpret_cast<const uint8_t *>(want);
    for(unsigned i=0;i<60;++i)if(a[i]!=b[i])return false;
    for(unsigned i=60;i<4096;++i)if(a[i])return false;
    return true;
}
inline bool acceptedResponse(const uint32_t *p,unsigned bytes){
    if(!p || (uintptr_t(p)&3) || bytes!=48)return false;
    if(p[0]!=1 || p[1]!=1 || p[2]!=7 || p[3]!=1 || p[4] || p[5]!=14 || p[6]!=1 || p[7]!=0x4000)return false;
    const auto *q=reinterpret_cast<const uint8_t *>(p+8);
    return q[0]==2 && q[1]==35 && q[2]==0 && q[3]==0x3c && q[4]==0 &&
           q[5]==7 && q[6]==0 && q[7]==2 && q[8]==4 && q[9]==0 && q[10]==0 && q[11]==0 && q[12]==0 && q[13]==0 &&
           q[14]==0 && q[15]==0;
}
}
