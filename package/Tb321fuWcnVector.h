// SPDX-License-Identifier: BSD-2-Clause-Patent
// Prc_Kirby image: the bytes at the 512 KiB boundary do not begin a
// second ELF. The normal BHIe transfer covers the entire stock image.
#pragma once
#include <stdint.h>
namespace tb_wlan_vector {
constexpr unsigned imageBytes=0x615040,imagePages=0x616,segment=0x80000,entries=13;
constexpr unsigned bytes=entries*16,base=0x98000000,address=0x98620000;
static_assert((entries-1)*segment+0x15040==imageBytes && imagePages==(imageBytes+4095)/4096 &&
              address>base+imagePages*4096 && bytes==208,"BHIe vector geometry");
constexpr uint64_t word(unsigned index){
    unsigned part=index/2;
    if(part>=entries)return 0;
    if(!(index&1))return base+part*segment;
    return (part+1==entries)?imageBytes-part*segment:segment;
}
inline bool build(uint64_t *p,unsigned available,bool write) {
    if(!p || available<4096 || (reinterpret_cast<uintptr_t>(p)&4095))return false;
    uint64_t total=0;
    for(unsigned i=0;i<512;i++){
        auto expected=word(i);
        if(write)p[i]=expected;
        else if(p[i]!=expected)return false;
        if(i&1)total+=expected;
    }
    return total==imageBytes;
}
}

