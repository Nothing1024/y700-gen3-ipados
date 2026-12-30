#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the actual v10 main and header with no decoder, media, clock or QoS calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "tools" / "tb321fu-swdecode27"
STUBS = r'''
#define _DARWIN_C_SOURCE
#include <pthread.h>
#include <pthread/qos.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define TB_SWDECODE_PIXEL_QOS112 1
#define TB_SWDECODE_ASSET_PIXELS111 1
#define TB_SWDECODE_PIXELS110 1
#define TB_SWDECODE_HD 1
#define TB_SWDECODE_PROGRESS 1
#define TB_SWDECODE_PARTS 1
#define TB_SWDECODE_NEON 1
#define TB_SWDECODE_EARLY_ASSET 1
#define TARGET_OS_IOS 0
#define USER TB_SWDECODE_PIXEL_USER112
static int original, offset, current, relative, reads, writes, clocks, cores, clips, closed;
static const char *fault, *terminal;
static bool asset;
static char wire[180];
#define IS(name) (!strcmp(fault, #name))
#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "%s:%d %s\n", fault, __LINE__, #x); exit(1); } } while (0)
#define pthread_self() ((pthread_t)(uintptr_t)1)
#define pthread_get_qos_class_np fake_get
#define pthread_set_qos_class_self_np fake_set
#define pthread_cpu_number_np fake_core
#define clock_gettime fake_time
#define clock_gettime_nsec_np(id) (IS(no_start) ? 0ULL : 1000000000ULL + clips * 1000000ULL)
#define alarm(n) ((void)0)

static int fake_get(pthread_t self, qos_class_t *q, int *p) {
    REQUIRE(asset && self == pthread_self());
    *q = (qos_class_t)current;
    *p = relative;
    ++reads;
    if ((reads == 2 && IS(wrong_class)) || (reads == 3 && IS(end_class))) *q = QOS_CLASS_BACKGROUND;
    if ((reads == 2 && IS(wrong_rel)) || (reads == 3 && IS(end_rel)) || (reads == 4 && IS(restore_rel))) ++*p;
    return (reads == 1 && IS(get)) || (reads == 2 && (IS(verify) || IS(verify_restore))) ||
           (reads == 3 && IS(end)) || (reads == 4 && IS(restore_read));
}
#if USER
static int fake_set(qos_class_t q, int p) {
    REQUIRE(asset && reads && !terminal);
    if (++writes == 1) {
        REQUIRE((int)q == 25 && p == 0);
        if (IS(set)) return 1;
    } else {
        REQUIRE((int)q == (original ? original : 9) && p == offset);
        if ((writes == 2 && (IS(restore_once) || IS(verify_restore))) || IS(restore_always)) return 1;
    }
    current = (int)q;
    relative = p;
    return 0;
}
#endif
static int fake_core(size_t *cpu) {
    static const size_t ids[] = {0, 7, 8, 3};
    REQUIRE(cores < 4);
    *cpu = ids[cores++];
    return cores == 4;  // valid-looking output but query failed
}
static int fake_time(clockid_t id, struct timespec *t) {
    REQUIRE(id == CLOCK_THREAD_CPUTIME_ID && clocks < 4);
    static const long ns[] = {10000, 19999, 20001, 20001};
    *t = (struct timespec){1, ns[clocks++]};
    if (clocks == 2) {
        if (IS(back)) t->tv_nsec = 9999;
        if (IS(excess)) t->tv_nsec = 1101000;
        if (IS(limit)) *t = (struct timespec){41, 10000};
        if (IS(negative)) t->tv_sec = -1;
        if (IS(nsec)) t->tv_nsec = 1000000000;
        if (IS(overflow)) t->tv_sec = INT64_MAX;
    }
    return (IS(no_begin) && clocks == 1) || (IS(no_end) && clocks == 2);
}
#include "PixelQos112.h"

struct Gate { int t; };
struct Result { uint64_t start, last_ns; unsigned us; const char *stage; };
enum { BudgetMs = 1500 };
static const uint64_t stream_start_ns = 1000000000;
#define stream_open() true
#define stream_close() (++closed)
#define now_ms() (IS(expire) && reads >= (USER ? 4 : 3) ? 2500u : 1000u)
#define step(s, ...) (!(IS(done) && !strcmp(s,"done")))
#define av_log_set_level(level) ((void)0)
#define av_version_info() "9.0.2"
#define avcodec_license() "LGPL version 2.1 or later"
#define neon_only() true
#define early_asset(g,end) (IS(asset_fail) ? "asset_error" : (asset = true, (const char *)0))
#define check(g,end) (IS(hot) ? "thermal" : IS(pause) && clips ? "timeout" : NULL)
#define tick110(r) ((r)->last_ns = (r)->start + 1000000, !IS(no_tick))
static const char *decode(unsigned i, struct Gate *g, uint64_t end, struct Result *r) {
    REQUIRE(asset && reads == 2 && i == (unsigned)clips && g && end == 2500);
    REQUIRE(clocks == 2*clips+1 && cores == clocks);
    REQUIRE(current == (USER ? 25 : original) && relative == (USER ? 0 : offset));
    ++clips;
    r->stage = IS(bad_frame) ? "rgba" : "ok";
    return IS(transport) ? "transport" : NULL;
}
static bool report(struct Gate g, const char *s, const struct Result *results, const struct SWRun112 *run) {
    REQUIRE(!g.t && results && !terminal && !run->changed && !run->confirmed);
    REQUIRE(current == (writes && !original ? 9 : original) && relative == offset);
    terminal = s;
    int n = emit112(wire, sizeof wire, run);
    REQUIRE(n > 0 && (size_t)n < sizeof wire);
    return true;
}
#define main diagnostic
'''

