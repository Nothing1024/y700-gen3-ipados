// SPDX-License-Identifier: BSD-2-Clause-Patent
// One APM readiness query, no graph, PCM, calibration or routing operations.
#pragma once
#include "ShengGpr.h"
#define TB_AUDIO_PORT 0x2001u
static inline int tb_audio_get(const uint8_t *bytes,uint32_t size,uint32_t token) {
    GprPacket p;
    if(!bytes || !token || size!=24 || bytes[6] || bytes[7] || gpr_decode(bytes,size,&p)!=GprOk)return 0;
    return p.dst_domain==GPR_DOMAIN_ADSP && p.src_domain==GPR_DOMAIN_APPS &&
           p.src_port==TB_AUDIO_PORT && p.dst_port==GPR_PORT_APM && p.token==token &&
           p.opcode==GPR_OP_APM_GET_SPF_STATE && !p.payload_bytes && p.size==24;
}
static inline int tb_audio_reply(GprSpfProbe *state,const uint8_t *bytes,uint32_t size) {
    GprPacket p;
    if(!state || !bytes || size>GPR_MAX_PACKET || gpr_decode(bytes,size,&p)!=GprOk ||
       bytes[6] || bytes[7] || p.size!=size || p.header_bytes!=24 || p.dst_domain!=GPR_DOMAIN_APPS ||
       p.src_domain!=GPR_DOMAIN_ADSP || p.dst_port!=TB_AUDIO_PORT ||
       p.src_port!=GPR_PORT_APM || p.token!=state->token ||
       !((p.opcode==GPR_OP_APM_SPF_STATE && p.payload_bytes==4) ||
         (p.opcode==GPR_OP_BASIC_RESULT && p.payload_bytes==8)))return SpfIgnored;
    return gpr_spf_receive(state,bytes,size);
}
