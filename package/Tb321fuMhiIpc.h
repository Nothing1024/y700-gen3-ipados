// SPDX-License-Identifier: BSD-2-Clause-Patent
// WCN7850 IPCR channels 20/21. Use the unused, aligned second half
// of the read-only command page as two empty transfer rings.
// A separate, compile-time opt-in is required to post any transfers.
#pragma once
#include "Tb321fuMhiQueues.h"
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER==24
#include "Tb321fuWlfw.h"
#endif
#if TB321FU_WLFW_BDF
#include "Tb321fuMhiBdf.h"
#endif
namespace tb_mhi_ipc {
struct BdfPlan;
using namespace tb_mhi_mem;
constexpr unsigned uplink=20,downlink=21,chans=2,txBytes=64*16,slots=4;
constexpr unsigned db=0x70,doorbellHi=db+4;
constexpr unsigned opcode[slots]={18,18,16,16};
constexpr unsigned chan[slots]={uplink,downlink,downlink,uplink};
constexpr unsigned base=iova[commands],firstEntry=base+length[commands];
// These two words can be firmware-owned. Never form an address or
// use them to advance queue state. Accept them only after START.
constexpr bool signature(unsigned ch,unsigned lo,unsigned hi){
    // Samples 15074602 (uplink) and 79175962 (both directions).
    return ch<chans && lo==ch+1 && hi==1;
}
constexpr unsigned begin(unsigned n){return firstEntry+n*txBytes;}
static_assert(begin(0)==0x9870c800 && begin(1)==0x9870cc00 && begin(1)+txBytes==iova[commands]+bytes &&
              !(begin(0)&1023) && !(begin(1)&1023) && length[commands]==2048,"empty IPCR rings");
constexpr unsigned command(unsigned i){
    return i<slots?(chan[i]<<24)|(opcode[i]<<16):0;
}
static_assert(command(0)==0x14120000 && command(1)==0x15120000 &&
              command(2)==0x15100000 && command(3)==0x14100000,"IPCR only");
constexpr bool legal(unsigned n,unsigned off,unsigned val) {
    return n<slots && ((off==doorbellHi && !val) || (off==db && val==base+16*(n+1)));
}
inline bool complete(unsigned i,const uint32_t *v) {
    return i<slots && v && v[0]==base+16*i && !v[1] && v[2]==0x1000000 && v[3]==0x210000;
}
inline bool space(const uint32_t *p,unsigned available){
    return p && !(uintptr_t(p)&4095) && available==count*bytes;
}
constexpr unsigned word(unsigned n,unsigned j){
    unsigned o=j%11;
    return o==0?0x201:o==1?n+1:o==2?1:entry(begin(n),txBytes,o);
}
inline bool configure(uint32_t *p,unsigned available){
    if(!space(p,available))return false;
    for(unsigned j=uplink*11;j<(downlink+1)*11;j++)if(p[j]!=value(cc0,j))return false;
    // Both rings must be empty and all command slots zero.
    for(unsigned j=0;j<words;j++)if(p[commands*words+j])return false;
    for(unsigned i=0;i<chans;i++)for(unsigned j=0;j<11;j++)
        p[(uplink+i)*11+j]=word(i,j);
    return true;
}
// Keep the whole page read-only to the device, including all
// descriptors after the command ring. A bit flip anywhere rejects it.
constexpr unsigned commandWord(unsigned j,unsigned n,bool armed,bool service=false,bool host=false,bool mem=false,bool tgt=false,const BdfPlan *bdf=nullptr){
    (void)tgt;(void)bdf;
#if TB321FU_WLFW_MEM
    if(mem && (!host || !service || !armed))return ~0u;
    if(mem && j>=length[commands]/4+12 && j<length[commands]/4+16){
        switch(j&3){
            case 0:return iova[txPage]+tb_wlfw::memOffset;
            case 2:return sizeof(tb_wlfw::memRequest);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#else
    if(mem)return ~0u;
#endif
#if TB321FU_WLFW_TGT
    if(tgt && (!mem || !host || !service || !armed))return ~0u;
    if(tgt && j>=length[commands]/4+16 && j<length[commands]/4+20){
        switch(j&3){
            case 0:return iova[txPage]+tb_wlfw::tgtOffset;
            case 2:return sizeof(tb_wlfw::tgtRequest);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#endif
#if TB321FU_WLFW_BDF
    if(bdf && (!tgt || !mem || !host || !service || !armed || !bdf->valid()))return ~0u;
    constexpr unsigned firstBdf=length[commands]/4+5*4;
    if(bdf && j>=firstBdf && j<firstBdf+4*bdf->posted){
        const unsigned k=(j-firstBdf)/4;
        switch(j&3){
            case 0:return iova[txPage];
            case 2:return tb_wlfw::bdf::frameSize(bdf->item[k]);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#if TB321FU_WLFW_M3
    if(bdf && bdf->m3 && j>=firstBdf+4*bdf->posted && j<firstBdf+4*bdf->posted+4){
        switch(j&3){
            case 0:return iova[txPage];
            case 2:return tb_wlfw::m3::frameSize;
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
    if(bdf && bdf->qdss && j>=firstBdf+4*bdf->posted+4 && j<firstBdf+4*bdf->posted+8){
        switch(j&3){
            case 0:return iova[txPage];
            case 2:return tb_wlfw::qdss::frameSize(0);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
    if(bdf && bdf->qdssSecond && j>=firstBdf+4*bdf->posted+8 && j<firstBdf+4*bdf->posted+12){
        switch(j&3){
            case 0:return iova[txPage];
            case 2:return tb_wlfw::qdss::frameSize(1);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
    if(bdf && bdf->wlan.count && j>=firstBdf+4*bdf->posted+12 &&
       j<firstBdf+4*bdf->posted+12+4*bdf->wlan.count){
        const unsigned k=(j-firstBdf-4*bdf->posted-12)/4;
        switch(j&3){
            case 0:return iova[txPage];
            case 2:return bdf->wlan.size(k);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#endif
#endif
#if TB321FU_WLFW_HOST
    if(host && (!service || !armed))return ~0u;
    if(host && j>=length[commands]/4+8 && j<length[commands]/4+12){
        switch(j&3){
            case 0:return iova[txPage]+tb_wlfw::hostOffset;
            case 2:return sizeof(tb_wlfw::host);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#else
    if(host)return ~0u;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER==24
    if(service && !armed)return ~0u;
    if(service && j>=length[commands]/4+4 && j<length[commands]/4+8){
        switch(j&3){
            case 0:return iova[txPage]+tb_wlfw::offset;
            case 2:return sizeof(tb_wlfw::request);
            case 3:return 0x20000|(1u<<9);
        }
        return 0;
    }
#else
    if(service)return ~0u;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
    if(armed && j>=length[commands]/4 && j<words){
        const unsigned ch=(j-length[commands]/4)/(txBytes/4);
        const unsigned slot=((j-length[commands]/4)%(txBytes/4))/4;
        unsigned rxSlots=receivers;
#if TB321FU_WLFW_BDF
        if(bdf)rxSlots+=bdf->receives;
#if TB321FU_WLFW_M3
        if(bdf && bdf->m3)rxSlots+=2;
        if(bdf && bdf->qdss)++rxSlots;
        if(bdf && bdf->qdssSecond)++rxSlots;
        if(bdf)rxSlots+=bdf->wlan.slots();
#endif
#endif
        if(ch>1 || slot>=(ch?rxSlots:1))return 0;
        const unsigned page=ch?rxPage+slot:txPage;
        // Transfer, IEOT, no chaining or BEI. All high words are zero.
        switch(j&3){case 0:return iova[page];case 2:return length[page];case 3:return 0x20000|(1u<<9);}
        return 0;
    }
#else
    if(armed)return ~0u;
#endif
    return j<n*4 && j%4==3?command(j/4):0;
}
inline bool enqueueCommand(uint32_t *p,unsigned available,unsigned n,bool armed=false,bool service=false,bool host=false,bool mem=false,bool tgt=false,const BdfPlan *bdf=nullptr){
    if(!space(p,available) || n>=slots)return false;
    if(service && (!armed || n<2))return false;
    if(host && !service)return false;
    if(mem && !host)return false;
    if(tgt && !mem)return false;
    if(bdf && !tgt)return false;
#if !TB321FU_WLFW_MEM
    if(mem)return false;
#endif
#if !TB321FU_WLFW_HOST
    if(host)return false;
#endif
#if !defined(TB321FU_WCN_POWER) || TB321FU_WCN_POWER!=24
    if(service)return false;
#endif
    unsigned *ctx=p+cr*words;
    if(ctx[3]!=base || ctx[4] || ctx[5]!=length[commands] || ctx[6] || ctx[8] ||
       ctx[9]!=base+16*n || ctx[10] || ctx[7]<base || ctx[7]>ctx[9] || (ctx[7]&15))return false;
    auto *ring=p+commands*words;
    for(unsigned j=0;j<words;j++)if(ring[j]!=commandWord(j,n,armed,service,host,mem,tgt,bdf))return false;
    ring[n*4+3]=command(n);
    ctx[9]=base+16*(n+1);
    return true;
}
// CHSTATE is bits 7:0, BRSTMODE bits 9:8. The WCN7850 in
// sample 32292015 wrote back only the RUNNING state. Linux also
// permits a masked update which leaves the host burst setting intact.
// The host never writes a changed mode or assumes a transfer occurred.
constexpr bool state(unsigned ch,unsigned done,unsigned actual){
    if(ch>=chans || done>slots)return false;
    if(done<=ch)return actual==0x201;
    unsigned expect=done<slots-ch?2:0;
    return actual==expect || actual==(0x200|expect);
}
// During an in-flight issue the device may update the command read
// pointer and the two channel states. No data buffer has been posted.
inline bool expected(unsigned i,unsigned j,unsigned actual,unsigned requested,unsigned completed){
    if(requested>slots || completed>requested || requested-completed>1)return false;
    if(i==cc0 && j>=uplink*11 && j<(downlink+1)*11){
        unsigned ch=j/11-uplink;
        if(j%11)return actual==word(ch,j%11);
        return state(ch,completed,actual) || state(ch,requested,actual);
    }
    if(i==cr && j==7){
        // Completion comes from ER0. A stationary CR.RP is permitted;
        // otherwise it must point to exactly this transaction boundary.
        return actual==base || actual==base+completed*16 || actual==base+requested*16;
    }
    if(i==cr && j==9)return actual==base+requested*16;
    if(i==commands)return actual==(j<requested*4 && j%4==3?command(j/4):0);
    return actual==value(i,j);
}
}