REPLAY = r'''
#undef main
int main(void) {
    char *argv[] = {"worker", "--host-test", NULL};
    char scenario[40];
    while (scanf("%39s%d%d", scenario, &original, &offset) == 3) {
        fault = scenario;
        current = original;
        relative = offset;
        reads = writes = clocks = cores = clips = closed = 0;
        asset = false;
        terminal = NULL;
        int rc = diagnostic(2, argv);
        REQUIRE(closed == 1 && clocks == 2*clips && cores == clocks);
        printf("{\"rc\":%d,\"status\":\"%s\",\"clips\":%d,\"reads\":%d,\"writes\":%d,"
               "\"last\":[%d,%d]%s", rc, terminal ? terminal : "-", clips, reads, writes,
               current, relative, terminal ? wire : "}\n");
    }
    return 0;
}
'''


@unittest.skipUnless(sys.platform == "darwin", "Darwin pthread type declarations required")
class PixelQosSafety(unittest.TestCase):
    def replay(self, user, cases):
        source = (ROOT / "TbSwDecode27.c").read_text()
        entry = "int main(int argc, char **argv) {"
        self.assertEqual(source.count(entry), 1)
        code = STUBS + source[source.index(entry):] + REPLAY
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "qos112"
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            flags = []
            if env.get("TB_SW_QOS112_SANITIZE") == "1":
                flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
            subprocess.run(["/usr/bin/clang", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fno-modules", *flags, f"-DTB_SWDECODE_PIXEL_USER112={int(user)}",
                            "-I", str(ROOT), "-x", "c", "-", "-o", str(binary)],
                           input=code, text=True, check=True, env=env, cwd=tmp, timeout=30)
            # Fail before launching if any real scheduler, endpoint or clock call slipped in.
            symbols = subprocess.check_output(["/usr/bin/nm", "-u", binary], text=True, env=env, cwd=tmp)
            self.assertNotRegex(symbols, r"_(pthread_|clock_gettime|sched_|thread_policy|alarm\b)")
            rows = subprocess.check_output([binary], text=True, timeout=5, env=env, cwd=tmp,
                                           input="".join(f"{f} {q} {p}\n" for f, q, p in cases))
        self.assertEqual(len(rows.splitlines()), len(cases))
        return zip(cases, map(json.loads, rows.splitlines()))

    def check_mode(self, user):
        no_data = [-1, 0] + [-1]*8
        setup = "get wrong_class wrong_rel verify".split() + (["set"] if user else [])
        early = "no_start no_tick transport done end end_class end_rel".split()
        restore = "restore_once restore_always restore_read restore_rel verify_restore".split() if user else []
        missing = "back excess limit negative nsec overflow no_begin no_end".split()
        invalid = [(0, -1), (18, 0), (21, -16), (21, 1)]
        cases = [("normal", q, p) for q in (0, 9, 17, 21, 25, 33) for p in ((0, -15) if q else (0,))]
        cases += [("invalid", q, p) for q, p in invalid]
        cases += [(f, 17, -3) for f in setup + early + restore + missing +
                  ["asset_fail", "hot", "pause", "expire", "bad_frame"]]
        cases += [("transport", 0, 0), ("verify", 0, 0)]
        self.assertEqual(len(cases), 47 if user else 41)
        for (fault, q, p), row in self.replay(user, cases):
            with self.subTest(fault=fault, original=q, relative=p):
                no_start = fault in setup + ["invalid", "asset_fail"]
                changed = user and fault not in ("asset_fail", "invalid", "get", "set")
                after = 9 if changed and not q else q
                self.assertEqual(row["last"], [25, 0] if fault == "restore_always" else [after, p])
                writes = 3 if fault in ("restore_once", "restore_always", "verify_restore") else 2 if changed else int(fault == "set")
                self.assertEqual(row["writes"], writes)
                if fault in ("asset_fail", "get", "invalid", "set"):
                    self.assertEqual(row["reads"], int(fault != "asset_fail"))
                if fault in ("verify", "wrong_class", "wrong_rel", "verify_restore"):
                    self.assertEqual(row["reads"], 3 if user else 2)
                if fault in ("no_start", "no_tick", "transport", "done"):
                    self.assertEqual(row["reads"], 4 if user else 2)
                if fault in early + restore:
                    self.assertEqual(row["status"], "-")
                    self.assertEqual(row["rc"], 1)
                    self.assertNotIn("qos", row)
                    self.assertEqual(row["clips"], 0 if fault in ("no_start", "verify_restore") else
                                     1 if fault in ("no_tick", "transport", "done") else 2)
                    continue
                status = dict(asset_fail="asset_error", hot="thermal", pause="timeout",
                              expire="timeout", bad_frame="decode").get(fault, "qos_error" if no_start else "ok")
                self.assertEqual(row["status"], status)
                self.assertEqual(row["rc"], int(status != "ok"))
                if no_start or fault == "hot":
                    self.assertEqual(row["clips"], 0)
                    self.assertEqual(row["qos"], no_data)
                    continue
                self.assertEqual(row["reads"], 4 if user else 3)
                self.assertEqual(row["clips"], 1 if fault == "pause" else 2)
                self.assertEqual(row["qos"], [q, p, 25 if user else q, after,
                                 -1 if fault in missing else 9, 0, 7, -1 if fault == "pause" else 0, -1, -1])

    def test_keep(self):
        self.check_mode(False)

    def test_user(self):
        self.check_mode(True)


if __name__ == "__main__":
    unittest.main()
