// SPDX-License-Identifier: BSD-2-Clause-Patent
// Prc_Kirby WLAN 1.5.10.184. Only the temporary DMA copy of the
// three observed zero pages in PT_LOAD 21 is device data. No CPU consumption.
#pragma once
#include <stdint.h>
namespace tb_wcn_work {
constexpr unsigned page=4096,bytes=page,offsets[]={0x520000,0x523000,0x527000};
constexpr unsigned pages=sizeof(offsets)/sizeof(offsets[0]);
constexpr unsigned end=offsets[pages-1]+page;
constexpr bool valid(){
    for(unsigned n=0;n<pages;n++){
        const unsigned offset=offsets[n];
        if((offset%page) || offset<0x50a000 || offset>0x528000-page ||
           (n && offset<=offsets[n-1]))return false;
    }
    return true;
}
static_assert(valid(),"disjoint RW PT_LOAD 21 data");
constexpr bool window(unsigned slot){
    for(auto offset:offsets)if(slot==offset/page)return true;
    return false;
}
inline bool zero(const uint8_t *source,unsigned length){
    if(!source || length!=0x615040)return false;
    for(auto offset:offsets)for(unsigned n=0;n<page;n++)if(source[offset+n])return false;
    return true;
}
struct Audit {
    uint8_t snapshot[bytes]{};
    unsigned count=0,lo=bytes,hi=0;
    bool taken=false;
    void begin(){count=hi=0;lo=bytes;taken=false;}
    bool inspect(const volatile uint8_t *src,bool compare,const uint8_t *baseline=nullptr){
        if(!src || compare!=taken)return false;
        for(unsigned i=0;i<bytes;++i){
            uint8_t value=src[i];
            if(compare){
                if(value!=snapshot[i])return false;
            }else{
                snapshot[i]=value;
                if(value!=(baseline?baseline[i]:0)){if(!count)lo=i;hi=i;++count;}
            }
        }
        taken=true;
        return true;
    }
};
}
