// SPDX-License-Identifier: BSD-2-Clause-Patent
// Read the AudioReach state and optionally exercise a software-only graph.
#include <IOKit/IOLib.h>
#include <IOKit/IOLocks.h>
#include <kern/clock.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include "ShengAdsp.h"
#include <IOKit/IOService.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOBufferMemoryDescriptor.h>
#include "Tb321fuAudioStream.h"
extern "C" volatile int32_t native_adsp_audio[8];
namespace {
// A GLINK open advertises receive buffers. Only the APM reply proves that
// the audio framework is ready. The first retry in 39795729 succeeded
// after 100 x 10 ms + 200 ms, so test a single 1250 ms link window first.
constexpr unsigned linkWindowMs=1250;
struct QueryTiming {
    uint64_t up,first,reply,end,ready;
    int delivered,deferred,refused;
};
unsigned elapsedUs(uint64_t start,uint64_t finish) {
    if(!start || finish<=start)return 0;
    uint64_t ns=0;
    absolutetime_to_nanoseconds(finish-start,&ns);
    return unsigned(ns/1000);
}
struct AudioSurvey {
    int stage;
    unsigned up,down,sent,wrong,payload,opcode;
    bool online;
    uint32_t firstOpcode,firstCode,firstStatus,firstRoute;
    GprSpfProbe probe;
    QueryTiming timing;
};
AudioSurvey data;
IOSimpleLock *lock;
ShengAdspChannel *channel;
#include "Tb321fuAudioMemory.inc"
#include "Tb321fuAudioLoop.inc"
#include "Tb321fuAudioGraph.inc"
// Keep the report copy off the kernel stack. The lock protects acquisition
// and publication only. Printing must never hold the ADSP message lock.
struct Snapshot {
    bool busy;
    AudioSurvey survey;
    GraphStatus graph;
    LoopStatus loop;
};
Snapshot snapshot;
void onState(void *,int up) {
    IOSimpleLockLock(lock);
    if(up)++data.up;else ++data.down;
    if(loop.streaming && up && data.up==1)data.timing.up=mach_absolute_time();
    data.online=up!=0;
    IOSimpleLockUnlock(lock);
}
void onMessage(void *,const uint8_t *bytes,uint32_t size) {
    IOSimpleLockLock(lock);
    if(loop.message(bytes,size) || graph.message(bytes,size)){IOSimpleLockUnlock(lock);return;}
    GprPacket header={};
    if(size<=GPR_MAX_PACKET && bytes && gpr_decode(bytes,size,&header)==GprOk) {
        if(!data.firstOpcode) {
            data.firstOpcode=header.opcode;
            data.firstRoute=tb_audio::le32(bytes+4);
            gpr_basic_result(&header,&data.firstCode,&data.firstStatus);
        }
        data.payload=header.payload_bytes;
        data.opcode=header.opcode;
    }
    const int reply=data.online?tb_audio_reply(&data.probe,bytes,size):SpfIgnored;
    if(reply==SpfIgnored)++data.wrong;
    else if(loop.streaming) {
        const uint64_t now=mach_absolute_time();
        if(data.probe.token==1)data.timing.reply=now;
        if(reply==SpfIsReady)data.timing.ready=now;
    }
    IOSimpleLockUnlock(lock);
}
bool stableLink() {
    // Never hold the GLINK callback lock across time conversion or sleep.
    for(unsigned i=0;i<=60;++i) {
        IOSimpleLockLock(lock);
        const bool linked=data.online && data.up==1 && !data.down;
        const uint64_t started=data.timing.up;
        IOSimpleLockUnlock(lock);
        if(!linked || !started)return false;
        if(elapsedUs(started,mach_absolute_time())>=linkWindowMs*1000)return true;
        if(i<60)IOSleep(25);
    }
    return false;
}
int query() {
    for(unsigned i=0;i<400;++i) {
        IOSimpleLockLock(lock);
        const bool up=data.online;
        IOSimpleLockUnlock(lock);
        if(up)break;
        IOSleep(25);
    }
    if(loop.streaming && !stableLink())return -3;
    for(unsigned n=0;n<3;++n) {
        uint8_t request[GPR_HEADER_BYTES]={};
        IOSimpleLockLock(lock);
        const bool linked=data.online && data.up==1 && !data.down;
        const auto size=linked?gpr_spf_next(&data.probe,request):0;
        const auto token=data.probe.token;
        if(loop.streaming && size && !n)data.timing.first=mach_absolute_time();
        IOSimpleLockUnlock(lock);
        if(!linked)return -3;
        if(!tb_audio_get(request,size,token))return -4;
        if(sheng_adsp_send(channel,request,size))return -5;
        IOSimpleLockLock(lock);++data.sent;IOSimpleLockUnlock(lock);
        for(unsigned i=0;i<100;++i) {
            IOSleep(10);
            IOSimpleLockLock(lock);
            if(i==99 && data.probe.state==SpfWaiting)gpr_spf_timeout(&data.probe);
            const auto state=data.probe.state;
            if(loop.streaming && !n && state!=SpfWaiting) {
                auto &t=data.timing;
                t.end=mach_absolute_time();
                // Observe only. The GLINK thread counts actual sends,
                // missing remote intents/FIFO space, and rejected sends.
                t.delivered=native_adsp_audio[0];
                t.deferred=native_adsp_audio[1];
                t.refused=native_adsp_audio[2];
            }
            IOSimpleLockUnlock(lock);
            if(state==SpfReady)return 3;
            if(state!=SpfWaiting)break;
        }
        IOSleep(200);
    }
    return -6;
}
void worker(void *,wait_result_t) {
    const int result=query();
    const int rc=result==3 && graph.mode?exerciseGraph():0;
    IOSimpleLockLock(lock);data.stage=result;graph.stage=rc;IOSimpleLockUnlock(lock);
    (void)thread_terminate(current_thread());
}
}
extern "C" void tb321fu_audio_open(void) {
    unsigned spf=0,dsp=0,seconds=0,conflict=0;
    if(!PE_parse_boot_argn("tb-spf",&spf,sizeof spf) || !spf || spf>5 ||
       !PE_parse_boot_argn("tb-dsp",&dsp,sizeof dsp) || dsp!=2 ||
       !PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof seconds) || seconds<85 ||
       PE_parse_boot_argn("tb321fu-desktop",&conflict,sizeof conflict) ||
       PE_parse_boot_argn("tb-imu",&conflict,sizeof conflict) ||
       PE_parse_boot_argn("tb-bat",&conflict,sizeof conflict) ||
       PE_parse_boot_argn("tb-wcn",&conflict,sizeof conflict) ||
       PE_parse_boot_argn("tb-bt",&conflict,sizeof conflict) ||
       PE_parse_boot_argn("tb-usb",&conflict,sizeof conflict) || lock)return;
    const bool requested=spf==5;
    if(requested &&
       (seconds>120 ||
        PE_parse_boot_argn("tb-dpu",&conflict,sizeof conflict) ||
        PE_parse_boot_argn("tb321fu-bl",&conflict,sizeof conflict)))return;
    lock=IOSimpleLockAlloc();
    if(!lock)return;
    graph.mode=requested?3:spf-1;
    loop.buffers.wide=spf>=4;
    loop.streaming=requested;
    data.stage=-1;
    gpr_spf_init(&data.probe,TB_AUDIO_PORT,3);
    static const ShengAdspClient client={onState,onMessage};
    channel=sheng_adsp_channel("adsp_apps",512,20,0,&client,nullptr);
    if(!channel)return;
    data.stage=2;
    thread_t thread=nullptr;
    if(kernel_thread_start(worker,nullptr,&thread)!=KERN_SUCCESS){data.stage=-2;return;}
    thread_deallocate(thread);
}
extern "C" void tb321fu_audio_report(void) {
    if(!lock)return;
    IOSimpleLockLock(lock);
    if(snapshot.busy){IOSimpleLockUnlock(lock);return;}
    snapshot.busy=true;
    snapshot.survey=data;
    snapshot.graph=graph;
    snapshot.loop=loop;
    IOSimpleLockUnlock(lock);
    const auto &s=snapshot.survey;
    const auto &g=snapshot.graph;
    const auto &r=snapshot.loop;
    graphReport(g);
    if(g.mode>=2)loopReport(r);
    const auto &a=s.probe;
    if(r.streaming) {
        const auto &t=s.timing;
        printf("[TB321FU-PCM-START] hold_ms=%u link_to_tx_us=%u first_rx_us=%u first_poll_us=%u ready_us=%u glink=%d/%d/%d\n",
               linkWindowMs,elapsedUs(t.up,t.first),elapsedUs(t.first,t.reply),
               elapsedUs(t.first,t.end),elapsedUs(t.first,t.ready),t.delivered,t.deferred,t.refused);
    }
    if(a.errors || s.wrong)printf("[TB321FU-AUDIO-FIRST] op=%x route=%x for=%x status=%x\n",
        s.firstOpcode,s.firstRoute,s.firstCode,s.firstStatus);
    printf("[TB321FU-AUDIO-GET] stage=%d up=%u down=%u state=%u sent=%u queries=%u replies=%u timeouts=%u errors=%u ignored=%u last=%x size=%u status=%u\n",
           s.stage,s.up,s.down,a.state,s.sent,a.queries,a.answers,a.timeouts,a.errors,s.wrong,s.opcode,s.payload,a.last_status);
    IOSimpleLockLock(lock);
    snapshot.busy=false;
    IOSimpleLockUnlock(lock);
}
