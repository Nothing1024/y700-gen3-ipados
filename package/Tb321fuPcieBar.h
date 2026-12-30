// SPDX-License-Identifier: BSD-2-Clause-Patent
// The controller decodes a 1 MiB bridge window. Region 1 maps just the
// first 4 KiB of WCN7850 BAR0 outbound. CPU reads only. No master enable.
#pragma once
#include <stdint.h>
namespace tb_pcie {
enum class MemReg:unsigned { Kind,Control,Start,StartHigh,Limit,Target,TargetHigh,LimitHigh,
                              Bridge,Base,BaseHigh,HostCommand,DeviceCommand };
constexpr unsigned memoryItems=13;
constexpr bool commandReg(MemReg reg){return reg==MemReg::HostCommand || reg==MemReg::DeviceCommand;}
constexpr bool window(uint32_t base,uint32_t bytes) {
    return bytes>=0x200000 && bytes<=0x2000000 && !(bytes&(bytes-1)) &&
        !(base&(bytes-1)) && base>=0x60300000 && uint64_t(base)+bytes<=0x64000000;
}
constexpr uint32_t opening(MemReg reg,uint32_t before,uint32_t start) {
    switch(reg) {
    case MemReg::Control:return 1u<<31;
    case MemReg::Start:case MemReg::Target:return start;
    case MemReg::Limit:return start+4095;
    case MemReg::Bridge:return (start&0xfff00000u)|((start>>16)&0xfff0);
    case MemReg::Base:return start|(before&15);
    case MemReg::HostCommand:case MemReg::DeviceCommand:return (before&0xffff)|2;
    default:return 0;
    }
}
struct MemWindow {
    unsigned base{},size{};
    uint32_t prior[memoryItems]{},touched=0,bad=0,raw=0;
    unsigned stage=0,restored=0,ready=0;
    int probe=0;
    constexpr MemWindow(unsigned start,unsigned bytes):base(start),size(bytes){}
    template<class Bus> bool prepare(Bus &b) {
        if(stage || !window(base,size) || !b.connected())return false;
        stage=1;
        for(unsigned i=0;i<memoryItems;i++){
            prior[i]=b.read(MemReg(i));
            if(prior[i]==~0u)return false;
        }
        // Only a reset, unassigned 64-bit memory BAR. No size probing
        // writes. Use the size reported by the matching stock PCI device.
        return !prior[1] && (prior[9]==4 || prior[9]==12) && !prior[10] &&
            !(prior[11]&7) && !(prior[12]&7) && !(prior[11]>>16) && !(prior[12]>>16) &&
            b.connected();
    }
    template<class Bus> bool apply(Bus &b,MemReg reg,bool begin=true) {
        const unsigned i=unsigned(reg);
        if(i>=memoryItems)return false;
        const uint32_t bit=1u<<i;
        if(!begin && !(touched&bit))return true;
        const auto old=prior[i],enabled=opening(reg,old,base);
        const auto expected=begin?old:enabled,desired=begin?enabled:old;
        auto v=b.read(reg);
        if(!begin && v==desired)return true;
        if(begin)touched|=bit;
        if(v==expected && (v==desired || (b.update(reg,expected,desired) && (v=b.read(reg))==desired)))return true;
        if(!bad){bad=i+1;raw=v;}
        return false;
    }
    template<class Bus> bool start(Bus &b) {
        stage=2;
        for(unsigned i=0;i<8;i++)if(i!=1 && !apply(b,MemReg(i)))return false;
        if(!apply(b,MemReg::Control))return false;
        stage=3;
        for(unsigned i=8;i<11;i++)if(!apply(b,MemReg(i)))return false;
        stage=4;
        if(!b.connected() || !apply(b,MemReg::HostCommand) || !apply(b,MemReg::DeviceCommand))return false;
        b.delay();
        for(unsigned i=0;i<memoryItems;i++)if(b.read(MemReg(i))!=opening(MemReg(i),prior[i],base))return false;
        return b.connected();
    }
    template<class Bus> bool restore(Bus &b) {
        bool ok=apply(b,MemReg::DeviceCommand,false);
        ok=apply(b,MemReg::HostCommand,false) && ok;
        if(!(b.read(MemReg::DeviceCommand)&7) && !(b.read(MemReg::HostCommand)&7)){
            for(unsigned i=11;i>8;--i)ok=apply(b,MemReg(i-1),false) && ok;
        } else ok=false;
        if(apply(b,MemReg::Control,false) && !b.read(MemReg::Control)){
            for(unsigned i=8;i;--i)if(i!=2)ok=apply(b,MemReg(i-1),false) && ok;
        } else ok=false;
        for(unsigned i=0;i<memoryItems;i++)if(b.read(MemReg(i))!=prior[i])ok=false;
        return ok && b.connected();
    }
    template<class Bus,class Probe> int run(Bus &b,Probe &visit){
        if(!prepare(b))return 91;
        ready=start(b);
        if(ready){stage=5;probe=visit();}
        restored=restore(b);
        if(!restored)return 93;
        return ready?probe:92;
    }
};
}
