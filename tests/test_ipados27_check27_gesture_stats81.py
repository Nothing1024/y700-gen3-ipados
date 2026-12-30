# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic single-window gesture receipt accounting. No real touch or rendering."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

HEADER = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'


class GestureStats(unittest.TestCase):
    def run_fixture(self, source, language):
        objc = language == 'objective-c'
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, TMPDIR=temp, HOME=temp, CLANG_MODULE_CACHE_PATH=temp+'/cache')
            env.pop('SDKROOT', None)
            exe = Path(temp) / 'fixture'
            cc = ['xcrun', '--sdk', 'macosx', 'clang'] if sys.platform == 'darwin' else shlex.split(env.get('CC', 'cc'))
            extra = ['-fobjc-arc', '-framework', 'Foundation'] if objc else ['-lm']
            subprocess.run([*cc, '-Wall', '-Wextra', '-Werror', '-O1', '-std=c11', '-I', HEADER,
                            '-x', language, '-', *extra, '-o', exe], input=source, text=True,
                           check=True, timeout=20, env=env, cwd=temp)
            if sys.platform == 'darwin':
                deps = subprocess.check_output(['otool', '-L', exe], env=env, text=True)
                for name in ('Metal.framework', 'UIKit', 'AppKit', 'QuartzCore', 'Network.framework', 'AVFoundation'):
                    self.assertNotIn(name, deps)
            subprocess.run([exe], check=True, timeout=4, env=env, cwd=temp)

    def test_clocks_order_interruptions_and_limits(self):
        self.run_fixture(FIXTURE, 'c')

    @unittest.skipUnless(sys.platform == 'darwin', 'Foundation required')
    def test_summary_only(self):
        self.run_fixture(SUMMARY, 'objective-c')


