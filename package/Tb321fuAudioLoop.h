// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed buffers for a software-only PCM round trip. No register addresses,
// module instances, memory handles or packet sizes can be supplied by an app.
#pragma once
#include "Tb321fuAudioGraph.h"
#include "Tb321fuImuDma.h"
namespace tb_audio {
constexpr unsigned slotCount=4, stride=4096, frameBytes=4, frames=960, period=frames*frameBytes;
constexpr unsigned capacity=stride*2*slotCount;
constexpr uint32_t stream=1, base=tb_imu::address;
constexpr uint32_t mapOp=0x0100100c,unmapOp=0x0100100d,mapDone=0x02001001;
constexpr uint32_t writeOp=0x0400100a,readOp=0x0400100b,writeDone=0x05001004,readDone=0x05001005;
constexpr uint32_t mapToken=0x200,unmapToken=0x201,inputToken=0x210,outputToken=0x220;
// Every in-flight slot has a unique token for the lifetime of the mapping.
// Batch zero preserves the tokens used by the one-shot 16/24-bit profiles.
constexpr unsigned streamBatches=25;
constexpr uint32_t transferToken(bool tx,unsigned batch) {
    return !batch ? (tx?inputToken:outputToken)
                  : 0x230u+(batch-1)*slotCount*2+(tx?0:slotCount);
}
static_assert(transferToken(false,streamBatches-1)+slotCount<=0x300,"loop reply namespace");
static_assert(tb_imu::bytes==3*4096+capacity && period<stride && base==0x10000000,
              "dedicated DSP page layout");
inline uint32_t le32(const uint8_t *b) {
    return uint32_t(b[0])|(uint32_t(b[1])<<8)|(uint32_t(b[2])<<16)|(uint32_t(b[3])<<24);
}
inline uint32_t encodeBuffer(uint8_t *b,unsigned space,uint32_t token,uint32_t handle,unsigned batch=0) {
    if(!b || batch>=streamBatches)return 0;
    GprPacket p={};
    p.src_domain=GPR_DOMAIN_APPS;p.dst_domain=GPR_DOMAIN_ADSP;
    p.src_port=TB_AUDIO_PORT;p.token=token;p.dst_port=manager;
    if(token==mapToken && !handle && !batch) {
        const uint32_t map[]={0x10003,0,base,stream,capacity,0,0,0,0};
        p.opcode=mapOp;
        return gpr_encode(b,space,&p,map,sizeof map);
    }
    if(!handle)return 0;
    if(token==unmapToken) {
        const uint32_t unmap[]={handle,0,0,0,0};
        p.opcode=unmapOp;
        return gpr_encode(b,space,&p,unmap,sizeof unmap);
    }
    bool tx=token>=inputToken && token<inputToken+slotCount;
    if(!tx && !(token>=outputToken && token<outputToken+slotCount))return 0;
    const unsigned which=tx?token-inputToken:slotCount+token-outputToken;
    p.token=transferToken(tx,batch)+token-(tx?inputToken:outputToken);
    const uint32_t data[]={base+which*stride,stream,handle,period,0,0,0,0,0,0,0};
    p.opcode=tx?writeOp:readOp;p.dst_port=tx?input:output;
    return gpr_encode(b,space,&p,data,tx?44:32);
}
constexpr unsigned frameSize(bool wide){return wide?8:frameBytes;}
static_assert(period==3840 && period/frameSize(true)==480 && period/frameSize(false)==960,"fixed stereo blocks");
struct Buffers {
    bool wide=false;
    unsigned batch=0;
    unsigned mapPending=0,unmapPending=0,unmapClient=0;
    unsigned reserved=0,unmapped=0,handle=0,mapStatus=0,unmapStatus=0;
    unsigned sent=0,returned=0,issued=0,received=0,bad=0,last=0,other=0,firstOther=0;
    uint32_t sizes[slotCount]={},offsets[slotCount]={};
    bool complete() const {
        constexpr unsigned all=(1u<<slotCount)-1;
        if(!wide || batch>=streamBatches || mapPending || unmapPending || !reserved ||
           unmapped || !handle || mapStatus || bad || sent!=all || returned!=all ||
           issued!=all || received!=all)return false;
        for(unsigned i=0;i<slotCount;++i)
            if(sizes[i]!=period || offsets[i])return false;
        return true;
    }
    bool advance() {
        if(!complete() || batch+1>=streamBatches)return false;
        ++batch;
        sent=returned=issued=received=0;
        for(unsigned i=0;i<slotCount;++i)sizes[i]=offsets[i]=0;
        return true;
    }
    // Called under the same lock as the outstanding-token masks.
    bool accept(const uint8_t *b,unsigned n) {
        GprPacket p={};
        if(!b || n<24 || n>GPR_MAX_PACKET || gpr_decode(b,n,&p) || p.header_bytes!=24 ||
           p.size!=n || p.dst_domain!=GPR_DOMAIN_APPS ||
           p.src_domain!=GPR_DOMAIN_ADSP || p.dst_port!=TB_AUDIO_PORT)return false;
        const uint8_t *d=p.payload;
        // Stock DSP 1.5.10.184 sample 11425782 returns client_data=0x90
        // on this successful unmap. Scope the exception to the single awaited
        // 32-byte answer. Transmit zero for every request, including unmap.
        if(p.token==unmapToken && unmapPending && handle && !unmapped && p.src_port==manager &&
           p.opcode==GPR_OP_BASIC_RESULT && n==32 && le32(d)==unmapOp &&
           (reservedClear(b) || (b[6]==0x90 && !b[7] && le32(d+4)==0))) {
            unmapStatus=le32(d+4);unmapped=1;unmapPending=0;unmapClient=b[6];
            if(unmapStatus)++bad;
            return true;
        }
        if(!reservedClear(b))return false;
        if(p.token==mapToken && mapPending && p.src_port==manager && !reserved) {
            if(p.opcode==mapDone && n==28) {
                handle=le32(d);reserved=1;mapPending=0;
                if(!handle)++bad;
                return true;
            }
            if(p.opcode==GPR_OP_BASIC_RESULT && n==32 && le32(d)==mapOp) {
                reserved=1;mapPending=0;mapStatus=le32(d+4);++bad;return true;
            }
            return false;
        }
        if(!handle || unmapped || batch>=streamBatches)return false;
        const auto in=transferToken(true,batch),out=transferToken(false,batch);
        bool tx=p.token>=in && p.token<in+slotCount;
        if(!tx && !(p.token>=out && p.token<out+slotCount))return false;
        const auto i=p.token-(tx?in:out);
        const auto bit=1u<<i;
        if(!((tx?sent:issued)&bit) || ((tx?returned:received)&bit))return false;
        if(p.opcode!=(tx?writeDone:readDone) || p.src_port!=(tx?input:output) ||
           p.payload_bytes<(tx?16u:24u) || (p.payload_bytes&3))return false;
        const uint8_t *addr=d+(tx?0:4);
        if(le32(addr)!=base+(i+(tx?0:slotCount))*stride || le32(addr+4)!=stream || le32(addr+8)!=handle)return false;
        unsigned status=le32(d+(tx?12:0));
        if(status){++bad;last=status;}
        if(tx)returned|=bit;
        else {
            const unsigned length=le32(d+16),offset=le32(d+20);
            if(!length || length>period || offset>period-length || ((length|offset)&(frameSize(wide)-1)))++bad;
            else{sizes[i]=length;offsets[i]=offset;}
            received|=bit;
        }
        return true;
    }
};
// Distinct low-level channel patterns, only within RAM.
inline uint16_t pattern(unsigned i) {
    return uint16_t(1u+(((i/2)*((i&1)?43u:31u)+((i&1)?701u:11u))%2039u));
}
// Signed test vectors include zero, the smallest step, both extrema
// and both signs on each channel. They never reach a hardware endpoint.
inline uint32_t sample24(unsigned i){
    if(i==0)return 0;
    if(i==1)return 1;
    if(i==2)return 0xffffffffu;
    if(i==3)return 0x007fffffu;
    if(i==4)return 0xff800000u;
    uint32_t v=((i>>1)*0x4d87b9u+((i&1)?0x285a3bu:0x9a07d5u))&0xffffffu;
    return (v&0x800000u)?v|0xff000000u:v;
}
inline uint8_t sampleByte(unsigned i,bool wide){
    if(wide)return uint8_t(sample24(i/4)>>(8*(i&3)));
    return uint8_t(pattern(i/2)>>(8*(i&1)));
}
inline void fill(uint8_t *m,bool wide=false) {
    for(unsigned i=0;i<capacity;++i)m[i]=0xa5;
    for(unsigned s=0;s<slotCount;++s)for(unsigned j=0;j<period;++j)
        m[s*stride+j]=sampleByte(s*period+j,wide);
}
struct Comparison {
    unsigned bytes=0,unequal=0,guard=0,changed=0,nonzero=0;
    bool exact(bool silent=false) const {
        return bytes==slotCount*period && (silent ? !nonzero : nonzero!=0) && !unequal && !guard && !changed;
    }
    template<class Expected>
    void compareWith(const uint8_t *m,const Buffers &report,Expected expected) {
        for(unsigned i=0;i<slotCount;++i) {
            const uint8_t *src=m+i*stride,*dst=src+slotCount*stride;
            for(unsigned j=0;j<period;++j)
                if(src[j]!=expected(i*period+j))++changed;
            for(unsigned j=period;j<stride;++j)if(src[j]!=0xa5 || dst[j]!=0xa5)++guard;
            unsigned n=report.sizes[i],offset=report.offsets[i];
            if(!(report.received&(1u<<i)))continue;
            if(n>period || offset>period-n || ((n|offset)&(frameSize(report.wide)-1))) {++guard;continue;}
            for(unsigned j=0;j<n;++j) {
                unsigned v=dst[offset+j];
                if(v!=expected(bytes))++unequal;
                if(v)++nonzero;
                ++bytes;
            }
        }
    }
    void compare(const uint8_t *m,const Buffers &report) {
        compareWith(m,report,[&report](unsigned i){return sampleByte(i,report.wide);});
    }
};
}
