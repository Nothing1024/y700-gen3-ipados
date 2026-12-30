// SPDX-License-Identifier: BSD-2-Clause-Patent
// H4 Command Complete for HCI Read Local Version Information (0x1001).
// Accept exactly one response. No reset, inquiry, address or key reads.
#pragma once
#include <stdint.h>
namespace tb_bt_version {
constexpr unsigned request=0x00100101;
struct Version {
    static constexpr unsigned opcodeLow=1,opcodeHigh=0x10;
    uint8_t bytes[15]{};
    unsigned used=0,hci=0,revision=0,lmp=0,company=0,sub=0;
    bool bad=false;
    bool append(uint32_t word,unsigned count){
        if(bad || !count || count>4 || count>sizeof(bytes)-used){bad=true;return false;}
        for(unsigned i=0;i<count;++i)bytes[used++]=uint8_t(word>>(8*i));
        return true;
    }
    bool parse(){
        // H4 event, Command Complete, exactly 12 bytes following the
        // length, nonzero command credit, matching opcode, success.
        if(bad || used!=sizeof(bytes) || bytes[0]!=4 || bytes[1]!=0x0e || bytes[2]!=12 ||
           !bytes[3] || bytes[4]!=1 || bytes[5]!=0x10 || bytes[6])return false;
        hci=bytes[7];revision=bytes[8]|(unsigned(bytes[9])<<8);lmp=bytes[10];
        company=bytes[11]|(unsigned(bytes[12])<<8);sub=bytes[13]|(unsigned(bytes[14])<<8);
        return hci && hci!=255 && lmp && lmp!=255 && company!=65535 &&
               revision!=65535 && sub!=65535;
    }
};
}
