// SPDX-License-Identifier: BSD-2-Clause-Patent
// Reuse the HELLO pages. Each additional transaction needs the exact
// previous reply, a stopped bus and a separate bounded permit.
#pragma once
#include "Tb321fuMhiPackets.h"
#if TB321FU_WLFW_WAIT
#include "Tb321fuWlfwIndication.h"
#endif
#if !defined(TB321FU_WCN_POWER) || TB321FU_WCN_POWER!=24
#error Dedicated WCN7850 firmware-service test only
#endif
namespace tb_mhi_ipc {
constexpr unsigned serviceTail=begin(0)+32,afterHello=iova[data]+48,afterReply=iova[data]+80;
static_assert(serviceTail==0x9870c820 && !writable(txPage) && !writable(commands) &&
              writable(rxPage+2) && afterReply==0x9870a050,"fixed WLFW rings");
constexpr bool serviceGrant(unsigned step,unsigned off,unsigned v){
    return step<2 && off==doorbell(0)+(step?0:4) && v==(step?serviceTail:0);
}
constexpr unsigned sendWord(unsigned j){
    if(j<sizeof(tb_wcn_qrtr::greet)/4)return tb_wcn_qrtr::greet[j];
    if(j>=tb_wlfw::offset/4 && j<tb_wlfw::offset/4+sizeof(tb_wlfw::request)/4)
        return tb_wlfw::request[j-tb_wlfw::offset/4];
    return 0;
}
#if TB321FU_WLFW_WAIT
static_assert(TB321FU_WLFW_WAIT==1 || TB321FU_WLFW_WAIT==10,"unexpected WLFW deadline");
constexpr unsigned waitBudgetMs=TB321FU_WLFW_WAIT==10?10000:2000;
constexpr unsigned serviceLimit=afterReply+(receivers-3)*16;
static_assert(receivers==8 && serviceLimit==0x9870a0a0 && count==rxPage+receivers+bdfRx,"fixed RX budget");
#else
constexpr unsigned serviceLimit=afterReply;
#endif
#if TB321FU_WLFW_HOST
constexpr unsigned hostTail=serviceTail+16,afterHost=afterReply+32,hostLimit=serviceLimit+16;
static_assert(hostTail==0x9870c830 && afterHost==0x9870a070 && hostLimit==0x9870a0b0 &&
              hostLimit==iova[data]+(receivers+3)*16,"one more TX, same receive budget");
constexpr bool hostGrant(unsigned step,unsigned off,unsigned value){
    return step<2 && off==doorbell(0)+(step?0:4) && value==(step?hostTail:0);
}
constexpr unsigned hostWord(unsigned j){
    if(j>=tb_wlfw::hostOffset/4 && j<tb_wlfw::hostOffset/4+sizeof(tb_wlfw::host)/4)
        return tb_wlfw::host[j-tb_wlfw::hostOffset/4];
    return sendWord(j);
}
#if TB321FU_WLFW_MEM
constexpr unsigned memTail=hostTail+16,beforeMem=afterHost+16,afterMem=beforeMem+32,memLimit=iova[data]+(receivers+4)*16;
static_assert(memTail==0x9870c840 && beforeMem==0x9870a080 && afterMem==0x9870a0a0 && memLimit==0x9870a0c0,
              "fourth TX, same eight preposted RX pages");
constexpr bool memGrant(unsigned step,unsigned off,unsigned value){
    return step<2 && off==doorbell(0)+(step?0:4) && value==(step?memTail:0);
}
constexpr unsigned memWord(unsigned j){
    if(j>=tb_wlfw::memOffset/4 && j<tb_wlfw::memOffset/4+sizeof(tb_wlfw::memRequest)/4)
        return tb_wlfw::memRequest[j-tb_wlfw::memOffset/4];
    return hostWord(j);
}
#if TB321FU_WLFW_TGT
constexpr unsigned tgtTail=memTail+16,beforeTgt=afterMem+16,afterTgt=beforeTgt+16,tgtLimit=iova[data]+(receivers+5)*16;
static_assert(tgtTail==0x9870c850 && beforeTgt==0x9870a0b0 && afterTgt==0x9870a0c0 && tgtLimit==0x9870a0d0,
              "fifth TX, same eight preposted RX pages");
constexpr bool tgtGrant(unsigned step,unsigned off,unsigned value){
    return step<2 && off==doorbell(0)+(step?0:4) && value==(step?tgtTail:0);
}
constexpr unsigned tgtWord(unsigned j){
    if(j>=tb_wlfw::tgtOffset/4 && j<tb_wlfw::tgtOffset/4+sizeof(tb_wlfw::tgtRequest)/4)
        return tb_wlfw::tgtRequest[j-tb_wlfw::tgtOffset/4];
    return memWord(j);
}
#endif
#if TB321FU_WLFW_BDF
constexpr unsigned bdfStart=tgtLimit;
constexpr unsigned bdfLimit=bdfStart+16*(BdfPlan::limit+bdfRx);
static_assert(bdfStart==0x9870a0d0 && tb_wlfw::bdf::fileChunks<=bdfRx &&
              bdfLimit<iova[data]+length[data] && receivers+bdfRx<txBytes/16 &&
              5+BdfPlan::limit<txBytes/16,"bounded transfer and event rings");
constexpr unsigned bdfTail(const BdfPlan &plan,unsigned ch){
    const unsigned shared=unsigned(plan.qdss)+unsigned(plan.qdssSecond);
    return ch?advance(1)+16*(plan.receives+2*unsigned(plan.m3)+shared+plan.wlan.slots()):
              tgtTail+16*(plan.posted+unsigned(plan.m3)+shared+plan.wlan.count);
}
constexpr unsigned bdfEnd(const BdfPlan &plan){return iova[data]+16*plan.end();}
constexpr unsigned bdfFinalEnd(const BdfPlan &plan){
    return bdfEnd(plan)+16*(2*unsigned(plan.qdss)+2*unsigned(plan.qdssSecond)+unsigned(plan.fwReady)+plan.wlan.events());
}
constexpr unsigned bdfWrites(const BdfPlan &plan){return plan.last()==tb_wlfw::bdf::resume?2:4;}
constexpr bool bdfGrant(const BdfPlan &plan,unsigned step,unsigned off,unsigned value){
    const unsigned ch=step+2<bdfWrites(plan);
    return plan.valid() && step<bdfWrites(plan) && off==doorbell(ch)+(step%2?0:4) &&
           value==(step%2?bdfTail(plan,ch):0);
}
#if TB321FU_WLFW_M3
static_assert(tb_wlfw::bdf::fileChunks+4+WlanPlan::maxSlots==bdfRx,"post-init RX capacity");
#if TB321FU_WLFW_PIN
// Diagnostic only. Inspect fixed, CPU-owned buffers after both masters stop.
// A status or a partial record here never advances the transaction state.
struct PinTrace {
    uint32_t ctrlEvents=0,dataEvents=0,order=0,notice=0,reply=0,extra=0;
    bool same(const PinTrace &r)const{
        return ctrlEvents==r.ctrlEvents && dataEvents==r.dataEvents && order==r.order &&
               notice==r.notice && reply==r.reply && extra==r.extra;
    }
    bool read(const uint32_t *p,unsigned capacity,const BdfPlan &plan){
        if(!p || (uintptr_t(p)&4095) || capacity!=count*bytes || !plan.valid() ||
           !plan.fwReady || plan.wlan.last()!=WlanOp::off || !plan.wlan.pins() ||
           plan.wlan.txn()!=39 || plan.receives!=tb_wlfw::bdf::fileChunks ||
           plan.posted!=37 || plan.wlan.slots()!=3)return false;
        const unsigned end=bdfFinalEnd(plan),first=end-48;
        const unsigned c=p[ec*words+7],d=p[ec*words+18];
        if(!aligned(c,control) || !aligned(d,data) || d<first || d>end ||
           end>iova[data]+length[data] || first<iova[data])return false;
        ctrlEvents=(c-iova[control])/16;
        dataEvents=(d-first)/16;
        if(ctrlEvents>5){
            const auto *v=p+control*words+20;
            const unsigned kind=(v[3]>>16)&255;
            if(!v[0] && !v[1] && !(v[2]&0xffffffu) &&
               (kind==32 || kind==64) && v[3]==(kind<<16))extra=(kind<<8)|(v[2]>>24);
        }
        const auto *v=p+data*words+(first-iova[data])/4;
        const unsigned tx=bdfTail(plan,0)-16,rx=bdfTail(plan,1)-32;
        for(unsigned k=0;k<dataEvents;++k,v+=4){
            unsigned kind=15;
            if(!v[1]){
                if(v[0]==tx && v[2]==0x2000034 && v[3]==0x14220000)kind=1;
                if(v[2]==0x2000030 && v[3]==0x15220000){
                    if(v[0]==rx)kind=2;
                    if(v[0]==rx+16)kind=3;
                }
            }
            order=(order<<4)|kind;
        }
        const auto *src=p+(count-2)*words;
        notice=pinNotification(src,bytes);
        reply=tb_wlfw::wlanmode::acceptedResponse(src+words,48,39,unsigned(WlanOp::off));
        if(reply)for(unsigned k=12;k<words;++k)if(src[words+k]){reply=0;break;}
        return true;
    }
};
#endif
constexpr bool wlanModeGrant(const BdfPlan &plan,unsigned step,unsigned off,unsigned value){
    const unsigned ch=step+2<plan.wlan.writes();
    return plan.valid() && plan.wlan.count && step<plan.wlan.writes() &&
           off==doorbell(ch)+(step%2?0:4) && value==(step%2?bdfTail(plan,ch):0);
}
constexpr unsigned m3Start(const BdfPlan &plan){return bdfEnd(plan)-32;}
constexpr unsigned m3Writes=4;
constexpr bool m3Grant(const BdfPlan &plan,unsigned step,unsigned off,unsigned value){
    const unsigned ch=step+2<m3Writes;
    return plan.valid() && plan.m3 && step<m3Writes &&
           off==doorbell(ch)+(step%2?0:4) && value==(step%2?bdfTail(plan,ch):0);
}
constexpr unsigned qdssWrites=4;
constexpr bool qdssGrant(const BdfPlan &plan,unsigned step,unsigned off,unsigned value){
    const unsigned ch=step+2<qdssWrites;
    return plan.valid() && plan.qdss && step<qdssWrites &&
           off==doorbell(ch)+(step%2?0:4) && value==(step%2?bdfTail(plan,ch):0);
}
constexpr unsigned qdssSecondWrites=4;
constexpr bool qdssSecondGrant(const BdfPlan &plan,unsigned step,unsigned off,unsigned value){
    const unsigned ch=step+2<qdssSecondWrites;
    return plan.valid() && plan.qdssSecond && step<qdssSecondWrites &&
           off==doorbell(ch)+(step%2?0:4) && value==(step%2?bdfTail(plan,ch):0);
}
#endif
#endif
#endif
#endif
struct Service {
    // Slot of the first TX completion in the original three-event batch.
    // Retain the order to reject a changed prefix on every later inspection.
    unsigned prefix=0,events=0,secondTx=0;
    tb_wlfw::Reply reply{};
#if TB321FU_WLFW_HOST
    bool hostPosted=false,hostReply=false;
    unsigned registeredTx=0,thirdTx=0,memSegments=0,memConfigs=0,memProtected=0;
    uint64_t memBytes=0;
    uint32_t size0=0,size1=0,kind0=0,kind1=0;
#if TB321FU_WLFW_MEM
    bool memPosted=false,memReply=false;
    unsigned hostTx=0,fourthTx=0;
#endif
#if TB321FU_WLFW_TGT
    bool tgtPosted=false,tgtReply=false;
    unsigned tgtTx=0,fifthTx=0;
#endif
#if TB321FU_WLFW_BDF
    const BdfPlan *plan=nullptr;
    unsigned bdfReplies=0,bdfSent=0,board=~0u;
    bool resumePending=false,fwReady=false;
#endif
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
    bool m3Posted=false,m3Reply=false;
    unsigned m3Tx=0;
    bool qdssTx=false,qdssDone=false;
    bool qdss2Tx=false,qdss2Done=false;
    unsigned modeTx=0,modeDone=0,rxFirst=0;
    unsigned pinTx=0,pinValue=0;
    WlanReplyIssue replyIssue{};
    bool modeConfirm=false;
#endif
    bool fresh()const{
        return reply.size==60 && !reply.result && !reply.error && reply.hasStatus==1 && !reply.status;
    }
#endif
#if TB321FU_WLFW_WAIT
    unsigned expectedEnd=0,indications=0;
    uint64_t fingerprint=14695981039346656037ull;
    bool indication(const uint32_t *src,unsigned size){
        tb_wlfw::Indication x{};
        if(!tb_wlfw::inspectIndication(src,size,x))return false;
#if TB321FU_WLFW_HOST
        const unsigned prior=indications;
        if(hostPosted && x.message==0x35){
            memSegments=x.segments;memBytes=x.totalBytes;
            memConfigs=x.configs;memProtected=x.protectedConfigs;
            size0=x.leadingSize[0];size1=x.leadingSize[1];
            kind0=x.leadingKind[0];kind1=x.leadingKind[1];
        }
#endif
        switch(x.message){
            case 0x21:indications|=1;break;
            case 0x37:indications|=2;break;
            case 0x38:indications|=4;break;
            case 0x35:indications|=8;break;
            default:return false;
        }
#if TB321FU_WLFW_HOST
        if(hostPosted && prior==indications)return false;
#endif
        // Compare stopped snapshots without retaining any addresses or payload.
        for(unsigned j=0;j<size/4;++j)fingerprint=(fingerprint^src[j])*1099511628211ull;
        return true;
    }
#endif
    bool same(const Service &b)const{
#if TB321FU_WLFW_WAIT
        if(expectedEnd!=b.expectedEnd || indications!=b.indications || fingerprint!=b.fingerprint)return false;
#endif
#if TB321FU_WLFW_HOST
        if(hostPosted!=b.hostPosted || registeredTx!=b.registeredTx || thirdTx!=b.thirdTx ||
           hostReply!=b.hostReply || memSegments!=b.memSegments || memBytes!=b.memBytes ||
           memConfigs!=b.memConfigs || memProtected!=b.memProtected ||
           size0!=b.size0 || size1!=b.size1 || kind0!=b.kind0 || kind1!=b.kind1)return false;
#if TB321FU_WLFW_MEM
        if(memPosted!=b.memPosted || memReply!=b.memReply || hostTx!=b.hostTx || fourthTx!=b.fourthTx)return false;
#endif
#if TB321FU_WLFW_TGT
        if(tgtPosted!=b.tgtPosted || tgtReply!=b.tgtReply || tgtTx!=b.tgtTx || fifthTx!=b.fifthTx)return false;
#endif
#if TB321FU_WLFW_BDF
        if(plan!=b.plan || bdfReplies!=b.bdfReplies || bdfSent!=b.bdfSent ||
           board!=b.board || resumePending!=b.resumePending)return false;
#if TB321FU_WLFW_M3
        if(m3Posted!=b.m3Posted || m3Reply!=b.m3Reply || m3Tx!=b.m3Tx || fwReady!=b.fwReady ||
           qdssTx!=b.qdssTx || qdssDone!=b.qdssDone || qdss2Tx!=b.qdss2Tx || qdss2Done!=b.qdss2Done || modeTx!=b.modeTx || modeDone!=b.modeDone || rxFirst!=b.rxFirst || pinTx!=b.pinTx || pinValue!=b.pinValue || !replyIssue.same(b.replyIssue) || modeConfirm!=b.modeConfirm)return false;
#endif
#endif
#endif
        return prefix==b.prefix && events==b.events && secondTx==b.secondTx && reply.same(b.reply);
    }
    bool parse(const uint32_t *p,unsigned available,unsigned er){
        if(!space(p,available) || events || prefix<1 || prefix>3 || p[ec*words+18]!=er)return false;
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
        m3Posted=plan && plan->m3;
        fwReady=fwReady || (plan && plan->fwReady);
#endif
#if TB321FU_WLFW_HOST
#if TB321FU_WLFW_MEM
#if TB321FU_WLFW_BDF
        if(plan){
            if(!plan->valid() || bdfReplies || bdfSent || !hostPosted || (registeredTx!=4 && registeredTx!=5) || hostTx<6 || hostTx>8 ||
               !memPosted || !tgtPosted || tgtTx<9 || tgtTx>11 ||
               er<bdfStart || er>bdfLimit || (er&15))return false;
#if TB321FU_WLFW_M3
            if(plan->m3){
                const unsigned e=bdfEnd(*plan);
                const unsigned target=bdfFinalEnd(*plan);
                const bool ok=plan->wlan.count ? (er==target || (!expectedEnd && er+16*WlanPlan::exchangeEvents(plan->wlan.last())==target)) :
                    plan->fwReady ? er==e+80 : plan->qdssSecond ? (er>=e+32 && er<=e+80 && !(er&15)) : plan->qdss ? (er>=e && er<=e+32 && !(er&15)) : (er==e-32 || er==e);
                if(plan->receives!=tb_wlfw::bdf::fileChunks || !ok ||
                   !(plan->wlan.count ? plan->wlan.matches(p+txPage*words) :
                                  plan->qdssSecond ? tb_wlfw::qdss::matchesRequest(p+txPage*words,1,tb_wlfw::qdss::transaction(1)) :
                                  plan->qdss ? tb_wlfw::qdss::matchesRequest(p+txPage*words,0,tb_wlfw::qdss::transaction(0))
                                : tb_wlfw::m3::matchesRequest(p+txPage*words,tb_wlan_dma::m3Iova)))return false;
            }else
#endif
            if((er!=bdfEnd(*plan) && (expectedEnd || er!=iova[data]+16*plan->previousEvents)) ||
               !plan->previousHash || plan->previousEvents+1u+(plan->last()!=tb_wlfw::bdf::resume)!=plan->end() ||
               !plan->matches(p+txPage*words))return false;
        }else
#endif
#if TB321FU_WLFW_TGT
        if(tgtPosted){
            if(!hostPosted || (registeredTx!=4 && registeredTx!=5) || hostTx<6 || hostTx>8 ||
               !memPosted || tgtTx<9 || tgtTx>11 || (er!=beforeTgt && (er<afterTgt || er>tgtLimit || (er&15))))return false;
        }else if(tgtTx)return false;
        else
#endif
        if(memPosted){
            if(!hostPosted || (registeredTx!=4 && registeredTx!=5) || hostTx<6 || hostTx>8 ||
               (er!=beforeMem && (er<afterMem || er>memLimit || (er&15))))return false;
        }else if(hostTx)return false;
        else
#endif
        if(hostPosted){
            if((registeredTx!=4 && registeredTx!=5) || (er!=afterReply &&
               (er<afterHost || er>hostLimit || (er&15))))return false;
        }else if(registeredTx)return false;
        else
#endif
        if(er!=afterHello && (er<afterReply || er>serviceLimit || (er&15)))return false;
        for(unsigned ch=0;ch<2;++ch){
            const auto *q=p+11*(uplink+ch);
            if(!signature(ch,q[7],q[8]))return false;
        }
        const unsigned n=(er-iova[data])/16;
        unsigned tx=0,rx=0;
#if TB321FU_WLFW_BDF
        bool gotTx=false,gotRx=false,askResume=false;
#endif
        tb_wcn_qrtr::Notice notices[2]{};
        for(unsigned i=0;i<n;++i){
            const auto *v=p+data*words+i*4;
            if(v[1] || (v[2]>>16)!=0x200)return false;
            const unsigned size=v[2]&0xffff;
#if TB321FU_WLFW_HOST
#if TB321FU_WLFW_MEM
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
            if(plan && plan->m3 && i>=plan->end()-2 && i<plan->end()){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xa ||
                   board!=tb_wlfw::bdf::defaultBoard || bdfSent!=plan->posted || bdfReplies!=plan->receives)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(i==plan->end()-2){
                    if(m3Reply || m3Tx || v[3]!=0x14220000 || tx!=5+plan->posted ||
                       v[0]!=begin(0)+tx*16 || size!=tb_wlfw::m3::frameSize)return false;
                    ++tx;m3Tx=1;
                }else{
                    if(m3Reply || !m3Tx || v[3]!=0x15220000 || rx!=receivers+bdfReplies ||
                       v[0]!=begin(1)+rx*16 || rx>=count-rxPage)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(!tb_wlfw::m3::acceptedResponse(src,size))return false;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;m3Reply=true;
                }
                continue;
            }
#endif
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
            if(plan && plan->m3 && plan->qdss && i>=plan->end() && i<plan->end()+2){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xa ||
                   board!=tb_wlfw::bdf::defaultBoard || bdfSent!=plan->posted || bdfReplies!=plan->receives ||
                   m3Tx!=1 || !m3Reply)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(i==plan->end()){
                    if(qdssTx || qdssDone || v[3]!=0x14220000 || tx!=5+plan->posted+1 ||
                       v[0]!=begin(0)+tx*16 || size!=tb_wlfw::qdss::frameSize(0))return false;
                    ++tx;qdssTx=true;
                }else{
                    if(!qdssTx || qdssDone || v[3]!=0x15220000 || rx!=receivers+bdfReplies+1 ||
                       v[0]!=begin(1)+rx*16 || rx>=count-rxPage)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(!tb_wlfw::qdss::acceptedResponse(src,size,tb_wlfw::qdss::transaction(0)))return false;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;qdssDone=true;
                }
                continue;
            }
#endif
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
            if(plan && plan->m3 && plan->qdssSecond && qdssDone && i>=plan->end()+2 && i<plan->end()+4){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xa ||
                   board!=tb_wlfw::bdf::defaultBoard || bdfSent!=plan->posted || bdfReplies!=plan->receives ||
                   m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(i==plan->end()+2){
                    if(qdss2Tx || qdss2Done || v[3]!=0x14220000 || tx!=5+plan->posted+2 ||
                       v[0]!=begin(0)+tx*16 || size!=tb_wlfw::qdss::frameSize(1))return false;
                    ++tx;qdss2Tx=true;
                }else{
                    if(!qdss2Tx || qdss2Done || v[3]!=0x15220000 || rx!=receivers+bdfReplies+2 ||
                       v[0]!=begin(1)+rx*16 || rx>=count-rxPage)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(!tb_wlfw::qdss::acceptedResponse(src,size,tb_wlfw::qdss::transaction(1)))return false;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;qdss2Done=true;
                }
                continue;
            }
            if(plan && plan->m3 && plan->qdssSecond && qdss2Done && i==plan->end()+4){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xa ||
                   board!=tb_wlfw::bdf::defaultBoard || bdfSent!=plan->posted || bdfReplies!=plan->receives ||
                   m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone || !qdss2Tx)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(v[3]!=0x15220000 || rx!=receivers+bdfReplies+3 ||
                   rx>=count-rxPage || v[0]!=begin(1)+rx*16)return false;
                const auto *src=p+(rxPage+rx)*words;
                if(!indication(src,size) || indications!=0xe)return false;
                for(unsigned j=0;j<size/4;++j)fingerprint=(fingerprint^src[j])*1099511628211ull;
                for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                ++rx;fwReady=true;
                continue;
            }
#if TB321FU_WLFW_BDF && TB321FU_WLFW_M3
            if(plan && plan->m3 && plan->wlan.count && plan->fwReady && i>=plan->end()+5){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xe ||
                   board!=tb_wlfw::bdf::defaultBoard || bdfSent!=plan->posted || bdfReplies!=plan->receives ||
                   m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone || !qdss2Tx || !qdss2Done || !fwReady)return false;
                const auto &w=plan->wlan;
                if(gotTx || gotRx || modeTx>=w.count || fingerprint!=w.prefix[modeTx] ||
                   tx!=5+plan->posted+3+modeTx || rx!=receivers+bdfReplies+4+modeDone+unsigned(pinTx!=0))return false;
                const auto op=w.op[modeTx];
                const bool resume=op==WlanOp::resume;
                if(resume!=modeConfirm || (!resume && (modeDone>=w.replies || rx>=count-rxPage)))return false;
                const bool pin=WlanPlan::pinBudget && op==WlanOp::off;
                if(pin){
                    if(pinTx || rx+1>=count-rxPage)return false;
                    pinTx=pinOrder(v,n-i,begin(0)+tx*16,begin(1)+rx*16,w.size(modeTx));
                    if(!pinTx)return false;
                    if(pinTx!=1)rxFirst|=1u<<modeTx;
                }else{
                    const auto order=completion(v,n-i,begin(0)+tx*16,begin(1)+rx*16,w.size(modeTx),resume);
                    if(order==Direction::invalid)return false;
                    if(order==Direction::rxTx)rxFirst|=1u<<modeTx;
                }
                for(unsigned j=0;j<4*WlanPlan::exchangeEvents(op);++j)
                    fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(pin){
                    const auto *ind=p+(rxPage+rx)*words;
                    if(!pinNotification(ind,words*4)){
                        replyIssue.inspect(ind,38+modeDone,op);
                        return false;
                    }
                    pinValue=(ind[10]>>16)|(ind[11]<<16);
                    for(unsigned j=0;j<12;++j)fingerprint=(fingerprint^ind[j])*1099511628211ull;
                    ++i;++rx;
                }
                modeConfirm=false;
                if(!resume){
                    const auto *src=p+(rxPage+rx)*words;
                    const unsigned txn=38+modeDone;
                    if(!(op==WlanOp::config ? tb_wlfw::wlancfg::acceptedResponse(src,48,txn) :
                         tb_wlfw::wlanmode::acceptedResponse(src,48,txn,unsigned(op)))){
                        replyIssue.inspect(src,txn,op);
                        return false;
                    }
                    for(unsigned j=0;j<12;++j)fingerprint=(fingerprint^src[j])*1099511628211ull;
                    for(unsigned j=12;j<words;++j)if(src[j]){replyIssue.reason=10;return false;}
                    modeConfirm=src[4]==1;
                    ++i;++rx;++modeDone;
                }
                ++tx;++modeTx;
                continue;
            }
