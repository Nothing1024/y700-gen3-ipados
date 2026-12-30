// SPDX-License-Identifier: MIT
// A single optional status observation. No clock, limit or interrupt controls.
#pragma once
#include <stdint.h>
namespace tb_cpu_sensor {
constexpr uint64_t physical=0x0c228000;
constexpr uint32_t span=0x1ff;
constexpr uint32_t offset=0x0a4;   // cpuss-0, TSENS0 channel 1
constexpr uint64_t rate=19200000;
static_assert(!(physical & 16383) && !(offset & 3) && offset+4<=span);
enum : int { idle=0, pending=1, mapped=2, observed=3, creation=-1, timer=-2,
             outside=-3, mapping=-4, invalid=-5, overrun=-6 };
enum : unsigned { mapOnly=1, singleStatus=2 };
struct Reading {
    unsigned sampled=0, valid=0, flags=0;
    int mc=0;
    uint32_t atMs=0, elapsedUs=0;
};
template <class Arg>
bool allowed(unsigned id,unsigned seconds,Arg get) {
    if (!id || id>99999999 || seconds!=120) return false;
    unsigned value=0;
    if (!get("tb321fu-sample",value) || value!=id ||
        !get("tb321fu-capture-sec",value) || value!=120 ||
        !get("tb321fu-bl",value) || value!=3 ||
        !get("vsync",value) || value!=60 ||
        !get("tb321fu-wdt-pet",value) || value!=1) return false;
    const char *const conflicts[]={"tb321fu-desktop","tb-dpu","tb-wcn","tb-spf","tb-dsp",
        "tb-imu","tb-bat","tb-usb","tb-bt","tb321fu-vm-diag","tb321fu-exc-diag","adsp-fw","sensor-trace"};
    for (const char *flag:conflicts) if (get(flag,value)) return false;
    return true;
}

template<unsigned mode,class Bus,class Ticks>
int once(Reading &r,uint64_t start,uint64_t frequency,Bus &bus,Ticks ticks) {
    static_assert(mode==mapOnly || mode==singleStatus);
    if (start==0 || frequency!=rate || r.sampled) return timer;
    const uint64_t t=ticks();
    if (t<=start || t-start<rate*49 || t-start>rate*60) return outside;
    r.atMs=static_cast<uint32_t>((t-start)/(rate/1000));
    if (!bus.attach(physical,span)) return mapping;
    const uint64_t pre=ticks();
    if (pre<t || pre-t>rate/100) return overrun;
    if (mode==singleStatus) {
        const uint32_t raw=bus.status();
        r.sampled=1;
        if (raw!=~0u && (raw & (1u<<21))) {
            r.valid=1;
            const int x=static_cast<int>(raw&4095u);
            r.mc=(x>=2048 ? x-4096 : x)*100;
            r.flags=(raw>>16)&31u;
        }
    }
    const uint64_t post=ticks();
    if (post<pre || post-t>rate/100) return overrun;
    r.elapsedUs=static_cast<uint32_t>(((post-t)*1000000+rate-1)/rate);
    return mode==mapOnly ? mapped : (r.valid ? observed : invalid);
}
}