FIXTURE = r'''
#include <assert.h>
#include <float.h>
#include <string.h>
#include "Check27GestureStats.h"

typedef Check27GestureStats Stats;

static Stats initial(void) {
    Stats s = {0};
    // Deliberately unrelated epochs. Only same-clock intervals are meaningful.
    assert(G81Start(&s, 32., 700.));
    assert(!G81Start(&s, 42., 52.));
    return s;
}

static Stats first(void) {
    Stats s = initial();
    assert(G81Tap(&s, 32.25, 700.25, 700.242) == 1);
    assert(s.pending == 1 && !s.paired && G81Delays(&s,false).medianUS == 8000.);
    return s;
}

static void reply(Stats *s, unsigned which) {
    if (which == 0) G81Submit(s,1,true,32.75);
    if (which == 1) G81Completed(s,1,true,32.75);
    if (which == 2) G81Presented(s,1,32.255,s->windowCA,32.270,32.75);
}

static void order(void) {
    // The worker may report submission after either asynchronous handler.
    unsigned cases = 0;
    for (unsigned a=0; a<3; ++a) for (unsigned b=0; b<3; ++b) {
        if (a == b) continue;
        Stats s = first();
        reply(&s,a);
        reply(&s,b);
        assert(s.pending && !s.paired && !G81Delays(&s,true).n);
        reply(&s,3-a-b);
        assert(!s.pending && s.paired==1 && !s.reordered && !s.duplicate);
        // The handler delay is 20 ms. 5 ms is the reported host timestamp offset
        // and 500 ms is the main queue receipt. Neither is the measured interval.
        assert(G81Delays(&s,true).medianUS == 20000.);
        ++cases;
    }
    assert(cases == 6);
    Stats s = first();
    G81Submit(&s,0,true,32.5);
    G81Completed(&s,2,true,32.5);
    assert(s.reordered==2 && !s.samples[0].signals);
    reply(&s,0); reply(&s,1); reply(&s,2);
    assert(G81Tap(&s,33.,701.,700.99)==2);
    reply(&s,0); // its timestamp predates the new touch, so time went backwards
    assert(s.stopped && s.clockFault==1 && s.paired==1);
    s = first();
    reply(&s,0); reply(&s,1); reply(&s,2);
    assert(G81Tap(&s,33.,701.,700.99)==2);
    G81Presented(&s,1,32.255,s.windowCA,32.270,33.01);
    G81Presented(&s,1,32.255,s.windowCA,32.270,33.01);
    assert(s.duplicate==2 && s.reordered==2 && !s.paired && s.pending==2);
    assert(!s.samples[1].signals && !G81Delays(&s,true).n);
    G81Presented(&s,2,33.012,s.windowCA,33.013,33.02);
    G81Completed(&s,2,true,33.02); G81Submit(&s,2,true,33.02);
    assert(s.paired==1 && G81Delays(&s,true).medianUS==13000.);
    for (unsigned kind=0;kind<3;++kind) {
        s = first();
        reply(&s,kind); reply(&s,kind);
        reply(&s,(kind+1)%3); reply(&s,(kind+2)%3);
        assert(s.duplicate==1 && !s.pending && !s.paired);
    }
}

static void missing(void) {
    for (unsigned mask=0;mask<8;++mask) {
        Stats s=first();
        for (unsigned i=0;i<3;++i) if (mask & (1u<<i)) reply(&s,i);
        G81Finish(&s,false,38.);
        assert(s.stopped && !s.pending && s.expired==(mask!=7) && s.paired==(mask==7));
        assert(s.missingSubmit==!(mask&1) && s.missingGPU==!(mask&2) && s.missingShown==!(mask&4));
        assert(!s.startUp && !s.lastUp && !s.lastTouch && !s.startCA && !s.windowCA && !s.lastCA && !s.lastShown);
        Stats frozen;
        memcpy(&frozen,&s,sizeof s);
        reply(&s,0); reply(&s,1); reply(&s,2);
        G81Finish(&s,true,39.);
        assert(!G81Tap(&s,40.,708.,707.99) && !G81Start(&s,40.,708.));
        assert(!memcmp(&s,&frozen,sizeof s));
    }
    Stats s=first();
    G81Finish(&s,true,32.26);
    assert(s.lostFocus==1 && !s.expired && !s.interrupted && s.missingShown);
    s=first();
    G81Finish(&s,false,32.26);
    assert(!s.lostFocus && !s.expired && s.interrupted && s.missingShown);
    s=first(); reply(&s,2); reply(&s,1);
    G81Submit(&s,1,false,32.8);
    assert(s.stopped && !s.pending && s.submitFailed && !s.paired && !s.missingShown);
    s=first(); reply(&s,0);
    G81Completed(&s,1,false,32.8);
    assert(s.stopped && !s.pending && s.gpuFailed && !s.paired && !s.missingShown);
    s=first(); reply(&s,0); reply(&s,1);
    G81Presented(&s,1,32.4,s.windowCA,32.45,38.);
    assert(s.stopped && s.expired && s.missingShown && !s.paired);
}

static void clocks(void) {
    static const double bad[] = {NAN, INFINITY, -INFINITY, -1., 0., DBL_MAX};
    for (unsigned i=0;i<sizeof bad/sizeof *bad;++i) {
        Stats s={0}; double x=bad[i];
        assert(!G81Start(&s,x,700.) && s.clockFault && s.stopped);
        s=initial();
        assert(!G81Tap(&s,32.25,700.25,x) && s.clockFault && !s.pending);
        s=initial();
        assert(!G81Tap(&s,32.25,x,700.2) && s.clockFault && s.stopped);
        s=first();
        G81Presented(&s,1,x,s.windowCA,32.4,32.5); reply(&s,0); reply(&s,1);
        assert(!s.paired && (x==0.?s.noTime:s.clockFault));
        s=first();
        G81Presented(&s,1,32.3,s.windowCA,x,32.5); reply(&s,0); reply(&s,1);
        assert(!s.paired && s.clockFault && !s.stopped);
        s=first(); G81Finish(&s,false,x);
        assert(!s.paired && s.stopped && s.clockFault);
    }
    double times[]={32.249,32.401,700.251};
    for (unsigned i=0;i<3;i++) {
        Stats s=first();
        G81Presented(&s,1,times[i],s.windowCA,32.4,32.5);
        reply(&s,0); reply(&s,1);
        assert(s.outside && !s.paired && !G81Delays(&s,true).n);
    }
    for (int i=0;i<2;i++) {
        Stats s=first(); reply(&s,0); reply(&s,1); reply(&s,2);
        assert(G81Tap(&s,33.,701.,700.99)==2);
        G81Presented(&s,2,i ? 32.25 : 32.255,s.windowCA,33.1,33.2);
        G81Submit(&s,2,true,33.2); G81Completed(&s,2,true,33.2);
        assert(s.outside==1 && s.paired==1 && (i ? s.reordered : s.duplicate));
    }
    Stats s=initial();
    assert(!G81Tap(&s,32.25,700.25,700.3) && s.clockFault);
    assert(!G81Tap(&s,32.25,700.25,699.9) && s.stale);
    assert(!G81Tap(&s,33.25,701.25,700.249) && s.stale==2);
    assert(G81Tap(&s,33.25,701.25,700.25)==1);
    assert(G81Delays(&s,false).maximumUS==1000000);
    s=initial(); assert(!G81Tap(&s,32.99,699.,698.) && s.stopped);
}

static void bounds(void) {
    Stats s=initial();
    assert(!G81Tap(&s,32.099,700.099,700.09) && s.tooSoon==1);
    assert(G81Tap(&s,32.1,700.1,700.099)==1);
    assert(!G81Tap(&s,32.2,700.2,700.099) && s.duplicate==1);
    assert(!G81Tap(&s,32.2,700.2,700.098) && s.reordered==1);
    s.busy=UINT_MAX;
    assert(!G81Tap(&s,32.3,700.3,700.299) && s.busy==UINT_MAX);
    s=initial();
    for (unsigned j=1;j<=G81Limit;++j) {
        double t=32.+j*.25, up=700.+j*.25;
        assert(G81Tap(&s,t,up,up-j*.001)==j);
        G81Submit(&s,j,true,t+.001);
        G81Presented(&s,j,t+.002,s.windowCA,t+.003*(13-j),t+.040);
        G81Completed(&s,j,true,t+.041);
        assert(s.paired==j && !s.pending);
        if (j<12) assert(!G81Tap(&s,t+.060,up+.060,up+.055));
    }
    assert(s.stopped && s.accepted==12 && s.tooSoon==11 && !G81Tap(&s,36.,704.,704.));
    G81Distribution d=G81Delays(&s,true);
    assert(d.n==12 && d.minimumUS==3000 && d.medianUS==19500 && d.maximumUS==36000);
    assert(G81Delays(&s,false).medianUS==6500);
    s=initial();
    assert(!G81Tap(&s,38.,706.,705.99) && s.expired && s.stopped);
}

// An earlier frame's timestamp can fit between window receipt and handler
// entry while preceding this drawable's encoding. Exercise all reply orders.
static void encodedBoundary(void) {
    const double window=32.25, frame=1./120.;
    const double end=window+3*frame, handled=window+5*frame;
    const double shown[]={window+frame,end,end+frame,handled,handled+frame};
    for (unsigned i=0;i<5;i++) for (unsigned a=0;a<3;a++) for (unsigned b=0;b<3;b++) {
        if (a==b) continue;
        Stats s=first();
        unsigned sequence[]={a,b,3-a-b};
        for (unsigned j=0;j<3;j++) {
            if (sequence[j]==2) G81Presented(&s,1,shown[i],end,handled,32.75);
            else reply(&s,sequence[j]);
        }
        const bool valid=(i!=0 && i!=4);
        assert(!s.pending && s.paired==valid && s.outside==!valid);
        assert(G81Delays(&s,false).medianUS==8000.);
        assert(G81Delays(&s,true).n==valid);
        if (valid) assert(G81Delays(&s,true).medianUS==41667.);
        else {
            assert(!s.lastShown && G81Tap(&s,33.,701.,700.99)==2);
            G81Presented(&s,2,33.02,33.01,33.03,33.04);
            G81Completed(&s,2,true,33.05); G81Submit(&s,2,true,33.06);
            assert(s.paired==1 && G81Delays(&s,true).medianUS==30000.);
        }
    }
    const double bad[]={0., NAN, INFINITY, window-frame, handled+frame};
    for (unsigned i=0;i<sizeof(bad)/sizeof(*bad);i++) {
        Stats s=first();
        G81Presented(&s,1,end,bad[i],handled,32.75);
        reply(&s,0); reply(&s,1);
        assert(!s.paired && s.clockFault==1 && !s.lastShown);
    }
}

int main(void) {
    encodedBoundary(); order(); missing(); clocks(); bounds();
    return 0;
}
'''

SUMMARY = r'''
#include <assert.h>
#include "Check27GestureStats.h"
int main(void) {
    @autoreleasepool {
        Check27GestureStats s={0};
        assert(G81Start(&s,12345.,98765.));
        assert([G81Report(&s) containsString:@"缺测"]);
        assert(G81Tap(&s,12345.2,98765.2,98765.191)==1);
        G81Presented(&s,1,12345.211,s.windowCA,12345.219,12345.23);
        G81Completed(&s,1,true,12345.24);
        G81Submit(&s,1,true,12345.25);
        G81Finish(&s,false,12345.3);
        NSString *r=G81Report(&s);
        assert([r containsString:@"有效配对 1"] && [r containsString:@"9.00 / 9.00 / 9.00 ms"]);
        assert([r containsString:@"窗口收到 → 呈现回调"] && [r containsString:@"19.00 / 19.00 / 19.00 ms"]);
        for (NSString *bad in @[@"12345", @"98765", @"28.00", @"11.00", @"50.00", @"坐标"])
            assert(![r containsString:bad]);
    }
    return 0;
}
'''


if __name__ == '__main__':
    unittest.main()
