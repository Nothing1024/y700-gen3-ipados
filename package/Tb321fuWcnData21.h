// SPDX-License-Identifier: BSD-2-Clause-Patent
// WLAN 1.5.10.184, initialized RW data at file offset 0x50a000.
// Give the device an independent copy. The embedded image and DMA source
// remain immutable. No additional IOVA or executable memory is exposed.
#pragma once
#include <stdint.h>
namespace tb_wcn_data21 {
constexpr unsigned page=4096,slot=0x50a,offset=slot*page;
constexpr unsigned bytes=6377536,program=52+21*32;
constexpr uint32_t header[8]={1,offset,0xf0000000,0xf0000000,0x1e000,0x1e000,0x1000006,page};
static_assert((header[6]&7)==6 && offset+page<=bytes,"non-executable data");
inline bool prepare(uint8_t *dst,unsigned n,const uint8_t *fw,unsigned size){
    if(!dst || !fw || n!=page || size!=bytes)return false;
    const auto d=reinterpret_cast<uintptr_t>(dst),f=reinterpret_cast<uintptr_t>(fw);
    if(d%page || (d>=f ? d-f<bytes : f-d<page))return false;
    for(unsigned i=0;i<sizeof(header);++i)
        if(fw[program+i]!=uint8_t(header[i/4]>>((i%4)*8)))return false;
    uint64_t fnv=14695981039346656037ull;
    for(unsigned i=0;i<page;++i)fnv=(fnv^fw[offset+i])*1099511628211ull;
    if(fnv!=0xe0b3e84d541fe37bull)return false;
    for(unsigned i=0;i<page;++i)dst[i]=fw[offset+i];
    return true;
}
}
