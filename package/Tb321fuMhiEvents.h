// SPDX-License-Identifier: BSD-2-Clause-Patent
// ER0 carries state, execution environment and, only if requested,
// strictly ordered command completions. Validate every other word
// including trailing bytes and all high halves. No pointer dereferences.
#pragma once
#include "Tb321fuMhiQueues.h"
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=21
#include "Tb321fuMhiIpc.h"
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
#include "Tb321fuMhiPackets.h"
#if TB321FU_WCN_POWER==24
#include "Tb321fuMhiWlfw.h"
#endif
#endif
namespace tb_mhi_mem {
constexpr unsigned posted(unsigned ring){
    return ring==control || ring==data ? iova[ring]+length[ring]-16:0;
}
inline bool post(uint32_t *p,unsigned n){
    if(!init(p,n,false))return false;
    p[ec*words+9]=posted(control);
    p[ec*words+20]=posted(data);
    return true;
}
struct Events {
    unsigned rp=0,rp1=0,n=0,m0=0,sbl=0,amss=0,illegal=0,bad=0,actual=0,wanted=0;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=21
    bool prepared=false;
    unsigned requested=0,completed=0;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
    bool armed=false;
    tb_mhi_ipc::Replies replies{};
#if TB321FU_WCN_POWER==24
    tb_mhi_ipc::Service service{};
#endif
#endif
    unsigned txState=0,rxState=0,crRead=0;
    unsigned channelLo[2]{},channelHi[2]{};
    // Host ownership is tracked by completions. A WCN7850 may
    // overwrite the device's CC.RP with two non-address words.
    // Only admit an observed pair after this channel's START event.
    // Neither half is ever used to calculate a CPU or DMA address.
    bool deviceWords(unsigned ch)const{
        if(ch>=2 || !prepared || requested<=ch || n<4+ch || illegal || !m0 || !sbl || !amss)return false;
        return tb_mhi_ipc::signature(ch,channelLo[ch],channelHi[ch]);
    }
    static constexpr unsigned limit=3+tb_mhi_ipc::slots;
#else
    static constexpr unsigned limit=4;
#endif
    unsigned type[limit]{},info[limit]{},lo[limit]{},hi[limit]{};
    bool same(const Events &b)const{
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
        if(armed!=b.armed)return false;
#if TB321FU_WCN_POWER==24
        if(!service.same(b.service))return false;
        if(!service.prefix)
#endif
        if(armed && !replies.same(b.replies))return false;
#endif
        if(prepared!=b.prepared || requested!=b.requested || completed!=b.completed ||
           txState!=b.txState || rxState!=b.rxState || crRead!=b.crRead)return false;
        for(unsigned k=0;k<2;k++)
            if(channelLo[k]!=b.channelLo[k] || channelHi[k]!=b.channelHi[k])return false;
#endif
        if(rp!=b.rp || rp1!=b.rp1 || n!=b.n || n>limit || bad || b.bad || illegal!=b.illegal)return false;
        for(unsigned i=0;i<n;i++)
            if(type[i]!=b.type[i] || info[i]!=b.info[i] || lo[i]!=b.lo[i] || hi[i]!=b.hi[i])return false;
        return true;
    }
    bool matches(const uint32_t *p,unsigned available, bool running,bool allowAmss=false) {
        if(rp || !p || (uintptr_t(p)&4095) || available<count*bytes)return false;
        rp=p[ec*words+7];rp1=p[ec*words+18];
        if(!aligned(rp,control) || (!running && rp!=iova[control]))return false;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
#if TB321FU_WCN_POWER==24
        if(service.prefix && !armed)return false;
#endif
        if(armed){
            if(!running || !prepared || !allowAmss || completed<2 || requested<2)return false;
#if TB321FU_WCN_POWER==24
            if(service.prefix){
                if(!service.parse(p,available,rp1))return false;
#if TB321FU_WLFW_WAIT
                if((service.expectedEnd && rp1!=service.expectedEnd) ||
                   (requested>2 && service.expectedEnd<tb_mhi_ipc::afterReply))return false;
#else
                if(requested>2 && rp1!=tb_mhi_ipc::afterReply)return false;
#endif
            }else
#endif
            if(!replies.parse(p,available,rp1))return false;
        }else
#endif
        if(rp1!=iova[data])return false;
        n=(rp-iova[control])/16;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
        txState=p[11*tb_mhi_ipc::uplink];
        rxState=p[11*tb_mhi_ipc::downlink];
        crRead=p[cr*words+7];
        for(unsigned k=0;k<2;k++){
            const auto *cc=p+11*(tb_mhi_ipc::uplink+k);
            channelLo[k]=cc[7];channelHi[k]=cc[8];
        }
#endif
        for(unsigned i=0;i<n;i++){
            const auto *v=p+control*words+i*4;
            if(i<limit){type[i]=v[3];info[i]=v[2];lo[i]=v[0];hi[i]=v[1];}
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
            if(prepared && i>=3){
                if(!allowAmss || !running || i-3>=requested || !tb_mhi_ipc::complete(i-3,v))++illegal;
                continue;
            }
#endif
            // For SC and EE only, Linux reads the state and type from
            // the last two words. Keep the unused pair opaque and never
            // interpret it as a transfer pointer. Require the cold SBL
            // pattern seen twice after bus stop on sample 78181519, or
            // a zero-filled header as in the Linux endpoint driver.
            const bool header=(!v[0] && !v[1]) || (v[0]==0x017ba038 && v[1]==0x3000);
            if(header && v[3]==0x200000 && v[2]==0x02000000)++m0;
            else if(header && v[3]==0x400000 && v[2]==0x01000000)++sbl;
            // Sample 72828478: final EE-only completion has an opaque
            // 7/0 prefix. Never accept it for a state or SBL notification.
            else if(allowAmss && (header || (v[0]==7 && !v[1] && i==2 && m0==1 && sbl==1)) &&
                    v[3]==0x400000 && v[2]==0x02000000)++amss;
            else ++illegal;
        }
        for(unsigned i=0;i<count;++i)for(unsigned j=0;j<words;++j){
            if(i==control && j<n*4)continue;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=21
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
            if(i==cc0 && j>=tb_mhi_ipc::uplink*11 && j<(tb_mhi_ipc::downlink+1)*11 &&
               (j%11==7 || j%11==8) && deviceWords(j/11-tb_mhi_ipc::uplink))continue;
#endif
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
            if(armed){
                unsigned v=p[i*words+j];
                if(i==commands || i==data || i>=txPage){
                    bool ok;
#if TB321FU_WCN_POWER==24
                    if(service.prefix)ok=service.accepts(i,j,v,requested);
                    else
#endif
                    ok=replies.accepts(i,j,v,requested);
                    if(!ok){
                        bad=i*words+j+1;actual=v;wanted=~0u;return false;
                    }
                    continue;
                }
                if(i==ec && j==18)continue; // validated by replies.parse
                if(i==cc0 && j>=tb_mhi_ipc::uplink*11 && j<(tb_mhi_ipc::downlink+1)*11){
                    const unsigned ch=j/11-tb_mhi_ipc::uplink;
                    if(j%11==7)continue;
                    if(j%11==9){
                        unsigned tail=tb_mhi_ipc::advance(ch);
#if TB321FU_WCN_POWER==24
                        if(service.prefix && !ch)tail=tb_mhi_ipc::serviceTail;
#if TB321FU_WLFW_HOST
                        if(service.hostPosted && !ch)tail=tb_mhi_ipc::hostTail;
#if TB321FU_WLFW_MEM
                        if(service.memPosted && !ch)tail=tb_mhi_ipc::memTail;
#endif
#if TB321FU_WLFW_TGT
                        if(service.tgtPosted && !ch)tail=tb_mhi_ipc::tgtTail;
#endif
#if TB321FU_WLFW_BDF
                        if(service.plan)tail=tb_mhi_ipc::bdfTail(*service.plan,ch);
#endif
#endif
#endif
                        if(v!=tail){
                            actual=v;bad=i*words+j+1;wanted=tail;return false;
                        }
                        continue;
                    }
                }
            }
#endif
            if(prepared && (i==cc0 || i==cr || i==commands)){
                if(!allowAmss || !running || !tb_mhi_ipc::expected(i,j,p[i*words+j],requested,completed)){
                    bad=i*words+j+1;actual=p[i*words+j];wanted=~0u;return false;
                }
                continue;
            }
#endif
            unsigned expect=value(i,j);
            if(i==ec){
                if(j==7)expect=rp;
                if(j==9)expect=posted(control);
                if(j==20)expect=posted(data);
            }
            if(p[i*words+j]!=expect){
                bad=i*words+j+1;actual=p[i*words+j];wanted=expect;return false;
            }
        }
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=22
        if(prepared && (n<3+completed || n>3+requested || m0!=1 || sbl!=1 || amss!=1))return false;
#endif
        return !illegal && m0<=1 && sbl<=1 && amss<=1;
    }
};
}