#endif
#endif
#if TB321FU_WLFW_BDF
            if(plan && i>=13){
                using namespace tb_wlfw::bdf;
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || fourthTx!=tgtTx ||
                   !hostReply || !memReply || !tgtReply || !fifthTx || indications!=0xa ||
                   board!=defaultBoard || bdfSent>=plan->posted)return false;
                if(i==plan->previousEvents && fingerprint!=plan->previousHash)return false;
                const unsigned op=plan->item[bdfSent];
                if(op!=(resumePending?resume:bdfReplies) || !frameSize(op))return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(v[3]==0x14220000){
                    if(gotTx || tx!=5+bdfSent || v[0]!=begin(0)+tx*16 || size!=frameSize(op))return false;
                    gotTx=true;++tx;
                }else{
                    if(gotRx || op==resume || rx!=receivers+bdfReplies || v[3]!=0x15220000 ||
                       v[0]!=begin(1)+rx*16 || rx>=receivers+plan->receives)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(!acceptedResponse(src,size,op))return false;
                    for(unsigned j=0;j<size/4;++j)fingerprint=(fingerprint^src[j])*1099511628211ull;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    askResume=src[4]==1;
                    gotRx=true;++rx;
                }
                if(gotTx && (op==resume || gotRx)){
                    if(op!=resume)++bdfReplies;
                    ++bdfSent;
                    resumePending=askResume;
                    askResume=gotTx=gotRx=false;
                }
                continue;
            }
