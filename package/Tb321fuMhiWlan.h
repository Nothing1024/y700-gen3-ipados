// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bounded WLFW transactions after 0x38. A QRTR confirmation consumes a
// TX slot but no QMI transaction number and no receive buffer.
#pragma once
#include "Tb321fuWlfwBdf.h"
#include "Tb321fuWlfwWlanMode.h"
#include "Tb321fuWlfwWlanCfg.h"
namespace tb_mhi_ipc {
enum class WlanOp : uint8_t { mission=0,waltest=3,off=4,resume=7,config=0x23 };
// Classify exactly the four pre-existing stop conditions. Log event indices
// only for aligned offsets in the existing ring. Do not issue another read.
constexpr unsigned waitIssue(bool active,unsigned seen,unsigned next,unsigned target){
    return unsigned(!active) | (unsigned(next<seen)<<1) |
           (unsigned(next>target)<<2) | (unsigned((next&15)!=0)<<3);
}
constexpr unsigned eventIndex(unsigned ptr,unsigned base){
    return ptr>=base && ptr-base<=4096 && !(ptr&15) ? (ptr-base)/16 : 65535;
}
// TX and RX complete on distinct MHI channels. Only the two adjacent
// entries of one outstanding exchange may commute. No cross-pair search.
enum class Direction : unsigned { invalid,tx,txRx,rxTx };
inline Direction completion(const uint32_t *v,unsigned left,unsigned tx,unsigned rx,unsigned bytes,bool resume){
    if(!v || !left || (!resume && left<2))return Direction::invalid;
    auto match=[](const uint32_t *e,unsigned addr,unsigned size,unsigned channel){
        return e[0]==addr && !e[1] && e[2]==(0x02000000u|size) && e[3]==channel;
    };
    if(match(v,tx,bytes,0x14220000)){
        if(resume)return Direction::tx;
        if(match(v+4,rx,48,0x15220000))return Direction::txRx;
    }else if(!resume && match(v,rx,48,0x15220000) && match(v+4,tx,bytes,0x14220000))
        return Direction::rxTx;
    return Direction::invalid;
}
// Classify a failed 48-byte reply without exposing message data. Result
// and error are sampled only for a correctly addressed common result TLV.
// The return value is diagnostic only and cannot authorize the next command.
struct WlanReplyIssue {
    uint16_t reason=0,result=0,error=0;
    // Only the bounded protocol header, never the four value bytes.
    uint16_t type=0,message=0,transaction=0,tag=0,bytes=0,confirm=0;
    bool same(const WlanReplyIssue &b)const{
        return reason==b.reason && result==b.result && error==b.error &&
            type==b.type && message==b.message && transaction==b.transaction &&
            tag==b.tag && bytes==b.bytes && confirm==b.confirm;
    }
    void inspect(const uint32_t *p,unsigned txn,WlanOp op){
        *this=WlanReplyIssue{};
        reason=1;
        if(!p || (uintptr_t(p)&3) || p[0]!=1 || p[1]!=1 || p[2]!=7 ||
           p[3]!=1 || p[6]!=1 || p[7]!=0x4000)return;
        reason=2;
        if(p[4]>1 || p[5]!=14)return;
        const auto q=reinterpret_cast<const uint8_t *>(p+8);
        reason=3;
        if(q[0]!=2){
            type=q[0];confirm=uint16_t(p[4]);
            if((type==4 || type==0) && q[5]==7 && !q[6] && !q[14] && !q[15]){
                message=uint16_t(unsigned(q[3])|(unsigned(q[4])<<8));
                transaction=uint16_t(unsigned(q[1])|(unsigned(q[2])<<8));
                tag=q[7];bytes=uint16_t(unsigned(q[8])|(unsigned(q[9])<<8));
            }
            return;
        }
        reason=4;
        if(q[1]!=txn || q[2])return;
        reason=5;
        if(q[3]!=(op==WlanOp::config?0x23:0x22) || q[4])return;
        reason=6;
        if(q[5]!=7 || q[6] || q[7]!=2 || q[8]!=4 || q[9])return;
        result=uint16_t(unsigned(q[10])|(unsigned(q[11])<<8));
        error=uint16_t(unsigned(q[12])|(unsigned(q[13])<<8));
        if(result || error){reason=7;return;}
        reason=(q[14] || q[15])?8:9;
    }
};
// RX completions remain FIFO. For one queued unsolicited notification,
// exactly one TX completion may precede, separate or follow both RX events.
inline unsigned pinOrder(const uint32_t *v,unsigned left,unsigned tx,unsigned rx,unsigned bytes){
    if(!v || left<3)return 0;
    for(unsigned t=0;t<3;++t){
        unsigned slot=rx;
        bool match=true;
        for(unsigned j=0;j<3;++j){
            const auto *e=v+4*j;
            const bool send=j==t;
            if(e[0]!=(send?tx:slot) || e[1] || e[2]!=(0x02000000u|(send?bytes:48u)) ||
               e[3]!=(send?0x14220000u:0x15220000u)){match=false;break;}
            if(!send)slot+=16;
        }
        if(match)return t+1;
    }
    return 0;
}
// The observed 0x2c indication has one optional uint32 TLV. Its value is
// included in the stable snapshot, never used as the OFF transaction result.
inline bool pinNotification(const uint32_t *src,unsigned available){
    if(!src || (uintptr_t(src)&3) || available!=tb_wlfw::bdf::page ||
       src[0]!=1 || src[1]!=1 || src[2]!=7 || src[3]!=1 || src[4] || src[5]!=14 ||
       src[6]!=1 || src[7]!=0x4000 || src[8]!=0x2c000404 || src[9]!=0x10000700 ||
       (src[10]&65535u)!=4 || src[11]>>16)return false;
    for(unsigned k=12;k<available/4;++k)if(src[k])return false;
    return true;
}
#if TB321FU_WLFW_RX_GAP
// Timed observation between the existing RX and TX doorbell pairs. Only
// observe the event producer. No TX retries, no extra receive pages, and no
// inference of any QMI reply from the event pointer. The ordinary full
// two-snapshot check still owns the complete exchange.
struct RxGap {
    unsigned polls=0,elapsed=0,last=0,first=0;
    template<class Port> int observe(Port &p,unsigned seen){
        if(polls || elapsed || last || !seen || (seen&15u) || seen>~0u-16u)return 299;
        last=seen;
        const unsigned start=p.millis();
        do{
            if(!p.active())return 300;
            const unsigned next=p.progress();
            elapsed=p.millis()-start;
            if(elapsed>400 || next<last || (next!=seen && next!=seen+16u))return 301;
            if(next!=last)first=polls+1;
            last=next;
            if(elapsed>=200 && polls)return 0;
            if(polls>=120)return 302;
            p.delay();
            ++polls;
        }while(true);
    }
};
#endif
#if TB321FU_WLFW_PIN_HOLD
// Matched control for the failure 137 ms after the previous exchange.
// No receive grant, TX, retry, or change of the prior pinned event prefix.
struct PinHold {
    unsigned polls=0,elapsed=0;
    template<class Port> int observe(Port &p,unsigned seen){
        if(polls || elapsed || !p.active() || p.progress()!=seen)return 296;
        const unsigned start=p.millis();
        do{
            p.delay();
            ++polls;
            elapsed=p.millis()-start;
            if(!p.active() || p.progress()!=seen || elapsed>400)return 297;
        }while(elapsed<200 && polls<120);
        return elapsed>=200?0:298;
    }
};
#endif
struct WlanPlan {
    static constexpr unsigned limit=6;
    static constexpr unsigned maxReplies=2u
#if defined(TB321FU_WLFW_MISSION) && TB321FU_WLFW_MISSION==1
        +1u
#endif
        ;
#if defined(TB321FU_WLFW_PIN) && TB321FU_WLFW_PIN==1
    static constexpr unsigned pinBudget=1;
#else
    static constexpr unsigned pinBudget=0;
#endif
    static constexpr unsigned maxSlots=maxReplies+pinBudget;
    WlanOp op[limit]{};
    uint64_t prefix[limit]{};
    unsigned count=0,replies=0;
    constexpr unsigned pins()const{
        return pinBudget && count && count<=limit && (op[count-1]==WlanOp::off ||
               (count>1 && op[count-1]==WlanOp::resume && op[count-2]==WlanOp::off));
    }
    constexpr unsigned slots()const{return replies+pins();}
    constexpr unsigned events()const{return count+slots();}
    constexpr WlanOp last()const{return count && count<=limit?op[count-1]:WlanOp::resume;}
    static constexpr unsigned exchangeEvents(WlanOp o){
        return o==WlanOp::resume?1:2+(o==WlanOp::off?pinBudget:0);
    }
    constexpr unsigned writes()const{return last()==WlanOp::resume?2:4;}
    constexpr unsigned txn()const{return last()==WlanOp::resume?0:37+replies;}
    constexpr unsigned size(unsigned k)const{
        return k>=count || k>=limit?0:op[k]==WlanOp::config?tb_wlfw::wlancfg::frameSize:
               op[k]==WlanOp::resume?sizeof(tb_wlfw::bdf::resumeFrame):tb_wlfw::wlanmode::frameSize;
    }
    constexpr bool ordered(unsigned k,WlanOp next)const{
        if(!k)return next==WlanOp::config || next==WlanOp::waltest;
        if(k>=limit || k>count)return false;
        if(next==WlanOp::resume)return op[k-1]!=WlanOp::resume;
        const auto prior=op[k-1]==WlanOp::resume && k>1 ? op[k-2]:op[k-1];
        if(next==WlanOp::off)return prior==WlanOp::waltest || prior==WlanOp::mission;
        return maxReplies==3 && next==WlanOp::mission && prior==WlanOp::config;
    }
    constexpr bool valid()const{
        if(count>limit || replies>maxReplies)return false;
        unsigned n=0;
        for(unsigned k=0;k<count;++k){
            if(!prefix[k] || !ordered(k,op[k]))return false;
            n+=op[k]!=WlanOp::resume;
        }
        return n==replies;
    }
    bool append(WlanOp next,bool confirm,uint64_t hash){
        if(!valid() || !hash || count>=limit || (next==WlanOp::resume)!=confirm ||
           !ordered(count,next) || (!confirm && replies>=maxReplies))return false;
        op[count]=next;prefix[count++]=hash;
        if(!confirm)++replies;
        return true;
    }
    bool packet(uint32_t *dst)const{
        if(!dst || (uintptr_t(dst)&3) || !count || !valid())return false;
        if(last()==WlanOp::config)return tb_wlfw::wlancfg::fillRequest(dst,txn());
        if(last()!=WlanOp::resume)return tb_wlfw::wlanmode::fillRequest(dst,txn(),unsigned(last()));
        __builtin_memset(dst,0,tb_wlfw::bdf::page);
        __builtin_memcpy(dst,tb_wlfw::bdf::resumeFrame,sizeof tb_wlfw::bdf::resumeFrame);
        return true;
    }
    bool matches(const uint32_t *src)const{
        if(!src || (uintptr_t(src)&3) || !count || !valid())return false;
        if(last()==WlanOp::config)return tb_wlfw::wlancfg::matchesRequest(src,txn());
        if(last()!=WlanOp::resume)return tb_wlfw::wlanmode::matchesRequest(src,txn(),unsigned(last()));
        using namespace tb_wlfw::bdf;
        if(__builtin_memcmp(src,resumeFrame,sizeof resumeFrame))return false;
        for(unsigned i=sizeof(resumeFrame)/4;i<page/4;++i)if(src[i])return false;
        return true;
    }
};
}
