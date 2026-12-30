# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep the live sampling clock independent of the dual-link observation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Cadence26(unittest.TestCase):
    @unittest.skipUnless(shutil.which('clang'), 'C compiler unavailable')
    def test_link_after_sample_and_next_interval(self):
        c = (ROOT / 'package/Tb321fuIpados27Progress.c').read_text()
        a = c.index('        const bool measure_links')
        b = c.index('        if (sec >= 60 && scan_test', a)
        d = c.index('        publish_summary(irq[2]', b)
        e = c.index('        if (daily) continue;', d)
        self.assertIn('IOSleep(sleep_ms);\n        sleep_ms = 5000;', c)
        post = c[d:e].replace('__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));', 'hz = clock_hz;')
        test = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include "Tb321fuDaily27.h"
#include "Tb321fuLoad27.h"
static struct tb_load_history load_history;
static unsigned disarmed;
static uint64_t ticks, duration;
static const uint64_t clock_hz=19200000;
static unsigned tb321fu_autoreset_deadline_sec=95, calls, publishes, at_ms, available;
static int link_status;
static bool native_legacy_panel_off, second_sleep, native_legacy_swap_accepted_count=true;
static uint64_t counter_now(void) {return ticks;}
static void tb321fu_ipados27_bt_timing(unsigned armed) {
    assert(!armed && publishes == 2);
    ++disarmed;
}
static bool tb321fu_display_is_asleep(void) {return second_sleep;}
static int tb321fu_ipados27_links(uint32_t *links) {
    ++calls;
    ticks += duration;
    links[0]=3;
    return 1;
}
static void publish_summary(unsigned irq, bool daily, uint64_t start) {
    assert(!irq && daily && !start);
    ++publishes;
    at_ms=(unsigned)(ticks/19200);
    available = (unsigned)link_status;
}
static unsigned sample(unsigned sec, bool stream_enabled, bool off, bool asleep) {
    unsigned sleep_ms=5000, irq[3]={0}, links[3]={0};
    const uint64_t start=0;
    const bool daily=true;
''' + c[a:b] + post + r'''
    return sleep_ms;
}
int main(void) {
    for(unsigned usec=333333;usec<=336000;++usec) {
        ticks=calls=publishes=link_status=0;
        duration=(uint64_t)usec*clock_hz/1000000;
        assert(sample(55,true,false,false)==5000 && !calls);
        ticks=clock_hz*5;
        unsigned delay=sample(60,true,false,false);
        assert(at_ms==5000 && !available && calls==1 && publishes==2);
        assert(delay==5000-usec/1000);
        ticks+=(uint64_t)delay*19200;
        assert(sample(65,true,false,false)==5000 && calls==1 && available && at_ms==10000);
        ticks=calls=link_status=0;
        assert(sample(60,false,false,false)==5000 && available && calls==1 && at_ms==usec/1000);
    }
    calls=link_status=0;
    assert(sample(60,true,true,false)==5000 && !calls);
    assert(sample(60,true,false,true)==5000 && !calls);
    assert(sample(90,true,false,false)==5000 && !calls);
    second_sleep=true;
    assert(sample(60,true,false,false)==5000 && !calls);
    second_sleep=false;
    native_legacy_panel_off=true;
    assert(sample(60,true,false,false)==5000 && !calls);
    native_legacy_panel_off=false;
    native_legacy_swap_accepted_count=false;
    assert(sample(60,true,false,false)==5000 && !calls);
    assert(!disarmed);
    native_legacy_swap_accepted_count=true;
    load_history.bt_enabled=1;
    link_status=0;
    duration=calls=publishes=0;
    assert(sample(85,true,false,false)==5000 && !disarmed && calls==1);
    assert(sample(90,true,false,false)==5000 && disarmed==1 && calls==1);
    assert(tb_daily_next_sleep(0,1,0)==5000);
    assert(tb_daily_next_sleep(0,1,UINT64_MAX)==5000);
    assert(tb_daily_next_sleep(2,1,1)==5000);
    assert(tb_daily_next_sleep(0,1000,1000)==5000);
    assert(tb_daily_next_sleep(100,1099,1000)==4001);
    assert(tb_daily_next_sleep(UINT64_MAX-2,1,1000)==5000);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'timing'
            subprocess.run(['clang', '-std=c11', '-x', 'c', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-I', ROOT/'package', '-o', path, '-'],
                           input=test, text=True, check=True)
            subprocess.run([path], timeout=10, check=True)