#endif
#if TB321FU_WLFW_TGT
            if(tgtPosted && i>=11){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || !hostReply || indications!=0xa)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(v[3]==0x14220000){
                    if(tx!=4 || v[0]!=begin(0)+64 || size!=sizeof(tb_wlfw::tgtRequest))return false;
                    ++tx;fifthTx=i+1;
                }else{
                    if(v[3]!=0x15220000 || rx!=7 || rx>=receivers || v[0]!=begin(1)+rx*16)return false;
                    const auto *src=p+(rxPage+rx)*words;
#if TB321FU_WLFW_BDF
                    if(!tb_wlfw::acceptedTgtCap(src,size,&board))return false;
                    for(unsigned j=0;j<size/4;++j)fingerprint=(fingerprint^src[j])*1099511628211ull;
#else
                    if(!tb_wlfw::acceptedTgtCap(src,size))return false;
#endif
                    if(tgtReply)return false;
                    tgtReply=true;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;
                }
                continue;
            }
#endif
            if(memPosted && i>=8){
                if(!fresh() || secondTx!=registeredTx || thirdTx!=hostTx || !hostReply || !(indications&8))return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(v[3]==0x14220000){
                    if(tx!=3 || v[0]!=begin(0)+48 || size!=sizeof(tb_wlfw::memRequest))return false;
                    ++tx;fourthTx=i+1;
                }else{
                    if(v[3]!=0x15220000 || rx<5 || rx>=receivers || v[0]!=begin(1)+rx*16)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(tb_wlfw::acceptedMem(src,size)){
                        if(memReply)return false;
                        memReply=true;
                    }else{
                        if(!indication(src,size))return false;
#if TB321FU_WLFW_BDF
                        if(src[4]==1)resumePending=true;
#endif
                    }
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;
                }
                continue;
            }
