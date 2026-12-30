# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay two independent sample windows. No player, display or media required."""
from collections import namedtuple
from itertools import product
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

HEADER = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
Tick = namedtuple("Tick", "wall media ready playing waiting pending", defaults=(True, True, False, False))
State = namedtuple("State", "result ticks gaps50 waits mask ready playing waiting invalid "
                            "first_ready first_playing longest first_media second_media last_wall last_media")


def reference(trace):
    """Recompute each observation from its valid prefix, including both earliest requests."""
    accepted = []
    invalid = False
    for tick in trace:
        if not (0 <= tick.wall < 6 and 0 <= tick.media <= 1) or (accepted and (
                tick.wall < accepted[-1].wall or tick.media < accepted[-1].media)):
            invalid = True
        if not invalid:
            accepted.append(tick)
        last = accepted[-1] if accepted else Tick(0, 0, False, False)
        gaps = [b.wall - a.wall for a, b in zip(accepted, accepted[1:])]
        ready = next((t.wall for t in accepted if t.ready), None)
        playing = next((t.wall for t in accepted if t.playing and not t.waiting), None)
        waits = sum(t.waiting and (i == 0 or not accepted[i-1].waiting) for i, t in enumerate(accepted))
        requests = {}
        for i, t in enumerate(accepted):
            if t.ready and t.playing and not (t.waiting or t.pending):
                for bit, (lo, hi) in enumerate(((.10, .45), (.55, .93)), 1):
                    if lo <= t.media < hi:
                        requests.setdefault(bit, i)
        result = next((bit for bit, i in requests.items() if i == len(accepted)-1), 0)
        yield State(-1 if invalid else result, len(accepted),
                    sum(math.floor(dt*1e9 + .5) >= 50_000_000 for dt in gaps),
                    waits, sum(requests), ready is not None, playing is not None, last.waiting, invalid,
                    ready or 0, playing or 0, max(gaps, default=0),
                    *(accepted[requests[k]].media if k in requests else 0 for k in (1, 2)),
                    last.wall, last.media)


