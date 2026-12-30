// SPDX-License-Identifier: BSD-2-Clause-Patent
// Affinity IDs in the checked TB321FU CPU nodes are 0x000..0x700 by 0x100.
// Isolated observation only. Never start a CPU or modify the power policy here.
#pragma once
#include <stdint.h>
namespace tb_cpu {
struct Survey {
    bool attempted=false;
    uint32_t version=0,queried=0,valid=0;
    int32_t support=-100,states[8]={-100,-100,-100,-100,-100,-100,-100,-100};
    template<class Read> void observe(unsigned conduit,unsigned returned,Read &read){
        if(attempted || conduit!=1 || returned!=0xfe)return;
        attempted=true;
        // Only use PSCI_FEATURES with a 1.x implementation.
        version=(uint32_t)read(0x84000000u,0,0);
        if((version>>16)!=1)return;
        constexpr uint64_t info=0xc4000004u;
        support=(int32_t)(uint32_t)read(0x8400000au,info,0);
        if(support!=0)return;
        for(unsigned i=1;i<8;++i){
            // Lowest affinity level 0 refers to one core.
            queried|=1u<<i;
            states[i]=(int32_t)(uint32_t)read(info,(uint64_t)i<<8,0);
            if(states[i]<0 || states[i]>2)return;
            valid|=1u<<i;
        }
    }
};
}
