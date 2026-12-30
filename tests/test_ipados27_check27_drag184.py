# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline only. No event injection, app execution or GPU access."""
import os
from pathlib import Path
import plistlib
import runpy
import shlex
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1]/'tools/tb321fu-check27'
TOOL = runpy.run_path(str(APP/'gesture_build.py'))


def replay(text, objc=False):
    with tempfile.TemporaryDirectory() as name:
        env = dict(os.environ, HOME=name, TMPDIR=name, CLANG_MODULE_CACHE_PATH=name+'/mod')
        env.pop('SDKROOT', None)
        cc = ['xcrun', '--sdk', 'macosx', 'clang'] if sys.platform == 'darwin' else shlex.split(env.get('CC', 'cc'))
        flags = ['-fobjc-arc', '-framework', 'Foundation'] if objc else ['-lm']
        exe = Path(name)/'check'
        subprocess.run([*cc, '-Wall', '-Wextra', '-Werror', '-O1', '-std=c11', '-I', APP,
                        '-x', 'objective-c' if objc else 'c', '-', *flags, '-o', exe],
                       cwd=name, env=env, text=True, input=text, timeout=25, check=True)
        if sys.platform == 'darwin':
            deps = subprocess.check_output(['otool', '-L', exe], env=env, text=True)
            for item in ('Metal.framework', 'UIKit', 'AppKit', 'QuartzCore', 'Network.framework', 'AVFoundation'):
                if item in deps:
                    raise AssertionError(item)
        return subprocess.check_output([exe], cwd=name, env=env, timeout=6, text=True)


class DragTiming(unittest.TestCase):
    def test_identical_120hz_inputs(self):
        self.assertEqual(replay(PREFIX + STREAM).splitlines(), [
            '120 120 0 0 120 1000 7833 119 8333 0 0',
            '120 40 79 1 40 1000 24500 39 25000 39 0',
            '120 15 104 1 15 1000 66167 14 66667 14 14'])

    def test_pending_deadline_loss_and_partial_receipts(self):
        replay(PREFIX + EDGES)

    @unittest.skipUnless(sys.platform == 'darwin', 'Foundation required')
    def test_foreground_report(self):
        replay(PREFIX + REPORT, objc=True)

    @unittest.skipUnless(sys.platform == 'darwin', 'plutil required')
    def test_distinct_opt_in(self):
        with tempfile.TemporaryDirectory() as name:
            dest = Path(name)/'manual'
            TOOL['export'](dest, True)
            TOOL['verify'](dest, True)
            with self.assertRaises(ValueError):
                TOOL['verify'](dest)
            manual, drag = TOOL['sources'](), TOOL['sources'](True)
            self.assertEqual(set(drag)-set(manual), {'Check27DragTiming.h'})
            self.assertEqual(drag[TOOL['SOURCE']], b'#define CHECK27_DRAG_TIMING 1\n'+manual[TOOL['SOURCE']])
            self.assertEqual(manual[TOOL['PRIVACY']], drag[TOOL['PRIVACY']])
            for files, title, suffix in ((manual, '触摸与色块', ''), (drag, '滑动与色块', 'Drag')):
                info = plistlib.loads(files['Info.plist'])
                self.assertEqual(info['CFBundleDisplayName'], title)
                self.assertFalse(set(info).intersection({'UIBackgroundModes', 'CFBundleURLTypes'}))
                objects = plistlib.loads(files[TOOL['PBX']])['objects']
                target, = (o for o in objects.values() if o['isa']=='PBXNativeTarget')
                for ref in objects[target['buildConfigurationList']]['buildConfigurations']:
                    settings = objects[ref]['buildSettings']
                    self.assertEqual(settings['PRODUCT_BUNDLE_IDENTIFIER'], 'org.example.TB321FU.Check27.Gesture'+suffix)
                    self.assertEqual(settings['OTHER_LDFLAGS'], ['$(inherited)', *TOOL['LINK']])
                    self.assertFalse(set(settings).intersection({'CODE_SIGN_ENTITLEMENTS', 'DEVELOPMENT_TEAM'}))
            (dest/TOOL['DRAG_HEADER']).write_bytes(b'')
            with self.assertRaises(ValueError):
                TOOL['verify'](dest, True)

    def test_opt_in_path(self):
        source = (APP/TOOL['SOURCE']).read_text()
        pad = source[source.index('- (void)check:'):source.index('// The serial worker')]
        for part in ('touches.count != 1', 'touch.window != w', 'touch.view != self',
                     'touch.phase != phase', 'touch.type != UITouchTypeDirect', 'local.count != 1',
                     'local.anyObject != touch', 'self.contact(w, phase, touch.timestamp)'):
            self.assertIn(part, pad)
        for phase in ('Began', 'Moved', 'Ended', 'Cancelled'):
            self.assertIn('phase:UITouchPhase'+phase+']', pad)
        self.assertIn('[event touchesForWindow:self].count > 1', source)
        self.assertIn('if (_token || ![self current:s]) return;', source)
        self.assertIn('if (_stroke.ended)', source)
        drain = source[source.index('- (void)drain:'):source.index('- (void)ready:')]
        steps = ('G184Next(&_stroke, &_stats, CACurrentMediaTime())', 'if (!token) return;', '_token = token;',
                 'dispatch_async(_worker', 'submit(s, layer, token')
        self.assertEqual([drain.index(step) for step in steps], sorted(drain.index(step) for step in steps))
        self.assertIn('G184Move(&_stroke, &_stats, w.entered, w.uptime, stamp)', source)
        self.assertIn('G184Report(&_stroke, &_stats)', source)
        self.assertEqual(source.count('G184Report('), 1)
        self.assertEqual(source.count('[cmd commit]'), 1)
        self.assertEqual(source.count('dispatch_after('), 1)
        self.assertNotRegex(source, r'locationInView|coalescedTouches|predictedTouches|displayLink|CADisplayLink')
        core = (APP/TOOL['DRAG_HEADER']).read_text()
        self.assertNotRegex(core, r'UITouch|UIEvent|NSURL|NSLog|os_log|NSFile|Audio|NSUserDefaults|socket|writeToFile')


