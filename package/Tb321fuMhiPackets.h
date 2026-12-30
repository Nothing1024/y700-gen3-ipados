// SPDX-License-Identifier: BSD-2-Clause-Patent
// One name-service probe to the local WCN7850. All DMA buffers are
// fixed, non-executable and separated by invalid guard mappings.
#pragma once
#include "Tb321fuMhiIpc.h"
#include "Tb321fuWcnHello.h"
namespace tb_mhi_ipc {
constexpr unsigned maxEvents=receivers+1;
#if TB321FU_WLFW_BDF && ((defined(TB321FU_WLFW_MISSION) && TB321FU_WLFW_MISSION==1) || (defined(TB321FU_WLFW_PIN) && TB321FU_WLFW_PIN==1))
static_assert(count==53 && iova[txPage]==0x9870e000 && iova[rxPage]==0x98710000 &&
              iova[51]==0x98742000 && iova[52]==0x98743000 && last==0x98743fff &&
              length[52]==bytes && writable(52) && sizeof(tb_wcn_qrtr::greet)==length[txPage],"extended RX extent");
#elif TB321FU_WLFW_BDF
static_assert(iova[txPage]==0x9870e000 && iova[rxPage]==0x98710000 &&
              iova[count-1]==0x98742000 && last==0x98742fff && sizeof(tb_wcn_qrtr::greet)==length[txPage],"QRTR extent");
#else
static_assert(iova[txPage]==0x9870e000 && iova[rxPage]==0x98710000 &&
              iova[count-1]==0x9871e000 && last==0x9871efff && sizeof(tb_wcn_qrtr::greet)==length[txPage],"QRTR extent");
#endif
constexpr unsigned advance(unsigned ch){return begin(ch)+(ch?receivers:1)*16;}
constexpr unsigned doorbell(unsigned ch){return 0x300+8*(uplink+ch);}
constexpr bool grant(unsigned step,unsigned off,unsigned value){
    return step<4 && off==doorbell(step<2)+(step%2?0:4) && value==(step%2?advance(step<2):0);
}
static_assert(grant(0,0x3ac,0) && grant(1,0x3a8,0x9870cc80) && grant(2,0x3a4,0) && grant(3,0x3a0,0x9870c810),"only IPCR");
inline bool armPackets(uint32_t *p,unsigned n){
    if(!space(p,n))return false;
    for(unsigned ch=0;ch<chans;++ch){
        const auto *context=p+11*(uplink+ch);
        if(!state(ch,2,context[0]))return false;
        for(unsigned j=1;j<11;++j){
            if((j==7 || j==8) && signature(ch,context[7],context[8]))continue;
            if(context[j]!=word(ch,j))return false;
        }
    }
    for(unsigned j=0;j<words;j++)if(p[commands*words+j]!=commandWord(j,2,false))return false;
    for(unsigned j=txPage*words;j<count*words;j++)if(p[j])return false;
    if(p[ec*words+18]!=iova[data] || p[cr*words+9]!=base+32)return false;
    for(unsigned j=0;j<sizeof(tb_wcn_qrtr::greet)/4;j++)p[txPage*words+j]=tb_wcn_qrtr::greet[j];
    for(unsigned j=length[commands]/4;j<words;++j)p[commands*words+j]=commandWord(j,2,true);
    for(unsigned ch=0;ch<chans;++ch)p[(uplink+ch)*11+9]=advance(ch);
    return true;
}
// Diagnostic only. Even when the normal decoder rejects a packet,
// inspect at most a bounded, acknowledged 52-byte control frame from
// this channel's own page. In particular, never follow a device pointer.
struct ControlProbe {
    unsigned type=0,source=0,confirm=0,payload=0,target=0,port=0,command=0;
    unsigned fields[4]{},present=0;
    bool read(const uint32_t *p,unsigned available,unsigned i){
        if(type || !space(p,available) || i>=receivers)return false;
        const unsigned rp=p[ec*words+18];
        if(!aligned(rp,data) || rp<=iova[data] || rp>iova[data]+16*(receivers+1))return false;
        unsigned seen=0;
        for(unsigned j=0;j<(rp-iova[data])/16;j++){
            const auto *item=p+data*words+4*j;
            if(item[3]==0x14220000 && item[0]==begin(0) && !item[1] && item[2]==0x2000034)continue;
            if(item[3]!=0x15220000 || item[0]!=begin(1)+16*seen || item[1] ||
               item[2]!=0x2000034 || seen>=receivers)return false;
            if(seen++!=i)continue;
            const auto *q=p+(rxPage+i)*words;
            if(q[0]!=1 || (q[1]!=tb_wcn_qrtr::hello && q[1]!=tb_wcn_qrtr::newServer) ||
               q[2]<=1 || q[2]>=tb_wcn_qrtr::ctrl || q[3]!=tb_wcn_qrtr::ctrl)return false;
            type=q[1];source=q[2];confirm=q[4];payload=q[5];target=q[6];port=q[7];command=q[8];
            for(unsigned k=0;k<4;k++){
                if(q[9+k])present|=1u<<k;
                if(command==type && payload==20)fields[k]=q[9+k];
            }
            return true;
        }
        return false;
    }
};
struct Replies {
    unsigned n=0,seen=0,sent=0,txAt=0,receipts=0,hellos=0,servers=0,invalid=0,bad=0;
    unsigned read[2]{},high[2]{},sample[4]{},header[4]{};
    tb_wcn_qrtr::Notice detail[receivers]{};
    // Diagnostic fields from the rejected notice and at most one adjacent
    // control record. Both are local integer copies only. The caller must have
    // stopped and drained both bus masters before inspecting the queue.
    ControlProbe rejected{},nextNotice{};
    bool fail(unsigned at){invalid=at;return false;}
    bool parse(const uint32_t *p,unsigned available,unsigned er){
        if(invalid || seen || !space(p,available) || !aligned(er,data))return fail(1);
        n=(er-iova[data])/16;
        if(n>maxEvents)return fail(2);
        for(unsigned ch=0;ch<chans;ch++){
            read[ch]=p[(uplink+ch)*11+7];
            high[ch]=p[(uplink+ch)*11+8];
        }
        for(unsigned i=0;i<n;++i){
            const auto *v=p+data*words+4*i;
            for(unsigned j=0;j<4;++j)sample[j]=v[j];
            if(v[1] || (v[2]>>16)!=0x200)return fail(3);
            unsigned size=v[2]&65535;
            if(v[3]==0x14220000){
                if(sent || v[0]!=begin(0) || size!=length[txPage])return fail(4);
                ++sent;txAt=i+1;
            }else if(v[3]==0x15220000){
                if(receipts>=receivers || v[0]!=begin(1)+16*receipts || size>tb_wcn_qrtr::maxControl)return fail(5);
                const auto *packet=p+(rxPage+receipts)*words;
                for(unsigned j=0;j<4;++j)header[j]=packet[j];
                auto &d=detail[receipts];
                if(!tb_wcn_qrtr::decode(packet,size,d)){
                    if(rejected.read(p,available,receipts))
                        (void)nextNotice.read(p,available,receipts+1);
                    return fail(6);
                }
                if(d.command==tb_wcn_qrtr::hello)++hellos;
                else if(d.command==tb_wcn_qrtr::newServer)++servers;
                else return fail(7);
                for(unsigned j=size/4;j<words;++j)if(packet[j]){bad=j;return fail(8);}
                ++receipts;
            }else return fail(9);
            ++seen;
        }
        for(unsigned ch=0;ch<chans;ch++){
            if(signature(ch,read[ch],high[ch]))continue;
            unsigned done=ch?receipts:sent;
            if(high[ch] || (read[ch]!=begin(ch) && read[ch]!=begin(ch)+16*done))return fail(10+ch);
        }
        return true;
    }
    bool same(const Replies &r)const{
        if(invalid || r.invalid || n!=r.n || n!=seen || n!=r.seen || txAt!=r.txAt ||
           sent!=r.sent || receipts!=r.receipts || receipts>receivers ||
           high[0]!=r.high[0] || high[1]!=r.high[1] || read[0]!=r.read[0] || read[1]!=r.read[1])return false;
        for(unsigned i=0;i<receipts;i++)if(!detail[i].same(r.detail[i]))return false;
        return true;
    }
    bool accepts(unsigned i,unsigned j,unsigned actual,unsigned requested)const{
        if(i==commands)return actual==commandWord(j,requested,true);
        if(i==txPage)return actual==(j<sizeof(tb_wcn_qrtr::greet)/4?tb_wcn_qrtr::greet[j]:0);
        if(i==data)return j<seen*4 || !actual;
        if(i>=rxPage && i<count)return i<rxPage+receipts || !actual;
        return false;
    }
};
}

