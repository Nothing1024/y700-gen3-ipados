// SPDX-License-Identifier: BSD-2-Clause-Patent
// Decode a local copy or a stopped RX page only. No request data is
// usable as a pointer, a mapping, an allocation size or a response.
#pragma once
#include "Tb321fuWlfw.h"
namespace tb_wlfw {
constexpr unsigned maxSegments=52, maxConfigs=2;
constexpr unsigned maxMemoryTlv=4+maxSegments*(9+maxConfigs*13);
constexpr unsigned maxIndication=(32+7+maxMemoryTlv+3)&~3u;
static_assert(maxMemoryTlv==1824 && maxIndication==1864,"stock WLFW indication sizes");
struct Indication {
    unsigned message=0,transaction=0,segments=0,configs=0,protectedConfigs=0,initFields=0;
    uint64_t totalBytes=0;
#if TB321FU_WLFW_HOST
    uint32_t leadingSize[2]{},leadingKind[2]{};
#endif
};
inline bool inspectIndication(const uint32_t *packet,unsigned size,Indication &out){
    if(!packet || (uintptr_t(packet)&3) || size<40 || size>maxIndication || (size&3))return false;
    const unsigned payload=packet[5];
    const unsigned msgid=le16(reinterpret_cast<const uint8_t *>(packet+8)+3);
    if(packet[0]!=1 || packet[1]!=1 || packet[2]!=peer || packet[3]!=port ||
       (packet[4] && !(msgid==0x37 && packet[4]==1)) || packet[6]!=1 || packet[7]!=client || payload<7 ||
       payload>7+maxMemoryTlv || ((payload+3)&~3u)!=size-32)return false;
    const uint8_t *p=reinterpret_cast<const uint8_t *>(packet+8);
    if(p[0]!=4 || le16(p+5)!=payload-7)return false;
    for(unsigned i=payload;i<size-32;++i)if(p[i])return false;
    Indication s{};
    s.message=le16(p+3);
    s.transaction=le16(p+1);
    const auto *end=p+payload;
    p+=7;
    switch(s.message){
        case 0x21: // FW_READY
        case 0x37: // FW_MEM_READY
            break;
        case 0x38: // FW_INIT_DONE, each of the three optional fields at most once
            while(p<end){
                if(end-p<3 || p[0]<16 || p[0]>18)return false;
                const unsigned tag=p[0]-16, bytes=le16(p+1);
                constexpr unsigned widths[]={4,2,8};
                if((s.initFields&(1u<<tag)) || bytes!=widths[tag] || end-p<3+bytes)return false;
                s.initFields|=1u<<tag;
                p+=3+bytes;
            }
            break;
        case 0x35: // REQUEST_MEM, a strict diagnostic subset of the vendor EI
            if(end-p<4 || p[0]!=1 || le16(p+1)!=end-p-3 || !p[3] || p[3]>maxSegments)
                return false;
            s.segments=p[3];
            p+=4;
            for(unsigned i=0;i<s.segments;++i){
                if(end-p<9 || p[8]>maxConfigs)return false;
                const uint32_t bytes=le16(p)|(uint32_t(le16(p+2))<<16);
                if(!bytes)return false;
                s.totalBytes+=bytes;
#if TB321FU_WLFW_HOST
                if(i<2){
                    s.leadingSize[i]=bytes;
                    s.leadingKind[i]=le16(p+4)|(uint32_t(le16(p+6))<<16);
                }
#endif
                const unsigned count=p[8];
                s.configs+=count;
                p+=9; // type is opaque, never interpreted as an index
                for(unsigned j=0;j<count;++j){
                    if(end-p<13 || p[12]>1)return false;
                    s.protectedConfigs+=p[12];
                    p+=13; // skip offset and length without retaining or following them
                }
            }
            break;
        default:
            return false;
    }
    if(p!=end)return false;
    out=s;
    return true;
}
}
