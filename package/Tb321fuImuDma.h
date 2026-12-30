// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exclusive ADSP test window for sensors (context 4) OR audio (context 1).
// These two modes are mutually exclusive. Never replace a live mapping.
// Only the last two free records and CB69, below touch CB70, may be claimed.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include "Tb321fuDisplayDomains.h"
namespace tb_imu {
constexpr uint64_t ramStart=0x8c007c000ull,ramEnd=ramStart+0x300000000ull;
constexpr unsigned bytes=11*4096,bank=69,slot=105;
constexpr unsigned address=0x10000000, cbar=0x1000+4*bank, cba2r=0x1800+4*bank;
enum class Owner {Sensor,Audio};
constexpr uint32_t ids[]={0x80801004,0x80201044};
// dtb_6.dts msm_audio_ion: (0x1001,0x80) and (0x1061,0x00).
constexpr uint32_t audioIds[]={0x80801001,0x80001061};
template<Owner owner> constexpr const uint32_t (&streams())[2] {
    static_assert(owner==Owner::Sensor || owner==Owner::Audio, "unsupported client");
    return owner==Owner::Sensor?ids:audioIds;
}
constexpr uint32_t faults=0xc00001feu;
inline bool validBase(uint64_t pa) {
    return pa>=ramStart && pa<=ramEnd-bytes && !(pa&4095);
}
inline bool build(uint64_t *v,uint64_t pa,size_t available) {
    if(!v || !validBase(pa) || available<bytes || (reinterpret_cast<uintptr_t>(v)&7))return false;
    for(unsigned i=0;i<bytes/8;++i)v[i]=0;
    v[0]=(pa+4096)|3;
    v[512+(address>>21)]=(pa+8192)|3;
    // Only the eight message pages are RW, XN, shareable. All 3 page
    // tables are inaccessible to the DSP, as is every other 32-bit IOVA.
    for(unsigned i=0;i<8;++i)v[1024+i]=(pa+(3+i)*4096)|0x60000000000f43ull;
    return true;
}
template<Owner owner=Owner::Sensor,class Map> inline bool inventory(Map &r) {
    if(!tb321fu_apps_cr0(r.get(0)) || r.get(0x20)!=0x4c017e6b || r.get(0x24)!=0x60000047 ||
       r.get(0x28)!=0x5111 || r.get(0x48)) return false;
    const uint32_t known[]={0x80000060,0x80000540,0x80000080,0x80021c00,0x80000040,0x80000480,0x800000a3};
    for(unsigned i=0;i<107;++i) {
        const unsigned match=r.get(0x800+i*4),route=r.get(0xc00+i*4);
        if(i<7) {
            if(match!=known[i] || route!=(i==6?70u:i))return false;
        } else if(match>>31)return false;
        if(!(match>>31))continue;
        if((route&255)==bank)return false;
        for(auto sid:streams<owner>()) {
            uint32_t mask=((match|sid)>>16)&0x7fff;
            if(!((match^sid)&0x7fff&~mask))return false;
        }
    }
    return !r.get(cbar) && !r.get(cba2r) &&
           !r.get(0x800+4*105) && !r.get(0x800+4*106) &&
           r.get(0xc00+4*105)==0x20000 && r.get(0xc00+4*106)==0x20000;
}
}

