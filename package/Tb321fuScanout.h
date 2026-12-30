// SPDX-License-Identifier: BSD-2-Clause-Patent
// 4 KiB stage-1 display tables. Only the active GOP rows and pinned compositor
// pages are readable. Unused entries are always invalid, including slot tails.
#pragma once
#include <stdint.h>
#include <stddef.h>

namespace tb_scan {
constexpr uint32_t boot=0xd5100000, pitch=6400, height=2560;
constexpr uint32_t frameBytes=pitch*height, pageSize=4096, entries=512;
constexpr uint32_t window=0x10000000, slots=4, slotSize=32u<<20, slotPages=slotSize/pageSize;
constexpr uint32_t bootStart=boot&~0x1fffffu;
constexpr uint32_t bootL3=(boot+frameBytes-bootStart+0x1fffffu)>>21;
constexpr uint32_t slotL3=slotSize>>21;
constexpr uint32_t tablePages=3+bootL3+slots*slotL3, tableBytes=tablePages*pageSize;
constexpr uint64_t ramStart=0x8c007c000ull, ramEnd=ramStart+0x300000000ull;
constexpr uint64_t readPage=(1ull<<10)|(3ull<<6)|3ull; // AF, read-only (EL0/EL1), normal NC, page.
static_assert(frameBytes%pageSize==0 && bootL3==9 && tablePages==76,"TB321FU geometry");
static_assert((boot>>30)==3 && ((boot+frameBytes-1)>>30)==3 && window+slots*slotSize<(1u<<30),"L1 bounds");

inline bool physical(uint64_t pa) {return pa>=ramStart && pa<ramEnd && !(pa&(pageSize-1));}
inline bool makeTables(uint64_t *p, uint64_t base, size_t available) {
    if (!p || available<tableBytes || !physical(base) || base>ramEnd-tableBytes) return false;
    for (unsigned i=0;i<tableBytes/8;++i) p[i]=0;
    p[0]=(base+pageSize)|3;
    p[3]=(base+2*pageSize)|3;
    for (unsigned i=0;i<bootL3;++i)
        p[2*entries+((bootStart>>21)&511)+i]=(base+(3+i)*pageSize)|3;
    for (unsigned i=0;i<frameBytes/pageSize;++i)
        p[3*entries+(boot-bootStart)/pageSize+i]=(boot+i*pageSize)|readPage;
    for (unsigned i=0;i<slots*slotL3;++i)
        p[entries+(window>>21)+i]=(base+(3+bootL3+i)*pageSize)|3;
    return true;
}
inline uint64_t *slotStart(uint64_t *p, unsigned slot) {
    return p+(3+bootL3)*entries+slot*slotPages;
}
inline uint32_t fillSlot(uint64_t *p, uint64_t base, unsigned slot, const uint64_t *pages, unsigned count) {
    if (!p || !pages || slot>=slots || count<frameBytes/pageSize || count>slotPages ||
        !physical(base) || base>ramEnd-tableBytes) return 0;
    for (unsigned i=0;i<count;++i)
        if (!physical(pages[i]) || (pages[i]>=base && pages[i]<base+tableBytes)) return 0;
    uint64_t *out=slotStart(p,slot);
    for (unsigned i=0;i<slotPages;++i) out[i]=i<count ? pages[i]|readPage : 0;
    return window+slot*slotSize;
}
inline bool validFrame(uint64_t width,uint64_t h,uint64_t stride,uint64_t length) {
    return width==1600 && h==height && stride>=pitch && !(stride&63) &&
           stride<=slotSize/height && length>=stride*height && length<=slotSize && !(length&4095);
}
template<class Pipe> inline bool bootPipe(const Pipe &p,unsigned k) {
    return k<2 && !p.secure && p.addr==boot && p.again==boot && p.pitch==pitch &&
           p.size==0x0a000320 && p.src==800*k && p.dest==p.size && p.xy==800*k &&
           p.format==0x237ff && p.op==0x80000000;
}
} // namespace tb_scan
