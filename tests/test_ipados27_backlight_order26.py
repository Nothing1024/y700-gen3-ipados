# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Stop the fake-bus worker on both sides of each power write and request the old direction."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REPLAY = runpy.run_path(str(ROOT / "tests/test_ipados27_backlight_recovery26.py"))

SYNC = r"""
#include <condition_variable>
#include <mutex>
#include <thread>
static std::mutex m;
static std::condition_variable cv;
static bool registered,notified,paused,releaseWorker,finished,returned;
static bool concurrent,duringRegister,preRegister;
static unsigned stopAt,blocked,unneeded,armed,cleared,indexNow;
static thread_local bool worker;
static void stop(unsigned index) {
    if(!concurrent || index!=stopAt)return;
    std::unique_lock<std::mutex> lock(m);
    if(paused)return;
    paused=true;
    cv.notify_all();
    cv.wait(lock,[]{return releaseWorker;});
}
"""

WAIT = r"""
void clear_wait(int,int) {registered=false;++cleared;}
void assert_wait_timeout(event_t p,int,unsigned t,unsigned scale){
    CHECK(!worker && p==&ui.sleepActive && t*scale==200000000u);
    ++armed;
    if(preRegister)pump();
    registered=true;
    if(duringRegister)pump();
}
void thread_block(int) {
    if(worker) throw Idle{};
    ++blocked;
    if(concurrent) {
        std::unique_lock<std::mutex> lock(m);
        releaseWorker=true;cv.notify_all();
        cv.wait(lock,[]{return notified||finished;});
        registered=false;
    } else {
        if(!notified)pump();
        if(!notified)++unneeded;
        registered=false;
    }
}
void thread_wakeup(event_t p) {
    if(p==&ui.target && immediate)pump();
    if(p==&ui.sleepActive) {
        std::unique_lock<std::mutex> lock(m);
        if(!registered)return;
        notified=true;
        cv.notify_all();
        if(concurrent)cv.wait(lock,[]{return returned;});
    }
}
"""

MAIN = r"""
static void clearTest() {
    registered=notified=paused=releaseWorker=finished=returned=false;
    concurrent=immediate=duringRegister=preRegister=false;
    stopAt=blocked=unneeded=armed=cleared=indexNow=0;
}
int main() {
  (void)changeDisplayPower;
  for(int fail:{0,1,2})for(bool off:{false,true})for(unsigned pos=0;pos<=4;++pos) {
    if(fail==2 && pos==4) continue;
    clearTest();reset();
    if(off){tb321fu_bl_set_sleep(true);pump();}
    CHECK(on()!=off && ui.sleepActive==off);
    tb321fu_bl_set_sleep(!off);
    unsigned prior=f.writes;
    indexNow=0;concurrent=true;stopAt=pos;
    std::thread task([]{
        pump();
        std::unique_lock<std::mutex> lock(m);
        finished=true;cv.notify_all();
    });
    {std::unique_lock<std::mutex> lock(m);cv.wait(lock,[]{return paused||finished;});CHECK(paused);}
    if(fail==2) {
        // Fail the older command at its final write. Its event must not
        // release the new waiter while its own command is still pending.
        f.skip=2u-(pos?pos-1u:0u); f.failNextWrite=2;
    } else if(fail==1) {
        // Complete the old opposite command. Fail the NEW command (disable
        // follows the zero write, enable precedes its brightness write).
        f.skip=3u-(pos?pos-1u:0u)+(off?2u:0u); f.failNextWrite=2;
    }
    const bool ok=tb321fu_bl27_wait_for_power(off);
    bool early=!blocked;
    unsigned announced=on();
    unsigned event=notified;
    {
        std::unique_lock<std::mutex> lock(m);
        releaseWorker=returned=true; cv.notify_all();
    }
    task.join();
    unsigned settled=on();
    unsigned writes=f.writes-prior;
    concurrent=false;for(int j=0;j<128;j++)pump();CHECK(f.writes==prior+writes);
    CHECK(!early && event && ok==(fail!=1));
    CHECK(!ok || (announced!=unsigned(off) && settled!=unsigned(off)));
    CHECK(writes==(fail==2 ? 7u : fail ? (off?7u:5u) : 6u));
  }
  for(int timing=0;timing<4;timing++)for(bool off:{false,true})for(unsigned trial=0;trial<2;trial++){
    clearTest();reset();
    if(!off){tb321fu_bl_set_sleep(true);pump();}
    if(trial) {
        f.skip=off?2u:0u; f.failNextWrite=2; tb321fu_bl_set_sleep(off);pump();
        CHECK(stats.err==1);
    }
    f.skip=off?2u:0u; f.failNextWrite=2;
    unsigned prior=f.writes;
    immediate=timing==0; preRegister=timing==1; duringRegister=timing==2;
    bool ok=tb321fu_bl27_wait_for_power(off);
    unsigned writes=f.writes-prior;
    CHECK(writes==(off?4u:2u) && !unneeded);
    CHECK(armed==unsigned(timing!=0) && cleared==unsigned(timing==1 || timing==2));
    CHECK(blocked==unsigned(timing==3));
    CHECK(!ok && !ui.failed && !f.failNextWrite);
    immediate=duringRegister=preRegister=false;
    notified=false;CHECK(tb321fu_bl27_wait_for_power(off) && on()!=off);
  }
}
"""

def unit(p):
    s=REPLAY['unit'](p).split('int main()')[0]
    s=SYNC+s.replace('bool touchOff,worker,immediate;','bool touchOff,immediate;')
    s=s.replace('++f->writes;', 'if(concurrent)stop(indexNow++ + 1u); ++f->writes;')
    s=s.replace('const uint32_t wantSleep = tb321fu_bl27::asleep(request);','const uint32_t wantSleep = tb321fu_bl27::asleep(request); if(request!=last)stop(0);')
    s=s.replace('if (!wantSleep) {\n                shown = targetLvl;', 'stop(4); if (!wantSleep) {\n                shown = targetLvl;')
    return s[:s.index('void clear_wait(')]+WAIT+s[s.index('void runWorker()'):]+MAIN


class PowerOrdering(unittest.TestCase):
    def test_opposite_in_flight_and_pre_registration_failure(self):
        with tempfile.TemporaryDirectory() as work:
            REPLAY["build"](work, unit(ROOT))
            subprocess.run(["./replay"], cwd=work, check=True, timeout=20)


if __name__ == "__main__":
    unittest.main()
