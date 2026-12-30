# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the production digitizer completion policy without IOKit or a device."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / "package"
SOURCE = r"""
#include "Tb321fuIpados27Hid.h"
#include <assert.h>
using namespace tb321fu_hid27;

int main() {
    Delivery stats = {0,0,0,0,0,0,noRetry};
    uint32_t seq = 0, out[8] = {};
    volatile uint32_t edge[4] = {1, 30, 7, 0};
    int prev[10] = {-1,-1,-1,-1,-1,-1,-1,-1,-1,-1};
    int px[10] = {}, py[10] = {};
    int ids[10] = {3, 9}, xs[10] = {450, 770}, ys[10] = {32152, 32153};
    auto submit = [&](uint32_t frame, bool ok, unsigned down, unsigned slots, bool retry=false) {
        stats.complete(ok, retry, frame, seq, prev, px, py, ids, xs, ys, down, slots);
        stats.snapshot(out, edge);
    };
    assert(stats.takeRetry() == noRetry);
    stats.snapshot(nullptr, edge);
    submit(2, false, 2, 2);
    assert(seq == 0 && prev[0] == -1 && stats.takeRetry() == noRetry);
    assert(out[0] == 0 && out[1] == 1 && !out[2] && !out[3] && !out[4] && !out[7]);
    submit(4, true, 2, 2);
    assert(seq == 4 && prev[0] == 3 && prev[1] == 9 && px[1] == 770 && py[0] == 32152);
    assert(out[0] == 1 && out[1] == 1 && !out[2] && out[3] == 1 && out[4] == 2);
    assert(out[5] == 1 && out[6] == 7 && out[7] == 1);

    // Repacking and moving into the bottom band must not count new starts.
    ids[0] = 9; ids[1] = 3; ys[0] = 32767; ys[1] = 32767;
    submit(6, true, 2, 2);
    assert(out[7] == 1 && out[3] == 2 && prev[1] == 3);
    xs[0] = 999;
    submit(8, false, 1, 2);
    assert(seq == 6 && prev[1] == 3 && px[0] == 450 && !out[2]);
    assert(stats.takeRetry() == noRetry);
    submit(10, true, 1, 2);
    assert(seq == 10 && prev[1] == -1 && px[0] == 999 && out[2] == 1);

    submit(12, false, 0, 1);
    assert(seq == 10 && prev[0] == 9 && out[2] == 1);
    uint32_t ticket = stats.takeRetry();
    assert(ticket == 12 && stats.takeRetry() == noRetry);
    assert(!stats.matchesRetry(ticket, 14, 0) && !stats.matchesRetry(ticket, 12, 1));
    assert(stats.matchesRetry(ticket, 12, 0));
    submit(ticket, true, 0, 1, true);
    assert(seq == 12 && prev[0] == -1 && out[2] == 2 && out[0] == 4 && out[1] == 3);
    assert(stats.takeRetry() == noRetry);

    // A later frame cancels a pending retry. Rollover remains a valid ticket.
    submit(14, true, 1, 1);
    assert(out[7] == 2);
    submit(16, false, 0, 1);
    submit(18, true, 2, 2);
    assert(stats.takeRetry() == noRetry && out[7] == 3);
    submit(0, false, 0, 2);
    assert(stats.takeRetry() == 0);
    submit(0, false, 0, 2, true);
    assert(stats.takeRetry() == noRetry && seq == 18 && out[2] == 2);
    submit(2, true, 0, 2);
    assert(out[0] == 7 && out[1] == 6 && out[2] == 4 && out[3] == 3 && out[4] == 2);
}
"""


class DigitizerTests(unittest.TestCase):
    def test_delivery(self):
        env = os.environ.copy()
        env.pop("SDKROOT", None)
        with tempfile.TemporaryDirectory() as workdir:
            exe = Path(workdir) / "digitizer"
            subprocess.run(
                [env.get("CXX", "clang++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                 "-I", str(PACKAGE), "-x", "c++", "-", "-o", str(exe)],
                input=SOURCE, text=True, check=True, env=env,
            )
            subprocess.run([str(exe)], check=True, env=env, cwd=workdir)


if __name__ == "__main__":
    unittest.main()
