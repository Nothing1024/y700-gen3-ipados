// SPDX-License-Identifier: BSD-2-Clause-Patent
// The late WLFW exchanges run below PCIe power, mapping and MHI calls.
// Keep their two observations off the kernel stack and out of DMA memory.
#pragma once
#include "Tb321fuMhiEvents.h"
namespace tb_mhi_mem {
struct ServiceSamples {
    Events first{},second{};
    unsigned busy=0;
    struct Lease {
        ServiceSamples &s;
        const bool held;
        Lease(const Lease&)=delete;
        Lease &operator=(const Lease&)=delete;
        explicit Lease(ServiceSamples &samples):s(samples),
            held(!__atomic_exchange_n(&s.busy,1u,__ATOMIC_ACQUIRE)){
            if(!held)return;
            // A zero fill alone would drop the board sentinel and FNV basis.
            static constexpr Events initial{};
            __builtin_memcpy(&s.first,&initial,sizeof initial);
            __builtin_memcpy(&s.second,&initial,sizeof initial);
        }
        ~Lease(){if(held)__atomic_store_n(&s.busy,0u,__ATOMIC_RELEASE);}
    };
};
}
