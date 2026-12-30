// SPDX-License-Identifier: BSD-2-Clause-Patent
// The combined timed test needs periodic USB-online GETs. Once disconnected,
// remain off until the next RAM boot. Never switch to host mode.
#pragma once
struct TbUsbOnline {
    unsigned latest=0,lastSeen=0,checks=0,offAt=0;
    bool check(unsigned time,unsigned round) {
        if(offAt)return false;
        ++checks;
        if(round>latest)lastSeen=time;
        if(!round || round<latest || time<lastSeen || time-lastSeen>=20) {
            offAt=time?time:1;
            return false;
        }
        latest=round;
        return true;
    }
};
