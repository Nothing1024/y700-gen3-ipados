// SPDX-License-Identifier: BSD-2-Clause-Patent
// WCN7850 MHI. No channel commands are posted at SBL. Only the event
// context and event rings are writable through the empty-ring survey.
// Command experiments also permit status and RP updates in CC0/CR.
// Transfer descriptors and command slots remain read-only, always.
#pragma once
#include <stdint.h>
namespace tb_mhi_mem {
constexpr unsigned bytes=4096, words=bytes/4;
constexpr unsigned cc0=0, cc1=1, ec=2, cr=3, control=4, data=5, commands=6;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
#if TB321FU_WLFW_BDF
#if ((defined(TB321FU_WLFW_MISSION) && TB321FU_WLFW_MISSION==1) || (defined(TB321FU_WLFW_PIN) && TB321FU_WLFW_PIN==1))
constexpr unsigned count=53,txPage=7,rxPage=8,receivers=8,bdfRx=37;
#else
constexpr unsigned count=52,txPage=7,rxPage=8,receivers=8,bdfRx=36;
#endif
#else
constexpr unsigned count=16,txPage=7,rxPage=8,receivers=8,bdfRx=0;
#endif
static_assert(rxPage+receivers+bdfRx==count,"IPCR buffer pages");
#else
constexpr unsigned count=7;
constexpr unsigned bdfRx=0;
#endif
constexpr unsigned iova[count]={0x98701000,0x98702000,0x98704000,0x98706000,0x98708000,0x9870a000,0x9870c000
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
    ,0x9870e000,0x98710000,0x98712000,0x98714000,0x98716000,0x98718000,0x9871a000,0x9871c000,0x9871e000
#if TB321FU_WLFW_BDF
    ,0x9871f000,0x98720000,0x98721000,0x98722000,0x98723000,0x98724000,0x98725000,0x98726000,0x98727000,0x98728000,0x98729000,0x9872a000,0x9872b000,0x9872c000,0x9872d000,0x9872e000,0x9872f000,0x98730000,0x98731000,0x98732000,0x98733000,0x98734000,0x98735000,0x98736000
    ,0x98737000,0x98738000,0x98739000,0x9873a000,0x9873b000,0x9873c000,0x9873d000,0x9873e000,0x9873f000,0x98740000,0x98741000,0x98742000
#if ((defined(TB321FU_WLFW_MISSION) && TB321FU_WLFW_MISSION==1) || (defined(TB321FU_WLFW_PIN) && TB321FU_WLFW_PIN==1))
    ,0x98743000
#endif
#endif
#endif
};
constexpr unsigned length[count]={4096,44*128-4096,44*2,44,16*32,16*256,16*128
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
    ,52,4096,4096,4096,4096,4096,4096,4096,4096
#if TB321FU_WLFW_BDF
    ,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096
    ,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096,4096
#if ((defined(TB321FU_WLFW_MISSION) && TB321FU_WLFW_MISSION==1) || (defined(TB321FU_WLFW_PIN) && TB321FU_WLFW_PIN==1))
    ,4096
#endif
#endif
#endif
};
constexpr bool writable(unsigned i){
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
    if(i==cc0 || i==cr)return true;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
    if(i>=rxPage && i<count)return true;
#endif
    return i==ec || i==control || i==data;
}
constexpr unsigned first=iova[cc0],last=iova[count-1]+bytes-1;
static_assert(first>=0x98700000 && last<0x98800000,"MHI isolated pages");
static_assert(length[cc1]==1536 && iova[cc1]==first+bytes,"128 adjacent 44-byte contexts");
constexpr unsigned entry(unsigned base,unsigned size,unsigned idx){
    return idx==3 || idx==7 || idx==9?base:idx==5?size:0;
}
constexpr unsigned value(unsigned slot,unsigned word){
    if(slot>=count || word>=words || word*4>=length[slot])return 0;
    if(slot==cc0 || slot==cc1){
        unsigned pos=word+slot*words,chan=pos/11,off=pos%11;
        if(chan!=20 && chan!=21)return 0;
        if(off==0)return 2<<8; // No burst. CHSTATE Disabled.
        if(off==1)return chan-19;
        if(off==2)return 1; // Event ring 1
        return 0;
    }
    if(slot==ec){
        unsigned n=word/11,off=word%11;
        if(off==0)return n<<16;
        if(off==1)return 1; // valid ER
        if(off==2)return n+1; // MSI index only. PCI MSI remains off.
        return entry(iova[control+n],length[control+n],off);
    }
    if(slot==cr)return entry(iova[commands],length[commands],word);
    return 0;
}
constexpr bool aligned(uint32_t ptr,unsigned ring){
    if(ring<control || ring>commands)return false;
    return ptr>=iova[ring] && ptr<iova[ring]+length[ring] && !(ptr&15);
}
inline bool init(uint32_t *p,unsigned available,bool write){
    if(!p || (reinterpret_cast<uintptr_t>(p)&4095) || available<count*bytes)return false;
    for(unsigned i=0;i<count;++i)for(unsigned j=0;j<words;++j){
        auto want=value(i,j);
        if(write)p[i*words+j]=want;
        else if(p[i*words+j]!=want)return false;
    }
    return true;
}
}
