// SPDX-License-Identifier: BSD-2-Clause-Patent
// The 21H461 CMUsage path reads the sample clock from its first HID child.
// Appending to the same report preserves the association across delayed readers.
#pragma once
#include "Tb321fuMotion.h"
namespace tb_motion {
constexpr uint8_t clockCollection[]={
    0x06,0x00,0xff,0x09,0x23,0xa1,0,   // Apple vendor message, physical
    0x06,0x15,0xff,0x09,2,               // sensor time
    0x15,0,0x26,0xff,0,0x75,8,0x95,8,0x81,2,0xc0
};
constexpr unsigned timedDescriptorBytes=sizeof orientationDescriptor+sizeof clockCollection;
constexpr unsigned timedReportBytes=1+sizeof(uint64_t);
static_assert(timedDescriptorBytes==60 && timedReportBytes==9);
inline unsigned timedDescriptor(uint8_t *buffer,size_t capacity,bool primary=false) {
    if(!buffer || capacity<timedDescriptorBytes)return 0;
    unsigned n=makeDescriptor(orientation,buffer,capacity)-1; // keep the application open
    // 21H461 selects the service by PrimaryUsagePage and PrimaryUsage.
    // Only the application changes. Keep the physical collection and payload.
    if(primary) {
        buffer[1]=0x20;buffer[2]=0;buffer[4]=0x8a;
    }
    for(uint8_t b:clockCollection)buffer[n++]=b;
    buffer[n++]=0xc0;
    return n;
}
inline unsigned timedReport(uint8_t *buffer,size_t capacity,uint8_t bits,uint64_t sample,
                            uint64_t previous) {
    if(!buffer || capacity<timedReportBytes || !bits || (bits&0x81) || (bits&(bits-1)) ||
       !sample || sample<=previous)return 0;
    buffer[0]=bits;
    for(unsigned i=0;i<8;++i)buffer[1+i]=uint8_t(sample>>(8*i));
    return timedReportBytes;
}
}
