# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Source contracts and synthetic traces. No SDK, UI, media or device required."""
from itertools import permutations
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / 'tools' / 'tb321fu-check27'
UI = (ROOT / 'Check27Delivery.m').read_text()


def section(start, stop):
    i = UI.index(start)
    return UI[i:UI.index(stop, i + len(start))]


class DeliveryHistory(unittest.TestCase):
    def ordered(self, source, *events):
        for event in events:
            self.assertIn(event, source)
        indices = [source.index(event) for event in events]
        self.assertEqual(indices, sorted(indices))

    @unittest.skipUnless(shutil.which('clang'), 'requires host clang')
    def test_real_policy_at_cutoff(self):
        # Extract the same C implementation the view uses, without any frameworks.
        unit = r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
''' + section('// HD97_POLICY_BEGIN', '// HD97_POLICY_END') + r'''
int main(void) {
    D97Policy init = {0};
    const uint64_t start = 5000, end = start + D97ObserveNS;
    assert(D97Start(&init, 1) && D97Submitted(&init, start));
    for (int skew = -1; skew <= 1; ++skew) {
        for (int state = 0; state < 4; ++state) {
            bool rendering = state & 1, ready = state & 2;
            D97Policy p = init;
            assert(D97Step(&p,end+skew,rendering,ready,1) == (skew < 0 ? D97Wait : D97End));
            assert(p.sampled == (skew < 0));
            assert(p.sawRendering == (skew < 0 && rendering));
            assert(p.sawReady == (skew < 0 && ready));
            assert(p.readyObserved == ((skew < 0 && state == 3) ? end-1 : 0));
            assert(!p.requested);
            p = init;
            assert(D97Step(&p,start,rendering,ready,1) == D97Wait);
            assert(D97Step(&p,end,true,true,1) == D97End);
            assert(p.sampled && p.sawRendering == rendering && p.sawReady == ready);
            assert(!p.requested);
        }
        D97Policy p = init;
        const uint64_t stable = end+skew-D97StableNS;
        assert(D97Step(&p,stable,true,true,7) == D97Wait);
        assert(D97Step(&p,end+skew,true,true,7) == (skew < 0 ? D97Read : D97End));
        assert(p.requested == (skew < 0));
    }
    assert(D97Step(&init,start,true,true,1) == D97Wait);
    assert(D97Step(&init,start+D97StableNS,true,true,1) == D97Read);
    for (int state = 0; state < 8; ++state) {
        D97Policy p = init;
        assert(D97Step(&p,end,state & 1,state & 2,(state & 4) ? 1 : 2)
               == (state == 7 ? D97End : D97Changed));
        assert(p.requested && p.readyObserved == start);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / 'limits.c'
            src.write_text(unit)
            env = dict(os.environ, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+'/cache')
            env.pop('SDKROOT', None)
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror',src,'-o','limits'],
                           env=env, cwd=td, check=True, timeout=20)
            subprocess.run([Path(td)/'limits'], env=env, cwd=td, check=True, timeout=5)

    def test_closed_window_retains_only_earlier_signals(self):
        step = section('static D97Decision D97Step', '// HD97_POLICY_END')
        self.ordered(step, 'now < p->submitted', 'const bool inWindow = now-p->submitted < D97ObserveNS;',
                     'if (inWindow) {', 'p->sampled = true;', 'p->sawRendering |= rendering;',
                     'p->sawReady |= ready;', 'if (p->requested) return D97Changed;',
                     'if (!inWindow) return D97End;', 'p->readyObserved = now;', 'return D97Read;')
        inside = step.split('if (inWindow) {', 1)[1].split('}', 1)[0]
        for outcome in ('sampled', 'sawRendering', 'sawReady'):
            self.assertEqual(inside.count('p->' + outcome), 1)
            self.assertEqual(step.count('p->' + outcome), 1)
        self.assertEqual(UI.count('_policy.sampled ? D97Yes('), 2)
        self.assertIn('首次同时满足', UI)
        length = int(re.search(r'D97ObserveNS = (\d+)', UI)[1])
        self.assertEqual(length, 1_500_000_000)

        # Truth table for the half-open observation window after submission.
        def observed(*samples):
            seen = [(a, b) for t, a, b in samples if 0 <= t < length]
            if not seen:
                return None, None, None
            return any(a for a, _ in seen), any(b for _, b in seen), any(a and b for a, b in seen)

        self.assertEqual(observed((length - 1, 1, 1)), (True, True, True))
        self.assertEqual(observed((0, 1, 0), (1, 0, 1)), (True, True, False))
        for t in (length, length + 1, length + 110_000_000):
            self.assertEqual(observed((t, 1, 1)), (None, None, None))
            self.assertEqual(observed((0, 0, 0), (t, 1, 1)), (False, False, False))

    def test_archive_only_after_drain_and_no_replay(self):
        finish = section('- (void)finish:', '- (void)cancel:')
        self.ordered(finish, '_job = nil', '[_layer removeFromSuperlayer]', '_savedIndex = savedCount;',
                     'recordWithAnswer:@"目视未确认"', 'drainingTicket = YES;', '[job clear]',
                     'dispatch_group_notify(drained,dispatch_get_main_queue()',
                     'if (activeTicket != job) return;', 'if (savedCount < 2) savedRoutes[savedCount++] = summary;',
                     'drainingTicket = NO;', 'activeTicket = nil;', '[keyPage controls]')
        self.assertIn('static NSString *savedRoutes[2];', UI)
        self.assertIn('line.length <= 768', UI)
        self.assertEqual(UI.count('savedCount++'), 1)
        controls = section('- (void)controls {', '- (void)viewDidLoad')
        self.assertIn('!_job && !_finishedStatus && usedRoutes', controls)
        self.assertIn('activeTicket ? (drainingTicket ?', controls)
        self.assertIn('savedCount == 2', controls)
        self.assertIn('savedRoutes[0],savedRoutes[1]', controls)
        self.assertIn('两路均已用过', controls)
        self.assertIn('建议先 B 后 A', UI)
        self.assertNotIn('_canAnswer =', controls)
        self.assertNotIn('[self begin:', UI)
        self.assertEqual(UI.count(' enqueueSampleBuffer:'), 1)
        self.assertEqual(UI.count(' copyDisplayedPixelBuffer]'), 1)

    def test_answer_is_page_bound_once_only(self):
        self.assertEqual(UI.count('_canAnswer = observe && first && _policy.submitted;'), 1)
        answer = section('- (void)answer:', '- (void)stopTap:')
        self.ordered(answer, '!_canAnswer || activeTicket', '_savedIndex >= 2', '_savedIndex + 1 != savedCount',
                     '![self foreground]', 'self.view.window != _window', '_window.windowScene != _scene',
                     '!D97Visible(button,_window)', '_canAnswer = NO', 'savedRoutes[_savedIndex] =')
        self.assertIn('_canAnswer = NO', section('- (void)inactive {', '- (void)lost:'))
        self.assertIn('inactive]; self.window = nil;', UI)
        self.assertIn('_canAnswer ? @"目视未确认" : _answer.text', section('- (void)begin:', '- (void)answer:'))
        self.assertNotIn('NSUserDefaults', UI)
        self.assertNotIn('writeTo', UI)

    def test_button_masks_before_and_after_new_scene(self):
        self.assertIn('if (usedRoutes & bit) return;', UI)
        self.assertEqual(UI.count('usedRoutes |= bit;'), 1)
        self.assertNotRegex(UI, r'\busedRoutes\s*=(?!=)')
        masks = dict(re.findall(r'_(direct|decoded)\.enabled = !activeTicket && !\(usedRoutes & (\d+)\);', UI))
        self.assertEqual(masks, {'direct': '1', 'decoded': '2'})

        def selectable(mask, busy):
            return {key for key, bit in masks.items() if not busy and not mask & int(bit)}

        for first, second in permutations(masks):
            used = 0
            self.assertEqual(selectable(used, False), {first, second})
            used |= int(masks[first])
            self.assertEqual(selectable(used, True), set())   # New window during cleanup.
            self.assertEqual(selectable(used, False), {second})
            used |= int(masks[second])
            self.assertEqual(selectable(used, True), set())
            self.assertEqual(selectable(used, False), set())  # Never auto-rearm in this process.


if __name__ == '__main__':
    unittest.main()
