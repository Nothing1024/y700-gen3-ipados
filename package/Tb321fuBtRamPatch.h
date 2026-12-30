// SPDX-License-Identifier: BSD-2-Clause-Patent
// Stock Hamilton hmtbtfw20.tlv. Read-only RAM-patch stream only.
// Caller must check the full stock file digest before using this parser.
// Linux drivers/bluetooth/btqca.h and btqca.c use chunks of at most 243.
#pragma once
#include <stdint.h>
namespace tb_bt_patch {
constexpr unsigned size=265528,chunk=243,frames=(size+chunk-1)/chunk;
constexpr unsigned wire=size+frames*6,version=0x73f6;
constexpr unsigned amount(unsigned i){
    if(i>=frames)return 0;
    return size-chunk*i<chunk?size-chunk*i:chunk;
}
static_assert(frames==1093 && wire==272086 && amount(frames-1)==172,"Hamilton stock only");
inline bool header(const unsigned char *p,unsigned n){
    constexpr unsigned char expected[]={
        0x01,0x34,0x0d,0x04,0x14,0x0d,0x04,0,0xf0,0x0c,4,0,1,0,3,0,
        0x19,0,0,0x02,0xf6,0x73,0,0,0,0,0,0
    };
    if(!p || n!=size)return false;
    for(unsigned i=0;i<sizeof(expected);i++)if(p[i]!=expected[i])return false;
    return true;
}
// WCN7850 expects a Command Complete for the last segment only.
// Status, opcode, subcommand and number of command packets must match.
constexpr uint8_t ack[]={0x04,0x0e,0x05,0x01,0x00,0xfc,0x00,0x1e};
inline bool finalAck(unsigned completed,unsigned total,const uint8_t *p,unsigned n){
    if(completed!=frames || total!=wire || !p || n!=sizeof(ack))return false;
    for(unsigned i=0;i<n;++i)if(ack[i]!=p[i])return false;
    return true;
}
struct Frame {
    const unsigned char *data=nullptr;
    unsigned offset=0,count=0;
    bool open(const unsigned char *image,unsigned n,unsigned index){
        if(data || count || offset || !header(image,n) || !amount(index))return false;
        offset=index*chunk;
        count=amount(index)+6;
        data=image;
        return true;
    }
    unsigned byte(unsigned i)const{
        if(!valid() || i>=count)return 0;
        switch(i){
            case 0:return 1;
            case 1:return 0;
            case 2:return 0xfc;
            case 3:return count-4;
            case 4:return 0x1e;
            case 5:return count-6;
            default:return data[offset+i-6];
        }
    }
    bool valid()const{
        return data && offset<size && !(offset%chunk) && count==amount(offset/chunk)+6;
    }
    unsigned words()const{return valid()?(count+3)/4:0;}
    bool word(unsigned i,uint32_t &out)const{
        if(!data || i>=words())return false;
        i*=4;
        out=byte(i)|(byte(i+1)<<8)|(byte(i+2)<<16)|(byte(i+3)<<24);
        return true;
    }
};
}
