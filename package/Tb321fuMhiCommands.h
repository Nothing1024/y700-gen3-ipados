// SPDX-License-Identifier: BSD-2-Clause-Patent
// Four command doorbells. A separate profile may issue a local HELLO.
// The host modifies the context and command pages only while BME is off.
#pragma once
#include "Tb321fuMhiIpc.h"
namespace tb_mhi_ipc {
struct Responses {
    unsigned polls=0,issued=0,ok=0,words=0,stops=0,awaited=0,bad=0,saw=0;
    template<class Port> int run(Port &p){
        if(polls || issued || ok || words || stops || !p.idle())return 172;
        for(unsigned n=0;n<slots;++n){
            if(!p.idle() || !p.post(n))return 173;
            int result=0;
            if(!p.start(n))result=174;
            for(unsigned j=0;!result && j<2;++j){
                auto off=j?db:doorbellHi;
                auto val=j?base+16*(n+1):0;
                if(!p.active() || !legal(n,off,val) || !p.kick(n,off,val)){
                    result=175;break;
                }
                ++words;
            }
            if(!result){
                ++issued;
                for(unsigned tries=0;tries<100;++tries){
                    p.wait();
                    ++polls;
                    if(!p.active()){result=176;break;}
                    unsigned rp=p.progress();
                    const auto expected=iova[control]+16*(3+n);
                    if(rp==expected)continue;
                    if(rp!=expected+16){bad=rp;result=177;break;}
                    ++awaited;break;
                }
                if(!result && awaited!=issued)result=178;
            }
            // On loss of ownership the adapter still attempts to stop
            // both masters. No second command or replay on any error.
            if(!p.stop(n))return 179;
            ++stops;
            if(result)return result;
            if(!p.idle() || !p.confirm(n))return 180;
            saw|=1U<<n;
            ++ok;
#if defined(TB321FU_WCN_POWER) && TB321FU_WCN_POWER>=23
            if(n==1){
                int rc=p.transfer();
                if(rc)return rc;
            }
#endif
        }
        return 0;
    }
};
}

