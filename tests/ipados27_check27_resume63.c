// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Check27Resume.h"
#include <assert.h>
#include <float.h>
#include <stdio.h>

static Check27Resume waiting(bool background) {
    Check27Resume s = {0};
    assert(!C63Arm(&s,false) && !C63Activate(&s,0,1.,1.));
    assert(C63Arm(&s,true)==1 && !C63Arm(&s,true));
    C63Observe(&s,1,C63Resign);
    if (background) {
        C63Observe(&s,1,C63EnterBackground);
        C63Observe(&s,1,C63EnterForeground);
    }
    assert(C63Activate(&s,1,10.,10.002) && s.viaBackground==background);
    return s;
}

static Check27Resume linked(bool background) {
    Check27Resume s=waiting(background);
    assert(!C63First(&s,1,C63OK,10.003,10.,10.01));
    assert(C63Registered(&s,1,10.005) && !C63Registered(&s,1,10.007));
    return s;
}

static void dropped(Check27Resume s, C63Reason reason) {
    assert(s.phase==C63Discarded && s.reason==reason && !C63Live(&s,s.token));
    assert(!s.totalNS && !s.restoreNS && !s.setupNS && !s.waitNS && !s.slotValid);
    assert(!s.active && !s.restored && !s.linked);
    assert(!C63First(&s,s.token,C63OK,10.1,10.,10.2));
    assert(s.reason==reason);
}

int main(void) {
    Check27Resume s=linked(true);
    assert(C63First(&s,1,C63OK,10.010,9.995,10.012));
    assert(s.phase==C63Measured && s.viaBackground && s.slotValid && s.crossesActive);
    assert(s.totalNS==10000000 && s.restoreNS==2000000 && s.setupNS==3000000 &&
           s.waitNS==5000000 && s.slotNS==17000000 && !s.lateNS);
    printf("background total=%u restore=%u setup=%u wait=%u ns\n",
           s.totalNS,s.restoreNS,s.setupNS,s.waitNS);
    C63Stop(&s,1,C63Heat);
    assert(!C63Within(&s,1,12.) && !C63Arm(&s,false) && s.phase==C63Measured);
    assert(C63Arm(&s,true)==2 && !s.totalNS);
    C63Observe(&s,2,C63Resign);
    assert(C63Activate(&s,2,20.,20.001));
    assert(C63Registered(&s,2,20.180)); // delayed key-window eligibility
    assert(!C63First(&s,1,C63OK,20.185,20.18,20.19) && !C63Within(&s,1,30.));
    C63Observe(&s,1,C63Resign);
    C63Stop(&s,1,C63Manual);
    assert(C63First(&s,2,C63OK,20.210,20.18,20.19));
    assert(!s.viaBackground && s.totalNS==210000000 && s.setupNS==179000000 &&
           s.waitNS==30000000 && s.slotNS==10000000 && s.lateNS==20000000);
    printf("inactive total=%u setup=%u wait=%u late=%u ns\n",
           s.totalNS,s.setupNS,s.waitNS,s.lateNS);
    const double bad[][2]={{NAN,10.02},{10.01,INFINITY},{10.03,10.04},{10.01,10.01},
                           {9.8,9.9},{7.,10.04},{10.01,12.},{0.,10.03}};
    for (unsigned i=0;i<sizeof bad/sizeof bad[0];++i) {
        s=linked(false);
        assert(C63First(&s,1,C63OK,10.02,bad[i][0],bad[i][1]));
        assert(!s.slotValid && !s.slotNS && !s.lateNS && s.totalNS==20000000);
        assert(!C63First(&s,1,C63OK,10.05,10.04,10.06) && s.totalNS==20000000);
    }
    s=linked(false); assert(C63First(&s,1,C63OK,10.9999999,10.995,11.));
    assert(s.totalNS==s.restoreNS+s.setupNS+s.waitNS && s.totalNS==999999900);
    s=linked(true); assert(!C63First(&s,1,C63OK,11.,10.99,11.01)); dropped(s,C63LinkTimeout);
    s=waiting(true); assert(!C63Within(&s,1,11.)); dropped(s,C63WindowTimeout);
    s=waiting(false); assert(!C63Registered(&s,1,10.)); dropped(s,C63Clock);
    s=linked(false); assert(!C63First(&s,1,C63OK,10.,10.,10.1)); dropped(s,C63Clock);
    s=linked(false); assert(!C63First(&s,1,C63OK,NAN,10.,10.1)); dropped(s,C63Clock);
    for (C63Reason reason=C63Manual;reason<=C63Interrupted;++reason) {
        s=linked(false);
        assert(!C63First(&s,1,reason,10.1,10.,10.2));
        dropped(s,reason);
    }
    s=waiting(true); C63Stop(&s,1,C63NoLink); dropped(s,C63NoLink);
    s=linked(false); C63Observe(&s,1,C63Resign); dropped(s,C63Interrupted);
    s=waiting(true); C63Observe(&s,1,C63EnterBackground); dropped(s,C63Interrupted);
    s=(Check27Resume){0}; assert(C63Arm(&s,true)==1);
    C63Observe(&s,1,C63Resign); C63Observe(&s,1,C63EnterBackground);
    assert(!C63Activate(&s,1,1.,1.)); dropped(s,C63BadOrder);
    assert(C63Arm(&s,true)==2); C63Observe(&s,2,C63EnterForeground); dropped(s,C63BadOrder);
    assert(C63Arm(&s,true)==3); C63Observe(&s,3,C63Resign);
    assert(!C63Activate(&s,3,1.,2.)); dropped(s,C63SetupTimeout);
    assert(C63Arm(&s,true)==4); C63Observe(&s,4,C63Resign);
    assert(!C63Activate(&s,4,DBL_MAX,DBL_MAX)); dropped(s,C63Clock);
    s.token=UINT64_MAX; assert(!C63Arm(&s,true));
    puts("OK - one-shot timing, partial slot, interruption, stale events, clock and deadline");
}
