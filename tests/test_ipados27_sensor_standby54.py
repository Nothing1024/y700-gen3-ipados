# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run real SEE receive/commit/prime code with a fake clock, GLINK and counting HID sinks."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

SEE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_see26.py")))
STUBS = r"""
#include <cstdio>
extern "C" void tb321fu_sensors_set_display_off(bool);
static unsigned emitted, reports, attempts, inStats, statsOff, sleepAfter, wakeAfter;
static int32_t latest;
static bool enabled, reject, dark;
static void display(bool off) {
    dark=off;
    tb321fu_sensors_set_display_off(off);
}
static void stats(uint32_t *started,uint32_t *count,uint32_t*,uint32_t*,uint32_t*,uint32_t*) {
    *started=enabled;
    *count=reports;
    if (statsOff) { --statsOff; display(true); }
    ++inStats;
}
static auto tb321fu_als_hid_stats=stats;
"""
CASES = r"""
static void queue(unsigned idx, unsigned bits=0x3f800000u, unsigned source=0) {
    // One ordinary indication for a just-advertised synthetic sensor.
    uint8_t id[24]{}, payload[14]{10,12}, event[40]{}, msg[96]{}, packet[152]{};
    PbWriter sw{id, 0, sizeof(id), false};
    sw.putVarint(9); sw.putFixed64(source ? source : idx+1); sw.putVarint(17); sw.putFixed64(3);
    unsigned length=sizeof(payload), msgid=kSnsStdSensorEventMsgId;
    put32(payload+2,bits);
    if (idx==kSensHall) {
        payload[0]=8; payload[1]=2; length=2; msgid=tb321fusens::kSnsHallEventMsgId;
    } else if (idx==kSensAls) { payload[1]=4; length=6; }
    PbWriter ew{event, 0, sizeof(event), false};
    ew.putVarint(8); ew.putVarint(msgid); ew.putBytes(3,payload,length);
    PbWriter mw{msg, 0, sizeof(msg), false};
    mw.putBytes(1,id,sw.pos); mw.putBytes(2,event,ew.pos);
    assert(!sw.err && !ew.err && !mw.err);
    put32(packet,1); put32(packet+4,kQrtrData);
    put32(packet+8,7); put32(packet+12,55);
    put32(packet+16,1); put32(packet+20,12+mw.pos);
    put32(packet+24,1); put32(packet+28,kSscClientPort);
    auto *q=packet+kQrtrHeader;
    q[0]=4; put16(q+3,kSscIndSmall); put16(q+5,5+mw.pos); q[7]=2;
    put16(q+8,2+mw.pos); put16(q+10,mw.pos); memcpy(q+12,msg,mw.pos);
    onQrtrRx(nullptr, packet, kQrtrHeader+12+mw.pos);
}

static unsigned offAttempts, offMotion, droppedRefresh;
static void init() {
    static volatile uint32_t panel=1, shown=0;
    panelOffPtr=&panel; panelShownPtr=&shown;
    enabled=true; reject=dark=false;
    emitted=reports=attempts=inStats=statsOff=sleepAfter=wakeAfter=0;
    latest=-1;
    tb321fu_hid27_sensor_sample=[](unsigned, int32_t, int32_t, int32_t) {
        ++emitted;
        if (dark) ++offMotion;
        if (sleepAfter==emitted) display(true);
    };
    tb321fu_als_hid_update=[](int32_t value) {
        if (!enabled) return;
        ++attempts;
        if (dark) ++offAttempts;
        if (reject) return;
        latest=value; ++reports;
    };
    reset();
    for (unsigned i=0;i<kSensCount;++i) advertise(i,i+1);
}

int main() {
    init();
    queue(kSensAls); queue(kSensAccel); queue(kSensMag); queue(kSensGyro); pump();
    assert(emitted==3 && reports==1 && latest==1000 && attempts==1);
    // A display notification wins before draining, or inside a non-wake callback.
    for (unsigned at=0; at<4; ++at) {
        init();
        queue(kSensAccel); queue(kSensGyro); queue(kSensMag);
        queue(kSensAls); queue(kSensHall);
        sleepAfter=at;
        if (!at) std::thread([] {display(true);}).join();
        pump();
        assert(gSens.activeDisplayOff && resumes==5 && gSens.prevCoverClosed==1);
        assert(!gSens.coverPowerTaps && !gSens.rxCount && !gSens.rxDrops);
        for (const auto &s:gSens.sens) assert(s.events==1);
        now+=2500; queue(kSensAls,0x40000000u); pump();
        assert(gSens.sens[kSensAls].events==2);
        unsigned prior=reports;
        display(false); pump();
        if (reports!=prior+1 || latest!=2000) ++droppedRefresh;
        display(false); pump(); assert(reports==prior+1);
        queue(kSensAls,0x40000000u); pump(); assert(reports==prior+1);
        unsigned old=emitted;
        queue(kSensGyro); pump(); assert(emitted==old+1);
    }

    // A motion output can synchronously overlap standby. The next output
    // from the very same sample must honour the new request.
    init(); rotations=0; sleepAfter=2;
    queue(kSensAccel,0x411ce979u); pump();
    now+=250; queue(kSensAccel,0x411ce979u); pump();
    assert(emitted==2 && gSens.activeDisplayOff);
    unsigned offPose=rotations;

    // The HID provider can start late. Off-time retries must not reach it.
    for (bool failFirst : {false,true}) {
        init(); enabled=false;
        queue(kSensAls); pump();
        display(true); pump();
        enabled=true; reject=failFirst;
        for (int i=0;i<3;++i) { now+=2001; pump(); }
        unsigned prior=reports;
        reject=false; display(false); pump();
        assert(reports==prior+1 && latest==1000);
    }
    // Off callback after the worker snapshot but before its prime attempt.
    init(); enabled=false;
    queue(kSensAls); pump(); enabled=true;
    statsOff=1; now+=2500; pump(); pump();
    assert(inStats && !statsOff && gSens.activeDisplayOff);
    unsigned prior=reports;
    display(false); pump();
    assert(reports==prior+1 && latest==1000);
    // Wake during the RX drain after one suppressed light sample. The old
    // provider already has a report, so the periodic primer cannot help.
    init(); queue(kSensAls); pump();
    assert(reports==1 && resumes==1);
    display(true); queue(kSensAls,0x40000000u); wakeAfter=2; pump();
    if (reports!=2 || latest!=2000 || gSens.activeDisplayOff) ++droppedRefresh;
    // The existing two-second retry must still work while awake.
    init(); enabled=false; queue(kSensAls); pump();
    enabled=true; reject=true; now+=2000; pump();
    assert(attempts==1 && !reports);
    ++now; pump(); assert(attempts==1);
    reject=false; now+=1999; pump();
    assert(attempts==2 && reports==1 && latest==1000);
    // A completed ALS sample belongs only to its own SEE subscription.
    // A quiet replacement may report just one event, even within 0.5 lux
    // and 1 s of the previous source's last value.
    unsigned staleWake=0, stalePrime=0, missedFirst=0;
    for (unsigned resetKind=0; resetKind<3; ++resetKind) {
        for (unsigned mode=0; mode<3; ++mode) {
            init(); enabled=(mode!=2);
            queue(kSensAls); pump(); // previous source, 1.0 lux
            auto &als=gSens.sens[kSensAls];
            assert(als.events==1 && als.seq==2);
            if (mode==1) { display(true); pump(); }
            const unsigned before=reports;
            const unsigned id=resetKind==0 ? 91 : 1;
            if (resetKind==0) advertise(kSensAls, id);
            if (resetKind==1) { enqueue(kQrtrDelServer,55); pump(); }
            if (resetKind==2) { onQrtrState(nullptr,0); pump(); }
            now+=mode==2 ? 2001 : 100;
            if (mode==1) display(false);
            enabled=true; pump();
            if (mode==1) staleWake+=reports-before;
            if (mode==2) stalePrime+=reports-before;
            if (resetKind==2) { onQrtrState(nullptr,1); pump(); }
            if (resetKind!=0) { enqueue(kQrtrNewServer,55); pump(); advertise(kSensAls,id); }
            assert(als.events==1 && als.seq==2);
            const unsigned afterReset=reports;
            queue(kSensAls,0x3fa00000u,id); pump(); // new source, 1.25 lux
            if (reports!=afterReset+1 || latest!=1250) ++missedFirst;
            assert(als.events==2 && als.seq==4);
            advertise(kSensAls,id); advertise(kSensGyro,83);
            const unsigned afterFirst=reports;
            now+=20; queue(kSensAls,0x3fa00000u,id); pump();
            assert(reports==afterFirst);
        }
    }
    // No subscription change: on-change ALS can legitimately be quiet.
    init(); queue(kSensAls); pump(); display(true); pump();
    now+=60000; advertise(kSensAls,1); display(false); pump();
    assert(reports==2 && latest==1000);
    // A replacement may already have delivered the next sample during sleep.
    init(); queue(kSensAls); pump(); display(true); pump();
    advertise(kSensAls,91); queue(kSensAls,0x3fa00000u,91); pump();
    assert(reports==1 && latest==1000);
    display(false); pump();
    assert(reports==2 && latest==1250);
    printf("stale_wake=%u stale_prime=%u missed_first=%u\n",staleWake,stalePrime,missedFirst);
    printf("nonwake_while_off=%u als_attempts_while_off=%u pose_while_off=%u lost_refresh=%u\n",
           offMotion,offAttempts,offPose,droppedRefresh);
    return (offMotion || offAttempts || offPose || droppedRefresh || staleWake || stalePrime || missedFirst) ? 1 : 0;
}
"""

