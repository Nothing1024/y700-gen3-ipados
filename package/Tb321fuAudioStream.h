// SPDX-License-Identifier: BSD-2-Clause-Patent
// Two planar Float32 channels -> interleaved, signed Q23 stereo. Inputs in the
// timed test are synthesized locally. No HAL, microphone or physical endpoint.
#pragma once
#include "Tb321fuAudioLoop.h"
#include "Tb321fuAudioQ23.h"
#include "Tb321fuAudioReference.h"

namespace tb_audio::q23 {
constexpr unsigned framesPerBlock=period/frameSize(true);
constexpr unsigned framesPerBatch=framesPerBlock*slotCount;
constexpr unsigned chunks[]={128,256,512,128,256,512,128};
constexpr unsigned chunkCount=sizeof(chunks)/sizeof(chunks[0]);
static_assert(framesPerBatch==1920 && framesPerBatch*streamBatches==48000,"one second of PCM");
static_assert(framesPerBatch==20*TB_AUDIO_REF_FRAMES && TB_AUDIO_REF_FRAMES<=framesPerBlock,
              "whole, contiguous reference excerpt at the start of the first output block");

inline uint32_t convert(uint32_t word) {return tb_audio_float_q23(word);}

struct PlanarWriter {
    uint8_t *data;
    unsigned frames=0,calls=0;
    // The caller owns all four input pages. Zero-fill a muted slice without
    // touching either plane. Reject an oversized slice before changing RAM.
    bool append(const uint32_t *left,const uint32_t *right,unsigned count,bool muted=false) {
        if(!data || !count || frames>framesPerBatch || count>framesPerBatch-frames ||
           (!muted && (!left || !right)))return false;
        for(unsigned i=0;i<count;++i) {
            const unsigned frame=frames+i;
            auto *dst=data+(frame/framesPerBlock)*stride+(frame%framesPerBlock)*frameSize(true);
            for(unsigned ch=0;ch<2;++ch) {
                const uint32_t value=muted?0:convert((ch?right:left)[i]);
                for(unsigned byte=0;byte<4;++byte)dst[4*ch+byte]=uint8_t(value>>(8*byte));
            }
        }
        frames+=count;
        ++calls;
        return true;
    }
};

// The final batch is the exact legacy Q23 sample, so it can be checked again
// after unmap. Left-only and right-only batches catch channel leakage. The
// remaining low-level input patterns distinguish all 24 reuses of these pages.
inline uint32_t source(unsigned batch,unsigned i) {
    if(batch==streamBatches-1)return sample24(i);
    if(batch==TB_AUDIO_REF_BATCH)return tb_audio_ref_word(i);
    if((batch==1 && (i&1)) || (batch==2 && !(i&1)))return 0;
    return (((i>>1)*((i&1)?997u:631u)+batch*337u+((i&1)?1399u:109u))&0x3fffu)-8192u;
}
inline uint32_t floatBits(uint32_t sample) {
    // The fixed fixture source always fits in signed Q23.
    if(!sample)return 0;
    const uint32_t sign=sample&0x80000000u;
    const uint32_t magnitude=sign?0u-sample:sample;
    const unsigned top=31u-unsigned(__builtin_clz(magnitude));
    if(top>23)return 0;
    return sign|((104u+top)<<23)|((magnitude<<(23-top))&0x7fffffu);
}
inline uint8_t expected(unsigned batch,unsigned byte) {
    return batch==0?0:uint8_t(source(batch,byte/4)>>(8*(byte&3)));
}

// Static worker scratch, never copied to the kernel stack or mapped to ADSP.
struct Fixture {
    uint32_t left[512],right[512];
    unsigned calls=0;
    bool prepare(uint8_t *data,unsigned batch) {
        calls=0;
        if(!data || batch>=streamBatches)return false;
        for(unsigned j=0;j<capacity;++j)data[j]=0xa5;
        PlanarWriter writer{data};
        for(unsigned n:chunks) {
            if(n>sizeof(left)/sizeof(left[0]))return false;
            for(unsigned i=0;i<n;++i) {
                const unsigned first=2*(writer.frames+i);
                left[i]=floatBits(source(batch,first));
                right[i]=floatBits(source(batch,first+1));
            }
            if(!writer.append(left,right,n,batch==0))return false;
        }
        calls=writer.calls;
        return writer.frames==framesPerBatch && calls==chunkCount;
    }
};

struct Report {
    unsigned batches=0,blocks=0,calls=0,frames=0,bytes=0,muted=0;
    unsigned diff=0,guard=0,changed=0,us=0,maxUs=0;
    tb_audio_match excerpt={};
    bool record(const Buffers &b,const Comparison &c,unsigned inputs,uint64_t ns) {
        diff+=c.unequal;
        guard+=c.guard;
        changed+=c.changed;
        if(!b.complete() || b.batch!=batches || inputs!=chunkCount || !c.exact(b.batch==0) ||
           !ns || ns>120000000000ull)return false;
        const unsigned elapsed=unsigned((ns+999)/1000);
        ++batches;
        blocks+=slotCount;
        calls+=inputs;
        frames+=c.bytes/frameSize(true);
        bytes+=c.bytes;
        if(!b.batch)muted+=c.bytes/frameSize(true);
        us+=elapsed;
        if(elapsed>maxUs)maxUs=elapsed;
        return true;
    }
};
}
