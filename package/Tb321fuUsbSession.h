// SPDX-License-Identifier: BSD-2-Clause-Patent
// Stock dwc3-msm.ko: dwc3_override_vbus_status changes bit 20 on a USB2
// peripheral session. It is a DWC3 input only. No VBUS supply or role control.
#pragma once
#include <stdint.h>
namespace tb_usb {
struct Session {
    static constexpr unsigned valid = 1u<<20;
    static constexpr uint64_t base = 0x0a6f8000;
    bool held=false;
    unsigned applied=0, restored=0;
    template<class Scratch> bool begin(Scratch &r,bool halted,bool mapped) {
        if(held || applied || restored || !halted || !mapped ||
           r.get(0x808)!=4 || r.get(0x810) || r.get(0x830))return false;
        held=true;
        r.input(valid);
        applied=r.get(0x810);
        if(applied==valid)return true;
        finish(r,true);
        return false;
    }
    template<class Scratch> bool finish(Scratch &r,bool halted) {
        if(!held || !halted)return false;
        unsigned old=r.get(0x810);
        if(old&valid)r.input(old&~valid);
        if(r.get(0x810)&valid)return false;
        restored=old==valid && !r.get(0x810) && !r.get(0x830) && r.get(0x808)==4;
        held=false;
        return restored;
    }
};
}
