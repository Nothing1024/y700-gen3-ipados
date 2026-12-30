// SPDX-License-Identifier: BSD-2-Clause-Patent
// DTBO 36 cnss_wlan_en_active, DTB 6 pcie0_perst_default. Only the two
// specified outputs are writable. BT_EN and both status signals are inputs.
#pragma once
#include <stdint.h>
namespace tb_wcn {
enum class Pin:unsigned { Wlan=16,Bluetooth=17,Status=18,WlanStatus=19,Perst=94 };
enum class Kind:unsigned {Config=0,Io=4};
constexpr uint32_t inputDown=1, wlanOutput=0x3c3, resetLow=0x201;
constexpr uint64_t page(Pin pin) {
    switch(pin) {
    case Pin::Wlan: return 0x0f110000;
    case Pin::Bluetooth: return 0x0f111000;
    case Pin::Status: return 0x0f112000;
    case Pin::WlanStatus: return 0x0f113000;
    case Pin::Perst: return 0x0f15e000;
    default: return 0;
    }
}
constexpr bool writable(Pin p) {return p==Pin::Wlan || p==Pin::Perst;}
constexpr bool permitted(Pin p,Kind k,uint32_t v) {
    if(!writable(p))return false;
    if(k==Kind::Io)return !v || (p==Pin::Wlan && v==2);
    if(k==Kind::Config)return v==inputDown || v==(p==Pin::Wlan?wlanOutput:resetLow);
    return false;
}
struct Pins {
    unsigned stage=0,seen=0,restored=0,sw=0,wl=0,bt=0,en=0,reset=0;
    int probe=0;
    template<class Port> static bool idle(Port &p) {
        for(unsigned i=0;i<5;++i) {
            constexpr Pin pins[5]={Pin::Wlan,Pin::Bluetooth,Pin::Status,Pin::WlanStatus,Pin::Perst};
            if(p.get(pins[i],Kind::Config)!=inputDown || p.get(pins[i],Kind::Io))return false;
        }
        return true;
    }
    template<class Port>
    static bool release(Port &p,Pin pin) {
        // Never take over a different function, even on timeout.
        const uint32_t current=p.get(pin,Kind::Config);
        if(!permitted(pin,Kind::Config,current))return false;
        bool ok=true;
        if(p.get(pin,Kind::Io)&2)ok=p.set(pin,Kind::Io,0);
        if(current!=inputDown)ok=p.set(pin,Kind::Config,inputDown) && ok;
        return ok && p.get(pin,Kind::Config)==inputDown && !(p.get(pin,Kind::Io)&2);
    }
    template<class Port,class Probe>
    int run(Port &p, Probe &visit) {
        if(stage || !idle(p))return 31;
        stage=1;
        bool resetOk=p.set(Pin::Perst,Kind::Config,resetLow) &&
                     p.get(Pin::Perst,Kind::Config)==resetLow && !p.get(Pin::Perst,Kind::Io);
        bool active=false,changed=false;
        if(resetOk) {
            stage=2;
            if(p.get(Pin::Wlan,Kind::Config)==inputDown && !p.get(Pin::Wlan,Kind::Io) &&
               !p.get(Pin::Bluetooth,Kind::Io)) {
                changed=true;
                if(p.set(Pin::Wlan,Kind::Io,2) && p.set(Pin::Wlan,Kind::Config,wlanOutput)) {
                    stage=3;
                    p.sleep(60);
                    sw=p.get(Pin::Status,Kind::Io);wl=p.get(Pin::WlanStatus,Kind::Io);
                    bt=p.get(Pin::Bluetooth,Kind::Io);en=p.get(Pin::Wlan,Kind::Io);
                    reset=p.get(Pin::Perst,Kind::Io);
                    if(en==3 && !reset && !bt && sw<=1 && wl<=1 &&
                       p.get(Pin::Wlan,Kind::Config)==wlanOutput &&
                       p.get(Pin::Perst,Kind::Config)==resetLow &&
                       p.get(Pin::Bluetooth,Kind::Config)==inputDown &&
                       p.get(Pin::Status,Kind::Config)==inputDown &&
                       p.get(Pin::WlanStatus,Kind::Config)==inputDown) {
                        stage=4;
                        active=true;
                        seen=1;
                        probe=visit();
                    }
                }
            }
        }
        bool clean=true;
        if(changed) {
            clean=release(p,Pin::Wlan);
            for(unsigned n=0;n<40;++n) {
                if(!p.get(Pin::Wlan,Kind::Io) && !p.get(Pin::Status,Kind::Io) &&
                   !p.get(Pin::WlanStatus,Kind::Io))break;
                p.sleep(2);
            }
        }
        clean=release(p,Pin::Perst) && clean;
        restored=clean && idle(p);
        if(!restored)return 33;
        if(!active)return 32;
        return probe;
    }
};
}
