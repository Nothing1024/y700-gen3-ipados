# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate optional first-frame evidence and the bounded no-sample pool control."""
import json
from pathlib import Path
import runpy
import shutil
import sys
import unittest

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / "test_ipados27_video25.py"))
BLACK = runpy.run_path(str(HERE / "test_ipados27_video_black25.py"))
SOFT = runpy.run_path(str(HERE / "test_ipados27_video_soft25.py"))
parse, evaluate, encode = BASE["parse"], BASE["evaluate"], BLACK["encode"]
FIXTURE = [1, 1, 0, 0, 1, 0, 1, 0]
GOOD = [0, 0, 0, 3, 0, False, 0, True, 0, 3]
BAD = [0, 0, -15595, 0, 0, True, 0, True, -6662, 0]


class FixtureProtocol(unittest.TestCase):
    def test_missing_and_valid(self):
        rows = BLACK["failures"]()
        prior = evaluate(parse(encode(rows)), BASE["counters"](4))
        self.assertNotIn("fixture", prior)
        self.assertNotIn("pool", prior)
        for words in (FIXTURE, [0]*8, [1, 0, 0, 1]*2, [1, 0, 0, 0]*2, [1, 1, 0, 0]*2):
            rows[-1]["fixture"] = words
            summary = evaluate(parse(encode(rows)), BASE["counters"](66))
            self.assertFalse(summary["ok"])
            self.assertEqual(summary["fixture"]["avcPassed"], words[1])
            self.assertEqual(summary["fixture"]["hevcMismatch"], words[6])
            self.assertNotIn("pool", summary)
        rows[-1]["pool"] = dict(jpeg420v=GOOD, avc420v=BAD, avcBGRA=GOOD, stop=None)
        summary = evaluate(parse(encode(rows)), BASE["counters"](66))
        self.assertEqual(summary["pool"]["avc420v"]["black"], -15595)
        self.assertEqual(summary["pool"]["avc420v"]["allocate"], -6662)
        self.assertEqual(summary["pool"]["avcBGRA"]["poolImage"], 3)
        self.assertEqual(summary["failed_clips"], prior["failed_clips"])
        for stop in ("thermal", "deadline", "snapshot", "timeout", "unavailable"):
            rows[-1]["pool"] = dict(jpeg420v=GOOD, avc420v=None, avcBGRA=None, stop=stop)
            self.assertEqual(parse(encode(rows)), rows)

    def test_invalid_snapshot_or_position(self):
        rows = BASE["rows"]()
        for words in (None, {}, [0]*7, [0]*9, [False]*8, [0.0]*8, [-1]*8,
                      [1, 1, 1, 0]*2, [0, 0, 0, 1]*2, [0]*4+[1, 2, 0, 0]):
            rows[-1]["fixture"] = words
            with self.assertRaises(ValueError):
                parse(encode(rows))
        for rows, i in ((BASE["rows"](), 1), (SOFT["comparison"](), 3)):
            rows[i]["fixture"] = FIXTURE
            with self.assertRaises(ValueError):
                parse(encode(rows))
        rows = BASE["rows"]()
        rows[-1]["pool"] = dict(jpeg420v=GOOD, avc420v=BAD, avcBGRA=GOOD, stop=None)
        with self.assertRaises(ValueError):
            parse(encode(rows))

    def test_invalid_trial_or_stop(self):
        rows = BASE["rows"]()
        rows[-1]["fixture"] = FIXTURE
        full = dict(jpeg420v=GOOD, avc420v=BAD, avcBGRA=GOOD, stop=None)
        for pool in (None, [], {}, dict(full, extra=False), dict(full, stop="bad"),
                     dict(full, stop="timeout"), dict(full, jpeg420v=None),
                     dict(full, avc420v=GOOD[:-1]), dict(full, avcBGRA="bad")):
            rows[-1]["pool"] = pool
            with self.assertRaises(ValueError):
                parse(encode(rows))
        for i, value in enumerate((-1, None, -15595, True, -12900, 1, -12900, 0, -6662, 4)):
            bad = GOOD.copy()
            bad[i] = value
            rows[-1]["pool"] = dict(full, jpeg420v=bad)
            with self.subTest(i=i), self.assertRaises(ValueError):
                parse(encode(rows))


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Apple frameworks")
class PoolControl(unittest.TestCase):
    def test_absent_short_hot_full_native_and_timeout(self):
        # Maximum-width counters in the four original lines. The worker uses
        # real publicly-created Mac sessions and receives no compressed samples.
        original = encode(BLACK["failures"]())
        harness = r"""
        #include <assert.h>
        #include <string.h>
        #include <stdint.h>
        #include <sys/sysctl.h>
        static int trial;
        static _Thread_local int controller;
        static int fixture(const char *name, void *out, size_t *sz, void *val, size_t len) {
            assert(!strcmp(name, "kern.tb321fu.vtfixture27") && *sz == 32 && !val && !len);
            const uint32_t words[] = {1,1,0,0,1,0,1,0};
            memcpy(out, words, *sz);
            if (trial == 1) *sz -= 4;
            return trial == 0 ? -1 : 0;
        }
        #define sysctlbyname fixture
        #define main standalone
        #include "TbVideo27.c"
        #undef main
        #undef sysctlbyname
        static const char *gate_check(struct Gate *g) {
            if (!controller && trial == 5) { usleep(650000); return "deadline"; }
            return tb_video_clock() >= g->until ? "deadline" : NULL;
        }
        int main(void) {
            controller = 1;
            const char initial[] = REPLACE_DATA;
            for (trial = 0; trial <= 5; ++trial) {
                struct Report r = {.lines = 4, .size = sizeof initial - 1};
                memcpy(r.data, initial, r.size);
                if (trial == 3) {
                    const size_t pad = sizeof r.data - r.size - 48;
                    memmove(r.data + pad, r.data, r.size);
                    memset(r.data, ' ', pad);
                    r.size += pad;
                }
                uint64_t start = tb_video_clock();
                struct Gate g = {.check=gate_check, .until=start+(trial == 5 ? 200000000ull : 1500000000ull)};
                if (trial == 2 || trial == 3) g.stop = "thermal";
                fixture_and_pools(&r, &g, start);
                assert(r.size <= sizeof r.data && r.lines == 4);
                assert(fwrite(r.data, 1, r.size, stdout) == r.size);
            }
        }
        """.replace("REPLACE_DATA", json.dumps(original.decode()))
        raw = BASE["TimedVideo"].compile_harness(harness)
        lines = raw.splitlines(keepends=True)
        self.assertEqual(len(lines), 24)
        for i in range(6):
            data = b"".join(lines[4*i:4*i+4])
            self.assertLessEqual(len(data), 4096)
            rows = parse(data)
            if i < 2:
                self.assertEqual(data, original)
                continue
            self.assertEqual(rows[-1]["fixture"], FIXTURE)
            if i == 3:
                self.assertNotIn("pool", rows[-1])
            elif i in (2, 5):
                self.assertEqual(rows[-1]["pool"]["stop"], "thermal" if i == 2 else "timeout")
            else:
                pool = evaluate(rows, BASE["counters"](4))["pool"]
                self.assertIsNone(pool["stop"])
                for name in BASE["VIDEO"]["POOL_TRIALS"]:
                    item = pool[name]
                    self.assertEqual((item["format"], item["create"], item["black"], item["allocate"]),
                                     (0, 0, 0, 0))
                    self.assertIn(item["blackImage"], (2, 3))
                    self.assertIn(item["poolImage"], (2, 3))


if __name__ == "__main__":
    unittest.main()
