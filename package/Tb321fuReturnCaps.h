// SPDX-License-Identifier: BSD-2-Clause-Patent
// Query the availability of the architectural warm restart. No reset here.
#pragma once
#include <stdint.h>
namespace tb_return {
struct Capabilities {
    int32_t warm=-100;
    bool asked=false;
    template<class Read> void observe(unsigned conduit,unsigned version,unsigned valid,Read &read){
        if(asked || conduit!=1 || valid!=0xfe || (version>>16)!=1 || !(version&0xffff))return;
        asked=true;
        warm=(int32_t)(uint32_t)read(0x8400000au,0xc4000012u,0);
    }
    bool available()const{return asked && warm==0;}
};
}
