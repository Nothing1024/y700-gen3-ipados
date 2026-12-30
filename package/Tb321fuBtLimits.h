// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed local LE capability reads for the Hamilton post-patch test.
// Bluetooth Core 5.4, Vol 4 Part E 7.8.27, .14, .41, .46, .57 and .58.
// Never request an address, a list entry, a radio operation or HCI Reset.
#pragma once
#if TB321FU_BT_LIMITS!=1 || TB321FU_BT_POST!=1 || TB321FU_BT_LE!=1 || TB321FU_BT!=11
#error Only the isolated post-patch limits profile may include this file
#endif
#include "Tb321fuBtInfo.h"

namespace tb_bt_version {
struct LocalLimits {
    // Read objects live with the single-use power worker, outside its stack.
    InfoRead<6> states{};
    InfoRead<7> acceptList{};
    InfoRead<8> resolvingList{};
    InfoRead<9> dataLength{};
    InfoRead<10> advertisingLength{};
    InfoRead<11> sets{};
    unsigned allowed=0,done=0,bytes=0,polls=0,peak=0;
    bool started=false;

    static unsigned le16(const uint8_t *p){return p[0]|unsigned(p[1])<<8;}
    static unsigned le32(const uint8_t *p){return le16(p)|le16(p+2)<<16;}
    unsigned statesLow()const{return le32(states.rx.id.bytes+7);}
    unsigned statesHigh()const{return le32(states.rx.id.bytes+11);}
    unsigned accepts()const{return acceptList.rx.id.bytes[7];}
    unsigned resolves()const{return resolvingList.rx.id.bytes[7];}
    unsigned txOctets()const{return le16(dataLength.rx.id.bytes+7);}
    unsigned txTime()const{return le16(dataLength.rx.id.bytes+9);}
    unsigned rxOctets()const{return le16(dataLength.rx.id.bytes+11);}
    unsigned rxTime()const{return le16(dataLength.rx.id.bytes+13);}
    unsigned advertising()const{return le16(advertisingLength.rx.id.bytes+7);}
    unsigned setCount()const{return sets.rx.id.bytes[7];}
    static bool validStates(unsigned lo,unsigned hi){return (lo || hi) && hi<0x400;}
    static bool validLength(unsigned n,unsigned us){return n>=27 && n<=251 && us>=328 && us<=17040;}
    static bool validAdvertising(unsigned n){return n>=31 && n<=1650;}

    template<unsigned Step,class Port,class Pins>
    bool read(Pins &pins,InfoRead<Step> &q){
        static_assert(Step>=6 && Step<=11,"fixed LE limits order");
        constexpr unsigned bit=1u<<(Step-6);
        if(!started || done!=(allowed&(bit-1)))return false;
        if(!(allowed&bit))return true;
        Port p(pins,Step);
        const int result=q.run(p);
        bytes+=q.tx.got;
        polls+=q.wait;
        if(q.wait>peak)peak=q.wait;
        if(result || !q.ready || !q.tx.closed || q.tx.abort || q.tx.discard ||
           q.tx.sent!=4 || q.tx.got!=q.completeBytes || !q.wait || q.wait>1200 ||
           p.flowWrites!=2 || p.sequence!=3 || !p.held())return false;
        if((Step==6 && !validStates(statesLow(),statesHigh())) ||
           (Step==7 && !accepts()) ||
           (Step==9 && (!validLength(txOctets(),txTime()) || !validLength(rxOctets(),rxTime()))) ||
           (Step==10 && !validAdvertising(advertising())) ||
           (Step==11 && (!setCount() || setCount()>240)))return false;
        done|=bit;
        return true;
    }
    template<class Port,class Pins>
    int run(Pins &pins,const LocalInformation &info){
        if(started || !info.supported.ready || !info.leFeatures.ready || !info.leBuffers.ready)return 163;
        started=true;
        allowed=info.limitMask();
        // The first two are mandatory LE commands. Never guess support for
        // optional commands based on the controller name or firmware version.
        if((allowed&3)!=3)return 163;
        if(!read<6,Port>(pins,states))return 164;
        if(!read<7,Port>(pins,acceptList))return 165;
        if(!read<8,Port>(pins,resolvingList))return 166;
        if(!read<9,Port>(pins,dataLength))return 167;
        if(!read<10,Port>(pins,advertisingLength))return 168;
        if(!read<11,Port>(pins,sets))return 169;
        return done==allowed?0:170;
    }
};
}
