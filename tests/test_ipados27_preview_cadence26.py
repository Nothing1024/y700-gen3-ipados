# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Regression for the actual Check27 time checks with a synthetic clock only."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
CLOCK = r"""
#include <math.h>
#include <stdbool.h>
#include <limits.h>
typedef bool BOOL;
#define YES true
#define nil false
// ACTUAL CONSTANTS
// ACTUAL ARRIVAL
static struct { PreviewTicks ticks; } _previewMetrics;
static unsigned _accepted;
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { double targetTimestamp, timestamp; } Tick;
static double _nextTarget;

static bool advance(Tick link, bool _pendingImage) {
    const double entry = link.timestamp;
    // ACTUAL CLOCK
    ++_accepted;
    return true;
}
static void sample(unsigned hz, double jitter, bool varySlots) {
    double first = 0, previous = 0;
    _nextTarget = 0;
    _accepted = 0;
    _previewMetrics.ticks = (PreviewTicks){0};
    unsigned shown = 0;
    for (unsigned i=1; i<=4*hz && shown<60; ++i) {
        double now=10000. + i/(double)hz + (i&1 ? jitter : -jitter);
        Tick link = {now, varySlots && previous ? previous : now-1./hz};
        previous = now;
        if (!advance(link,true)) continue;
        if (!shown) first=now;
        double error=fabs(now-first-shown/30.);
        if (error > .5/hz + 2*jitter + .000002) {
            fprintf(stderr,"%u Hz frame %u missed nearest slot by %.3f ms\n",hz,shown,error*1000);
            exit(1);
        }
        ++shown;
        assert(!advance(link,true)); // duplicate
        assert(!advance((Tick){now-.1,now-.12},true));
    }
    assert(shown==60 && _accepted==60 && _previewMetrics.ticks.valid>=59);
}
int main(void) {
    // The old fixed tolerance halved this cadence despite a ready frame.
    sample(30,.003,true);
    sample(30,.003,false);
    for (unsigned hz=30; hz<=240; ++hz) sample(hz,0,false);
    for (unsigned hz=30;hz<=120;hz*=2) sample(hz,.0015,true);
    _nextTarget=0;
    _accepted=0;
    _previewMetrics.ticks = (PreviewTicks){0};
    assert(!advance((Tick){NAN,0},true));
    assert(!advance((Tick){INFINITY,1},true));
    assert(!advance((Tick){0,0},true));
    assert(!advance((Tick){8.,7.99},false));
    assert(!_nextTarget && advance((Tick){10.,NAN},true));
    assert(!advance((Tick){10.001,10.001},true));
    assert(advance((Tick){10.25,10.23},true)); // late, once
    assert(!advance((Tick){10.25,10.23},true));
    assert(!advance((Tick){10.258,10.25},true));
    assert(advance((Tick){10.25+1./30,10.25},true));
    return 0;
}
"""


@unittest.skipUnless(shutil.which("clang"), "requires a C compiler")
class PreviewCadence(unittest.TestCase):
    def test_display_slots_jitter_stall_and_stale_time(self):
        src = (APP / "Main.m").read_text()
        tick = src[src.index("- (void)previewTick:"):src.index("- (void)togglePreview")]
        clock = tick[tick.index("    const double target ="):tick.index("    UIImage *picture")]
        clock += tick[tick.index("    if (!_nextTarget"):tick.index("    _screen.image = picture;")]
        metrics = (APP / "PreviewMetrics.h").read_text()
        signature = metrics.index("static inline void previewArrival(")
        arrival = metrics[metrics.rindex("typedef struct {", 0, signature):metrics.index("\n}", signature) + 2]
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "clock"
            bounds = next(line for line in (APP / "Preview.h").read_text().splitlines()
                          if line.startswith("enum { PreviewFrames ="))
            code = CLOCK.replace("// ACTUAL CONSTANTS", bounds).replace("// ACTUAL ARRIVAL", arrival)
            code = code.replace("// ACTUAL CLOCK", clock.replace("return;", "return false;"))
            env = {k:v for k,v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["clang","-std=c11","-Os","-Wall","-Wextra","-Werror",
                            "-x","c","-","-lm","-o",output],
                           input=code,check=True,text=True,timeout=30,env=env)
            subprocess.run([output],check=True,timeout=5,env=env)


if __name__ == "__main__":
    unittest.main()
