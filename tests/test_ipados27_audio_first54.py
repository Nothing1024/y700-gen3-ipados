# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the board's output loop with zero arrays, inert acknowledgements and an integer clock."""
from pathlib import Path
import runpy
import unittest

FIXTURE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_power_audio25.py")))
AUDIO = FIXTURE["AUDIO"]


def section(start, end):
    a = AUDIO.index(start)
    return AUDIO[a:AUDIO.index(end, a)]


MODEL = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>

enum : uint32_t {
    kPeriodFrames=480, kOutChannels=2, kTdmChannels=8, kTdmPeriodBytes=kPeriodFrames*kTdmChannels*4,
    kRingFrames=65536, kSlots=8, kInFlight=4, kSlotStride=16384, kMsgMax=128, kMsgRing=64,
    kKeepMs=5000, kPort=1, kMillisecondScale=1, NATIVE_IOA2_RING_FRAMES=4096,
    NATIVE_IOA2_ROUTE_SPEAKER=1, PAD_AR_OP_WRITE_DONE=1, PAD_AR_OP_READ_DONE=2,
    GPR_OP_BASIC_RESULT=3, PAD_AR_OP_GRAPH_PREPARE=4, PAD_AR_OP_GRAPH_START=5,
    PAD_AR_OP_GRAPH_STOP=6, ShengAudioOutputReady=1, ShengAudioOutputRunning=2,
    ShengAudioInputRunning=4, PadArBad=0
};
enum { THREAD_WAITING=1, THREAD_UNINT=0, THREAD_AWAKENED=2, THREAD_CONTINUE_NULL=0 };
struct PadArAnswer { uint32_t opcode,token,status,handle; uint64_t address; };
struct NativeIOA2SharedState {
    int16_t *speaker_ring;
    uint32_t output_epoch, speaker_running, speaker_volume, mic_running;
};
struct ShengAudioControl { uint64_t out_frames; uint32_t state; } ctl;
struct Audio {
// STATE
    struct { uint32_t length; uint8_t data[kMsgMax]; } ring[kMsgRing];
    uint32_t ringCount, ringHead, answers, lastOpcode, ringLock;
    uint8_t *bufferVa;
    int16_t *out;
    uint32_t peakOut, handle, sentPeriods, donePeriods, inFlight, starts, stops, want;
    int32_t lastStatus;
    uint64_t dspAddr, done, next, first, stopAsked;
    bool running, statusRead, capturing, micReady;
    ShengAudioControl *ctl;
} gAudio;
uint64_t native_audio_clock[4];
using event_t=void *;
struct End {};
static uint64_t tick, limit, endTick, nextMessage, firstSuccess, lastAttempt;
static unsigned gap, opcode, attempts, reject, ignored;
static uint64_t nowMs(){return tick;}
static uint64_t mach_absolute_time(){return tick*19200;}
static void clock_interval_to_deadline(uint32_t ms,int,uint64_t *out){*out=tick+ms;}
static void IOSimpleLockLock(unsigned) {}
static void IOSimpleLockUnlock(unsigned) {}
static int assert_wait_deadline(event_t,int,uint64_t end){limit=end;return THREAD_WAITING;}
static void clear_wait(int,int){}
static int current_thread(){return 1;}
static void thread_block(int){
    if (gap && nextMessage<=limit) {
        tick=nextMessage;
        nextMessage+=gap;
        auto &s=gAudio.ring[gAudio.ringHead];
        s.length=1; s.data[0]=opcode; gAudio.ringCount=1;
    } else tick=limit;
}
static int pad_ar_parse(uint8_t *p, uint32_t n, PadArAnswer *a){
    assert(n==1); a->opcode=p[0]; return 1;
}
static void native_ioa2_audio_tick(){if (tick>=endTick) throw End{};}
static uint32_t native_ioa2_volume_q15(uint32_t v){assert(!v);return 0;}
static void cacheClean(void*,unsigned){}
static void native_ioa2_on_output_dma(uint32_t,uint64_t,uint64_t){}
static void syncPlayback(){assert(false);}
static void refreshAmpStatus(){}
static void handleCaptured(const PadArAnswer&){++ignored;}
static void startInput(){assert(false);}
static void stopInput(){assert(false);}
static uint32_t pad_ar_write(uint8_t*,uint32_t,unsigned,unsigned,uint64_t,unsigned,unsigned){return 1;}
static bool sendPacket(uint8_t*,unsigned){
    if (!firstSuccess && attempts) assert(tick >= lastAttempt + 20);
    lastAttempt=tick;
    if (++attempts<=reject) return false;
    if (!firstSuccess) firstSuccess=tick;
    return true;
}
static bool graphLifecycle(unsigned){return true;}
static uint64_t framesNow(){return 0;}
static void powerDownAmps(){}
static void powerUpAmps(){}
static void IOSleep(unsigned){}
// METHODS
static void run(){
// LOOP
}
static int trial(unsigned interval, unsigned failureCount, unsigned msg) {
    static int32_t dma[kSlots*kSlotStride/4];
    static int16_t ring[NATIVE_IOA2_RING_FRAMES*2], legacy[kRingFrames*2];
    NativeIOA2SharedState endpoint{ring, 1, 1, 0, 0};
    gAudio=Audio{}; ctl={};
    gAudio.bufferVa=reinterpret_cast<uint8_t*>(dma);
    gAudio.out=legacy; gAudio.ioa2=&endpoint; gAudio.ctl=&ctl;
    gap=interval; reject=failureCount; opcode=msg; attempts=ignored=0;
    tick=100; nextMessage=tick+gap; endTick=tick+1000; firstSuccess=lastAttempt=0;
    try { run(); } catch(const End&) {}
    assert(gAudio.starts==1 && !gAudio.stops && !gAudio.peakOut && !gAudio.done);
    assert(ignored==(opcode==PAD_AR_OP_READ_DONE ? gAudio.answers : 0u));
    assert(!gAudio.ioa2DmaFrames && !ctl.out_frames);
    bool ok;
    if (failureCount>=100) {
        ok=!firstSuccess && !gAudio.inFlight && !gAudio.ioa2OutPos && attempts==51;
    } else {
        ok=firstSuccess==100+20*failureCount && gAudio.inFlight==4 &&
           gAudio.ioa2OutPos==4*kPeriodFrames && attempts==4+failureCount;
    }
    printf("gap=%u kind=%u failures=%u first_ms=%lld sent=%u tries=%u replies=%u pass=%d\n",
        gap,opcode,reject,firstSuccess ? (long long)(firstSuccess-100) : -1LL,
        gAudio.sentPeriods,attempts,gAudio.answers,ok);
    return !ok;
}
static int drain() {
    static int32_t dma[kSlots*kSlotStride/4];
    static int16_t ring[NATIVE_IOA2_RING_FRAMES*2], legacy[kRingFrames*2];
    NativeIOA2SharedState endpoint{ring, 1, 0, 0, 0};
    gAudio=Audio{}; ctl={};
    gAudio.bufferVa=reinterpret_cast<uint8_t*>(dma);
    gAudio.out=legacy; gAudio.ioa2=&endpoint; gAudio.ctl=&ctl;
    tick=100; gap=reject=attempts=0; firstSuccess=lastAttempt=0;
    for (unsigned standby=0; standby<=1; ++standby) {
        gAudio.displayStandby=standby;
        const auto before=tick;
        endTick=before+1;
        try { run(); } catch(const End&) {}
        assert(!attempts && !gAudio.starts && tick-before==(standby ? 250 : 100));
    }
    auto reply=[](unsigned n){
        handleAnswer({PAD_AR_OP_WRITE_DONE,n,0,0,(n%kSlots)*kSlotStride});
    };
    endpoint.speaker_running=1;
    startOutput();
    reject=100;  // Refills fail until the last previously accepted slot completes.
    for(unsigned n=0;n<4;++n) reply(n);
    assert(!gAudio.inFlight && gAudio.ioa2OutPos==1920 && gAudio.ioa2DmaFrames==1920);
    gap=10; nextMessage=tick+gap; opcode=GPR_OP_BASIC_RESULT;
    const auto drained=tick;
    firstSuccess=lastAttempt=reject=attempts=0;
    endTick=tick+100;
    try { run(); } catch(const End&) {}
    const bool ok=firstSuccess==drained+20 && gAudio.inFlight==4 && gAudio.starts==1 &&
                   gAudio.ioa2OutPos==3840 && gAudio.ioa2DmaFrames==1920;
    printf("drained=1 first_ms=%lld pass=%d\n", firstSuccess ? (long long)(firstSuccess-drained) : -1LL,ok);
    if (!ok) return 1;
    endpoint.speaker_running=0;
    for(unsigned n=4;n<8;++n) reply(n);
    assert(gAudio.ioa2DmaFrames==1920 && gAudio.ioa2OutPos==3840);
    ++endpoint.output_epoch;
    endpoint.speaker_running=1;
    for(unsigned n=8;n<12;++n) reply(n);
    assert(gAudio.ioa2DmaFrames==0 && gAudio.ioa2OutPos==1920);
    reply(12);
    assert(gAudio.ioa2DmaFrames==480 && gAudio.starts==1);
    endpoint.speaker_running=0;
    gap=0; endTick=tick+kKeepMs+100;
    try { run(); } catch(const End&) {}
    assert(!gAudio.running && gAudio.stops==1 && gAudio.starts==1 && !gAudio.peakOut);
    return 0;
}
int main(){
    unsigned errors=0;
    constexpr unsigned gaps[]={0,1,10,19,20,21}, rejects[]={0,1,3,100};
    for (const unsigned gapMs : gaps) {
        for (const unsigned failures : rejects) {
            errors+=trial(gapMs,failures,GPR_OP_BASIC_RESULT);
            errors+=trial(gapMs,failures,PAD_AR_OP_READ_DONE);
        }
    }
    printf("cases=48 failed=%u\n",errors);
    return drain() || errors;
}
"""


def code():
    state = section("    NativeIOA2SharedState *ioa2", "#endif\n};\n\nAudioState")
    wait = section("bool nextAnswer(", "bool sendPacket(")
    output = section("bool submitPeriod(", "__attribute__((noinline))\nbool setupMicPath")
    done = section("void handleAnswer(const PadArAnswer &a) {", "__attribute__((noinline))\nbool publishService")
    loop = section("           gAudio.bootMs, gAudio.ampsFound, gAudio.handle, gAudio.micStage);",
                   "\n}\n} // namespace").split("\n", 1)[1]
    return MODEL.replace("// STATE", state).replace("// METHODS", wait + output + done).replace("// LOOP", loop)


class FirstPeriod(unittest.TestCase):
    def test_retry_budget_with_competing_replies(self):
        FIXTURE["host"](code())


if __name__ == "__main__":
    unittest.main()
