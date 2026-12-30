// SPDX-License-Identifier: BSD-2-Clause-Patent
// Prc_Kirby, SE14. Only the vote for wrapper 2 serial engine 6 may
// change. Keep its inherited XO source. Do not change shared AHB votes.
#pragma once
#include <stdint.h>
namespace tb_bt {
constexpr unsigned seVote=1u<<10,coldVote=0x00f300cf;
constexpr unsigned baseClock=0x11e754;
struct Clock {
    uint32_t prior=~0u,on=~0u,off=~0u,cmd=0,cfg=0;
    unsigned stage=0,wake=0,sleep=0;
    int probe=0;
    bool attempted=false,ready=false,restored=false;
    template<class Port> bool idle(Port &p)const{
        return p.isolated() && p.vote()==coldVote && p.branch()==0x80004000 &&
            p.cmd()==0x80000000 && p.cfg()==0x100000 && p.shared();
    }
    template<class Port> bool running(Port &p)const{
        return p.vote()==(coldVote|seVote) && !(p.branch()&0x80000000) &&
            !(p.cmd()&0x80000001) && p.cfg()==0x100000 && p.shared();
    }
    template<class Port> bool begin(Port &p){
        if(stage || !idle(p))return false;
        stage=1;
        prior=p.vote();
        if(prior!=coldVote || !idle(p))return false;
        attempted=true;
        if(!p.select(true))return false;
        stage=2;
        for(unsigned i=0;i<200;++i){
            ++wake;
            on=p.branch();cmd=p.cmd();cfg=p.cfg();
            if(!(on&0x80000000) && !(cmd&0x80000001))break;
            p.wait();
        }
        ready=running(p) && p.isolated();
        if(ready)stage=3;
        return ready;
    }
    template<class Port> bool close(Port &p){
        if(!attempted || restored)return false;
        // Do not undo unrelated clock votes which may have changed.
        if((p.vote()&seVote) && !p.select(false))return false;
        for(unsigned i=0;i<200;++i){
            ++sleep;
            off=p.branch();
            if(off&0x80000000)break;
            p.wait();
        }
        restored=idle(p);
        return restored;
    }
    template<class Port,class Visit> int run(Port &p,Visit &visit){
        bool active=begin(p);
        if(active)probe=visit();
        if(attempted && !close(p))return 3;
        return active?probe:2;
    }
};
}

