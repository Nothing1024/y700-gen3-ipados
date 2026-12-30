// SPDX-License-Identifier: BSD-2-Clause-Patent
// DTB 6 bt_kiwi and bt_en_sleep. BT_EN is the only writable output.
// WLAN_EN, SW_CTRL, WLAN_SW_CTRL and UART are observed, never driven.
#pragma once
#include <stdint.h>
namespace tb_bt_en {
constexpr uint64_t base=0x0f111000;
constexpr unsigned input=1,output=0x201;
constexpr bool permitted(unsigned offset,unsigned val){
    return (!offset && (val==input || val==output)) || (offset==4 && (!val || val==2));
}
// GPIO24 CTS and GPIO27 RX are external inputs. Sample 86871208
// shows CTS asserted low and RX high with the chip awake. After
// shutdown CTS may remain low. Never drive either input to set it.
inline unsigned levels(const uint32_t *cfg,const uint32_t *io){
    if(!cfg || !io)return ~0u;
    unsigned v=0;
    for(unsigned n=0;n<4;++n){
        if(cfg[n]!=input || io[n]>1)return ~0u;
        v|=io[n]<<n;
    }
    return v;
}
constexpr bool quiet(unsigned v){return v==5 || v==4;}
constexpr bool enabled(unsigned v){return v==12;}
struct Switch {
    unsigned step=0,sw=0,wl=0,en=0,wlan=0,polls=0;
    int probe=0;
    bool restored=false;
    template<class Port> bool off(Port &p)const{
        return p.observers() && p.cfg()==input && !p.io() && !p.sw() && !p.wl() && !p.wlan();
    }
    template<class Port> bool active(Port &p)const{
        return p.observers() && p.cfg()==output && p.io()==3 && p.sw()==1 && p.wl()<=1 && !p.wlan();
    }
    template<class Port> bool restore(Port &p){
        unsigned v=p.cfg();
        if(v!=input && v!=output)return false;
        if(v==output && (p.io()&2))p.put(4,0);
        p.sleep(50);
        if(p.cfg()==output && !(p.io()&2))p.put(0,input);
        for(unsigned n=0;n<10;++n){
            ++polls;
            if(off(p))return true;
            p.sleep(5);
        }
        return false;
    }
    template<class Port,class Probe> int run(Port &p,Probe &visit){
        if(step || !off(p))return 51;
        step=1;
        bool low=p.put(0,output) && p.cfg()==output && !p.io();
        bool high=false;
        if(low){
            step=2;p.sleep(100);
            if(p.observers() && p.cfg()==output && !p.io() && !p.wlan() && !p.sw() && !p.wl()){
                step=3;
                high=p.put(4,2);
                p.sleep(50);
                en=p.io();sw=p.sw();wl=p.wl();wlan=p.wlan();
                high=high && active(p);
            }
        }
        if(high){
            step=4;
            probe=visit();
            if(!probe && !active(p))probe=54;
        }
        restored=restore(p);
        return !restored?55:(!low?52:(!high?53:probe));
    }
};
}