#endif
            if(hostPosted && i>=5){
                if(!fresh() || secondTx!=registeredTx)return false;
                for(unsigned j=0;j<4;++j)fingerprint=(fingerprint^v[j])*1099511628211ull;
                if(v[3]==0x14220000){
                    if(tx!=2 || v[0]!=begin(0)+32 || size!=sizeof(tb_wlfw::host))return false;
                    ++tx;thirdTx=i+1;
                }else{
                    if(v[3]!=0x15220000 || rx<3 || rx>=receivers || v[0]!=begin(1)+rx*16)return false;
                    const auto *src=p+(rxPage+rx)*words;
                    if(tb_wlfw::acceptedHost(src,size)){
                        if(hostReply)return false;
                        hostReply=true;
                    }else if(!indication(src,size))return false;
                    for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                    ++rx;
                }
                continue;
            }
#endif
            if(v[3]==0x14220000) {
                if(i>=5 || v[0]!=begin(0)+tx*16 || size!=(tx?sizeof(tb_wlfw::request):sizeof(tb_wcn_qrtr::greet)) || tx>=2 ||
                   (i<3?(i+1!=prefix || tx!=0):tx!=1))return false;
                if(tx)secondTx=i+1;
                ++tx;
            }else{
                if(v[3]!=0x15220000 || v[0]!=begin(1)+rx*16 || rx>=receivers)return false;
                const auto *src=p+(rxPage+rx)*words;
                if(i<3){
                    if(rx>=2 || size!=52 || !tb_wcn_qrtr::decode(src,size,notices[rx]))return false;
                }else if(i<5){
                    if(rx!=2 || !tb_wlfw::decode(src,size,reply))return false;
#if TB321FU_WLFW_WAIT
                }else if(tx!=2 || rx!=i-2 || !indication(src,size)){
                    return false;
#endif
                }
                for(unsigned j=size/4;j<words;++j)if(src[j])return false;
                ++rx;
            }
        }
        unsigned sent=n==3?1u:2u;
