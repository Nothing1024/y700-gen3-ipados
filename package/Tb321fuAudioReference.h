// SPDX-License-Identifier: BSD-2-Clause-Patent
// A fixed 96-frame excerpt of the synthetic AAC decode. The codec and the
// DSP check their own output. Neither receives a pointer from the other.
#pragma once
#include <stdint.h>

enum { TB_AUDIO_REF_FIRST=3072, TB_AUDIO_REF_FRAMES=96, TB_AUDIO_REF_WORDS=192,
       TB_AUDIO_REF_BATCH=3 };
#ifndef TB_AUDIO_GENERATE_REFERENCE
#include "Tb321fuAudioSamplesQ23.h"
struct tb_audio_match {
    uint32_t words,hash,diff,max_delta;
};
static inline uint32_t tb_audio_ref_word(unsigned i) {
    return (uint32_t)(int32_t)tb_audio_ref_q23[i%TB_AUDIO_REF_WORDS];
}
static inline void tb_audio_ref_append(struct tb_audio_match *r,uint32_t actual) {
    if(r->words>=TB_AUDIO_REF_WORDS)return;
    const uint32_t expected=tb_audio_ref_word(r->words);
    if(!r->words)r->hash=2166136261u;
    r->hash=(r->hash^actual)*16777619u;
    if(actual!=expected) {
        const int64_t error=(int64_t)(int32_t)actual-(int64_t)(int32_t)expected;
        const uint32_t distance=(uint32_t)(error<0?-error:error);
        ++r->diff;
        if(distance>r->max_delta)r->max_delta=distance;
    }
    ++r->words;
}
#endif