def traces():
    yield "wait", [Tick(0, 0, True, False, True), Tick(.1, .1, True, False, True),
                   Tick(.15, .1, pending=True), Tick(.199999999, .1), Tick(.250000001, .2, waiting=True),
                   Tick(.3, .45, waiting=True), Tick(.4, .6), Tick(.4, .6)]
    yield "missed", [Tick(.1, .10, pending=True), Tick(.45, .45), Tick(.55, .55), Tick(.7, .7)]
    yield "held", [Tick(.11, .11), Tick(.2, .2), Tick(.55, .55, pending=True),
                   Tick(.92, .92, pending=True), Tick(.93, .93), Tick(1, 1)]
    yield "late", [Tick(0, 0), Tick(math.nextafter(6., 0.), .1), Tick(6, .6), Tick(6.01, .9)]
    yield "wall_back", [Tick(.1, .1), Tick(.09, .2), Tick(.8, .7)]
    yield "media_back", [Tick(.1, .1), Tick(.6, .55), Tick(.7, .2), Tick(.8, .8)]
    for start in (.10, .55):
        for flags in product((False, True), repeat=4):
            yield (start, flags), [Tick(.8, start, *flags), Tick(.9, start), Tick(1, start + .02)]
    for edge in (.10, .45, .55, .93):
        for x in (math.nextafter(edge, 0.), edge, math.nextafter(edge, 1.)):
            yield ("edge", x), [Tick(1, x)]
    for value in (math.nan, math.inf, -math.inf, -.001, 6.01):
        yield ("wall", value), [Tick(value, .1), Tick(.8, .8)]
        yield ("media", value), [Tick(.2, value), Tick(.8, .8)]
    yield "past_end", [Tick(1, math.nextafter(1., 2.)), Tick(2, 1)]
    for hz in (60, 120, 165):
        yield hz, [Tick(i/hz, (i*30//hz)/30) for i in range(hz+1)]


class ClockRules(unittest.TestCase):
    def test_wait_entries_and_poll_boundaries(self):
        rows = list(reference(dict(traces())["wait"]))
        self.assertEqual([r.waits for r in rows], [1, 1, 1, 1, 2, 2, 2, 2])
        self.assertEqual([r.gaps50 for r in rows], [0, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual([r.result for r in rows], [0, 0, 0, 1, 0, 0, 2, 0])
        last = rows[-1]
        self.assertTrue(last.ready and last.playing)
        self.assertEqual((last.first_ready, last.first_playing), (0., .15))
        self.assertAlmostEqual(last.longest, .1, places=12)
        self.assertEqual((last.mask, last.first_media, last.second_media), (3, .1, .6))

    def test_request_numbers_survive_a_missed_window(self):
        cases = dict(traces())
        missed = list(reference(cases["missed"]))
        self.assertEqual([r.result for r in missed], [0, 0, 2, 0])
        self.assertEqual((missed[-1].mask, missed[-1].first_media, missed[-1].second_media), (2, 0, .55))
        self.assertEqual([r.result for r in reference(cases["held"])], [1, 0, 0, 0, 0, 0])
        for hz in (60, 120, 165):
            rows = list(reference(cases[hz]))
            self.assertEqual([r.result for r in rows if r.result], [1, 2])
            self.assertEqual((rows[-1].ticks, rows[-1].mask, rows[-1].gaps50), (hz+1, 3, 0))

    def test_exact_edges_and_request_gates(self):
        for edge, before, at in ((.10, 0, 1), (.45, 1, 0), (.55, 0, 2), (.93, 2, 0)):
            for media, expected in ((math.nextafter(edge, 0.), before), (edge, at),
                                    (math.nextafter(edge, 1.), at)):
                self.assertEqual(next(reference([Tick(1, media)])).result, expected)
        for flags in product((False, True), repeat=4):
            for x, bit in ((.10, 1), (.55, 2)):
                rows = [Tick(1, x, *flags), Tick(2, x), Tick(3, x)]
                expected = [bit, 0, 0] if flags == (True, True, False, False) else [0, bit, 0]
                self.assertEqual([r.result for r in reference(rows)], expected)
        for bad in (math.nan, math.inf, -math.inf, -.001, 6.01):
            for t in (Tick(bad, .1), Tick(.2, bad)):
                self.assertEqual([r.result for r in reference([t, Tick(1, .55)])], [-1, -1])

    def test_sticky_invalid_preserves_earlier_observations(self):
        cases = dict(traces())
        for name, expected in (("late", [0, 1, -1, -1]), ("wall_back", [1, -1, -1]),
                               ("media_back", [1, 2, -1, -1]), ("past_end", [-1, -1])):
            rows = list(reference(cases[name]))
            self.assertEqual([r.result for r in rows], expected)
            self.assertEqual(rows[-1], rows[-2])
            self.assertTrue(rows[-1].invalid)


# Compile the real dependency-free header once. Use synthetic, round-trippable C
# constants for the endpoints, then compare every observable after every tick.
DRIVER = r"""
#include "PlayerClock128.h"
#include <assert.h>
#include <stdio.h>

static const struct {
    bool reset;
    double wall, media;
    bool ready, playing, waiting, pending;
} steps[] = {
    /* INPUT */
};

int main(void) {
    PlayerClock128 c = {.ticks = UINT_MAX};
    assert(playerTick128(NULL, 0, 0, false, false, false, false) == -1);
    assert(playerTick128(&c, 0, 0, true, true, false, false) == -1);
    assert(c.invalid && c.ticks == UINT_MAX);
    for (size_t i = 0; i < sizeof steps / sizeof steps[0]; ++i) {
        if (steps[i].reset) c = (PlayerClock128){0};
        int request = playerTick128(&c, steps[i].wall, steps[i].media, steps[i].ready,
                                    steps[i].playing, steps[i].waiting, steps[i].pending);
        printf("%d %u %u %u %u %d %d %d %d %.17g %.17g %.17g %.17g %.17g %.17g %.17g\n",
               request, c.ticks, c.gaps50, c.waits, c.requestMask, c.sawReady, c.sawPlaying,
               c.wasWaiting, c.invalid, c.firstReady, c.firstPlaying, c.longestGap,
               c.requestMedia[0], c.requestMedia[1], c.lastTick, c.lastMedia);
    }
    return 0;
}
"""


def literal(x):
    if math.isnan(x):
        return "NAN"
    if math.isinf(x):
        return "INFINITY" if x > 0 else "-INFINITY"
    return float(x).hex()


def fixture():
    inputs, expected = [], []
    for name, trace in traces():
        for i, (t, state) in enumerate(zip(trace, reference(trace))):
            items = [str(int(i == 0)), literal(t.wall), literal(t.media), *(str(int(b)) for b in t[2:])]
            inputs.append("{" + ", ".join(items) + "},")
            expected.append((name, i, state))
    return DRIVER.replace("/* INPUT */", "\n    ".join(inputs)), expected


class ClockNative(unittest.TestCase):
    def test_header_matches_every_prefix(self):
        source, expected = fixture()
        with tempfile.TemporaryDirectory() as temp:
            env = dict(os.environ, TMPDIR=temp, HOME=temp, CLANG_MODULE_CACHE_PATH=temp + "/cache")
            env.pop("SDKROOT", None)
            src, exe = Path(temp) / "ticks.c", Path(temp) / "ticks"
            src.write_text(source)
            cc = (["xcrun", "--sdk", "macosx", "clang"] if sys.platform == "darwin"
                  else shlex.split(env.get("CC", "cc")))
            subprocess.run([*cc, "-Wall", "-Wextra", "-Werror", "-O1", "-std=c11", "-I", HEADER,
                            src, "-lm", "-o", exe], check=True, timeout=20, env=env, cwd=temp)
            output = subprocess.check_output([exe], text=True, timeout=4, env=env, cwd=temp)
        rows = output.splitlines()
        self.assertEqual(len(rows), len(expected))
        for (name, index, state), row in zip(expected, rows):
            with self.subTest(trace=name, tick=index):
                self.assertEqual(State(*map(float, row.split())), state)


if __name__ == "__main__":
    unittest.main()
