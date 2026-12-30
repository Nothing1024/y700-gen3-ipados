// SPDX-License-Identifier: BSD-2-Clause-Patent
// A single local QRTR name-service HELLO over the WCN7850's PCIe IPCR
// endpoint. No DATA, QMI, radio, network or user payloads.
#pragma once
#include <stdint.h>
namespace tb_wcn_qrtr {
constexpr uint32_t local=1,ctrl=0xfffffffeu,all=0xffffffffu;
constexpr uint32_t hello=2,newServer=4;
constexpr uint32_t greet[]={1,hello,local,ctrl,0,20,all,ctrl, hello,0,0,0,0};
static_assert(sizeof(greet)==52,"QRTR version 1 and 20-byte control payload");
constexpr unsigned maxControl=52;
// Qualcomm IPC Router extended HELLO (android kernel/msm 22772af9).
// Versions and capabilities are observations, never requests to change
// transport mode. Keep the unextended 4-byte and zero-filled forms.
inline uint32_t helloCheck(const uint32_t *p){
    uint32_t sum=0;
    for(unsigned i=0;i<5;i++)sum+=(p[i]&0xffffu)+(p[i]>>16);
    while(sum>>16)sum=(sum&0xffffu)+(sum>>16);
    return 0xffffu-sum;
}
struct Notice {
    uint32_t command=0,source=0,service=0,instance=0,node=0,port=0,format=0,target=0,size=0;
    uint32_t checksum=0,versions=0,capabilities=0;
    bool same(const Notice &d)const{
        return command==d.command && source==d.source && service==d.service && instance==d.instance &&
               node==d.node && port==d.port && format==d.format && target==d.target && size==d.size &&
               checksum==d.checksum && versions==d.versions && capabilities==d.capabilities;
    }
};
inline bool decode(const uint32_t *p,unsigned bytes,Notice &out){
    if(!p || (uintptr_t(p)&3) || bytes>maxControl || bytes<20 || (bytes&3))return false;
    Notice s{};
    uint32_t len=0,dest=0;
    unsigned header=0;
    if(p[0]==1){
        if(bytes<36 || p[3]!=ctrl || p[4] || p[7]!=ctrl)return false;
        s.format=1;s.command=p[1];s.source=p[2];len=p[5];dest=p[6];header=8;
    }else if((p[0]&0xffff00ffu)==3){
        if((p[2]>>16)!=0xffff || (p[3]>>16)!=0xffff)return false;
        s.format=3;s.command=p[0]>>8;s.source=p[2]&0xffff;
        len=p[1];dest=p[3]&0xffff;header=4;
        if(s.source==0xffff)return false;
        if(dest==0xffff)dest=all;
    }else return false;
    if(s.source<=local || s.source>=ctrl || (dest!=local && dest!=all) ||
       len!=bytes-4*header || p[header]!=s.command)return false;
    if(s.command==hello){
        if(len!=4 && len!=20)return false;
        const uint32_t *h=p+header;
        if(len==20 && (h[1] || h[2] || h[3] || h[4])){
            // Require a V1-compatible mask, no reserved bits, zero reserved
            // word, and the exact 16-bit one's-complement control checksum.
            if(s.format!=1 || h[1]>0xffff || !(h[2]&2u) || (h[2]&0x80000001u) ||
               h[4] || helloCheck(h)!=0xe110)return false;
            s.checksum=h[1];s.versions=h[2];s.capabilities=h[3];
        }
    }else if(s.command==newServer){
        if(len!=20)return false;
        s.service=p[header+1];s.instance=p[header+2];
        s.node=p[header+3];s.port=p[header+4];
        if(!s.service || s.service>=ctrl || s.node!=s.source || !s.port || s.port>=ctrl)return false;
    }else return false;
    s.target=dest;s.size=bytes;
    out=s;
    return true;
}
}
