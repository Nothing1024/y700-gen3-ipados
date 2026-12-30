// SPDX-License-Identifier: BSD-2-Clause-Patent
// WCN7850 local WLFW v1, instance 1. A single indication registration.
// Only the separate one-client trial can continue past this request.
#pragma once
#include "Tb321fuWcnHello.h"
namespace tb_wlfw {
// Insist on the exact HELLO and advertisement from capture 31857677.
// Do not derive the destination, a DMA pointer or a length from a peer.
constexpr uint32_t peer=7,port=1,client=0x4000;
inline bool endpoint(const tb_wcn_qrtr::Notice &a,const tb_wcn_qrtr::Notice &b) {
    const tb_wcn_qrtr::Notice hello={2,peer,0,0,0,0,1,0xffffffffu,52,0x1ee3,0xa,0};
    const tb_wcn_qrtr::Notice server={4,peer,0x45,0x101,peer,port,1,1,52,0,0,0};
    return a.same(hello) && b.same(server);
}
constexpr unsigned offset=128;
// Little endian QRTR v1, QMI request type 0, transaction 1, ID 0x0020.
#if TB321FU_WLFW_STOCK
#if TB321FU_WLFW_STOCK!=1 || TB321FU_WLFW_WAIT!=10 || TB321FU_WCN_POWER!=24
#error The 12-field registration needs a standalone, bounded observer
#endif
// IND_REGISTER fields from Lenovo 1.5.10.184. 51 bytes of TLVs, two pad bytes.
// check-tb321fu-wlfw-abi.py rebuilds this from the stock descriptors and compares all 92 bytes.
constexpr uint32_t request[]={
    1,1,1,client,0,58,peer,port,
    0x20000100,0x14003300,0x15010001,0x454c0004,0x01164b4e,
    0x01170100,0x01180100,0x011b0100,0x011c0100,0x011d0100,
    0x011e0100,0x011f0100,0x01210100,0x01250100,0x00000100
};
static_assert(sizeof(request)==92,"stock registration");
#else
// TLV 0x10 enables FW_READY, 0x15 is the WLAN host client ID. The last
// two bytes are transport padding and not part of the QMI message.
constexpr uint32_t request[]={
    1,1,1,client,0,18,peer,port,
    0x20000100,0x10000b00,0x15010001,0x454c0004,0x00004b4e
};
static_assert(sizeof(request)==52,"FW_READY registration");
#endif
static_assert(offset+sizeof(request)<=4096 && offset>=sizeof(tb_wcn_qrtr::greet),"bounded WLFW request");
#if TB321FU_WLFW_HOST
#if TB321FU_WLFW_HOST!=1 || TB321FU_WLFW_STOCK!=1 || TB321FU_WLFW_WAIT!=10 || TB321FU_WCN_POWER!=24
#error The one-client trial needs a fresh 12-field registration and a 10 second observation
#endif
// Transaction 2, message 0x34. The only TLV is num_clients=1.
// No physical ranges, IRQs, board data, memory replies or radio-mode controls.
constexpr unsigned hostOffset=256;
constexpr uint32_t host[]={
    1,1,1,client,0,14,peer,port,0x34000200,0x10000700,0x00010004,0
};
static_assert(sizeof(host)==48 && hostOffset>=offset+sizeof(request) &&
              hostOffset+sizeof(host)<=4096,"bounded single client request");
inline bool acceptedHost(const uint32_t *p,unsigned bytes){
    constexpr uint32_t response[]={1,1,peer,port,0,14,1,client,0x34000202,0x02000700,4,0};
    if(!p || (uintptr_t(p)&3) || bytes!=sizeof(response))return false;
    for(unsigned i=0;i<sizeof(response)/4;++i)if(p[i]!=response[i])return false;
    return true;
}
#if TB321FU_WLFW_MEM
#if TB321FU_WLFW_MEM!=1 || TB321FU_WLFW_HOST!=1 || TB321FU_WLFW_STOCK!=1 || TB321FU_WLFW_WAIT!=10 || TB321FU_WCN_POWER!=24
#error WLFW RESPOND_MEM requires the isolated host observation
#endif
// Transaction 3, message 0x36 (RESPOND_MEM). Two 17-byte entries from the
// stock mem_seg_resp_s descriptor: 0x98a00000 (7536640, type 1, restore 0)
// and 0x99400000 (8454144, type 4, restore 0), inside the isolated 32 MiB map.
constexpr unsigned memOffset=384;
constexpr uint32_t memRequest[]={
    1,1,1,client,0,45,peer,port,
    0x36000300u,0x01002600u,0x00020023u,0x0098a000u,0x00000000u,0x01007300u,
    0x00000000u,0x99400000u,0x00000000u,0x00810000u,0x00000004u,0x00000000u
};
static_assert(sizeof(memRequest)==80 && memOffset>=hostOffset+sizeof(host) &&
              memOffset+sizeof(memRequest)<=4096,"bounded RESPOND_MEM request");
inline bool acceptedMem(const uint32_t *p,unsigned bytes){
    constexpr uint32_t response[]={1,1,peer,port,0,14,1,client,0x36000302,0x02000700,4,0};
    if(!p || (uintptr_t(p)&3) || bytes<sizeof(response) || (bytes&3))return false;
    if(bytes==sizeof(response)){
        for(unsigned i=0;i<sizeof(response)/4;++i)if(p[i]!=response[i])return false;
        return true;
    }
    // A live 0x36 reply carried an optional 61-byte share_mem TLV with a
    // one-byte count and three 20-byte records. Check only the shape and
    // integer bounds; never use any value as a pointer or address.
    if(bytes!=112 || p[0]!=1 || p[1]!=1 || p[2]!=peer || p[3]!=port || p[4] ||
       p[6]!=1 || p[7]!=client || p[5]!=bytes-34)return false;
    const auto *q=reinterpret_cast<const uint8_t *>(p+8);
    if(q[0]!=2 || q[1]!=3 || q[2] || q[3]!=0x36 || q[4] ||
       (unsigned(q[5])|unsigned(q[6])<<8)!=bytes-41 || q[7]!=2 ||
       (unsigned(q[8])|unsigned(q[9])<<8)!=4)return false;
    for(unsigned i=10;i<14;++i)if(q[i])return false;
    if(q[14]!=0x10 || (unsigned(q[15])|unsigned(q[16])<<8)!=61)return false;
    const auto *c=q+17;
    const unsigned n=c[0];
    if(n<1 || n>8 || 1+20*n!=61)return false;
    for(unsigned i=0;i<n;++i){
        const auto *e=c+1+20*i;
        const unsigned type=unsigned(e[0])|unsigned(e[1])<<8|unsigned(e[2])<<16|unsigned(e[3])<<24;
        uint64_t start=0,size=0;
        for(unsigned j=0;j<8;++j){start|=uint64_t(e[4+j])<<(8*j);size|=uint64_t(e[12+j])<<(8*j);}
        if(type>8 || !size || start<0x98000000ull || start>=0x9a000000ull || size>0x9a000000ull-start)return false;
    }
    for(unsigned i=78;i<bytes-32;++i)if(q[i])return false;
    return true;
}
#if TB321FU_WLFW_TGT
// Fifth local transfer: the empty 0x24 TGT_CAP request after FW_MEM_READY.
// The response is variable-length and its contents are never used as an
// address or copied: only the QMI success envelope and length are checked.
constexpr unsigned tgtOffset=512;
constexpr uint32_t tgtRequest[]={
    1,1,1,client,0,7,peer,port,0x24000400u,0
};
static_assert(sizeof(tgtRequest)==40 && tgtOffset>=memOffset+sizeof(memRequest) &&
              tgtOffset+sizeof(tgtRequest)<=4096,"bounded TGT_CAP request");
inline bool acceptedTgtCap(const uint32_t *p,unsigned bytes,unsigned *board=nullptr){
    if(!p || (uintptr_t(p)&3) || bytes<=48 || bytes>4096 || (bytes&3))return false;
    const unsigned payload=p[5];
    if(p[0]!=1 || p[1]!=1 || p[2]!=peer || p[3]!=port || p[4] || p[6]!=1 || p[7]!=client ||
       payload<14 || payload>bytes-32 || ((payload+3)&~3u)!=bytes-32)return false;
    const auto *q=reinterpret_cast<const uint8_t *>(p+8);
    if(q[0]!=2 || q[1]!=4 || q[2] || q[3]!=0x24 || q[4] ||
       (unsigned(q[5])|unsigned(q[6])<<8)!=payload-7 || q[7]!=2 || q[8]!=4 || q[9])return false;
    for(unsigned i=10;i<14;++i)if(q[i])return false;
    // cnss2 +0x241b8 / +0x242bc uses RF board (tag 0x11) or 0xff, never SoC (0x12).
    bool present=false;
    unsigned id=0xff;
    for(unsigned pos=14;pos<payload;){
        if(payload-pos<3 || q[pos]<0x10)return false;
        unsigned tag=q[pos],n=unsigned(q[pos+1])|(unsigned(q[pos+2])<<8);
        pos+=3;
        if(n>payload-pos)return false;
        if(tag==0x11){
            if(present || n!=4)return false;
            present=true;
            id=unsigned(q[pos])|(unsigned(q[pos+1])<<8)|(unsigned(q[pos+2])<<16)|(unsigned(q[pos+3])<<24);
        }
        pos+=n;
    }
    for(unsigned j=payload;j<bytes-32;++j)if(q[j])return false;
    if(board)*board=id;
    return true;
}
#endif
#endif
#endif
inline unsigned le16(const uint8_t *p){return p[0]|unsigned(p[1])<<8;}
struct Reply {
    unsigned size=0,result=0,error=0,hasStatus=0;
    uint64_t status=0;
    bool same(const Reply &b)const{
        return size==b.size && result==b.result && error==b.error && hasStatus==b.hasStatus && status==b.status;
    }
};
inline bool decode(const uint32_t *words,unsigned size,Reply &out){
    if(!words || (uintptr_t(words)&3) || (size!=48 && size!=60))return false;
    const unsigned payload=size==48?14:25;
    if(words[0]!=1 || words[1]!=1 || words[2]!=peer || words[3]!=port ||
       words[4] || words[5]!=payload || words[6]!=1 || words[7]!=client)return false;
    const auto *p=reinterpret_cast<const uint8_t *>(words+8);
    if(p[0]!=2 || le16(p+1)!=1 || le16(p+3)!=0x20 || le16(p+5)!=payload-7 ||
       p[7]!=2 || le16(p+8)!=4)return false;
    Reply s{};
    s.size=size;s.result=le16(p+10);s.error=le16(p+12);
    if(s.result>1 || (s.result==0)!=(s.error==0))return false;
    if(payload==25){
        if(p[14]!=0x10 || le16(p+15)!=8)return false;
        s.hasStatus=1;
        for(unsigned i=0;i<8;i++)s.status|=uint64_t(p[17+i])<<(8*i);
    }
    for(unsigned i=payload;i<size-32;i++)if(p[i])return false;
    out=s;
    return true;
}
}
