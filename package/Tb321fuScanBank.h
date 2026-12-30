// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only called with the display context (CB3). Never program shared SMMU
// registers, the USB bank, the UFS bank or a stream match. Compare every
// programmed field before the display can fetch a translated address.
#pragma once
#include "Tb321fuScanout.h"

namespace tb_scan {
constexpr uint32_t faults=0xc00001feu;
constexpr unsigned ttbrLow=0x20, ttbrHigh=0x24, tcr2=0x10, tcr=0x30, mair=0x38;
constexpr unsigned offsets[5]={tcr2,tcr,ttbrLow,ttbrHigh,mair};
struct BankState {
    uint32_t original=0, previous[5]={}, observed[5]={}, control=0, fsr=0;
    uint32_t faultLo=0, faultHi=0, syndrome=0, restored=0;
    bool changed=false;
    template<class Bank> bool ready(Bank &cb) {
        fsr=cb.get(0x58);
        if (!(fsr&faults))return true;
        faultLo=cb.get(0x60);faultHi=cb.get(0x64);syndrome=cb.get(0x68);
        return false;
    }
    template<class Bank> bool restore(Bank &cb) {
        if (!changed) return true;
        cb.set(0,original);
        cb.barrier();
        if (cb.get(0)!=original) return false;
        for(unsigned i=0;i<5;++i)cb.set(offsets[i],previous[i]);
        if (fsr&faults) {
            if (fsr&(1u<<30))cb.set(8,1);
            cb.set(0x58,fsr&faults);
        }
        cb.barrier();
        if (!cb.sync() || (cb.get(0x58)&faults))return false;
        for(unsigned i=0;i<5;++i)if(cb.get(offsets[i])!=previous[i])return false;
        changed=false;restored=1;
        return true;
    }
    template<class Bank> int enable(Bank &cb,uint64_t pa,uint32_t expected) {
        if (changed || !physical(pa) || pa>ramEnd-tableBytes || (expected&1) ||
            cb.get(0)!=expected || !ready(cb))return -20;
        original=expected;
        for(unsigned i=0;i<5;++i)previous[i]=cb.get(offsets[i]);
        // 36-bit PA, upstream sign extension, 32-bit input VA, 4K / NC walks.
        const uint32_t wanted[5]={1u|(7u<<15),32u|(1u<<23),uint32_t(pa),uint32_t(pa>>32),0x44};
        changed=true;restored=0;
        for(unsigned i=0;i<5;++i) cb.set(offsets[i],wanted[i]);
        cb.barrier();
        bool good=true;
        for(unsigned i=0;i<5;++i) {
            observed[i]=cb.get(offsets[i]);
            // IDR2/OAS=36, 32-bit VIG addresses. MMU-500 can read TBI0
            // and TBI1 as ones. Require the exact handoff readback, just
            // as in ArmSmmu4KContext, with no other field relaxed.
            bool fixedTbi=i==0 && (previous[i]&0x60)==0x60 &&
                          observed[i]==(wanted[i]|0x60);
            good&=observed[i]==wanted[i] || fixedTbi;
        }
        if (!good || cb.get(0)!=original) return restore(cb)?-21:-29;
        if (!cb.sync()) return restore(cb)?-22:-29;
        // Record and terminate any failed display transaction locally.
        // No unowned IRQ and no stall on a translation fault.
        cb.set(0,1u|(1u<<5));
        cb.barrier();
        control=cb.get(0);
        if (control!=0x21 || !ready(cb)) return restore(cb)?-23:-29;
        return 1;
    }
};
} // namespace tb_scan