#if TB321FU_WLFW_HOST
        if(hostPosted){
            if(!fresh() || secondTx!=registeredTx)return false;
#if TB321FU_WLFW_MEM
#if TB321FU_WLFW_BDF
#if TB321FU_WLFW_M3
            if(plan && plan->m3){
                if(!tgtReply || !fifthTx || !tgtPosted || !memReply || !hostReply ||
                   fourthTx!=tgtTx || thirdTx!=hostTx ||
                   !(indications==0xa || (fwReady && indications==0xe)) ||
                   board!=tb_wlfw::bdf::defaultBoard ||
                   gotTx || gotRx || bdfSent!=plan->posted || bdfReplies!=plan->receives)return false;
                const unsigned e=plan->end();
                if(n==e-2){
                    if(m3Tx || m3Reply || qdssTx || qdssDone || qdss2Tx || qdss2Done || fwReady)return false;
                    sent=5+plan->posted;
                }else if(n==e){
                    if(m3Tx!=1 || !m3Reply || qdssTx || qdssDone || qdss2Tx || qdss2Done || fwReady)return false;
                    sent=5+plan->posted+1;
                }else if(n==e+2){
                    if(!plan->qdss || m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone || qdss2Tx || qdss2Done || fwReady)return false;
                    sent=5+plan->posted+2;
                }else if(n==e+4){
                    if(!plan->qdssSecond || !plan->qdss || m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone || !qdss2Tx || !qdss2Done || fwReady)return false;
                    sent=5+plan->posted+3;
                }else if(n>=e+5){
                    const auto &w=plan->wlan;
                    if(!plan->qdssSecond || !plan->qdss || m3Tx!=1 || !m3Reply || !qdssTx || !qdssDone ||
                       !qdss2Tx || !qdss2Done || !fwReady || n!=e+5+modeTx+modeDone+unsigned(pinTx!=0))return false;
                    if(modeTx!=w.count || modeDone!=w.replies || unsigned(pinTx!=0)!=w.pins()){
                        if(!w.count || expectedEnd || modeTx+1!=w.count ||
                           modeDone+unsigned(w.last()!=WlanOp::resume)!=w.replies ||
                           unsigned(pinTx!=0)+unsigned(WlanPlan::pinBudget && w.last()==WlanOp::off)!=w.pins() ||
                           fingerprint!=w.prefix[modeTx] || (w.last()==WlanOp::resume)!=modeConfirm)return false;
                    }
                    sent=5+plan->posted+3+modeTx;
                }else return false;
            }else
#endif
            if(plan){
                if(!tgtReply || !fifthTx || !tgtPosted || !memReply || !hostReply ||
                   fourthTx!=tgtTx || thirdTx!=hostTx ||
                   !(indications==0xa || (fwReady && indications==0xe)) ||
                   board!=tb_wlfw::bdf::defaultBoard ||
                   gotTx || gotRx || rx!=receivers+bdfReplies)return false;
                if(n==plan->previousEvents){
                    if(fingerprint!=plan->previousHash || bdfSent+1!=plan->posted ||
                       plan->last()!=(resumePending?tb_wlfw::bdf::resume:bdfReplies) ||
                       !tb_wlfw::bdf::frameSize(plan->last()))return false;
                }else if(bdfSent!=plan->posted || bdfReplies!=plan->receives)return false;
                sent=5+bdfSent;
            }else
#endif
#if TB321FU_WLFW_TGT
            if(tgtPosted){
                if(!memReply || !fourthTx || thirdTx!=hostTx || !hostReply)return false;
                if(er!=beforeTgt){
                    if(!tgtReply || !fifthTx)return false;
                    sent=5;
                }else if(expectedEnd)return false;
                else sent=4;
            }else
#endif
            if(memPosted){
                if(!hostReply || thirdTx!=hostTx || !(indications&8))return false;
                if(er!=beforeMem){
                    if(!memReply || !fourthTx || ((indications&~8u)==0)!=(er==afterMem))return false;
                    sent=4;
                }else if(expectedEnd)return false;
                else sent=3;
            }else
#endif
            if(er!=afterReply){
                if(!hostReply || !thirdTx || (indications==0)!=(er==afterHost))return false;
                sent=3;
            }else if(expectedEnd)return false;
        }
