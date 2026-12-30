# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay split HID timer lifetimes and callback dispatch on an isolated work loop."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1] / "package"
HOST = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <initializer_list>
#define TOUCH_FINGERS 10
#define OSDynamicCast(T,x) static_cast<T *>(x)
#define OSSafeReleaseNULL(p) ((p) = nullptr)
enum {kIOReturnSuccess=0, kIODirectionNone=1};
struct OSObject {};
struct IOService : OSObject {};
static unsigned failed, stops, clears, checkpoints, actions, sensor, retries;
static bool PE_parse_boot_argn(const char *,unsigned *,unsigned) {return false;}
static void native_hid_input_observed(unsigned,int) {}
using Callback = void (*)(void *,uint32_t);
static Callback sink, touch;
static void *ctx;
static void native_buttons_set_sink(Callback fn,void *owner) {sink=fn;ctx=owner;}
static void native_touch_set_sink(Callback fn,void *) {touch=fn;}
struct IOHIDDevice : IOService {
    virtual bool start(IOService *) {return true;}
    virtual void stop(IOService *) {++stops;}
    virtual void free() {}
    IOService *getProvider() {return nullptr;}
    bool setProperty(const char *,bool) {return true;}
};
struct IOBufferMemoryDescriptor {
    static IOBufferMemoryDescriptor *withCapacity(int,int) {return nullptr;}
};
struct IOTimerEventSource {
    unsigned ms=0;
    using Tick=void (*)(OSObject *,IOTimerEventSource *);
    Tick fire=nullptr;
    static IOTimerEventSource *timerEventSource(OSObject *,Tick fn) {
        static IOTimerEventSource obj;
        obj={0,fn};
        return failed==1 ? nullptr : &obj;
    }
    void setTimeoutMS(unsigned n) {ms=n;}
    void cancelTimeout() {ms=0; ++clears;}
};
struct IOWorkLoop {
    bool added=false;
    static IOWorkLoop *workLoop() {static IOWorkLoop o;assert(!o.added);return &o;}
    int addEventSource(IOTimerEventSource *) {added=failed!=2;return !added;}
    void removeEventSource(IOTimerEventSource *) {assert(added);added=false;}
    void runAction(void (*)(OSObject *),OSObject *o,void *) {assert(added && o);++actions;}
};
#if TB321FU_IPADOS27
namespace tb321fu_hid27 {enum { noRetry=0 };}
static struct {unsigned seq;unsigned takeRetry(){unsigned n=seq;seq=0;return n;}} touchDelivery;
#endif
struct NativeHidInput : IOHIDDevice {
    int sensorIndex=-1;
    bool buttonsOnly=false,touchOnly=false,touchEnabled=false;
    IOWorkLoop *inputLoop=nullptr;
    IOTimerEventSource *timer=nullptr;
    IOBufferMemoryDescriptor *touchReportBuf=nullptr;
    static void buttonsAction(OSObject *) {}
    static void touchNotify(void *,uint32_t) {}
    static void discoverSensors(IOService *) {}
    static void native_hid_live_checkpoint(NativeHidInput *) {++checkpoints;}
    void touchSend(uint32_t) {++retries;}
    void sendSensorReport() {++sensor;}
    // DRIVER
    unsigned advance(unsigned ms) {
        unsigned calls=0;
        while(timer->ms && timer->ms<=ms) {
            ms-=timer->ms; timer->ms=0; ++calls; timer->fire(this,timer);
        }
        if(timer->ms)timer->ms-=ms;
        return calls;
    }
};
int main() {
    for(unsigned mode:{1u,2u,0u}) {
        failed=mode;
        NativeHidInput d;
        d.buttonsOnly=true;
        if(failed) {
            assert(!d.start(nullptr) && !sink && !touch && !d.timer && stops==mode);
        } else {
            assert(d.start(nullptr) && sink && !touch && ctx==&d && d.timer);
            unsigned calls=0, elapsed=0;
            for(unsigned t:{90u,95u,3600u}) {
                calls+=d.advance(1000*(t-elapsed));
                elapsed=t;
                sink(ctx,0);
                printf("ipados=%u virtual_s=%u callbacks=%u\n",TB321FU_IPADOS27,t,calls);
            }
            assert(!checkpoints && !sensor && !retries && actions==3);
            d.stop(nullptr);
            assert(!sink && !ctx && !d.timer && clears==1 && stops==3);
            if(calls!=(TB321FU_IPADOS27?0u:3600u)) return 1;
        }
        d.free();
    }
    NativeHidInput d;
    d.touchOnly=true;
    assert(d.start(nullptr) && touch && !sink && d.advance(1000)==1 && checkpoints==1);
#if TB321FU_IPADOS27
    touchDelivery.seq=2;
    d.timer->setTimeoutMS(8);
    assert(!d.advance(7) && d.advance(1)==1 && retries==1 && checkpoints==1);
#endif
    assert(d.advance(1000)==1 && checkpoints==2);
    d.stop(nullptr); d.free();
    assert(!touch);
    for(int i:{0,1}) {
        NativeHidInput s;
        s.sensorIndex=i;
        assert(s.start(nullptr) && s.timer->ms==25);
        assert(s.advance(1000)==(i?40u:10u));
        s.stop(nullptr); s.free();
    }
    NativeHidInput combined;
    assert(combined.start(nullptr) && sink && combined.timer->ms==1000);
    combined.stop(nullptr); combined.free();
    assert(!sink && !touch && sensor==50 && clears==5 && stops==7);
}
"""


def source(pkg):
    drv = (pkg / "NativeHidInput.cpp").read_text()
    def part(start, stop):
        i = drv.index(start)
        return drv[i:drv.index(stop, i)]
    impl = (part("static void buttonsNotify(", "static IOReturn buttonsAction(") +
            part("static void tick(OSObject *owner", "if(!self->down && !hasEventDriver") +
            "assert(false); }\n" + part("bool start(IOService *provider) override", "\n};"))
    return HOST.replace("// DRIVER", impl)


class ButtonIdle(unittest.TestCase):
    def test_split(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        for enabled in (0, 1):
            with self.subTest(ipados=enabled), tempfile.TemporaryDirectory() as d:
                exe = Path(d) / "split"
                subprocess.run([env.get("CXX","clang++"), "-std=c++17", "-O1", "-Wall",
                                "-Wextra", "-Werror", "-Wno-pointer-bool-conversion",
                                "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                f"-DTB321FU_IPADOS27={enabled}", "-x", "c++", "-", "-o", str(exe)],
                               input=source(PACKAGE), text=True, env=env, check=True, timeout=30)
                result = subprocess.run([str(exe)], cwd=d, env=env, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
