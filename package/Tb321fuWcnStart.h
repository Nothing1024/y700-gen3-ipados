// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdint.h>
#if TB321FU_WLFW_LATE
#if TB321FU_WLFW_LATE!=1 || TB321FU_WLFW_WAIT!=10 || TB321FU_WCN_POWER!=24 || TB321FU_WLFW_DATA20!=1 || TB321FU_WLFW_DATA21!=1 || TB321FU_WLFW_CONFIG!=1 || TB321FU_WLFW_MISSION!=1 || TB321FU_WLFW_WALTEST || TB321FU_WLFW_PIN || defined(TB321FU_BT) || defined(TB321FU_BT_POWER) || defined(TB321FU_LPASS)
#error Late readiness requires a dedicated MISSION trial
#endif
#endif
namespace tb_wcn {
// A single late check is allowed only for slow, error-free storage.
// Failure, pin ownership changes and an earlier attempt are terminal.
struct StartGate {
    uint64_t first=0,second=0;
    unsigned when=0;
    bool waiting=false,closed=false;
    int check(unsigned elapsed,uint64_t reads,uint64_t failures,bool idle){
        if(closed || (waiting?elapsed!=35:elapsed!=20))return -16;
        if(waiting)second=reads;else first=reads;
        closed=true;waiting=false;
        if(failures)return -14;
        if(!idle)return -11;
        if(reads<40000){
            if(elapsed==35)return -14;
            closed=false;waiting=true;
            return -15;
        }
        when=elapsed;
        return 1;
    }
};
}

