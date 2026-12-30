// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bluetooth Core 5.4, Vol 4, Part E 7.4.2, 7.4.3 and 7.4.5.
// Fixed local reads only, in order, after the expected ROM version.
#pragma once
#if TB321FU_BT_POST
#if TB321FU_BT!=11 || TB321FU_BT_POST!=1 || TB321FU_BT_INFO || TB321FU_BT_LE!=1
#error Post-patch information requires exact version readback and the gated LE pair
#endif
#elif TB321FU_BT!=8 || TB321FU_BT_INFO!=1
#error Local information belongs to the limited version test only
#endif
#include "Tb321fuBtLocal.h"

namespace tb_bt_version {
#if TB321FU_BT_LE
static_assert(TB321FU_BT_LE==1,"fixed LE read profile only");
#if TB321FU_BT_LIMITS
constexpr unsigned maxInfo=11;
#else
constexpr unsigned maxInfo=5;
#endif
#else
constexpr unsigned maxInfo=3;
#endif
constexpr unsigned infoWord(unsigned index){
    return index==0?request:index==1?0x00100301u:index==2?0x00100501u:
           index==3?0x00100201u:
#if TB321FU_BT_LE
           index==4?0x00200301u:index==5?0x00200201u:
#if TB321FU_BT_LIMITS
           index==6?0x00201c01u:index==7?0x00200f01u:index==8?0x00202a01u:
           index==9?0x00202f01u:index==10?0x00203a01u:index==11?0x00203b01u:
#endif
#endif
           0u;
}
template<unsigned Index> struct InfoData {
    static_assert(Index>=1 && Index<=maxInfo,"Unexpected local request");
    static constexpr unsigned opcodeHigh=(infoWord(Index)>>16)&255;
    static constexpr unsigned opcodeLow=(infoWord(Index)>>8)&255;
    uint8_t bytes[Index==1?15:Index==2?14:Index==3?71:Index==4?15:Index==5?10:
                  Index==6 || Index==9?15:Index==10?9:8]{};
    unsigned used=0;
    bool bad=false;
    bool append(uint32_t w,unsigned n){
        if(bad || n<1 || n>4 || n>sizeof(bytes)-used){bad=true;return false;}
        for(unsigned j=0;j<n;j++)bytes[used++]=uint8_t(w>>(8*j));
        return true;
    }
    bool parse()const{
        return !bad && used==sizeof(bytes) && bytes[0]==4 && bytes[1]==14 && bytes[2]==used-3 &&
               bytes[3] && bytes[4]==opcodeLow && bytes[5]==opcodeHigh && bytes[6]==0;
    }
    unsigned bits()const{
        unsigned n=0;
        for(unsigned i=7;i<used;i++)
            for(unsigned k=0;k<8;k++)n+=(bytes[i]>>k)&1u;
        return n;
    }
};
template<unsigned Step> using InfoRead=LocalRead<FrameReader<InfoData<Step>>,infoWord(Step)>;
struct LocalInformation {
    InfoRead<1> features{};
    InfoRead<2> buffers{};
    InfoRead<3> supported{};
    unsigned completed=0;
    unsigned mtu()const{return buffers.rx.id.bytes[7]|unsigned(buffers.rx.id.bytes[8])<<8;}
    unsigned packets()const{return buffers.rx.id.bytes[10]|unsigned(buffers.rx.id.bytes[11])<<8;}

#if TB321FU_BT_LE
    // Core 5.4 Vol 4 Part E 7.8.3 and 7.8.2 v1, read-only.
    InfoRead<4> leFeatures{};
    InfoRead<5> leBuffers{};
    unsigned leReads=0;
    bool leAllowed()const{
        // Supported Commands octet 25, bits 1 and 2. No scan or event-mask command.
        return completed==3 && (supported.rx.id.bytes[7+25]&6)==6;
    }
    unsigned leMtu()const{return leBuffers.rx.id.bytes[7]|unsigned(leBuffers.rx.id.bytes[8])<<8;}
    unsigned lePackets()const{return leBuffers.rx.id.bytes[9];}
#if TB321FU_BT_LIMITS
    // Core 5.4 Vol 4 Part E 6.27, zero-based Supported_Commands octets.
    // Return only presence bits, not the contents of any controller list.
    unsigned limitMask()const{
        if(!leAllowed() || leReads!=2)return 0;
        const auto *c=supported.rx.id.bytes+7;
        return ((c[28]>>3)&1u) | ((c[26]>>6)&1u)<<1 | ((c[34]>>6)&1u)<<2 |
               ((c[35]>>3)&1u)<<3 | ((c[36]>>6)&3u)<<4;
    }
#endif
    template<unsigned Step,class Port> bool leRead(Port &p,InfoRead<Step> &q){
        static_assert(Step==4 || Step==5,"only LE local features and buffer size");
        if(!leAllowed() || leReads!=Step-4 || q.run(p) || !q.ready || !q.tx.closed ||
           q.tx.abort || q.tx.discard || q.tx.sent!=4 || q.tx.got!=q.completeBytes ||
           p.flowWrites!=2 || p.sequence!=3 || !p.held())return false;
        ++leReads;
        return true;
    }
#endif
    template<unsigned Step,class Port> bool read(Port &p,InfoRead<Step> &q){
        static_assert(Step>=1 && Step<=3,"base capability reads");
        if(completed!=Step-1 || q.run(p) || !q.ready || !q.tx.closed || q.tx.abort || q.tx.discard ||
           q.tx.sent!=4 || q.tx.got!=q.completeBytes || p.flowWrites!=2 || p.sequence!=3 || !p.held())return false;
        ++completed;
        return true;
    }
};
}
#if TB321FU_BT_LIMITS
#include "Tb321fuBtLimits.h"
#endif
