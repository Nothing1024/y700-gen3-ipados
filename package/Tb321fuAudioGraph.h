// SPDX-License-Identifier: BSD-2-Clause-Patent
// One fixed AudioReach graph. All four modules are software endpoints or
// PCM transforms. This graph has no microphone, speaker, bus, or clock path.
#pragma once
#include "Tb321fuAudioGet.h"
namespace tb_audio {
constexpr uint32_t section=0x4001,container=0x4001,input=0x6001,decoder=0x6002,
                   encoder=0x6003,output=0x6004,manager=GPR_PORT_APM;
enum class Step:unsigned {Open,Transform,Format,Prepare,Start,Stop,Close,Count};
constexpr uint32_t op(Step s) {
    switch(s) {
        case Step::Open:return 0x01001000;
        case Step::Transform:
        case Step::Format:return 0x01001006;
        case Step::Prepare:return 0x01001001;
        case Step::Start:return 0x01001002;
        case Step::Stop:return 0x01001003;
        case Step::Close:return 0x01001004;
        default:return 0;
    }
}
constexpr uint32_t destination(Step s){return s==Step::Format?input:manager;}
static_assert(__BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__,"AudioReach payload order");
constexpr uint32_t group[]={
    0,0,0,400,
    // One subgraph, low latency playback, RX.
    manager,0x08001001,48,0,1,section,3,
    0x0800100e,4,2,0x0800100f,4,2,0x08001010,4,1,
    // A single generic stream container in ADSP.
    manager,0x08001000,64,0,1,container,4,
    0x08001011,8,1,0x0b001001,0x08001012,4,1,
    0x08001013,4,8192,0x08001014,4,2,
    // Software module list: shared memory -> decoder -> encoder -> shared memory.
    manager,0x08001002,48,0,1,section,container,4,
    0x07001000,input,0x07001005,decoder,0x07001004,encoder,0x07001001,output,
    manager,0x08001003,104,0,4,
    input,1,0x08001015,8,0,1,decoder,1,0x08001015,8,1,1,
    encoder,1,0x08001015,8,1,1,output,1,0x08001015,8,1,0,0,
    manager,0x08001004,56,0,3,input,1,decoder,2,decoder,1,encoder,2,encoder,1,output,2,0
};
// 21H461 board profiles share the same four software modules. AudioReach
// encodes width/alignment and storage/Q as pairs of little-endian halves.
// 16-bit Q15 and sign-extended, LSB-aligned 24-bit Q23 in a 32-bit word.
template<bool wide> constexpr uint32_t width=wide?0x10018:0x10010;
template<bool wide> constexpr uint32_t storage=wide?0x170020:0xf0010;
template<bool wide> constexpr uint32_t transform[]={
    0,0,0,96,
    decoder,0x08001008,32,0,1,0x09001000,20,width<wide>,storage<wide>,0x10001,0x20000,0x201,
    encoder,0x08001008,32,0,1,0x09001000,20,width<wide>,storage<wide>,0x10001,0x20000,0x201
};
template<bool wide> constexpr uint32_t format[]={
    0,0,0,48,input,0x0800100c,32,0,1,0x09001000,36,48000,width<wide>,storage<wide>,0x20001,0x201
};
constexpr uint32_t list[]={0,0,0,24,manager,0x08001005,8,0,1,section};
static_assert(sizeof(group)==416 && sizeof(transform<false>)==112 && sizeof(format<false>)==64 &&
              sizeof(transform<true>)==112 && sizeof(format<true>)==64 && sizeof(list)==40,
              "APM payload sizes");
inline uint32_t command(uint8_t *out,unsigned capacity,Step step,uint32_t token,bool wide=false) {
    if(!out || !token || !op(step))return 0;
    GprPacket p={};
    p.dst_domain=GPR_DOMAIN_ADSP;p.src_domain=GPR_DOMAIN_APPS;
    p.src_port=TB_AUDIO_PORT;p.dst_port=destination(step);p.token=token;p.opcode=op(step);
    switch(step){
        case Step::Open:return gpr_encode(out,capacity,&p,group,sizeof(group));
        case Step::Transform:return gpr_encode(out,capacity,&p,wide?transform<true>:transform<false>,sizeof(transform<false>));
        case Step::Format:return gpr_encode(out,capacity,&p,wide?format<true>:format<false>,sizeof(format<false>));
        default:return gpr_encode(out,capacity,&p,list,sizeof(list));
    }
}
// AudioReach gpr/api/gpr_packet.h: client_data occupies word 1 bits
// 16..19. Only bits 20..31 are reserved (GPR_PKT_RESERVED_MASK).
inline bool reservedClear(const uint8_t *b){return !(b[6]&0xf0u) && !b[7];}
inline bool completion(const uint8_t *bytes,unsigned size,Step step,uint32_t token,uint32_t &status) {
    GprPacket p={};uint32_t code=0,value=0;
    if(!bytes || size!=32 || !token || !op(step) || gpr_decode(bytes,size,&p)!=GprOk ||
       p.size!=size || p.header_bytes!=24 || !reservedClear(bytes) ||
       p.dst_domain!=GPR_DOMAIN_APPS || p.src_domain!=GPR_DOMAIN_ADSP ||
       p.src_port!=destination(step) || p.dst_port!=TB_AUDIO_PORT || p.token!=token ||
       gpr_basic_result(&p,&code,&value) || code!=op(step))return false;
    status=value;
    return true;
}
}
