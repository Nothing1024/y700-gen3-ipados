# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the actual worker/ACK policy on a virtual clock. No UI, decoder or media."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"

C = r"""
#include "PreviewAhead107.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

// Thirds of microseconds. The UI assigns at most once per nominal 30 Hz slot.
enum { Slot=100000, Limit=12000000, Bytes=1280*720*4 };
typedef struct {
    PreviewFlow107 flow;
    unsigned now, due, first, second, previous, biggest, longGaps, active;
    unsigned pending, credit, waits, peak, shown;
    bool cancelled;
} Model;
static void advance(Model *m, unsigned to) {
    assert(m->now <= to);
    if (m->pending && m->due <= to) {
        assert(!m->credit && m->pending == m->shown + 1);
        unsigned time = m->due;
        if (m->previous) {
            unsigned gap = time - m->previous;
            if (gap > m->biggest) m->biggest = gap;
            if (gap >= Slot * 3 / 2) ++m->longGaps;
        }
        m->previous = time;
        if (!m->shown) m->first = time;
        if (m->shown == 1) m->second = time;
        m->shown = m->pending;
        m->active = 1;
        m->pending = 0;
        if (m->shown != P107Total) {
            assert(p107Ack(&m->flow, m->shown));
            m->credit = 1;
        }
    }
    m->now = to;
}
static bool push(Model *m, unsigned i, bool ahead) {
    // Worst simultaneous owned RGBA frames in this event model. No allocation.
    unsigned owners = m->active + !!m->pending + 1;
    if (owners > m->peak) m->peak = owners;
    return p107Push(&m->flow, i / P107Clip, i % P107Clip, ahead,
        ^bool{ return !m->cancelled && m->now < Limit; },
        ^bool{
            assert(!m->pending && !m->credit && i == m->shown);
            m->pending = i + 1;
            m->due = (m->now / Slot + 1) * Slot;
            return true;
        },
        ^bool{
            ++m->waits;
            if (m->pending) advance(m, m->due);
            if (m->shown == P107Total) {
                advance(m, m->previous + Slot); // Local preview's terminal hold.
                assert(!m->credit && p107Ack(&m->flow, m->shown));
                m->credit = 1;
            }
            assert(m->credit == 1);
            m->credit = 0;
            return true;
        });
}
static Model run(bool ahead, unsigned scenario) {
    Model m = {0};
    p107Init(&m.flow);
    for (unsigned i=0; i<P107Total; ++i) {
        unsigned us = 10000;
        if (scenario == 1 && (i%30 == 1 || i%30 == 8 || i%30 == 21)) us = 41000;
        if (scenario == 2 && i%30 != 0) us = 39000;
        advance(&m, m.now + 3*us);
        assert(push(&m, i, ahead));
        if ((i+1)%30 == 0) {
            assert(!m.credit && !m.pending && m.waits == i+1 && m.shown == i+1);
            assert(m.flow.consumed == m.flow.posted);
        }
    }
    assert(m.now == m.previous + Slot && p107Complete(&m.flow));
    assert(m.peak <= (ahead ? 3u : 2u));
    printf("scenario=%u ahead=%d assignments=%u waits=%u first_us=%u gap12_us=%u "
           "max_gap_us=%u gaps_ge_50ms=%u finish_us=%u model_rgba_bytes=%u\n",
           scenario,ahead,m.shown,m.waits,m.first/3,(m.second-m.first)/3,
           m.biggest/3,m.longGaps,m.now/3,m.peak*Bytes);
    return m;
}

static void faults(void) {
    P107Action yes=^bool{ return true; }, no=^bool{ return false; };
    for (unsigned fault=0;fault<12;++fault) {
        PreviewFlow107 value;
        PreviewFlow107 *p=&value;
        p107Init(p);
        __block unsigned sends=0;
        __block bool valid=true;
        P107Action live=^bool{ return valid; };
        P107Action publish=^bool{ ++sends; return true; };
        if (fault == 0) assert(!p107Push(p,0,1,true,live,publish,yes)); // out of order
        else if (fault == 1) assert(!p107Push(p,0,0,true,no,publish,yes)); // thermal/cancel
        else if (fault == 2) assert(!p107Push(p,0,0,true,live,no,yes)); // failed post
        else {
            assert(p107Push(p,0,0,true,live,publish,no));
            if (fault == 3) assert(!p107Ack(p,2));                  // future ordinal
            if (fault == 4) { assert(p107Ack(p,1)); assert(!p107Ack(p,1)); }
            if (fault == 5) p107Stop(p);                            // scene left
            if (fault == 6) valid=false;                            // cancelled before wait
            unsigned n = fault==7 ? 0 : 1;                         // duplicate producer
            assert(!p107Push(p,0,n,true,live,publish,^bool{
                if (fault==8) return false;                        // wait timed out
                if (fault==9) return true;                         // wake without receipt
                assert(fault==10 || fault==11);
                assert(p107Ack(p,1));
                if (fault==10) valid=false;                        // deadline after confirmation
                else p107Stop(p);                                  // cancelled wake
                return true;
            }));
        }
        assert(!p107Complete(p) && !p107Ack(p,1));                  // late receipt rejected
        assert(!p107Push(p,0,0,true,yes,publish,yes) && sends<=1);
    }
    // Stale receipt on a previous flow must not acknowledge the next round.
    Model prior={0}, next={0};
    p107Init(&prior.flow); p107Init(&next.flow);
    assert(push(&prior,0,true)); p107Stop(&prior.flow);
    prior.pending=prior.credit=prior.active=0;
    assert(push(&next,0,true));
    assert(!p107Ack(&prior.flow,1));
    assert(push(&next,1,true) && next.shown==1 && next.pending==2 && !next.credit);
    p107Stop(&next.flow);
    next.pending=next.credit=next.active=0;
    puts("12 rejection paths and independent round state OK");
}
int main(void) {
    for(unsigned s=0;s<3;++s) {
        Model a=run(false,s), b=run(true,s);
        assert(a.first==b.first && b.longGaps<=a.longGaps);
        if (!s) assert(!a.longGaps && !b.longGaps && a.now==b.now);
        if (s==1) assert(a.longGaps==6 && !b.longGaps);
        if (s==2) assert(b.longGaps); // bounded lookahead cannot fix sustained overload
    }
    faults();
    return 0;
}
"""


