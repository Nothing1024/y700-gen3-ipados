// SPDX-License-Identifier: BSD-2-Clause-Patent
// Linux drivers/bluetooth/btqca.c qca_read_soc_version(). Single
// local version request for WCN7850. No patch or NVM commands.
#pragma once
#include <stdint.h>
namespace tb_bt_version {
constexpr unsigned request=0x01fc0001u,query=0x19;
struct Version {
    static constexpr unsigned opcodeLow=0,opcodeHigh=0xfc;
    uint8_t bytes[21]{};
    unsigned used=0,product=0,patch=0,rom=0,soc=0;
    bool bad=false;
    bool append(uint32_t data,unsigned n){
        if(bad || !n || n>4 || n>sizeof(bytes)-used){bad=true;return false;}
        for(unsigned i=0;i<n;i++)bytes[used++]=uint8_t(data>>(i*8));
        return true;
    }
    unsigned half(unsigned i)const{return bytes[i]|(unsigned(bytes[i+1])<<8);}
    unsigned word(unsigned i)const{return half(i)|(half(i+2)<<16);}
    // Linux consumes the twelve version bytes after this extra
    // field. Record it separately and bound it to zero or twelve.
    static constexpr bool tag(unsigned v){return v==0 || v==12;}
    bool parse(){
        if(bad || used!=sizeof(bytes) || bytes[0]!=4 || bytes[1]!=14 || bytes[2]!=18 ||
           !bytes[3] || bytes[4] || bytes[5]!=0xfc || bytes[6] || bytes[7]!=query || !tag(bytes[8]))return false;
        product=word(9);patch=half(13);rom=half(15);soc=word(17);
        return product && product!=~0u && patch!=65535 && rom && rom!=65535 && soc && soc!=~0u;
    }
};
}