namespace tb_imu {
constexpr unsigned fields[]={0x10,0x30,0x20,0x24,0x38};
constexpr unsigned smr=0x800+4*slot,s2cr=0xc00+4*slot;
template<Owner owner> struct Context {
    uint32_t saved[5]={},oldMatch[2]={},oldRoute[2]={},previous=0;
    uint32_t before=0,after=0,failed=0,observed=0,expected=0,restored=0;
    bool routed=false,configured=false;
    // After the audio service confirms unmap, remove both stream matches
    // and restore their faulting routes. Stop the unused bank without
    // reprogramming its translation type. Pin its tables until warm reset.
    template<class M,class B> bool disarm(M &global,B &cb) {
        static_assert(owner==Owner::Audio,"timed audio only");
        if(!routed || !configured || restored || cb.get(0)!=0x21 || global.get(0x48) ||
           global.get(cbar)!=0x10000 || global.get(cba2r)!=1 || (cb.get(0x58)&faults))return false;
        for(unsigned i=0;i<2;++i)
            if(oldMatch[i] || oldRoute[i]!=0x20000 || global.get(smr+4*i)!=audioIds[i] ||
               global.get(s2cr+4*i)!=bank)return false;
        for(unsigned i=0;i<2;++i)global.set(smr+4*i,0);
        for(unsigned i=0;i<2;++i)if(global.get(smr+4*i))return false;
        for(unsigned i=0;i<2;++i)global.set(s2cr+4*i,oldRoute[i]);
        for(unsigned i=0;i<2;++i)if(global.get(s2cr+4*i)!=oldRoute[i])return false;
        routed=false;
        cb.set(0,0);
        if(cb.get(0) || !cb.sync())return false;
        return !cb.get(0) && !(cb.get(0x58)&faults) && !global.get(0x48) &&
               global.get(cbar)==0x10000 && global.get(cba2r)==1;
    }
    template<class M,class B> bool restore(M &global,B &cb) {
        // Always disconnect both streams before changing a translation.
        // A readback failure leaves the backing pages pinned until CP reset.
        if (routed) {
            for(unsigned i=0;i<2;++i)global.set(smr+4*i,oldMatch[i]);
            for(unsigned i=0;i<2;++i)if(global.get(smr+4*i)!=oldMatch[i])return false;
            for(unsigned i=0;i<2;++i)global.set(s2cr+4*i,oldRoute[i]);
            for(unsigned i=0;i<2;++i)if(global.get(s2cr+4*i)!=oldRoute[i])return false;
            routed=false;
        }
        cb.set(0,0);
        if(cb.get(0))return false;
        if(configured) {
            for(unsigned i=0;i<5;++i)cb.set(fields[i],saved[i]);
            if(!cb.sync())return false;
            for(unsigned i=0;i<5;++i)if(cb.get(fields[i])!=saved[i])return false;
            configured=false;
        }
        global.set(cbar,0);global.set(cba2r,0);
        if(global.get(cbar) || global.get(cba2r))return false;
        cb.set(0,previous);
        if(cb.get(0)!=previous)return false;
        restored=1;
        return true;
    }
    template<class M,class B> int enable(M &r,B &cb,uint64_t pa) {
        if(!validBase(pa) || routed || configured || !inventory<owner>(r))return -4;
        previous=cb.get(0);
        if((previous&1) || cb.get(0x58))return -5;
        for(unsigned i=0;i<2;++i) {
            oldMatch[i]=r.get(smr+4*i);
            oldRoute[i]=r.get(s2cr+4*i);
            if(oldMatch[i]>>31)return -6;
        }
        if(!inventory<owner>(r) || cb.get(0)!=previous)return -7;
        auto stop=[&](int code){return restore(r,cb)?code:-29;};
        cb.set(0,0);
        if(cb.get(0))return stop(-8);
        r.set(cba2r,1);r.set(cbar,0x10000);
        if(r.get(cba2r)!=1 || r.get(cbar)!=0x10000)return stop(-9);
        for(unsigned i=0;i<5;++i)saved[i]=cb.get(fields[i]);
        before=saved[0];
        configured=true;
        const uint32_t target[]={0x38001,0x800020,uint32_t(pa),uint32_t(pa>>32),0xff};
        for(unsigned i=0;i<5;++i)cb.set(fields[i],target[i]);
        after=cb.get(fields[0]);
        for(unsigned i=0;i<5;++i) {
            const unsigned actual=cb.get(fields[i]);
            if(actual==target[i] || (!i && (before&0x60)==0x60 && actual==0x38061))continue;
            failed=fields[i];observed=actual;expected=target[i];return stop(-10);
        }
        if(!cb.sync() || cb.get(0x58)&faults)return stop(-11);
        cb.set(0,0x21);
        if(cb.get(0)!=0x21 || cb.get(0x58)&faults)return stop(-12);
        for(unsigned i=0;i<2;++i)
            if(r.get(smr+4*i)!=oldMatch[i] || r.get(s2cr+4*i)!=oldRoute[i])return stop(-13);
        routed=true;
        for(unsigned i=0;i<2;++i)r.set(s2cr+4*i,bank);
        for(unsigned i=0;i<2;++i)if(r.get(s2cr+4*i)!=bank)return stop(-14);
        for(unsigned i=0;i<2;++i)r.set(smr+4*i,streams<owner>()[i]);
        for(unsigned i=0;i<2;++i)if(r.get(smr+4*i)!=streams<owner>()[i])return stop(-15);
        if(cb.get(0)!=0x21 || (cb.get(0x58)&faults) || r.get(0x48))return stop(-16);
        return 1;
    }
};
using State=Context<Owner::Sensor>;
using AudioState=Context<Owner::Audio>;
}