#endif
        if(!tb_wlfw::endpoint(notices[0],notices[1]) || tx!=sent || rx!=n-tx)return false;
        events=n;
        return true;
    }
    bool accepts(unsigned i,unsigned j,unsigned actual,unsigned requested)const{
#if TB321FU_WLFW_HOST
#if TB321FU_WLFW_MEM
#if TB321FU_WLFW_BDF
        if(plan){
            if(i==commands)return actual==commandWord(j,requested,true,true,true,true,true,plan);
            if(i==txPage)return true; // plan->matches compared all 4096 bytes in parse()
            if(i==data)return j<4*events || !actual;
#if TB321FU_WLFW_M3
            if(plan->m3)return i>=rxPage && i<count && (i<rxPage+receivers+bdfReplies+(m3Reply?1u:0u)+(qdssDone?1u:0u)+(qdss2Done?1u:0u)+modeDone+unsigned(pinTx!=0)+(fwReady?1u:0u) || !actual);
#endif
            if(i>=rxPage && i<count)return i<rxPage+receivers+bdfReplies || !actual;
            return false;
        }
#endif
#if TB321FU_WLFW_TGT
        if(tgtPosted){
            if(i==commands)return actual==commandWord(j,requested,true,true,true,true,true);
            if(i==txPage)return actual==tgtWord(j);
            if(i==data)return j<4*events || !actual;
            if(i>=rxPage && i<count)return i<rxPage+events-(fifthTx?5:4) || !actual;
            return false;
        }
#endif
        if(memPosted){
            if(i==commands)return actual==commandWord(j,requested,true,true,true,true);
            if(i==txPage)return actual==memWord(j);
            if(i==data)return j<4*events || !actual;
            if(i>=rxPage && i<count)return i<rxPage+events-(fourthTx?4:3) || !actual;
            return false;
        }
#endif
        if(hostPosted){
            if(i==commands)return actual==commandWord(j,requested,true,true,true);
            if(i==txPage)return actual==hostWord(j);
            if(i>=rxPage && i<count)return i<rxPage+events-(thirdTx?3:2) || !actual;
        }
#endif
        if(i==commands)return actual==commandWord(j,requested,true,true);
        if(i==txPage)return actual==sendWord(j);
        if(i==data)return j<4*events || !actual;
        if(i>=rxPage && i<count)return i<rxPage+(events>=5?events-2:2) || !actual;
        return false;
    }
};
inline bool addRegistration(uint32_t *p,unsigned available,unsigned prefix){
    if(!space(p,available) || p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=afterHello ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=advance(0) || p[11*downlink+9]!=advance(1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]))return false;
    Service before{};
    before.prefix=prefix;
    if(!before.parse(p,available,afterHello))return false;
    for(unsigned j=0;j<words;++j){
        if(p[commands*words+j]!=commandWord(j,2,true) ||
           p[txPage*words+j]!=(j<sizeof(tb_wcn_qrtr::greet)/4?tb_wcn_qrtr::greet[j]:0))return false;
        if(j>=12 && p[data*words+j])return false;
    }
    for(unsigned j=(rxPage+2)*words;j<count*words;++j)if(p[j])return false;
    for(unsigned j=0;j<sizeof(tb_wlfw::request)/4;++j)
        p[txPage*words+tb_wlfw::offset/4+j]=tb_wlfw::request[j];
    for(unsigned j=length[commands]/4+4;j<length[commands]/4+8;++j)
        p[commands*words+j]=commandWord(j,2,true,true);
    p[11*uplink+9]=serviceTail;
    return true;
}

