// SPDX-License-Identifier: BSD-2-Clause-Patent
// The version response is fixed at compile time. A FIFO transfer may
// end in the middle of an H4 packet when the hardware stale timer fires.
#pragma once
#if defined(TB321FU_BT) && (TB321FU_BT==9 || TB321FU_BT==11)
#include "Tb321fuBtSoc.h"
#else
#include "Tb321fuBtVersion.h"
#endif
#include "Tb321fuBtLoop.h"
namespace tb_bt_version {
constexpr unsigned completeBytes=sizeof(Version::bytes);
constexpr unsigned fifoWords=(completeBytes+3)/4;
template<class Payload> struct FrameReader {
    static constexpr unsigned completeBytes=sizeof(Payload::bytes);
    static constexpr unsigned fifoWords=(completeBytes+3)/4;
    Payload id{};
    unsigned pieces=0,words=0,status=0,invalid=0,expected=0,stopped=0;
    bool failed=false;
    bool prefix()const{
#if defined(TB321FU_BT) && (TB321FU_BT==9 || TB321FU_BT==11)
        constexpr unsigned leading[]={4,0x0e,completeBytes-3,0,Payload::opcodeLow,Payload::opcodeHigh,0,0x19,0};
#else
        constexpr unsigned leading[]={4,0x0e,completeBytes-3,0,Payload::opcodeLow,Payload::opcodeHigh,0};
#endif
        for(unsigned i=0;i<id.used && i<sizeof(leading)/sizeof(*leading);i++){
#if defined(TB321FU_BT) && (TB321FU_BT==9 || TB321FU_BT==11)
            if(completeBytes!=21 && i==7)break;
            if(i==8){
                if(!Version::tag(id.bytes[i]))return false;
                continue;
            }
#endif
            if(i==3?!id.bytes[i]:id.bytes[i]!=leading[i])return false;
        }
        return true;
    }
    bool reject(unsigned reason){invalid=reason;failed=true;return false;}
    // Consume one FIFO count snapshot, including a possibly partial word.
    // No address and no unknown payload are exposed in the summary.
    template<class Port> bool take(Port &p) {
        if(failed || !p.active())return reject(1);
        if(id.used>=completeBytes)return reject(2);
        status=p.get(tb_uart::rxs);
        unsigned n=status&tb_uart::countMask;
        if(!n || n>fifoWords || (status&0x0e000000))return reject(3);
        bool last=(status&0x80000000u)!=0;
        unsigned tail=(status>>28)&7;
        if(tail>3 || (!last && tail))return reject(4);
        expected=4*(n-1)+(tail?tail:4);
        if(expected>completeBytes-id.used)return reject(5);
        ++pieces;
        for(unsigned i=0;i<n;i++){
            if(!p.active() || (p.get(tb_uart::rxs)&tb_uart::countMask)<n-i)return reject(6);
            unsigned len=i+1==n && tail?tail:4;
            if(!id.append(p.get(tb_uart::rxf),len))return reject(7);
            ++words;
            if(!prefix())return reject(8);
        }
        return true;
    }
    template<class Port> bool parsed(Port &p){
        if(!p.active() || failed || stopped || id.used!=completeBytes || !prefix() || !id.parse())return false;
        stopped=1;
        return !(p.get(tb_uart::rxs)&tb_uart::countMask);
    }
};
using Receive=FrameReader<Version>;
}
