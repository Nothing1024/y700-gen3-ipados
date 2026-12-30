// SPDX-License-Identifier: BSD-2-Clause-Patent
// Raw SSC data stays in the device's factory coordinate system. No kernel FP.
#pragma once
#include <stdint.h>
#include <stddef.h>
#include "Nt01SensorValue.h"
namespace tb_motion {
enum : unsigned {accel=1,gyro=2,orientation=3};
enum : unsigned {ambiguous,portrait,upsideDown,landscapeLeft,landscapeRight,faceUp,faceDown};
// A physical sensor collection under the 21H461 HID Sensor application
// (0xff0c, 3). One unnumbered report per input endpoint.
constexpr uint8_t vectorDescriptor[]={
    0x06,0x0c,0xff,0x09,3,0xa1,1,
    0x05,0x20,0x09,0x73,0xa1,0,
    0x17,1,0,0,0x80,0x27,0xff,0xff,0xff,0x7f,0x55,0x0d,0x75,32,0x95,3,
    0x0a,0x53,4,0x0a,0x54,4,0x0a,0x55,4,0x81,2,0xc0,0xc0
};
constexpr uint8_t orientationDescriptor[]={
    0x06,0x0c,0xff,0x09,3,0xa1,1,
    0x05,0x20,0x09,0x8a,0xa1,0,
    0x06,0x0c,0xff,0x19,0x64,0x29,0x6a,0x15,0,0x25,1,0x75,1,0x95,7,
    0x81,2,0x95,1,0x81,3,0xc0,0xc0
};
constexpr unsigned descriptorBytes=sizeof vectorDescriptor;
inline unsigned makeDescriptor(unsigned stream, uint8_t *buffer, size_t capacity) {
    if(stream<accel || stream>orientation || !buffer)return 0;
    unsigned n=stream==orientation?sizeof orientationDescriptor:sizeof vectorDescriptor;
    if(capacity<n)return 0;
    for(unsigned i=0;i<n;++i)buffer[i]=stream==orientation?orientationDescriptor[i]:vectorDescriptor[i];
    if(stream==gyro) {
        buffer[10]=0x76;
        for(unsigned i=0;i<3;++i)buffer[30+3*i]=uint8_t(0x57+i);
    }
    return n;
}
inline bool vector(unsigned stream,const uint32_t raw[3],int32_t out[3]) {
    if(!raw || !out || stream<accel || stream>orientation)return false;
    const bool spin=stream==gyro;
    for(unsigned i=0;i<3;++i) {
        if((raw[i]&0x7f800000)==0x7f800000)return false;
        int32_t v=nt01_sensor_scaled(raw[i],spin?57295780u:100000000u,spin?1000u:980665u);
        // Reject outliers before any signed arithmetic in the orientation filter.
        const int32_t limit=spin?2400000:18000;
        if(v>limit || v< -limit)return false;
        out[i]=v;
    }
    return true;
}
// One writer on the orientation work loop. The report thread reads a
// single snapshot. Keep the actual HID submission separate from UI rotation.
struct DirectionTrace {
    uint64_t value=0;
    struct Snapshot { uint8_t attempted,accepted; uint32_t recent; };
    Snapshot snapshot() const {
        const uint64_t s=__atomic_load_n(&value,__ATOMIC_RELAXED);
        return {uint8_t(s),uint8_t(s>>8),uint32_t(s>>16)};
    }
    void attempt(uint8_t bits) {
        __atomic_fetch_or(&value,uint64_t(bits),__ATOMIC_RELAXED);
    }
    void accept(uint8_t bits) {
        if(!bits || (bits&0x81) || (bits&(bits-1)))return;
        auto s=snapshot();
        // Newest axis is the low nibble, using the orientation enum above.
        s.recent=(s.recent<<4)|uint32_t(__builtin_ctz(unsigned(bits)));
        const uint64_t next=s.attempted|(uint64_t(s.accepted|bits)<<8)|(uint64_t(s.recent)<<16);
        __atomic_store_n(&value,next,__ATOMIC_RELAXED);
    }
};
// The timed display test consumes each step once, on a fresh sample.
// Never deliver a late burst of turns if the input source is interrupted.
static inline bool scriptedDirection(unsigned posted,unsigned ms,uint8_t &bits) {
    const uint8_t sequence[]={2,8,2,16,2};
    if(posted>=sizeof sequence)return false;
    const unsigned start=45000u+posted*10000u;
    if(ms<start || ms-start>=2000u)return false;
    bits=sequence[posted];
    return true;
}
struct Orientation {
    uint8_t last=0,candidate=0,stable=0;
    unsigned changes=0;
    uint64_t tick=0;
    void reset(){stable=0;candidate=0;}
    // Do not guess about the screen at high acceleration or near diagonals.
    // Five distinct samples at rest are required for a one-hot transition.
    bool sample(const int32_t g[3],uint64_t when,uint8_t &bits) {
        if(!when || when<=tick || !g)return false;
        if(tick && when-tick>19200000ull/2)reset();
        tick=when;
        int32_t a[3]={};
        int64_t norm=0;
        for(unsigned i=0;i<3;++i) {
            if(g[i]>1300 || g[i]< -1300){reset();return false;}
            a[i]=g[i]<0?-g[i]:g[i];
            norm+=int64_t(g[i])*g[i];
        }
        if(norm<750*750 || norm>1250*1250){reset();return false;}
        unsigned type=ambiguous;
        if(a[2]>=870 && a[0]<460 && a[1]<460)type=g[2]>0?faceUp:faceDown;
        else if(a[2]<=640 && a[1]>a[0]+230 && a[1]>=680)type=g[1]>0?portrait:upsideDown;
        else if(a[2]<=640 && a[0]>a[1]+230 && a[0]>=680)type=g[0]>0?landscapeLeft:landscapeRight;
        if(type==ambiguous){reset();return false;}
        uint8_t next=uint8_t(1u<<type);
        if(next!=candidate){stable=0;candidate=next;}
        if(stable<5)++stable;
        if(stable<5 || last==next)return false;
        bits=next;
        return true;
    }
    void accepted(uint8_t bits) {if(last && last!=bits)++changes;last=bits;}
};
}
