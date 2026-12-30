// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the actual bounded workers and the terminal formatter. No sockets,
// devices or system configuration. Only the numerical converters are real.
#import <Foundation/Foundation.h>
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <time.h>
static dispatch_group_t active;
static dispatch_semaphore_t gate;
static _Atomic unsigned created,disposed;
static _Atomic uint64_t pcm_deadline,rate_deadline;
static bool mode(const char *name) { return !strcmp(getenv("RATE_CASE"),name); }

static OSStatus begin(AudioStreamBasicDescription const *in,AudioStreamBasicDescription const *out,
                      AudioConverterOptions options,AudioConverterRef *c) {
    const bool rate=in->mSampleRate==44100;
#if TB_APP_PLANAR
    const bool planar=in->mBitsPerChannel==24 || out->mBitsPerChannel==24;
    if (planar && mode("planar_error")) return -53;
#endif
#if TB_APP_RESUME
    const bool resume=out->mSampleRate==44100;
    if (resume && mode("resume_error")) return -54;
#endif
    if (!rate && mode("pcm_error")) return -51;
    if (rate && (mode("rate_error") || mode("js_error") || mode("mtu_error"))) return -52;
    const OSStatus rc=AudioConverterNewWithOptions(in,out,options,c);
    if (!rc && *c) {
        ++created;
        bool hold=rate ? mode("hold_rate") : mode("hold_pcm");
#if TB_APP_PLANAR
        if (planar) hold=mode("hold_planar");
#endif
#if TB_APP_RESUME
        if (resume) hold=mode("hold_resume");
#endif
        if (hold)
            assert(!dispatch_semaphore_wait(gate,dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC)));
    }
    return rc;
}
static OSStatus end_converter(AudioConverterRef c) {
    OSStatus rc=AudioConverterDispose(c);
    ++disposed;
    return rc;
}
#define AudioConverterNewWithOptions begin
#define AudioConverterDispose end_converter
#include "AppPcm26.h"
#include "AppPcmRate26.h"
#if TB_APP_TEXT_TIMING
#include "AppTextTiming26.h"
#endif
#if TB_APP_PLANAR
#include "AppPlanar43.h"
static struct AppPlanar observe_planar(uint64_t deadline) {
    assert(created==4 && disposed==4 && rate_deadline==deadline && pcm_deadline==deadline);
    return planar_check(deadline);
}
#define planar_check observe_planar
#endif

#if TB_APP_RESUME
#include "AppResume45.h"
static struct AppResume observe_resume(uint64_t deadline) {
    assert(created==6 && disposed==6 && rate_deadline==deadline && pcm_deadline==deadline);
    return resume_check(deadline);
}
#define resume_check observe_resume
#endif

static struct AppPcm observe_pcm(uint64_t deadline) {
    pcm_deadline=deadline;
    assert(deadline>clock_gettime_nsec_np(CLOCK_MONOTONIC));
    assert(deadline-clock_gettime_nsec_np(CLOCK_MONOTONIC)<=100*NSEC_PER_MSEC);
    return pcm_check(deadline);
}
static struct AppPcmRate observe_rate(uint64_t deadline) {
    assert(created==2 && disposed==2 && pcm_deadline==deadline);
    rate_deadline=deadline;
    return pcm_rate_check(deadline);
}
#define pcm_check observe_pcm
#define pcm_rate_check observe_rate
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define PLATFORM "ipados"
#define TB_APP_MTU 1
#define TB_APP_PHASES 1
#define TB_APP_SUITE 1
#define TB_APP_TEXT_STEPS 1
#define TB_APP_PCM 1
#define TB_APP_RATE 1
#define alarm(n) assert((n)==79)
static dispatch_group_t make_group(void) {
    gate=dispatch_semaphore_create(0);
    active=dispatch_group_create();
    return active;
}
#define dispatch_group_create() make_group()
// DECLARATIONS
static void suite_sql(struct AppSuite *s) {s->sql="ok";s->rows=2;}
static void suite_pdf(struct AppSuite *s) {s->pdf="ok";s->checked=Bytes;}
static void suite_text(struct AppSuite *s) {
#if TB_APP_TEXT_TIMING
    for (unsigned step=1; step<=16; step<<=1) assert(text_timing_mark(&s->text_timing,step,s->text_deadline));
#endif
    s->text="ok";s->glyphs=6;s->layout=true;s->text_steps=31;
}
#include "AppPhases26.h"
// FORMATTERS
static const char *qualify(struct Observation *o,bool late,uint64_t deadline) {
    (void)deadline;
    if (mode("snapshot")) return "snapshot";
    if (mode("thermal")) {o->t=85;o->cpu=81000;return "thermal";}
    o->t=(late||mode("late_start"))?75:45;
    o->cpu=68000;
    return NULL;
}
static void observe(struct Observation *o) {
    o->path.state="unsatisfied";o->path.callbacks=1;o->en0.state="present";
}
static const char *probe(struct Result *r) {
    observe(&r->first);
    r->media=(struct Media){"ok",0,true,128,1};
    r->mtu=(struct AppMtu){"ok",0,1500,1500,1500,1500,true,true};
    if (mode("mtu_error")) {r->mtu.status="mismatch";r->mtu.get=1492;}
    r->js=mode("js_error")?0:JsReference;
    r->rawChecked=r->pngChecked=Bytes;
    r->pngBytes=128;r->jpegChecked=512;
    r->capacity=(struct Capacity){"ok",10,8};
    return r->js ? "ok" : "js";
}
static bool publish_once(const char *line,size_t n) {
    assert(n && n<=4096 && line[n-1]=='\n');
    if (mode("hold_rate") || mode("hold_pcm") || mode("hold_planar") || mode("hold_resume")) {
        assert(dispatch_group_wait(active,DISPATCH_TIME_NOW));
        assert(created==disposed+1);
        dispatch_semaphore_signal(gate);
        assert(!dispatch_group_wait(active,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
    }
    assert(created==disposed);
    if (mode("snapshot") || mode("thermal"))assert(!pcm_deadline && !rate_deadline);
    else if (mode("hold_pcm") || mode("pcm_error"))assert(pcm_deadline && !rate_deadline);
    else {
        // Freeze the original check before diagnostic output. A late worker cannot rescue it.
        const bool shared_deadline=rate_deadline && rate_deadline==pcm_deadline;
        if (!shared_deadline)
            fprintf(stderr,"Host fixture deadline failure. Later observations pcm=%u rate=%u "
                    "created=%u disposed=%u. Synthetic terminal %.*s",
                    (unsigned)(pcm_deadline!=0),(unsigned)(rate_deadline!=0),created,disposed,(int)n,line);
        assert(shared_deadline);
    }
    return fwrite(line,1,n,stdout)==n;
}
// ACTUAL_MAIN
