// SPDX-License-Identifier: BSD-2-Clause-Patent
// Wait only for publication of the one configured Data volume. Discovery
// cannot attach a store or mount anything. A conflicting identity is final.
#pragma once
#include <stdint.h>
namespace tb_data {
enum class State:unsigned {Ready=1,NoMedia=2,NoName=3,NoNode=4,Duplicate=5,Identity=6,Provider=7,
                           Device=8,Unavailable=9,WrongVolume=10,Timeout=11};
inline bool pending(State state){
    return state==State::NoMedia || state==State::NoName || state==State::NoNode;
}
struct Wait {
    static constexpr unsigned limit=201,delay=10;
    unsigned attempts=0;
    State last=State::Unavailable;
    unsigned deferred=0;
    template<class Probe,class Rest>
    State run(Probe &probe,Rest &rest){
        if(attempts)return State::Unavailable;
        while(attempts<limit){
            ++attempts;
            last=probe();
            if(!pending(last))return last;
            deferred|=1u<<unsigned(last);
            if(attempts<limit)rest(delay);
        }
        return State::Timeout;
    }
};
inline bool diskName(const char *s,unsigned n) {
    if(!s || n<7 || n>57 || s[0]!='d' || s[1]!='i' || s[2]!='s' || s[3]!='k')return false;
    unsigned i=4;
    while(i<n && s[i]>='0' && s[i]<='9')++i;
    if(i==4 || i>=n || s[i++]!='s' || i==n)return false;
    for(;i<n;++i)if(s[i]<'0' || s[i]>'9')return false;
    return !s[n];
}
}
