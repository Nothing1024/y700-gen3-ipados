// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU / SM8650: four EPSS windows from Lenovo dtb_6.dts. No votes.
#pragma once
#include <stdint.h>
namespace tb_clock {
constexpr uint64_t address(unsigned d) {
    return d<4 ? 0x17d91000ULL+4096*d : 0;
}
constexpr unsigned cpus(unsigned d) {
    return d==0?0x03:d==1?0x60:d==2?0x80:d==3?0x1c:0;
}
constexpr unsigned ceiling(unsigned d) {
    return d==0?118:d==1?154:d==2?172:d==3?164:0;
}
struct Range {
    uint32_t samples=0,missing=0,lo=0,hi=0,sum=0;
    void add(unsigned value) {
        if(!value){++missing;return;}
        if(!samples || value<lo)lo=value;
        if(!samples || value>hi)hi=value;
        sum+=value;++samples;
    }
};
struct Measurement {
    // 0-60, 60-90, 90-120, 120-160. Keep invalid and disabled reads explicit.
    Range ranges[4][4]{};
    uint32_t tick=0,first=0,last=0,bad=0;
    template<class Read> bool take(uint32_t elapsedMs,Read read){
        if(!elapsedMs || elapsedMs<=last || tick>=640){++bad;return false;}
        if(elapsedMs>=160000)return false;
        if(!tick)first=elapsedMs;
        last=elapsedMs;++tick;
        const unsigned w=last<60000?0:last<90000?1:last<120000?2:3;
        for(unsigned d=0;d<4;++d) {
            const unsigned enabled=read(d,0);
            const unsigned mult=enabled!=~0u && (enabled&1u)?read(d,0x20)&0xffu:0;
            ranges[d][w].add(mult<=ceiling(d)?mult:0);
        }
        return true;
    }
};
} // namespace tb_clock
