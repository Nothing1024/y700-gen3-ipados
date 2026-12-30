# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic timestamps and receipts. No input, UI or rendering APIs."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / 'tools/tb321fu-check27'

SOURCE = r"""
#include <assert.h>
#include <stdio.h>
#define CHECK27_DRAG_TIMING 1
#include "Check27DragTiming.h"

static Check27GestureStats s;
static G184Stroke d;

static void move(unsigned ms, unsigned fault) {
    double entry = 32. + ms / 1000., up = 700. + ms / 1000.;
    double stamps[] = {up - .001, s.lastTouch, s.lastTouch - .001, NAN, up + .001, 699.};
    unsigned valid = d.valid;
    G184Move(&d, &s, entry, up, stamps[fault]);
    assert(d.valid == valid + !fault && !s.stopped);
}

static void settle(unsigned token, unsigned order, double shown, double now) {
    static const char *orders[] = {"sgp", "spg", "gsp", "gps", "psg", "pgs"};
    double encoded = s.selectedCA + .001;
    for (const char *p = orders[order]; *p; ++p) {
        if (*p == 's') G81Submit(&s, token, true, now);
        if (*p == 'g') G81Completed(&s, token, true, now);
        if (*p == 'p') G81Presented(&s, token, shown, encoded, shown + .0005, now);
    }
    assert(!s.pending && s.paired == token);
}

int main(void) {
    unsigned cases = 0, errors = 0;
    for (unsigned order = 0; order < 6; ++order)
    for (unsigned fault = 1; fault <= 5; ++fault)
    for (unsigned mask = 0; mask < 16; ++mask) {
        s = (Check27GestureStats){0};
        d = (G184Stroke){0};
        assert(G81Start(&s, 32., 700.));
        assert(G184Begin(&d, &s, 32.110, 700.110, 700.109));
        move(120, 0); // A in flight, B waiting, possible replacement B2.
        assert(G184Next(&d, &s, 32.120) == 1);
        if (mask & 1) move(124, fault);
        move(128, 0);
        if (mask & 2) move(129, fault);
        if (mask & 4) move(130, 0);
        if (mask & 8) move(131, fault);
        assert(!G184Next(&d, &s, 32.132));
        settle(1, order, 32.124, 32.133);
        assert(G184Next(&d, &s, 32.133) == 2);
        settle(2, order, 32.136, 32.137);
        move(138, 0); // C is still in flight when the finger lifts.
        assert(G184Next(&d, &s, 32.138) == 3);
        G184End(&d, 32.144);
        settle(3, order, 32.188, 32.190);
        G81Finish(&s, false, 32.191);
        assert(!d.queuedEntry && d.replaced == !!(mask & 4));
        assert(d.valid == s.accepted + d.replaced && s.paired == 3);
        G184Summary all = G184Summarize(&s, G184Gap);
        G184Summary dense = G184Summarize(&s, G184DenseGap);
        assert(all.n == 2 && all.p50 == 12000 && all.max == 52000 && all.over50 == 1);
        // The boundary is the window arrival of B (128 ms) or B2 (130 ms),
        // not the receipt which finally allowed its selection at 133 ms.
        bool left = (mask & 1) || ((mask & 2) && (mask & 4));
        bool right = (mask & 8) || ((mask & 2) && !(mask & 4));
        errors += s.samples[1].sparse != left || s.samples[2].sparse != right ||
            dense.n != 2u - left - right || dense.over20 != !right || dense.over50 != !right ||
            dense.max != (!right ? 52000u : !left ? 12000u : 0u);
        if (order == 0 && fault == 1 && mask == 2)
            printf("example: all=%u dense=%u maxUs=%u over50=%u\n",
                   all.n, dense.n, dense.max, dense.over50);
        ++cases;
    }
    printf("cases=%u errors=%u\n", cases, errors);
}
"""


class DragContinuity(unittest.TestCase):
    def test_rejected_move_on_either_side_of_the_selected_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=tmp+'/mod')
            env.pop('SDKROOT', None)
            cc = (['xcrun', '--sdk', 'macosx', 'clang'] if sys.platform == 'darwin'
                  else shlex.split(env.get('CC', 'cc')))
            exe = Path(tmp)/'continuity'
            subprocess.run([*cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-I', APP, '-x', 'c', '-', '-lm', '-o', exe], input=SOURCE,
                           cwd=tmp, env=env, text=True, timeout=20, check=True)
            result = subprocess.check_output([exe], cwd=tmp, env=env, text=True, timeout=5)
            self.assertEqual(result.splitlines(), [
                'example: all=2 dense=1 maxUs=12000 over50=0', 'cases=480 errors=0'])


if __name__ == '__main__':
    unittest.main()
