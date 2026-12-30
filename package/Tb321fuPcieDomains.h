// SPDX-License-Identifier: BSD-2-Clause-Patent
// DTB6 gcc_apcs_gdsc_vote_ctrl, PCIe0 bit 0 and its PHY bit 3.
// No individual GDSCR write. PERST is held throughout this transaction.
#pragma once
#include <stdint.h>
namespace tb_pcie {
// PARF_LTSSM: [5:0] follows the current state, bit 8 is enable.
// Ignore only the state, never the other controls or an invalid read.
constexpr uint32_t trainingControl(uint32_t value) {return value&~0x3fu;}
constexpr uint32_t domainsMask=9, powerOn=1u<<31;
constexpr uint32_t offCore=0x22f801,offPhy=0x222801,offVotes=0x1f;
struct Domains {
    uint32_t core{},phy{},on{},off{},up{},down{},restored{};
    int probe{};
    template<class Bus> bool wait(Bus &b,bool starting) {
        unsigned &polls=starting?up:down;
        for(unsigned i=1;i<=200;i++) {
            polls=i;
            uint32_t a=b.core(),p=b.phy();
            if(a==~0u||p==~0u)return false;
            if(starting) {
                core=a;phy=p;
                if((a&p&powerOn) && b.collapse()==(offVotes&~domainsMask))return true;
            } else if(a==offCore && p==offPhy && b.collapse()==offVotes)return true;
            b.delay();
        }
        return false;
    }
    template<class Bus,class Probe> int run(Bus &b,Probe &visit) {
        if(up || down || b.core()!=offCore || b.phy()!=offPhy || b.collapse()!=offVotes ||
           !b.safe())return 41;
        const bool applied=b.vote(offVotes,offVotes&~domainsMask);
        on=b.collapse();
        const bool ready=applied && on==(offVotes&~domainsMask) && wait(b,true) && b.safe();
        if(ready)probe=visit();
        uint32_t current=b.collapse();
        // Merge any unrelated votes. Reject a change to either owned bit.
        if(!(current&domainsMask))b.vote(current,current|domainsMask);
        restored=wait(b,false);
        off=b.collapse();
        if(!restored || off!=offVotes || !b.safe())return 43;
        if(!ready)return 42;
        return probe;
    }
};
}