PREFIX = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define CHECK27_DRAG_TIMING 1
#include "Check27DragTiming.h"
typedef Check27GestureStats Stats;

static Stats s;
static G184Stroke d;
static void begin(void) {
    memset(&s, 0, sizeof s);
    memset(&d, 0, sizeof d);
    assert(G81Start(&s, 32., 700.));
    assert(G184Begin(&d, &s, 32.1, 700.1, 700.095));
}
'''

STREAM = r'''
// Always 120 moves/s, same 1 ms UIKit timestamp age. Synthetic main queue
// settles one request every k ticks, after the move on that tick.
static void stream(unsigned k) {
    begin();
    for (unsigned j=0; j<=120; ++j) {
        double at = 32.25 + j/120., up = 700.25 + j/120.;
        if (j<120) G184Move(&d, &s, at, up, up-.001);
        if (j && j%k==0) {
            unsigned tok = s.pending;
            assert(tok == j/k);
            G81Presented(&s, tok, at-.001, s.windowCA+.001, at-.0005, at);
            G81Submit(&s, tok, true, at);
            G81Completed(&s, tok, true, at);
        }
        if (j==120) G184End(&d, at);
        assert(!!G184Next(&d, &s, at) == (j<120 && j%k==0));
    }
    G81Finish(&s, false, 33.26);
    assert(d.valid==d.moves && d.valid==s.accepted+d.replaced+d.expired+d.discarded);
    assert(s.accepted==s.paired && !d.expired && !s.stale && !s.clockFault);
    G184Summary a=G184Summarize(&s,G184Age), h=G184Summarize(&s,G184Handler);
    G184Summary g=G184Summarize(&s,G184Gap), dense=G184Summarize(&s,G184DenseGap);
    assert(a.n==s.paired && h.n==a.n && g.n==a.n-1 && dense.n==g.n);
    assert(G184Summarize(&s,G184Encoded).p95==1000);
    printf("%u %u %u %u %u %u %u %u %u %u %u\n",
           d.moves,s.accepted,d.replaced,d.discarded,s.paired,a.p50,h.p95,g.n,g.p95,g.over20,g.over50);
}

