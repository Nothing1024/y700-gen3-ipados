// SPDX-License-Identifier: BSD-2-Clause-Patent
// Stock Lenovo 1.5.10.184 cnss2 0x250d0..0x251b4.  Each request fits in
// one read-only MHI TX page, including its QRTR header and padding.
#pragma once
#include <stdint.h>
extern "C" const unsigned char tb321fu_bdf_data[88860];
extern "C" const unsigned char tb321fu_regdb_data[24278];
namespace tb_wlfw::bdf {
constexpr unsigned page=4096,wire=7,overhead=38,maxData=6144;
constexpr unsigned frame(unsigned payload){return (32+wire+payload+3)&~3u;}
constexpr unsigned chunkData=page-32-wire-overhead;
constexpr unsigned chunks(unsigned total){return total/chunkData+(total%chunkData!=0);}
constexpr unsigned chunkLen(unsigned total,unsigned i){
    return i>=chunks(total)?0:i+1==chunks(total)?total-i*chunkData:chunkData;
}
constexpr unsigned regSize=sizeof(tb321fu_regdb_data),boardSize=sizeof(tb321fu_bdf_data);
constexpr unsigned regChunks=chunks(regSize),fileChunks=regChunks+chunks(boardSize);
constexpr unsigned defaultBoard=0xff;
static_assert(overhead+maxData==6182 && frame(6182)==6224 && chunkData==4019 &&
              frame(overhead+chunkData)==page && frame(overhead+chunkData+1)>page &&
              regChunks==7 && fileChunks==30,"0x25 transfer budget");
// QRTR RESUME_TX back to the fixed WLFW endpoint, only for confirm_rx=1.
// See Linux net/qrtr/af_qrtr.c qrtr_send_resume_tx and uapi/linux/qrtr.h.
constexpr uint32_t resumeFrame[]={1,7,1,0x4000,0,20,7,1,7,1,0x4000,0,0};
constexpr uint8_t resume=0xff;
constexpr unsigned frameSize(unsigned item){
    if(item==resume)return sizeof(resumeFrame);
    if(item>=fileChunks)return 0;
    return frame(overhead+(item<regChunks?chunkLen(regSize,item):chunkLen(boardSize,item-regChunks)));
}
static_assert(frameSize(0)==4096 && frameSize(6)==244 && frameSize(29)==520,"file tails");
inline void put16(uint8_t *b,unsigned p,unsigned v){b[p]=v;b[p+1]=v>>8;}
inline void put32(uint8_t *b,unsigned p,unsigned v){for(unsigned i=0;i<4;i++)b[p+i]=v>>(8*i);}
struct Header {
    uint8_t first[69]{},last[8]{};
    unsigned build(unsigned chunk,unsigned total,unsigned fileId){
        if((total!=regSize && total!=boardSize) || fileId!=defaultBoard || chunk>=chunks(total))return 0;
        const unsigned size=chunkLen(total,chunk),left=total-chunk*chunkData;
        const bool reg=total==regSize;
        first[0]=first[4]=first[8]=first[28]=1;
        put32(first,12,0x4000);put32(first,20,wire+overhead+size);first[24]=7;
        put16(first,33,5+(reg?0:regChunks)+chunk);
        put16(first,35,0x25);put16(first,37,overhead+size);
        first[39]=first[40]=first[42]=1;
        auto scalar=[&](unsigned pos,unsigned tag,unsigned value){
            first[pos]=tag;put16(first,pos+1,4);put32(first,pos+3,value);
        };
        scalar(43,0x10,fileId);scalar(50,0x11,left);scalar(57,0x12,chunk);
        first[64]=0x13;put16(first,65,size+2);put16(first,67,size);
        last[0]=0x14;last[1]=1;last[3]=left==size;
        last[4]=0x15;last[5]=1;last[7]=reg?4:1;
        return size;
    }
};
inline unsigned fillRequest(uint32_t *dst,unsigned chunk,const unsigned char *data,unsigned total,unsigned fileId){
    Header header{};
    const unsigned n=header.build(chunk,total,fileId);
    if(!dst || (uintptr_t(dst)&3) || !data || !n)return 0;
    auto *b=reinterpret_cast<uint8_t *>(dst);
    __builtin_memcpy(b,header.first,sizeof header.first);
    __builtin_memcpy(b+sizeof header.first,data+chunk*chunkData,n);
    __builtin_memcpy(b+sizeof header.first+n,header.last,sizeof header.last);
    __builtin_memset(b+77+n,0,page-77-n);
    return frame(overhead+n);
}
inline bool matchesRequest(const uint32_t *p,unsigned chunk,const unsigned char *data,unsigned total,unsigned fileId){
    Header header{};
    const unsigned n=header.build(chunk,total,fileId);
    if(!p || (uintptr_t(p)&3) || !data || !n)return false;
    const auto *b=reinterpret_cast<const uint8_t *>(p);
    if(__builtin_memcmp(b,header.first,sizeof header.first) ||
       __builtin_memcmp(b+sizeof header.first,data+chunk*chunkData,n) ||
       __builtin_memcmp(b+sizeof header.first+n,header.last,sizeof header.last))return false;
    for(unsigned j=77+n;j<page;++j)if(b[j])return false;
    return true;
}
inline bool acceptedResponse(const uint32_t *p,unsigned bytes,unsigned item){
    if(!p || (uintptr_t(p)&3) || item>=fileChunks || (bytes!=48 && bytes!=60))return false;
    const unsigned payload=bytes==48?14:25;
    if(p[0]!=1 || p[1]!=1 || p[2]!=7 || p[3]!=1 || p[4]>1 || p[5]!=payload || p[6]!=1 || p[7]!=0x4000)return false;
    const auto *q=reinterpret_cast<const uint8_t *>(p+8);
    if(q[0]!=2 || q[1]!=5+item || q[2] || q[3]!=0x25 || q[4] || q[5]!=payload-7 || q[6] ||
       q[7]!=2 || q[8]!=4 || q[9] || q[10] || q[11] || q[12] || q[13])return false;
    // Optional u64 in the stock 0x25 response. Never treat it as an address.
    if(payload>14 && (q[14]!=0x10 || q[15]!=8 || q[16]))return false;
    for(unsigned j=payload;j<bytes-32;++j)if(q[j])return false;
    return true;
}
}
