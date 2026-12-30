// SPDX-License-Identifier: BSD-2-Clause-Patent
// Timed WCN7850 test. No other DMA client shares these data pages or
// context. Firmware and the separate runtime data page use the DTBO 36 pool.
#pragma once
#include "Tb321fuPcieRoutes.h"
#if (TB321FU_WLFW_WORK20 && ((TB321FU_WLFW_WORK20<4 || TB321FU_WLFW_WORK20>25) || TB321FU_WLFW_SLOT507!=1)) || \
    ((TB321FU_WLFW_WORK20>=8 && TB321FU_WLFW_WORK20<=25) != (TB321FU_WLFW_INIT20==1)) || (TB321FU_WLFW_INIT20 && TB321FU_WLFW_INIT20!=1)
#error WORK20 requires a recorded MISSION layout and slot 507 profile
#endif
#if TB321FU_WLFW_SLOT507
#if TB321FU_WLFW_SLOT507!=1 || TB321FU_WLFW_LATE!=1 || TB321FU_WLFW_DATA20!=1 || TB321FU_WLFW_DATA21!=1 || TB321FU_WLFW_WAIT!=10 || TB321FU_WCN_POWER!=24
#error Slot 507 requires the late MISSION profile
#endif
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=15
#include "Tb321fuWcnVector.h"
#if TB321FU_WCN_POWER>=16
#include "Tb321fuMhiQueues.h"
#if TB321FU_WCN_POWER>=20
#include "Tb321fuWcnWork.h"
#if TB321FU_WLFW_DATA21
#include "Tb321fuWcnData21.h"
#if TB321FU_WLFW_DATA20
#include "Tb321fuWcnData20.h"
#endif
#endif
#endif
#endif
#endif
namespace tb_wlan_dma {
constexpr uint64_t ramStart=0x8c007c000ull,ramEnd=ramStart+0x300000000ull;
constexpr uint32_t iova=0x98000000,slot=106,bank=69,stream=0x80001401;
constexpr unsigned page=4096;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=15
#if TB321FU_WLFW_MEM
constexpr unsigned leaves=16, payloadPages=tb_wlan_vector::imagePages, vectorPages=1;
constexpr unsigned memFirst[2]={5*512,10*512};
constexpr unsigned memPages[2]={1840,2064};
constexpr uint32_t memIova[2]={iova+memFirst[0]*page,iova+memFirst[1]*page};
#if TB321FU_WLFW_M3
constexpr unsigned m3Pages=74,m3First=memFirst[1]+memPages[1]+512;
constexpr uint32_t m3Iova=iova+m3First*page;
static_assert(m3Pages*page>=299660 && m3First+m3Pages<=leaves*512,"separated M3 DMA map");
#endif
static_assert(memIova[0]==0x98a00000u && memIova[1]==0x99400000u &&
              memPages[0]*page==7536640u && memPages[1]*page==8454144u &&
              memFirst[0]>=4*512+512 && memFirst[0]+memPages[0]+512<=memFirst[1] &&
              memFirst[1]+memPages[1]+512<=leaves*512,"separated 32 MiB WLFW map");
#else
constexpr unsigned leaves=4, payloadPages=tb_wlan_vector::imagePages, vectorPages=1;
#endif
constexpr unsigned vectorSlot=(tb_wlan_vector::address-iova)/page;
static_assert(tb_wlan_vector::base==iova && vectorSlot>payloadPages && vectorSlot<4*512 &&
              (tb_wlan_vector::address&(page-1))==0,"separated firmware and vector");
#else
constexpr unsigned leaves=1, payloadPages=128, vectorPages=0, vectorSlot=0;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=16
constexpr unsigned queues=tb_mhi_mem::count;
static_assert(tb_mhi_mem::first>tb_wlan_vector::address+page && tb_mhi_mem::last<iova+leaves*0x200000 &&
              tb_mhi_mem::bytes==page && queues==(TB321FU_WCN_POWER>=23?16+tb_mhi_mem::bdfRx:7),"MHI queue range");
#else
constexpr unsigned queues=0;
#endif
constexpr unsigned tablePages=2+leaves,tableBytes=tablePages*page,pages=payloadPages+vectorPages+queues;
constexpr unsigned queueOffset=tableBytes+(payloadPages+vectorPages)*page;
constexpr unsigned cellCount=1+leaves+pages;
constexpr unsigned size=pages*page,shadowOffset=size+tableBytes,queueBytes=queues*page;
static_assert(shadowOffset==queueOffset+queueBytes,"bounded MHI queues");
#if TB321FU_WLFW_RX_GAP && (TB321FU_WLFW_RX_GAP!=1 || TB321FU_WLFW_PIN!=1 || TB321FU_WLFW_PIN_HOLD)
#error "Receive timing needs the isolated WALTEST pin test with no preceding delay"
#endif
#if TB321FU_WLFW_PIN_HOLD && (TB321FU_WLFW_PIN_HOLD!=1 || TB321FU_WLFW_PIN!=1)
#error "Holding the prior exchange requires the paired notification test"
#endif
#if TB321FU_WLFW_PIN && (TB321FU_WLFW_PIN!=1 || TB321FU_WLFW_WALTEST!=1 || TB321FU_WLFW_DATA21!=1 || TB321FU_WLFW_MISSION || TB321FU_WLFW_CONFIG)
#error "Extra RX requires isolated WALTEST, OFF, and the private initialized data copy"
#endif
#if TB321FU_WLFW_DATA21
#if TB321FU_WCN_POWER!=24 || TB321FU_WLFW_M3!=1 || TB321FU_WLFW_DATA21!=1 || \
    !((TB321FU_WLFW_WALTEST==1 && !TB321FU_WLFW_CONFIG && !TB321FU_WLFW_MISSION) || \
    (!TB321FU_WLFW_WALTEST && TB321FU_WLFW_CONFIG==1 && (!TB321FU_WLFW_MISSION || TB321FU_WLFW_MISSION==1)))
#error "WLAN initialized data mapping requires a dedicated post-FW_READY test"
#endif
constexpr unsigned scratchBytes=page;
static_assert(tb_wcn_data21::page==page && tb_wcn_data21::bytes==tb_wlan_vector::imageBytes &&
              !tb_wcn_work::window(tb_wcn_data21::slot) && (queues==52 || queues==53),"separate page");
#else
constexpr unsigned scratchBytes=0;
#endif
#if TB321FU_WLFW_DATA20
#if TB321FU_WLFW_DATA20!=1 || TB321FU_WLFW_DATA21!=1 || TB321FU_WLFW_MISSION!=1 || TB321FU_WLFW_CONFIG!=1 || TB321FU_WLFW_WALTEST || TB321FU_WLFW_PIN
#error "MISSION data requires configured MISSION with separate initialized data"
#endif
constexpr unsigned work20Offset=shadowOffset+scratchBytes,work20Bytes=tb_wcn_data20::storage;
static_assert(queues==53 && scratchBytes==page && tb_wcn_data20::page==page &&
              tb_wcn_data20::bytes==tb_wlan_vector::imageBytes &&
              (tb_wcn_data20::slots[tb_wcn_data20::count-1]+1)*page<=tb_wcn_data21::offset,"separate non-executable MISSION workspace");
#else
constexpr unsigned work20Bytes=0;
#endif
constexpr unsigned allocated=shadowOffset+scratchBytes+work20Bytes;
constexpr unsigned smr=0x800+4*slot,s2cr=0xc00+4*slot,cbar=0x1000+bank*4,cba2r=0x1800+bank*4;
constexpr uint64_t readOnly=0x60000000000fc3ull; // XN, nG, AF, ISH, RO, EL0, page
constexpr uint32_t faultBits=0xc00001fe;
constexpr unsigned root=iova>>30, mid=512+((iova>>21)&511);
static_assert((iova&0x1fffff)==0 && mid+leaves<=1024 && iova+leaves*0x200000<=0xb0000000 &&
              (queues==53 ? (pages==1612 && cellCount==1+leaves+1612 && shadowOffset==(2+leaves+1612)*page) :
               queues==52 ? (pages==1611 && cellCount==1+leaves+1611 && shadowOffset==(2+leaves+1611)*page) :
               queues==50 ? (pages==1609 && cellCount==1+leaves+1609 && allocated==(2+leaves+1609)*page) :
               queues==48 ? (pages==1607 && cellCount==1+leaves+1607 && allocated==(2+leaves+1607)*page) :
               queues==16 ? (pages==1575 && cellCount==1+leaves+1575 && allocated==(2+leaves+1575)*page) :
               queues ? (pages==1566 && cellCount==1571 && allocated==0x624000) :
               vectorPages ? (pages==1559 && cellCount==1564 && allocated==0x61d000) :
                             (pages==128 && cellCount==130 && allocated==0x83000)), "stock PCIe IOVA");
constexpr bool valid(uint64_t address){return address>=ramStart && address<=ramEnd-allocated && !(address&4095);}
inline uint64_t descriptor(uint64_t pa,unsigned i,uint64_t m0=0,uint64_t m1=0,uint64_t m2=0) {
    (void)m0;(void)m1;(void)m2;
    if(i==root)return (pa+page)|3;
    if(i>=mid && i<mid+leaves)return (pa+(2+i-mid)*page)|3;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=20
    static_assert(tb_wcn_work::end<=payloadPages*page && tb_wcn_work::page==page,"work data page");
    if(i>=1024 && i<1024+payloadPages && tb_wcn_work::window(i-1024))
        return (pa+tableBytes+(i-1024)*page)|(readOnly&~0x80ull);
#endif
#if TB321FU_WLFW_DATA21
    if(i==1024+tb_wcn_data21::slot)return (pa+shadowOffset)|(readOnly&~0x80ull);
#endif
#if TB321FU_WLFW_DATA20
    for(unsigned n=0;n<tb_wcn_data20::count;++n)
        if(i==1024+tb_wcn_data20::slots[n])return (pa+work20Offset+n*page)|(readOnly&~0x80ull);
#endif
    if(i>=1024 && i<1024+payloadPages)return (pa+tableBytes+(i-1024)*page)|readOnly;
    if(vectorPages && i==1024+vectorSlot)return (pa+tableBytes+payloadPages*page)|readOnly;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=16
    for(unsigned q=0;q<queues;q++){
        if(i!=1024+(tb_mhi_mem::iova[q]-iova)/page)continue;
        auto perms=tb_mhi_mem::writable(q)?(readOnly&~0x80ull):readOnly;
        return (pa+queueOffset+q*page)|perms;
    }
#endif
#if TB321FU_WLFW_MEM
    if(m0 && m1){
        if(i>=1024+memFirst[0] && i<1024+memFirst[0]+memPages[0])
            return (m0+uint64_t(i-(1024+memFirst[0]))*page)|(readOnly&~0x80ull);
        if(i>=1024+memFirst[1] && i<1024+memFirst[1]+memPages[1])
            return (m1+uint64_t(i-(1024+memFirst[1]))*page)|(readOnly&~0x80ull);
    }
#if TB321FU_WLFW_M3
    if(m2 && i>=1024+m3First && i<1024+m3First+m3Pages)
        return (m2+uint64_t(i-(1024+m3First))*page)|(readOnly&~0x80ull);
#endif
#endif
    return 0;
}
inline bool tables(uint64_t *t,uint64_t pa,uint64_t n,bool write,uint64_t m0=0,uint64_t m1=0,uint64_t m2=0) {
    if(!valid(pa) || n<allocated || !t || (reinterpret_cast<uintptr_t>(t)&4095))return false;
    if(m0 || m1 || m2){
#if TB321FU_WLFW_MEM
        const uint64_t b0=uint64_t(memPages[0])*page,b1=uint64_t(memPages[1])*page;
        auto apart=[](uint64_t a,uint64_t x,uint64_t b,uint64_t y){return a<b?b-a>=x:a-b>=y;};
        if(!m0 || !m1 || (m0&4095) || (m1&4095) || m0<ramStart || m0>ramEnd-b0 ||
           m1<ramStart || m1>ramEnd-b1 || !apart(m0,b0,pa,allocated) ||
           !apart(m1,b1,pa,allocated) || !apart(m0,b0,m1,b1))return false;
#if TB321FU_WLFW_M3
        if(m2){
            const uint64_t b2=uint64_t(m3Pages)*page;
            if((m2&4095) || m2<ramStart || m2>ramEnd-b2 ||
               !apart(m2,b2,pa,allocated) || !apart(m2,b2,m0,b0) || !apart(m2,b2,m1,b1))return false;
        }
#else
        if(m2)return false;
#endif
#else
        return false;
#endif
    }
    for(unsigned i=0;i<tableBytes/8;i++){
        auto expected=descriptor(pa,i,m0,m1,m2);
        if(write)t[i]=expected;
        else if(t[i]!=expected)return false;
    }
    return true;
}
struct Context {
    uint64_t table=0;
    uint32_t before=0,after=0,prior=0,fsr=0;
    unsigned stage=0,attempt=0,original=0;
    bool configured=false,installed=false,detached=false;
    template<class M,class B> bool owned(M &m,B &b)const {
        return installed && configured && !detached && valid(table) &&
            m.get(smr)==stream && m.get(s2cr)==bank && m.get(cbar)==0x10000 &&
            m.get(cba2r)==1 && b.get(0)==0x21 && b.get(0x10)==after &&
            b.get(0x30)==0x800020 && b.get(0x38)==0xff && b.get(0x20)==uint32_t(table) &&
            b.get(0x24)==uint32_t(table>>32) && !m.get(0x48) && !(b.get(0x58)&faultBits);
    }
    template<class M,class B> bool stop(M &m,B &b){
        if(!stage || detached)return false;
        // Never clear an entry that has changed owner. No CBAR writeback.
        if(attempt>=2 && m.get(smr)==stream && m.get(s2cr)==bank)m.set(smr,0);
        if(m.get(smr))return false;
        if(attempt && m.get(s2cr)==bank)m.set(s2cr,0x20000);
        if(m.get(s2cr)!=0x20000)return false;
        if(stage>=3) {
            if(b.get(0)!=0 && b.get(0)!=0x21)return false;
            b.set(0,0);
            if(b.get(0) || !b.sync())return false;
        }
        detached=true;
        installed=false;
        fsr=b.get(0x58);
        return !(fsr&faultBits) && !m.get(0x48) && m.get(cbar)==0x10000 && m.get(cba2r)==1;
    }
    template<class M,class B> int install(M &m,B &b,uint64_t pa){
        tb_pcie::Routes r{};
        if(stage || !valid(pa) || !r.observe(m))return 101;
        prior=b.get(0);
        if((prior&1) || b.get(0x58))return 102;
        tb_pcie::Routes repeat{};
        if(!repeat.observe(m) || prior!=b.get(0))return 103;
        table=pa;stage=1;
        b.set(0,0);
        if(b.get(0))return 104;
        m.set(cba2r,1);m.set(cbar,0x10000);
        if(m.get(cba2r)!=1 || m.get(cbar)!=0x10000)return 105;
        stage=2;
        before=b.get(0x10);
        const uint32_t offsets[]={0x10,0x30,0x20,0x24,0x38};
        const uint32_t target[]={0x38001,0x800020,uint32_t(pa),uint32_t(pa>>32),0xff};
        for(unsigned i=0;i<5;i++){
            b.set(offsets[i],target[i]);
            if(b.get(offsets[i])!=target[i] && (i || (before&0x60)!=0x60 || b.get(offsets[i])!=0x38061))return 106;
        }
        after=b.get(0x10);stage=3;
        if(!b.sync() || (b.get(0x58)&faultBits))return 107;
        b.set(0,0x21);
        if(b.get(0)!=0x21 || (b.get(0x58)&faultBits))return 108;
        configured=true;
        stage=4;
        if(m.get(smr) || m.get(s2cr)!=0x20000 || m.get(0x48))return 109;
        attempt=1;m.set(s2cr,bank);
        if(m.get(s2cr)!=bank || m.get(smr))return 110;
        attempt=2;m.set(smr,stream);
        if(m.get(smr)!=stream)return 111;
        installed=true;stage=5;
        return owned(m,b)?0:112;
    }
};
}