class Ahead107(unittest.TestCase):
    def test_ui_guards_and_single_handoff(self):
        source = (APP / "Main.m").read_text()
        guard = source.split("#if CHECK27_PREVIEW_AHEAD &&", 1)[1].split("#error", 1)[0]
        for key in ("CHECK27_PREVIEW_AHEAD != 1", "!CHECK27_PREVIEW ||", "!CHECK27_PREVIEW_LOCAL",
                    "!CHECK27_PREVIEW_FULL_RES", "!TB_AV_LOCAL", "CHECK27_PREVIEW_METAL"):
            self.assertIn(key, guard)
        preview = source.split("- (void)runPreviewRound {", 1)[1].split("owner.localRun = nil", 1)[0]
        for term in ("[PreviewRound107 new]", "p107Init(&round107->flow)", "self.localRun == task && allowed()",
                     "p107Push(&round107->flow, clip, frame, true", "p107Complete(&round107->flow)",
                     "self->_round107 != round107", "self->_previewAck != ack || !self.previewing", "self->_pendingImage ||",
                     "self->_pendingImage = owner", "dispatch_semaphore_wait(ack, deadline)"):
            self.assertEqual(preview.count(term), 1, term)
        self.assertNotIn("dispatch_sync(", preview)
        stop = source.split("- (void)stopPreview:(NSString *)reason completed:(BOOL)completed {", 1)[1]
        seq = ["p107Stop(&_round107->flow)", "_round107 = nil", "[self.localRun cancel]",
               "_pendingImage = nil", "dispatch_semaphore_signal(_previewAck)", "_previewAck = nil"]
        self.assertEqual(sorted(seq, key=stop.index), seq)
        ack = source.split("- (BOOL)confirmPreview107 {", 1)[1].split("- (void)previewTick:", 1)[0]
        self.assertLess(ack.index("[self previewCurrent]"), ack.index("p107Ack"))
        tick = source.split("- (void)previewTick:(CADisplayLink *)link {")[1].split("- (void)togglePreview")[0]
        self.assertEqual(tick.count("[self confirmPreview107]"), 2)
        self.assertIn("_accepted < PreviewFrames * PreviewClips && ![self confirmPreview107]", tick)
        self.assertIn("target + tolerance >= _nextTarget", tick)
        self.assertEqual(tick.count("_screen.image = picture"), 1)
        self.assertNotIn("dispatch_semaphore_wait", tick)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "iPhoneOS clang required")
    def test_ios_transition_uses_baseline_arm64(self):
        # Plain arm64 iPhoneOS may otherwise select CASAL even at deployment level 27.
        program = b'#include "PreviewAhead107.h"\nbool ack(PreviewFlow107 *p) {return p107Ack(p, 2);}'
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, 'TMPDIR': directory}
            env.pop("SDKROOT", None)
            assembly = subprocess.run(["xcrun", "--sdk", "iphoneos", "clang", "-std=c11", "-fblocks",
                                       "-target", "arm64-apple-ios27.0", "-O2", "-I", APP, "-Wall", "-Wextra",
                                       "-Werror", "-S", "-x", "c", "-", "-o", "-"], cwd=directory,
                                      env=env, input=program, stdout=subprocess.PIPE, timeout=20, check=True)
            text = assembly.stdout.decode("utf-8")
            self.assertIn("ldaxr", text)
            self.assertIn("stlxr", text)
            self.assertNotRegex(text, r'(?m)^\s*cas[a-z]*\s|__aarch64_cas')

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang"), "Mac clang required")
    def test_virtual_slots_and_real_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            env = {**os.environ, 'TMPDIR': directory, 'CLANG_MODULE_CACHE_PATH': str(d/'cache')}
            env.pop("SDKROOT", None)
            src = d / 'probe.c'
            src.write_text(C)
            subprocess.run(['clang', '-std=c11', '-fblocks', '-O1', '-Wall', '-Wextra',
                            '-Werror', '-I', APP, src, '-o', d/'sim'], check=True,
                           env=env, cwd=d, timeout=20)
            subprocess.run([d/'sim'], check=True, cwd=d, env=env, timeout=3)


if __name__ == '__main__':
    unittest.main()