#if TB321FU_WLFW_HOST
inline bool addHost(uint32_t *p,unsigned available,unsigned prefix,unsigned second){
    if(!space(p,available) || p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=afterReply ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=serviceTail || p[11*downlink+9]!=advance(1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]))return false;
    Service prior{};
    prior.prefix=prefix;
    if(!prior.parse(p,available,afterReply) || !prior.fresh() || prior.secondTx!=second)return false;
    for(unsigned j=0;j<words;++j){
        if(p[commands*words+j]!=commandWord(j,2,true,true) || p[txPage*words+j]!=sendWord(j))return false;
        if(j>=20 && p[data*words+j])return false;
    }
    for(unsigned j=(rxPage+3)*words;j<count*words;++j)if(p[j])return false;
    for(unsigned j=0;j<sizeof(tb_wlfw::host)/4;++j)
        p[txPage*words+tb_wlfw::hostOffset/4+j]=tb_wlfw::host[j];
    for(unsigned j=length[commands]/4+8;j<length[commands]/4+12;++j)
        p[commands*words+j]=commandWord(j,2,true,true,true);
    p[11*uplink+9]=hostTail;
    return true;
}
#if TB321FU_WLFW_MEM
inline bool addMemResponse(uint32_t *p,unsigned available,unsigned prefix,unsigned second,unsigned third){
    if(!space(p,available) || p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=beforeMem ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=hostTail || p[11*downlink+9]!=advance(1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]))return false;
    Service prior{};
    prior.prefix=prefix;prior.hostPosted=true;prior.registeredTx=second;
    if(!prior.parse(p,available,beforeMem) || !prior.fresh() || prior.secondTx!=second ||
       prior.thirdTx!=third || !prior.hostReply || prior.indications!=8 ||
       prior.memSegments!=2 || prior.size0!=7536640u || prior.size1!=8454144u ||
       prior.kind0!=1 || prior.kind1!=4 || prior.memBytes!=7536640u+8454144u ||
       prior.memConfigs || prior.memProtected)return false;
    for(unsigned j=0;j<words;++j){
        if(p[commands*words+j]!=commandWord(j,2,true,true,true) || p[txPage*words+j]!=hostWord(j))return false;
        if(j>=32 && p[data*words+j])return false;
    }
    for(unsigned j=(rxPage+5)*words;j<count*words;++j)if(p[j])return false;
    for(unsigned j=0;j<sizeof(tb_wlfw::memRequest)/4;++j)
        p[txPage*words+tb_wlfw::memOffset/4+j]=tb_wlfw::memRequest[j];
    for(unsigned j=length[commands]/4+12;j<length[commands]/4+16;++j)
        p[commands*words+j]=commandWord(j,2,true,true,true,true);
    p[11*uplink+9]=memTail;
    return true;
}
#if TB321FU_WLFW_TGT
inline bool addTgtCap(uint32_t *p,unsigned available,unsigned prefix,unsigned second,unsigned third,unsigned fourth){
    if(!space(p,available) || p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=beforeTgt ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=memTail || p[11*downlink+9]!=advance(1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]))return false;
    Service prior{};
    prior.prefix=prefix;prior.hostPosted=true;prior.registeredTx=second;
    prior.memPosted=true;prior.hostTx=third;
    if(!prior.parse(p,available,beforeTgt) || !prior.fresh() || prior.secondTx!=second ||
       prior.thirdTx!=third || prior.fourthTx!=fourth || !prior.hostReply || !prior.memReply ||
       prior.events!=11 || prior.indications!=0xa || prior.tgtPosted || prior.fifthTx)return false;
    for(unsigned j=0;j<words;++j){
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true))return false;
        if(p[txPage*words+j]!=memWord(j))return false;
    }
    for(unsigned j=(rxPage+7)*words;j<count*words;++j)if(p[j])return false;
    for(unsigned j=0;j<sizeof(tb_wlfw::tgtRequest)/4;++j)
        p[txPage*words+tb_wlfw::tgtOffset/4+j]=tb_wlfw::tgtRequest[j];
    for(unsigned j=length[commands]/4+16;j<length[commands]/4+20;++j)
        p[commands*words+j]=commandWord(j,2,true,true,true,true,true);
    p[11*uplink+9]=tgtTail;
    return true;
}
#if TB321FU_WLFW_BDF
// Only transfer descriptors and channel write pointers are host-owned.
// Never synthesize a device completion or prefill a receive page.
inline bool addBdf(uint32_t *p,unsigned available,BdfPlan &plan,const Service &prior){
    if(!space(p,available) || p[ec*words+7]!=iova[control]+80 ||
       p[ec*words+18]!=bdfEnd(plan) || p[cr*words+9]!=base+32 ||
       p[11*uplink+9]!=bdfTail(plan,0) || p[11*downlink+9]!=bdfTail(plan,1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]) ||
       prior.plan!=(plan.posted?&plan:nullptr) || prior.bdfSent!=plan.posted ||
       prior.bdfReplies!=plan.receives || prior.events!=plan.end() || !prior.fresh() ||
       !prior.hostReply || !prior.memReply || !prior.tgtReply || !prior.fifthTx ||
       prior.board!=tb_wlfw::bdf::defaultBoard || prior.indications!=0xa)return false;
    for(unsigned j=0;j<words;++j){
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true,true,prior.plan))return false;
        if(!plan.posted && p[txPage*words+j]!=tgtWord(j))return false;
        if(j>=prior.events*4 && p[data*words+j])return false;
    }
    for(unsigned j=(rxPage+receivers+plan.receives)*words;j<count*words;++j)if(p[j])return false;
    if(plan.posted && !plan.matches(p+txPage*words))return false;
    if(!plan.append(prior.resumePending,prior.bdfReplies))return false;
    plan.previousHash=prior.fingerprint;
    plan.previousEvents=prior.events;
    if(!plan.packet(p+txPage*words))return false;
    for(unsigned ch=0;ch<2;++ch){
        if(ch && prior.resumePending)continue;
        const unsigned tail=bdfTail(plan,ch);
        const unsigned at=(tail-base-16)/4;
        for(unsigned j=at;j<at+4;++j)p[commands*words+j]=commandWord(j,2,true,true,true,true,true,&plan);
        p[11*(uplink+ch)+9]=tail;
    }
    return true;
}
#if TB321FU_WLFW_M3
inline bool addM3(uint32_t *p,unsigned available,BdfPlan &plan,const Service &prior){
    if(!space(p,available) || !plan.valid() || plan.m3 ||
       plan.receives!=tb_wlfw::bdf::fileChunks ||
       p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=bdfEnd(plan) ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=bdfTail(plan,0) ||
       p[11*downlink+9]!=bdfTail(plan,1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]) ||
       prior.plan!=&plan || prior.bdfSent!=plan.posted || prior.bdfReplies!=plan.receives ||
       prior.events!=plan.end() || !prior.fresh() || !prior.hostReply || !prior.memReply ||
       !prior.tgtReply || !prior.fifthTx || prior.board!=tb_wlfw::bdf::defaultBoard ||
       prior.indications!=0xa)return false;
    for(unsigned j=0;j<words;++j)
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true,true,&plan))return false;
    if(!plan.matches(p+txPage*words))return false;
    if(!plan.appendM3())return false;
    if(!tb_wlfw::m3::fillRequest(p+txPage*words,tb_wlan_dma::m3Iova))return false;
    auto writeDesc=[&](unsigned tail){
        const unsigned at=(tail-base-16)/4;
        for(unsigned j=at;j<at+4;++j)
            p[commands*words+j]=commandWord(j,2,true,true,true,true,true,&plan);
    };
    writeDesc(bdfTail(plan,0));
    writeDesc(advance(1)+16*(plan.receives+1));
    writeDesc(advance(1)+16*(plan.receives+2));
    p[11*uplink+9]=bdfTail(plan,0);
    p[11*downlink+9]=bdfTail(plan,1);
    return true;
}
inline bool addQdss(uint32_t *p,unsigned available,BdfPlan &plan,const Service &prior){
    if(!space(p,available) || !plan.valid() || !plan.m3 || plan.qdss || plan.fwReady ||
       plan.receives!=tb_wlfw::bdf::fileChunks ||
       p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=bdfEnd(plan) ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=bdfTail(plan,0) ||
       p[11*downlink+9]!=bdfTail(plan,1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]) ||
       prior.plan!=&plan || prior.bdfSent!=plan.posted || prior.bdfReplies!=plan.receives ||
       prior.events!=plan.end() || !prior.fresh() || !prior.hostReply || !prior.memReply ||
       !prior.tgtReply || !prior.fifthTx || prior.board!=tb_wlfw::bdf::defaultBoard ||
       prior.indications!=0xa || prior.m3Tx!=1 || !prior.m3Reply ||
       prior.qdssTx || prior.qdssDone || prior.qdss2Tx || prior.qdss2Done || prior.fwReady)return false;
    for(unsigned j=0;j<words;++j)
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true,true,&plan))return false;
    if(!tb_wlfw::m3::matchesRequest(p+txPage*words,tb_wlan_dma::m3Iova))return false;
    plan.qdss=true;
    if(!tb_wlfw::qdss::fillRequest(p+txPage*words,0,tb_wlfw::qdss::transaction(0)))return false;
    auto writeDesc=[&](unsigned tail){
        const unsigned at=(tail-base-16)/4;
        for(unsigned j=at;j<at+4;++j)
            p[commands*words+j]=commandWord(j,2,true,true,true,true,true,&plan);
    };
    writeDesc(bdfTail(plan,0));
    writeDesc(bdfTail(plan,1));
    p[11*uplink+9]=bdfTail(plan,0);
    p[11*downlink+9]=bdfTail(plan,1);
    return true;
}
inline bool addQdssSecond(uint32_t *p,unsigned available,BdfPlan &plan,const Service &prior){
    if(!space(p,available) || !plan.valid() || !plan.m3 || !plan.qdss || plan.qdssSecond || plan.fwReady ||
       plan.receives!=tb_wlfw::bdf::fileChunks ||
       p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=bdfEnd(plan)+32 ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=bdfTail(plan,0) ||
       p[11*downlink+9]!=bdfTail(plan,1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]) ||
       prior.plan!=&plan || prior.bdfSent!=plan.posted || prior.bdfReplies!=plan.receives ||
       prior.events!=plan.end()+2 || !prior.fresh() || !prior.hostReply || !prior.memReply ||
       !prior.tgtReply || !prior.fifthTx || prior.board!=tb_wlfw::bdf::defaultBoard ||
       prior.indications!=0xa || prior.m3Tx!=1 || !prior.m3Reply ||
       !prior.qdssTx || !prior.qdssDone || prior.qdss2Tx || prior.qdss2Done || prior.fwReady)return false;
    for(unsigned j=0;j<words;++j)
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true,true,&plan))return false;
    if(!tb_wlfw::qdss::matchesRequest(p+txPage*words,0,tb_wlfw::qdss::transaction(0)))return false;
    plan.qdssSecond=true;
    if(!tb_wlfw::qdss::fillRequest(p+txPage*words,1,tb_wlfw::qdss::transaction(1)))return false;
    auto writeDesc=[&](unsigned tail){
        const unsigned at=(tail-base-16)/4;
        for(unsigned j=at;j<at+4;++j)
            p[commands*words+j]=commandWord(j,2,true,true,true,true,true,&plan);
    };
    writeDesc(bdfTail(plan,0));
    writeDesc(bdfTail(plan,1));
    p[11*uplink+9]=bdfTail(plan,0);
    p[11*downlink+9]=bdfTail(plan,1);
    return true;
}
// Extend only the transcript just verified on the live port. The shared
// TX page is rewritten after its previous TX event and two stable reads.
__attribute__((noinline)) inline bool stageWlanMode(uint32_t *p,unsigned available,BdfPlan &plan,
                 const Service &prior,unsigned &end,uint64_t &hash,WlanOp op){
    if(!space(p,available) || !plan.valid() || !plan.fwReady ||
       plan.receives!=tb_wlfw::bdf::fileChunks || end!=bdfFinalEnd(plan) ||
       prior.expectedEnd!=end || prior.fingerprint!=hash || !hash ||
       p[ec*words+7]!=iova[control]+80 || p[ec*words+18]!=end ||
       p[cr*words+9]!=base+32 || p[11*uplink+9]!=bdfTail(plan,0) ||
       p[11*downlink+9]!=bdfTail(plan,1) ||
       !state(0,2,p[11*uplink]) || !state(1,2,p[11*downlink]) ||
       prior.plan!=&plan || prior.bdfSent!=plan.posted || prior.bdfReplies!=plan.receives ||
       prior.events!=plan.end()+5+plan.wlan.events() || !prior.fresh() ||
       !prior.hostReply || !prior.memReply || !prior.tgtReply || !prior.fifthTx ||
       prior.board!=tb_wlfw::bdf::defaultBoard || prior.indications!=0xe ||
       prior.m3Tx!=1 || !prior.m3Reply || !prior.qdssTx || !prior.qdssDone ||
       !prior.qdss2Tx || !prior.qdss2Done || !prior.fwReady ||
       prior.modeTx!=plan.wlan.count || prior.modeDone!=plan.wlan.replies ||
       unsigned(prior.pinTx!=0)!=plan.wlan.pins() ||
       plan.posted+3+plan.wlan.count>=BdfPlan::limit || end>=bdfLimit ||
       end+16*WlanPlan::exchangeEvents(op)>bdfLimit ||
       plan.receives+4+plan.wlan.slots()+WlanPlan::exchangeEvents(op)-1>bdfRx)return false;
    for(unsigned j=0;j<words;++j)
        if(p[commands*words+j]!=commandWord(j,2,true,true,true,true,true,&plan))return false;
    auto *src=p+txPage*words;
    if(!(plan.wlan.count ? plan.wlan.matches(src) :
         tb_wlfw::qdss::matchesRequest(src,1,tb_wlfw::qdss::transaction(1))))return false;
    auto next=plan.wlan;
    if(!next.append(op,prior.modeConfirm,hash) || !next.packet(src))return false;
    plan.wlan=next;
    for(unsigned ch=0;ch<(op==WlanOp::resume?1u:2u);++ch){
        const unsigned tail=bdfTail(plan,ch),at=(tail-base-16)/4;
        const unsigned first=at-(WlanPlan::pinBudget && ch && op==WlanOp::off?4:0);
        for(unsigned j=first;j<at+4;++j)
            p[commands*words+j]=commandWord(j,2,true,true,true,true,true,&plan);
        p[11*(uplink+ch)+9]=tail;
    }
    end=0;hash=0;
    return true;
}

