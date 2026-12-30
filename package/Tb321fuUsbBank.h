// SPDX-License-Identifier: BSD-2-Clause-Patent
// Local programming for CB4 of the handed-off USB30 primary device. Never
// allocate an SMMU stream, touch a different context or change global policy.
#pragma once
#include "Tb321fuUsbDma.h"
#include "Tb321fuDisplayDomains.h"
namespace tb_usb {
constexpr uint32_t faults=0xc00001feu;
constexpr unsigned offsets[]={0x10,0x30,0x20,0x24,0x38};
template<class Page> inline bool halted(const Page &r) {
    return r.get(0x120)==0x33313130 && r.get(0x140)==0x4020400a &&
        r.get(0x14c)==0x10420086 && (r.get(0x110)&0x3000)==0x2000 &&
        !(r.get(0x704)&0xc0000000) && (r.get(0x70c)&(1u<<22));
}
template<class Page> bool ready(const Page &sm,const Page &attr,const Page &cb,const Page &controller) {
    Tb321fuDomain d;
    return halted(controller) && tb321fu_apps_cr0(sm.get(0)) && !sm.get(0x48) &&
        tb321fu_domain(sm,attr,cb,4,0x40,d) && d.exclusive(4,0x80000040) &&
        d.control==0xe0 && !d.tcr && d.cbar==0x1f000 && d.cba2r==1;
}
struct Bank {
    uint32_t old[5]={},ctl=0,fsr=0,far=0,syndrome=0,restored=0,stage=0;
    bool changed=false;
    template<class C> bool ok(C &cb) {
        fsr=cb.get(0x58);
        if(!(fsr&faults))return true;
        far=cb.get(0x60);syndrome=cb.get(0x68);return false;
    }
    template<class C> bool restore(C &cb) {
        if(!changed)return true;
        // The controller must still be halted. Never fall back to bypass
        // while a request is in flight, even on a driver error.
        if(!cb.stopped())return false;
        cb.set(0,0xe0);cb.barrier();
        if(cb.get(0)!=0xe0)return false;
        for(unsigned i=0;i<5;++i)cb.set(offsets[i],old[i]);
        cb.barrier();
        if(!cb.sync() || (cb.get(0x58)&faults))return false;
        for(unsigned i=0;i<5;++i)if(cb.get(offsets[i])!=old[i])return false;
        restored=1;changed=false;return true;
    }
    template<class C> int enable(C &cb,uint64_t pa) {
        if(changed || !physical(pa) || pa>ramEnd-tableBytes || !cb.stopped() ||
           cb.get(0)!=0xe0 || cb.get(0x30) || !ok(cb))return -1;
        for(unsigned i=0;i<5;++i)old[i]=cb.get(offsets[i]);
        const uint32_t want[]={0x38001,0x800020,uint32_t(pa),uint32_t(pa>>32),0xff};
        changed=true;restored=0;stage=1;
        for(unsigned i=0;i<5;++i)cb.set(offsets[i],want[i]);
        cb.barrier();
        for(unsigned i=0;i<5;++i) {
            const uint32_t seen=cb.get(offsets[i]);
            if(seen!=want[i] && !(i==0 && (old[0]&0x60)==0x60 && seen==0x38061))
                return restore(cb)?-2:-9;
        }
        stage=2;
        if(!cb.sync() || !cb.stopped() || cb.get(0)!=0xe0 || !ok(cb))return restore(cb)?-3:-9;
        // Terminate translation faults locally. Do not enable a shared IRQ.
        cb.set(0,0x21);cb.barrier();
        ctl=cb.get(0);
        if(ctl!=0x21 || !ok(cb))return restore(cb)?-4:-9;
        stage=3;return 1;
    }
};
}