def source(pkg):
    s = (pkg / 'Tb321fuSensors.cpp').read_text()
    def part(start,stop):
        i = s.index(start)
        return s[i:s.index(stop,i)]
    driver = (part("using tb321fusens::PbReader;", "uint64_t nowMs()") +
              part("struct RxSlot {", "void sensorsThread(") +
              part('extern "C" void tb321fu_sensors_set_display_off(', 'extern "C" int nt01_sensor_snapshot('))
    worker = part("const uint32_t up = __atomic_load_n(&gSens.linkUpEvent", "uint64_t deadline = 0;")
    host = SEE['HOST'].split("static void checkpoint()")[0]
    host = host.replace("if (le32(pkt + 4) == kQrtrResumeTx) ++resumes;",
                        "if (le32(pkt + 4) == kQrtrResumeTx && ++resumes==wakeAfter) display(false);")
    return host.replace("// DRIVER", STUBS + driver).replace("// WORKER", worker) + CASES

class SensorStandby54(unittest.TestCase):
    def test_output(self):
        pkg = SEE['PACKAGE']
        env = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "standby"
            subprocess.run([env.get('CXX','clang++'),'-DTB321FU_IPADOS27=1','-std=c++17',
                            '-Wall','-Wextra','-Werror','-Wno-unused-const-variable','-O1',
                            '-pthread','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                            '-I',str(pkg),'-x','c++','-','-o',str(exe)],
                           input=source(pkg),text=True,check=True,timeout=30,env=env)
            result = subprocess.run([str(exe)],cwd=d,capture_output=True,text=True,timeout=10,env=env)
            self.assertEqual(result.returncode,0,result.stdout + result.stderr)
if __name__=='__main__':
    unittest.main()
