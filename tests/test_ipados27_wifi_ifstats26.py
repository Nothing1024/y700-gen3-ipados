#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the generated en0 input progress check with mock ifnet counters."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
GENERATED = ((ROOT.parent / 'refs/UniXNU/out/tb321fu/ipados-27.0.1-24A446' if (ROOT.parent / 'refs/UniXNU/out/tb321fu/ipados-27.0.1-24A446').is_dir() else ROOT.parent / 'refs-ipados27/UniXNU/out/tb321fu/ipados-27.0.1-24A446')
             / 'tb321fu_ipados27/tree/build/tb321fu-wifi/WifiNet.cpp')
PATCH = runpy.run_path(str(ROOT / 'scripts/tb321fu_ipados27_wifi.py'))['patch_ifstats']

READ = '  struct ifnet_stats_param stats; memset(&stats, 0, sizeof stats); ifnet_stat(gIf, &stats);'
GUARDED = '  struct ifnet_stats_param stats{};\n  if (ifnet_stat(gIf, &stats)) return;'
COMPARE = '  const bool moving = stats.packets_in != lastIn, offered = gRxFrames != lastFrames;'

PREAMBLE = r"""
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>

static struct { unsigned count, kicks, cleared, longest; bool kicked; } gStall;
static uint32_t gRxFrames;
static int gIf;
static unsigned logs;
static void mock_log(int, const char *, ...) { ++logs; }
#define log mock_log

struct ifnet_stats_param { uint64_t packets_in; };
static int readError;
static uint64_t packets;
static int ifnet_stat(int, ifnet_stats_param *out) {
    // On failure the output can be untouched or partially filled.
    if (readError != EIO) out->packets_in = packets;
    return readError;
}
"""

CASES = r"""
static void sample(uint32_t offered, uint64_t received, int error = 0) {
    gRxFrames = offered;
    packets = received;
    readError = error;
    check_input();
}
int main() {
    sample(0, 0);
    sample(1, 0, EIO);
    sample(2, 0, EIO);
    assert(!gStall.count && !gStall.longest);
    sample(2, 2);
    assert(!logs);

    // Real stall, then a gap. A bad output must neither invent progress
    // nor advance the previous successful sample's offered counter.
    sample(3, 2);
    assert(gStall.count == 1 && gStall.longest == 1);
    gStall.kicked = true;
    sample(4, UINT64_MAX, EAGAIN);
    sample(4, 0, EIO);
    assert(gStall.kicked && !gStall.cleared && !logs);
    sample(4, 2);
    assert(gStall.count == 1 && gStall.longest == 2);
    sample(4, 4);
    assert(!gStall.kicked && gStall.cleared == 1 && logs == 1);
    sample(4, 4);
    assert(gStall.count == 1 && !gStall.kicked);
    sample(5, 4);
    assert(gStall.count == 2 && gStall.longest == 2);
}
"""


class WifiIfstats26(unittest.TestCase):
    def test_only_progress_read_is_guarded(self):
        # The traffic logger has an identical read but a different consumer.
        block = READ + '\n' + COMPARE
        self.assertEqual(PATCH(READ + '\n' + block), READ + '\n' + GUARDED + '\n' + COMPARE)
        for invalid in (READ, block + '\n' + block):
            with self.assertRaises(ValueError):
                PATCH(invalid)

    @unittest.skipUnless(GENERATED.is_file(), 'requires the staged 24A446 WifiNet.cpp')
    def test_generated_callback_across_failed_reads(self):
        source = GENERATED.read_text()
        start = source.index('void check_input() {')
        callback = source[start:source.index('\n}', start) + 2]
        # Accept both a pre-build tree and a regenerated tree. Exercise the
        # production transform and compile the actual callback in either case.
        result = PATCH(callback.replace(GUARDED, READ))
        if GUARDED in callback:
            self.assertEqual(result, callback)
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory(prefix='tb-wifi-ifstats-') as temp:
            work = Path(temp)
            (work / 'replay.cpp').write_text(PREAMBLE + result + CASES)
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            'replay.cpp', '-o', 'replay'], cwd=work, env=env, check=True)
            subprocess.run(['./replay'], cwd=work, env=env, check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
