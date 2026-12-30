# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the board publication, audio wait and PCM paths without any hardware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "package"
AUDIO = (PKG / "Tb321fuAudio.cpp").read_text()


def host(source):
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    with tempfile.TemporaryDirectory() as td:
        binary = Path(td) / "test"
        subprocess.run([env.get("CXX", "clang++"), "-std=c++17", "-O1", "-Wall", "-Wextra",
                        "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-fno-omit-frame-pointer", "-DTB321FU_IPADOS27=1", "-I", str(PKG),
                        "-x", "c++", "-", "-o", str(binary)], input=source, text=True,
                       env=env, check=True, cwd=td, timeout=45)
        subprocess.run([str(binary)], check=True, env=env, cwd=td, timeout=10)


class PowerAudio25(unittest.TestCase):
    def test_battery_registry_units_and_missing_replies(self):
        source = (PKG / "Tb321fuBattery.cpp").read_text()
        start = source.index("const bool online=", source.index("bool publish(const Tb321fuBatteryReading"))
        end = source.index("const OSSymbol *key=OSSymbol::withCString(kIOPMFullyChargedKey)", start)
        host(r"""
#include <cassert>
#include <map>
#include <string>
#include "Tb321fuBatteryGet.h"

constexpr auto kIOPMPSAmperageKey = "Amperage";
constexpr auto kIOPMPSCycleCountKey = "CycleCount";
constexpr bool yes = true, no = false;
constexpr auto kOSBooleanTrue = &yes, kOSBooleanFalse = &no;
struct OSSymbol {
    const char *key;
    static const OSSymbol *withCString(const char *key) { return new OSSymbol{key}; }
    void release() const { delete this; }
};
using Values = std::map<std::string, uint64_t>;
struct Store : Values {
    void removeObject(const char *key) { erase(key); }
    const bool *getObject(const char *key) {
        return count(key) ? (at(key) ? kOSBooleanTrue : kOSBooleanFalse) : nullptr;
    }
};
struct Battery {
    Store visible, cache, *properties = &cache;
    bool settingsChangedSinceUpdate = false;
    bool setProperty(const char *key, uint64_t value, int = 0) { visible[key] = value; return true; }
    bool matches(const char *key, unsigned value) {
        return visible.count(key) && visible.at(key) == value;
    }
    bool getProperty(const char *key) { return visible.count(key); }
    void removeProperty(const char *key) { visible.erase(key); }
    void setPSProperty(const OSSymbol *key, const bool *value) {
        cache[key->key] = *value;
        settingsChangedSinceUpdate = true;
    }
    void setAmperage(int value) { cache[kIOPMPSAmperageKey] = uint32_t(value); }
    void setCycleCount(unsigned value) { cache[kIOPMPSCycleCountKey] = value; }
    void setBatteryInstalled(bool value) { assert(value); }
    void setExternalConnected(bool value) { cache["external"] = value; }
    void setExternalChargeCapable(bool value) { cache["capable"] = value; }
    void setIsCharging(bool value) { cache["charging"] = value; }
    void setCurrentCapacity(unsigned value) { cache["percent"] = value; }
    void setMaxCapacity(unsigned value) { assert(value == 100); }
    void setVoltage(unsigned value) { cache["mv"] = value; }
    void setTimeRemaining(int value) { assert(value == 0xffff); }
    void setAdapterInfo(int value) { cache["adapter"] = value; }
    void publish(const Tb321fuBatteryReading &r) {
        const int percent = tb321fu_battery_percent(&r);
        if (percent < 0) return;
""" + source[start:end] + r"""
        cache["full"] = full;
        // updateStatus copies existing keys, and never removes absent ones.
        for (const auto &kv: cache) visible[kv.first] = kv.second;
    }
};
int main() {
    Battery b;
    Store &v = b.visible;
    Tb321fuBatteryReading r = {{1,1,9949,4382999,1,2510,-1097999,52,6550000,6321000}, (1u<<TbFields)-1};
    b.publish(r);
    assert(v.at("percent")==99 && v.at("mv")==4382);
    assert(v.at("AppleRawCurrentCapacity")==6288 && v.at("AppleRawMaxCapacity")==6321);
    assert(v.at("Amperage")==uint32_t(-1097) && v.at("InstantAmperage")==uint64_t(-1097));
    assert(v.at("CycleCount")==52 && !v.count("AdapterDetails"));
    assert(v.at("charging") && v.at("AppleRawExternalConnected") && !v.at("full"));
    assert(v.at("DesignCapacity")==6550 && v.at("NominalChargeCapacity")==6321);
    auto absent=[&](const char *name) {
        assert(!v.count(name) && !b.cache.count(name));
    };
    auto noFull=[&] {
        absent("AppleRawMaxCapacity");
        absent("AppleRawCurrentCapacity");
        absent("NominalChargeCapacity");
    };
    // Losing only the learned full capacity used to jump from 6288 mAh
    // to 6516 mAh at the same 99.49% charge by substituting the design.
    r.valid &= ~(1u<<TbFullCap);
    b.settingsChangedSinceUpdate=false;
    b.publish(r);
    noFull();
    assert(v.at("DesignCapacity")==6550 && v.at("percent")==99 && v.at("charging"));
    assert(b.settingsChangedSinceUpdate);
    b.settingsChangedSinceUpdate=false;
    b.publish(r);
    assert(!b.settingsChangedSinceUpdate);
    r.valid &= ~(1u<<TbDesignCap);
    b.publish(r);
    absent("DesignCapacity");
    noFull();
    // A reported full capacity remains usable without a design reading.
    r.valid |= 1u<<TbFullCap;
    b.settingsChangedSinceUpdate=false;
    b.publish(r);
    absent("DesignCapacity");
    assert(v.at("AppleRawMaxCapacity")==6321 && v.at("NominalChargeCapacity")==6321);
    assert(v.at("AppleRawCurrentCapacity")==6288 && b.settingsChangedSinceUpdate);
    r.valid |= 1u<<TbDesignCap;
    r.values[TbDesignCap]=r.values[TbFullCap]=0;
    b.publish(r);
    absent("DesignCapacity");
    noFull();
    r.values[TbDesignCap]=6550000;
    r.values[TbFullCap]=6321000;
    r.values[TbCapacity]=0;
    b.publish(r);
    assert(v.at("DesignCapacity")==6550 && v.at("AppleRawMaxCapacity")==6321);
    assert(v.at("percent")==0 && v.at("AppleRawCurrentCapacity")==0 && !v.at("full"));
    r.values[TbCapacity]=9950;
    b.publish(r);
    assert(v.at("percent")==100 && !v.at("full") && v.at("AppleRawCurrentCapacity")==6289);
    r.values[TbStatus]=3;
    r.values[TbCurrent]=0;
    b.publish(r);
    assert(!v.at("charging") && v.at("external") && v.at("InstantAmperage")==0);
    r.values[TbStatus]=4;
    r.valid &= ~((1u<<TbCurrent)|(1u<<TbCycleCount));
    b.publish(r);
    assert(v.at("full") && v.at("external") && !v.at("charging"));
    assert(!v.count("Amperage") && !v.count("InstantAmperage") && !v.count("CycleCount"));
    assert(!b.cache.count("Amperage") && !b.cache.count("CycleCount") && b.settingsChangedSinceUpdate);
    r.values[TbCapacity]=10000;
    r.values[TbFullCap]=-1;
    b.publish(r);
    noFull();
    assert(v.at("full") && v.at("percent")==100 && !v.at("charging"));
    r.values[TbFullCap]=6222999;
    b.publish(r);
    assert(v.at("AppleRawCurrentCapacity")==6222 && v.at("AppleRawMaxCapacity")==6222);
    assert(v.at("NominalChargeCapacity")==6222 && v.at("full"));
    r.valid &= ~(1u<<TbOnline);
    r.values[TbOnline]=0;
    b.publish(r);
    assert(v.at("AppleRawExternalConnected"));  // missing GET is not a disconnect
    r.valid=(1u<<TbFields)-1;
    r.values[TbStatus]=2;
    r.values[TbCurrent]=490999;
    b.publish(r);
    assert(!v.at("AppleRawExternalConnected") && !v.at("external") && !v.at("charging"));
    assert(!v.at("full") && v.at("Amperage")==490 && v.at("InstantAmperage")==490);
    assert(v.at("CycleCount")==52);
}
""")

    def test_start_wakes_idle_waiter_and_never_cancels_a_command(self):
        wait = AUDIO[AUDIO.index("bool nextAnswer("):AUDIO.index("bool sendPacket(")]
        callback = 'extern "C" void tb321fu_audio_endpoint_wake('
        wake = AUDIO[AUDIO.index(callback):AUDIO.index("\n}", AUDIO.index(callback)) + 2]
        host(r"""
#include <cassert>
#include <cstdint>
#include <cstring>
struct PadArAnswer { uint32_t opcode; };
constexpr unsigned kMsgMax=128, kMsgRing=64, kMillisecondScale=1, PadArBad=0;
constexpr int THREAD_WAITING=1, THREAD_UNINT=0, THREAD_AWAKENED=2, THREAD_CONTINUE_NULL=0;
struct {
    struct { uint32_t length; uint8_t data[kMsgMax]; } ring[kMsgRing];
    uint32_t ringCount, ringHead, answers, lastOpcode, endpointWake;
    int ringLock;
} gAudio;
using event_t=void *;
static uint64_t tick, limit;
static unsigned wakeups, sleeps;
static int inject;
extern "C" void tb321fu_audio_endpoint_wake(void);
void thread_wakeup(event_t event) { assert(event==&gAudio.ringCount); ++wakeups; }
uint64_t nowMs(){return tick;}
void clock_interval_to_deadline(uint32_t dt, int, uint64_t *result){*result=tick+dt;}
void IOSimpleLockLock(int) {}
void IOSimpleLockUnlock(int) {}
int assert_wait_deadline(event_t, int, uint64_t end){
    limit=end;
    if (inject==1) tb321fu_audio_endpoint_wake();
    if (inject==2) {
        gAudio.ring[gAudio.ringHead].length=1;
        gAudio.ring[gAudio.ringHead].data[0]=71;
        gAudio.ringCount=1;
    }
    inject=0;
    return THREAD_WAITING;
}
void clear_wait(int, int){}
int current_thread(){return 1;}
void thread_block(int){++sleeps; tick=limit;}
int pad_ar_parse(uint8_t *p, uint32_t n, PadArAnswer *a){
    assert(n==1); a->opcode=p[0]; return 1;
}
""" + wake + wait + r"""
int main(){
    PadArAnswer a{};
    tb321fu_audio_endpoint_wake();
    tb321fu_audio_endpoint_wake();
    assert(!nextAnswer(a,250,true) && !tick && !sleeps);
    inject=1; // start races the worker just as it registers a wait
    assert(!nextAnswer(a,100,true) && !tick && !sleeps);
    assert(wakeups==3);
    assert(!nextAnswer(a,250,true) && tick==250 && sleeps==1);
    tb321fu_audio_endpoint_wake();
    gAudio.ring[0].length=1;
    gAudio.ring[0].data[0]=42;
    gAudio.ringCount=1;
    assert(nextAnswer(a,2500) && a.opcode==42 && gAudio.answers==1);
    assert(!nextAnswer(a,2500) && tick==2750);
    assert(!nextAnswer(a,100,true) && tick==2750);
    inject=2;
    assert(nextAnswer(a,2500) && a.opcode==71 && tick==2750 && gAudio.answers==2);
}
""")

    def test_dma_epoch_mute_and_enqueue_failure(self):
        # Real board submit/completion code. Only the IOA2 endpoint, GPR
        # transport, DMA memory and DSP replies are doubles.
        state = AUDIO[AUDIO.index("    NativeIOA2SharedState *ioa2"):AUDIO.index("#endif\n};\n\nAudioState")]
        submit = AUDIO[AUDIO.index("bool submitPeriod("):AUDIO.index("__attribute__((noinline))\nvoid startOutput")]
        done = AUDIO[AUDIO.index("void handleAnswer(const PadArAnswer &a) {"):AUDIO.index("__attribute__((noinline))\nbool publishService")]
        lifecycle = AUDIO[AUDIO.index("void startOutput()"):AUDIO.index("__attribute__((noinline))\nbool setupMicPath")]
        host(r"""
#include <cassert>
#include <cstdint>
#include <cstring>
enum : uint32_t { kSlots=8, kInFlight=4, kSlotStride=16384, kPeriodFrames=480, kTdmChannels=8,
    kTdmPeriodBytes=kPeriodFrames*kTdmChannels*4, kRingFrames=65536, kPort=0x2001, kMsgMax=128,
    NATIVE_IOA2_RING_FRAMES=4096, NATIVE_IOA2_ROUTE_SPEAKER=1, GPR_MAX_PACKET=512,
    PAD_AR_OP_WRITE_DONE=1, PAD_AR_OP_READ_DONE=2, GPR_OP_BASIC_RESULT=3,
    PAD_AR_OP_GRAPH_PREPARE=4, PAD_AR_OP_GRAPH_START=5, PAD_AR_OP_GRAPH_STOP=6,
    ShengAudioOutputReady=1, ShengAudioOutputRunning=2, kOutChannels=2 };
struct PadArAnswer { uint32_t opcode,token,status,handle; uint64_t address; };
struct NativeIOA2SharedState {
    int16_t *speaker_ring;
    uint32_t output_epoch, speaker_running, speaker_volume;
};
struct ShengAudioControl { uint64_t out_frames; uint32_t state; } ctl;
struct Audio {
""" + state + r"""
    uint8_t *bufferVa;
    int16_t *out;
    uint32_t peakOut, handle, sentPeriods, donePeriods, inFlight, starts, stops;
    int32_t lastStatus;
    uint64_t dspAddr, done, next, first;
    bool running, statusRead;
    ShengAudioControl *ctl;
} gAudio;
uint64_t native_audio_clock[4];
uint32_t native_ioa2_volume_q15(uint32_t vol){return vol==0 ? 0u : 32768u;}
void cacheClean(void*, unsigned){}
void native_ioa2_on_output_dma(uint32_t, uint64_t, uint64_t){}
void syncPlayback(){assert(false);}
void refreshAmpStatus(){}
void handleCaptured(const PadArAnswer&){assert(false);}
uint64_t mach_absolute_time(){return 1;}
bool transmit;
uint32_t pad_ar_write(uint8_t*, uint32_t n, unsigned, unsigned, uint64_t, unsigned, unsigned){
    assert(n>=68); return 68;
}
bool sendPacket(uint8_t*,unsigned){return transmit;}
static bool allowStop=true, amp;
bool graphLifecycle(unsigned op){return op!=PAD_AR_OP_GRAPH_STOP || allowStop;}
uint64_t framesNow(){return 0;}
void powerDownAmps(){amp=false;}
void powerUpAmps(){amp=true;}
void IOSleep(unsigned){}
""" + submit + done + lifecycle + r"""
int main(){
    static int32_t dma[kSlots*kSlotStride/4];
    static int16_t ring[NATIVE_IOA2_RING_FRAMES*2];
    NativeIOA2SharedState endpoint{ring, 1, 1, 100};
    gAudio.bufferVa=reinterpret_cast<uint8_t*>(dma);
    gAudio.ioa2=&endpoint;
    gAudio.dspAddr=0x1b7000000;
    gAudio.handle=123;
    gAudio.ctl=&ctl;
    gAudio.running=true;
    ring[0]=32767;
    assert(!submitPeriod(0));
    assert(ring[0]==32767 && !gAudio.ioa2OutPos && !gAudio.inFlight && !gAudio.peakOut);
    transmit=true;
    ring[1]=-32768;
    for (unsigned i=0;i<4;++i) assert(submitPeriod(i));
    gAudio.next=4;
    assert(!ring[0] && !ring[1] && dma[0]==23169*65536 && dma[1]==-23170*65536);
    for (unsigned ch=2;ch<kTdmChannels;++ch) assert(!dma[ch]);
    auto reply=[](unsigned n){
        handleAnswer({PAD_AR_OP_WRITE_DONE,n,0,gAudio.handle,
                      gAudio.dspAddr+(n%kSlots)*kSlotStride});
    };
    reply(0);
    assert(gAudio.ioa2DmaFrames==480 && gAudio.inFlight==4);
    assert(native_audio_clock[0]==480);
    endpoint.speaker_running=0;  // silent tail while the old graph stays warm
    reply(1);
    endpoint.output_epoch=2;
    endpoint.speaker_running=1;
    endpoint.speaker_volume=0;
    ring[0]=2468;
    for(unsigned i=2;i<=5;++i) reply(i);
    assert(!gAudio.ioa2DmaFrames && !ring[0] && !dma[6*kSlotStride/4]);
    assert(native_audio_clock[0]==0);  // no completion from this epoch yet
    reply(6);
    assert(gAudio.ioa2DmaFrames==480);
    assert(native_audio_clock[0]==480);
    reply(6); // duplicate must not refill, steal a slot or advance the clock
    assert(gAudio.ioa2DmaFrames==480 && gAudio.next==11 && gAudio.inFlight==4);
    handleAnswer({PAD_AR_OP_WRITE_DONE,7,0,0,gAudio.dspAddr+7*kSlotStride});
    handleAnswer({PAD_AR_OP_WRITE_DONE,7,0,gAudio.handle,gAudio.dspAddr});
    assert(gAudio.next==11 && gAudio.inFlight==4);
    // A short wrap clears both ends of the ring, not adjacent frames.
    gAudio.ioa2OutPos=4095;
    memset(ring,0x44,sizeof(ring));
    endpoint.speaker_volume=100;
    reply(7);
    assert(!ring[8190] && !ring[8191] && !ring[0] && !ring[957]);
    assert(ring[8189] && ring[958]);
    assert(!submitPeriod(11+kSlots));  // slot 3 still owned by the DSP
    static int16_t legacy[kRingFrames*2];
    gAudio.out=legacy;
    ctl.state=ShengAudioOutputReady|ShengAudioOutputRunning;
    stopOutput();
    assert(!gAudio.running && !amp && !gAudio.outputBlocked && ctl.state==ShengAudioOutputReady);
    startOutput();  // old wall time must not recycle DSP tokens
    assert(amp && gAudio.first==12 && gAudio.next==16 && gAudio.inFlight==4);
    reply(4);
    assert(gAudio.inFlight==4 && gAudio.next==16 && !gAudio.ioa2DmaFrames);
    assert(native_audio_clock[0]==0);  // no completion after restarting the graph
    allowStop=false;
    stopOutput();
    assert(!amp && !ctl.state && gAudio.outputBlocked);
    startOutput();
    assert(!amp && !gAudio.running && gAudio.starts==1 && gAudio.stops==2);
}
""")
