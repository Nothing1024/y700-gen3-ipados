// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bounded, single-outstanding H4 session over an already verified SE14.
// Core Vol 4 Part E 4.4, 7.7.14 and 7.7.15. Opcode 0 updates command
// credits independently of the outstanding command and its eventual reply.
#pragma once
#if TB321FU_BT_H4!=1 || TB321FU_BT!=11 || TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || \
    TB321FU_BT_INFO || TB321FU_BT_LIMITS || TB321FU_BT_IBS || TB321FU_BT_FAST
#error H4 requires an isolated Hamilton post-patch profile
#endif
#include "Tb321fuBtInfo.h"
namespace tb_bt_h4 {
using Model=tb_bt_version::LocalInformation;
constexpr unsigned total=40,midpoint=20,limit=5000,quiet=2500,window=100,
                   maxPolls=1800,maxIdle=3500,maxGrants=16;
static_assert(tb_bt_version::maxInfo==5 && tb_bt_version::infoWord(1)==0x00100301 &&
              tb_bt_version::infoWord(2)==0x00100501 && tb_bt_version::infoWord(3)==0x00100201 &&
              tb_bt_version::infoWord(4)==0x00200301 && tb_bt_version::infoWord(5)==0x00200201,
              "five immutable local reads");
struct View {
    const uint8_t *bytes;
    unsigned size;
};
template<class T> static View view(const T &read){
    const auto &data=read.rx.id;
    if(!read.ready || !read.tx.closed || read.tx.abort || read.tx.discard || read.tx.result ||
       read.tx.sent!=4 || read.tx.got!=sizeof(data.bytes) || !data.parse())return {nullptr,0};
    return {data.bytes,sizeof(data.bytes)};
}
static View reply(const Model &m,unsigned index){
    switch(index){
    case 1:return view(m.features);
    case 2:return view(m.buffers);
    case 3:return view(m.supported);
    case 4:return view(m.leFeatures);
    case 5:return view(m.leBuffers);
    default:return {nullptr,0};
    }
}
struct Channel {
    unsigned initial=0,available=0,minimum=0,issued=0,done=0,got=0;
    unsigned cc=0,cs=0,used=0,target=0,kind=0,update=0;
    bool failed=false;
    bool begin(const Model &m){
        if(initial || failed || !m.leAllowed() || m.leReads!=2)return false;
        for(unsigned i=1;i<=5;++i)if(!reply(m,i).bytes)return false;
        minimum=available=initial=m.leBuffers.rx.id.bytes[3];
        return true;
    }
    unsigned next()const{
        if(!initial || failed || issued>=total || issued!=done || !available || used)return 0;
        return tb_bt_version::infoWord(issued%5+1);
    }
    bool sent(unsigned word){
        if(!word || word!=next())return false;
        ++issued;--available;return true;
    }
    bool reject(){failed=true;return false;}
    // Compare with the five reads from this boot, excluding the variable
    // command credit. Do not store or print unrecognized bytes.
    bool feed(const Model &m,unsigned b){
        if(!initial || failed || b>255)return reject();
        if(!used){
            if(b!=4)return reject();
            kind=target=update=0;
        }else if(used==1){
            if(b!=14 && b!=15)return reject();
            kind=b;
        }else if(used==2){
            target=3+b;
            if((kind==14 && target==6) || (kind==15 && target==7)){
                if(cc+cs>=maxGrants)return reject();
            }else if(kind!=14 || issued!=done+1 || target!=reply(m,done%5+1).size)return reject();
        }else if(used==(kind==14?3u:4u)){
            update=b;
        }else if(target<=7){
            if(b)return reject();
        }else{
            const auto ref=reply(m,done%5+1);
            if(used>=ref.size || b!=ref.bytes[used])return reject();
        }
        ++got;
        if(++used!=target)return true;
        if(target==6)++cc;
        else if(target==7)++cs;
        else ++done;
        used=0;available=update;
        if(available<minimum)minimum=available;
        return true;
    }
    bool complete()const{
        return !failed && issued==total && done==total && !used && available &&
               got==1000+6*cc+7*cs && cc+cs<=maxGrants;
    }
};
struct Session {
    tb_uart::Exchange engine{};
    Channel channel{};
    unsigned starts=0,start=0,elapsed=0,atIdle=0,idleMs=0,naps=0,polls=0,peak=0,flow=0;
    int result=-1;
    bool closed=false;
    template<class Port> bool take(Port &p,const Model &m){
        using namespace tb_uart;
        const unsigned raw=p.get(rxs),n=raw&countMask,tail=(raw>>28)&7;
        if(!n || n>48 || (raw&0x0e000000) || tail>3 || (tail && !(raw&0x80000000)))return false;
        for(unsigned i=0;i<n;++i){
            if(!p.listening() || (p.get(rxs)&countMask)<n-i)return false;
            const unsigned v=p.get(rxf),bytes=i+1==n && tail?tail:4;
            for(unsigned j=0;j<bytes;++j)if(!channel.feed(m,(v>>(8*j))&255))return false;
        }
        return true;
    }
    template<class Port> int sample(Port &p,const Model &m){
        using namespace tb_uart;
        if(!channel.begin(m) || !engine.idle(p) || !p.held() || !p.cts() || p.get(0x270)!=4)return 191;
        start=p.now();
        engine.ownS=true;
        if(!p.action(sc,cmd))return 192;
        ++starts;
        if(!engine.wait(p,actS,true) || p.get(rxs) || p.get(txs) || !p.flow(true))return 193;
        unsigned began=p.now(),waited=0,paused=0,fragment=0;
        for(;;){
            if(p.now()-start>=limit || !p.listening())return 194;
            const bool partial=channel.used!=0;
            if(p.get(rxs) && !take(p,m))return 195;
            const unsigned now=p.now();
            if(now-start>=limit || (partial && now-fragment>=window))return 194;
            if(!partial && channel.used)fragment=now;
            if(!atIdle && channel.done==midpoint){
                if(now-began>=window || waited>=maxPolls)return 197;
                atIdle=midpoint;paused=now;
            }
            if(atIdle && idleMs<quiet){
                idleMs=now-paused;
                if(idleMs<quiet){
                    if(++naps>maxIdle)return 196;
                    p.rest();
                    continue;
                }
                began=now;waited=0;
            }
            if(now-began>=window || ++waited>maxPolls)return 197;
            ++polls;
            if(waited>peak)peak=waited;
            if(!p.get(rxs) && p.cts()){
                if(channel.complete())return 0;
                if(channel.next()){
                    if(!p.send(channel,engine,start))return 198;
                    began=now;waited=0;
                }
            }
            p.delay();
        }
    }
    template<class Port> bool close(Port &p){
        using namespace tb_uart;
        if(!p.active())return false;
        const bool blocked=!p.receiving || p.flow(false);
        flow=p.flowWrites;
        const bool main=engine.cancel(p,true);
        if(!engine.cancel(p,false) || !main || !p.active() || p.get(status) || p.get(txs))return false;
        const unsigned n=p.get(rxs)&countMask;
        if(n>48 || (n && !engine.ownS))return false;
        for(unsigned i=0;i<n;++i){
            if(!p.active() || (p.get(rxs)&countMask)!=n-i)return false;
            (void)p.get(rxf);++engine.discard;
        }
        closed=engine.clear(p,ss) && engine.clear(p,ms) && engine.idle(p) &&
               blocked && p.held() && p.get(0x270)==4;
        return closed;
    }
    template<class Port> int run(Port &p,const Model &m){
        if(result!=-1 || starts || closed || engine.ownS)return 190;
        result=sample(p,m);
        if(engine.ownS && !close(p))return result=199;
        if(starts)elapsed=p.now()-start;
        if(!result && (!closed || flow!=2 || starts!=1 || engine.abort || engine.discard ||
           !channel.complete() || atIdle!=midpoint || idleMs<quiet || elapsed<idleMs ||
           elapsed>=limit || p.sequence!=total+1))return result=200;
        return result;
    }
};
}