#endif
#endif
#endif
#endif
#endif

struct Registration {
    unsigned writes=0,polls=0,same=0,seen=0;
    bool started=false,stopped=false;
#if TB321FU_WLFW_WAIT
    unsigned extraPolls=0,waited=0;
#endif
    template<class Port> int observe(Port &p){
        if(!p.active())return 195;
        const unsigned next=p.progress();
        if(next<afterHello || next>serviceLimit || (next&15) || next<seen)return 196;
        same=next==seen?same+1:0;
        seen=next;
        return 0;
    }
    template<class Port> int run(Port &p){
        if(started || writes || polls || stopped)return 191;
        started=true;
        if(!p.ready() || !p.prepare() || !p.ready())return 192;
        int rc=p.enable()?0:193;
        for(unsigned i=0;!rc && i<2;++i){
            const unsigned off=doorbell(0)+(i?0:4),value=i?serviceTail:0;
            if(!p.active() || !serviceGrant(i,off,value) || !p.push(i,off,value))rc=194;
            else ++writes;
        }
        while(!rc && polls<100){
            p.delay();++polls;
            rc=observe(p);
            if(seen>=afterReply && same>=4)break;
        }
#if TB321FU_WLFW_WAIT
        // While live only inspect the progress word. Never replenish a queue.
        // Stop at the first stable extra batch or at either time limit.
        if(!rc && seen==afterReply && same>=4){
            const unsigned start=p.millis();
            while(!rc && extraPolls<waitBudgetMs/2 && waited<waitBudgetMs){
                p.delay();++extraPolls;
                rc=observe(p);
                waited=p.millis()-start;
                if(seen>afterReply && same>=4)break;
            }
        }
#endif
        stopped=p.disable();
        if(!stopped)return 197;
        if(rc)return rc;
        if(seen<afterReply || same<4)return 198;
#if TB321FU_WLFW_WAIT
        return p.inspect(seen)?0:199;
#else
        return p.inspect()?0:199;
#endif
    }
};
}