int main(void) {
    stream(1); stream(3); stream(8);
    return 0;
}
'''

EDGES = r'''
static unsigned issue(double at) {
    double up=at+668.;
    G184Move(&d,&s,at,up,up-.002);
    unsigned token=G184Next(&d,&s,at);
    assert(token && s.pending==token);
    return token;
}
static void finish(unsigned token, double at) {
    G81Submit(&s,token,true,at+.003);
    G81Completed(&s,token,true,at+.003);
    G81Presented(&s,token,at+.002,at+.001,at+.003,at+.003);
}
static void queue(void) {
    unsigned orders=0;
    for (unsigned a=0;a<3;++a) for (unsigned b=0;b<3;++b) {
        if (a==b) continue;
        ++orders;
        begin(); assert(issue(32.250)==1);
        G184Move(&d,&s,32.255,700.255,700.251);
        G184Move(&d,&s,32.261,700.261,700.258);
        assert(d.replaced==1 && d.valid==3 && s.accepted==1);
        assert(!G184Next(&d,&s,32.262));
        unsigned order[]={a,b,3-a-b};
        for (unsigned i=0;i<3;i++) {
            if (order[i]==0) G81Submit(&s,1,true,32.265);
            if (order[i]==1) G81Completed(&s,1,true,32.265);
            if (order[i]==2) G81Presented(&s,1,32.256,32.253,32.258,32.265);
            if (i<2) assert(!G184Next(&d,&s,32.265) && !G184Summarize(&s,G184Handler).n);
        }
        assert(G184Next(&d,&s,32.266)==2 && s.windowCA==32.261 && !d.queuedEntry);
        assert(s.samples[1].ageUS==3000);
        G184End(&d,32.267);
        assert(!G184Next(&d,&s,32.268) && s.pending==2);
        G81Completed(&s,2,true,32.300);
        G81Presented(&s,2,32.280,32.269,32.291,32.300);
        G81Submit(&s,2,true,32.300);
        assert(s.paired==2 && s.samples[1].selectedUS==5000 && s.samples[1].encodedUS==3000 && s.samples[1].handlerUS==30000);
        assert(G184Summarize(&s,G184Age).p50==2000 && G184Summarize(&s,G184Age).p95==3000);
        assert(G184Summarize(&s,G184Handler).p50==8000 && G184Summarize(&s,G184Handler).max==30000);
        G184Summary g=G184Summarize(&s,G184DenseGap);
        assert(g.n==1 && g.p95==24000 && g.over20==1 && !g.over50);
        G184Move(&d,&s,32.301,700.301,700.300);
        assert(d.moves==3 && !d.lastEntry);
        G81Finish(&s,false,32.31);
    }
    assert(orders==6);
    // A previously queued move may still be selected after a pause.
    begin();
    finish(issue(32.250),32.250);
    G184Move(&d,&s,32.255,700.255,700.254);
    assert(G184Next(&d,&s,32.275)==2);
    finish(2,32.275);
    assert(G184Summarize(&s,G184Gap).over20==1 && !G184Summarize(&s,G184DenseGap).n);
    // A pending move's encoding cannot predate its selection, even when it
    // follows window receipt and the Metal time fits the narrower bracket.
    begin();
    G184Move(&d,&s,32.250,700.250,700.249);
    assert(G184Next(&d,&s,32.265)==1 && G184Summarize(&s,G184Selected).n==0);
    G81Presented(&s,1,32.266,32.251,32.27,32.28);
    G81Submit(&s,1,true,32.28); G81Completed(&s,1,true,32.28);
    assert(s.clockFault==1 && !s.paired && !s.selectedCA && !G184Summarize(&s,G184Handler).n);
    begin();
    G184Move(&d,&s,32.250,700.250,700.249);
    assert(!G184Next(&d,&s,32.250+.050) && d.expired==1 && !d.discarded && !s.accepted);
    G184Move(&d,&s,32.310,700.310,700.309);
    assert(G184Next(&d,&s,32.310+.049999)==1);
    G184Move(&d,&s,32.36,700.36,700.359);
    G184Move(&d,&s,32.42,700.42,700.419);
    G184End(&d,32.421);
    assert(d.expired==2 && !d.replaced && d.discarded==1 && s.accepted==1 && d.valid==4);
    G81Finish(&s,true,32.422);
    assert(s.missingShown && s.lostFocus && !s.paired && !d.queuedEntry && !d.lastEntry);
    Stats copy=s;
    finish(1,32.43);
    assert(!memcmp(&copy,&s,sizeof s));
}
static void breaks(void) {
    begin();
    finish(issue(32.250),32.250);
    finish(issue(32.270),32.270);
    finish(issue(32.280),32.280);
    assert(G184Summarize(&s,G184Gap).n==2 && G184Summarize(&s,G184DenseGap).n==1);
    assert(!G184Summarize(&s,G184Gap).over20);
    G81Completed(&s,2,true,32.284); // Duplicate invalidates BOTH neighboring intervals.
    assert(s.paired==2 && !G184Summarize(&s,G184Gap).n && s.duplicate==1);
    assert(issue(32.290)==4);
    G81Presented(&s,4,0,32.291,32.293,32.294);
    G81Completed(&s,4,true,32.294); G81Submit(&s,4,true,32.294);
    finish(issue(32.300),32.300);
    assert(!G184Summarize(&s,G184Gap).n && s.noTime==1);
    assert(issue(32.310)==6);
    G81Presented(&s,6,32.311,32.312,32.313,32.314);
    G81Completed(&s,6,true,32.314); G81Submit(&s,6,true,32.314);
    finish(issue(32.320),32.320);
    assert(!G184Summarize(&s,G184Gap).n && s.outside==1 && s.paired==4);
    double prior=s.lastTouch;
    G184Move(&d,&s,32.325,700.325,prior);
    G184Move(&d,&s,32.326,700.326,prior-.001);
    G184Move(&d,&s,32.327,700.327,NAN);
    G184Move(&d,&s,32.328,700.328,699.);
    assert(d.moves==11 && d.valid==7 && s.duplicate==2 && s.reordered==2 && s.clockFault && s.stale);
    finish(issue(32.330),32.330);
    assert(G184Summarize(&s,G184Gap).n==1 && !G184Summarize(&s,G184DenseGap).n);
    G184Move(&d,&s,32.334,700.310,700.300);
    assert(s.stopped && s.clockFault==2 && !G184Next(&d,&s,32.335));
}
static void deadline(void) {
    for (unsigned i=0; i<8; ++i) {
        begin(); issue(32.25);
        if (i&1) G81Submit(&s,1,true,32.26);
        if (i&2) G81Completed(&s,1,true,32.26);
        if (i&4) G81Presented(&s,1,32.255,32.251,32.258,32.26);
        G184End(&d,38.);
        G81Finish(&s,false,38.);
        assert(s.missingSubmit==!(i&1) && s.missingGPU==!(i&2) && s.missingShown==!(i&4));
        assert(s.expired==(i!=7) && G184Summarize(&s,G184Age).n==(i==7));
    }
    begin(); issue(32.25);
    G81Completed(&s,1,true,32.26); G81Submit(&s,1,true,32.26);
    G81Presented(&s,1,32.255,32.251,32.258,38.);
    assert(s.stopped && s.expired && s.missingShown && !s.paired);
    begin(); issue(32.25);
    G81Submit(&s,1,false,32.26);
    assert(s.stopped && s.submitFailed && !s.paired);
    begin(); issue(32.25);
    G81Submit(&s,1,true,32.26); G81Presented(&s,1,32.255,32.251,32.258,32.26);
    G81Completed(&s,1,false,32.26);
    assert(s.stopped && s.gpuFailed && !s.paired && !G184Summarize(&s,G184Handler).n);
}
static void capacity(void) {
    begin();
    double stamp=32.25;
    for (unsigned j=0; j<=20; ++j) {
        finish(issue(stamp),stamp);
        stamp += j==19 ? .060 : .008;
    }
    G184Summary r=G184Summarize(&s,G184Gap);
    assert(r.n==20 && r.p50==8000 && r.p95==8000 && r.max==60000 && r.over20==1 && r.over50==1);
    assert(G184Summarize(&s,G184DenseGap).n==19);
    begin();
    assert(G81Limit==1024);
    for (unsigned j=0;j<G81Limit;++j) {
        double t=32.25+j*.005;
        finish(issue(t),t);
    }
    G184Move(&d,&s,37.4,705.4,705.399);
    assert(s.stopped && s.accepted==G81Limit && d.moves==G81Limit && !G184Next(&d,&s,37.41));
    G184Summary g=G184Summarize(&s,G184DenseGap);
    assert(g.n==1023 && g.p50==5000 && g.p95==5000 && g.max==5000);
}
int main(void) {
    queue(); breaks(); deadline(); capacity();
    return 0;
}
'''

REPORT = r'''
int main(void) {
    @autoreleasepool {
        begin();
        NSString *none=G184Report(&d,&s);
        assert([none containsString:@"其中 >20 / >50 ms  缺测"]);
        assert(![none containsString:@"0.000"]);
        G184Move(&d,&s,32.25,700.25,700.249);
        assert(G184Next(&d,&s,32.251)==1);
        G81Presented(&s,1,32.266,32.254,32.27,32.28);
        G81Completed(&s,1,true,32.28); G81Submit(&s,1,true,32.28);
        G184End(&d,32.281); G81Finish(&s,true,32.281);
        NSString *report=G184Report(&d,&s);
        for (NSString *part in @[@"排队超期 0", @"有效配对 1", @"应用合并丢弃 0", @"失焦 1",
                                 @"相邻 Metal 呈现间隔  缺测", @"输入连续子集  缺测",
                                 @"1.000 / 1.000 / 1.000", @"3.000 / 3.000 / 3.000",
                                 @"20.000 / 20.000 / 20.000"]) assert([report containsString:part]);
        for (NSString *part in @[@"700.25", @"32.25", @"21.000", @"通过", @"坐标"])
            assert(![report containsString:part]);
    }
    return 0;
}
'''

if __name__ == '__main__':
    unittest.main()
