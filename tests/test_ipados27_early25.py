# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the actual early27 producer and sysctl handler in a host process."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

PACKAGE = Path(__file__).resolve().parents[1] / "package"
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
PROGRESS = (PACKAGE / "Tb321fuIpados27Progress.c").read_text()
DIAG = (PACKAGE / "Tb321fuDiagSysctl.cpp").read_text()

SAMPLER = r"""
#include "Tb321fuLoad27.h"
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
volatile uint32_t tb321fu_autoreset_deadline_sec = 95, tb321fu_autoreset_elapsed_sec = 30;
static uint32_t sample[64];
static struct { uint32_t extra[6]; } observed;
static void tb321fu_ramoops_append(const char *s) { (void)s; }
static void tb321fu_ipados27_wifi_stats(uint32_t *p) { memset(p, 0, 16 * sizeof(*p)); }
static void tb321fu_ipados27_beacon_stats(uint32_t *p) { memset(p, 0, 4 * sizeof(*p)); }
static void tb321fu_ipados27_wifi_filter_stats(uint32_t *p) { memset(p, 0, 4 * sizeof(*p)); }
static void tb321fu_ipados27_bt_discovery(uint32_t *p) { memset(p, 0, 20 * sizeof(*p)); }
static void tb321fu_ipados27_bt_receipts(uint32_t *p) { memset(p, 0, 4 * sizeof(*p)); }
static void tb321fu_ipados27_display25_stats(uint32_t *p) { memset(p, 0, 6 * sizeof(*p)); }
static void tb321fu_ipados27_repeat_stats(uint32_t *p) { memset(p, 0, 4 * sizeof(*p)); }
static uint32_t tb321fu_ipados27_short_retries(void) { return 0; }
static uint32_t native_touch_stage_done, native_touch_irq_stats[4], native_touch_split_spi;
static uint32_t tb321fu_ipados27_hid_checkpoint(void) { return 0; }
static void tb321fu_ipados27_audio_stats(uint32_t *p) { memset(p, 0, 6 * sizeof(*p)); }
""" + PROGRESS[PROGRESS.index("static __attribute__((noinline)) void checksum"):
               PROGRESS.index("\n}", PROGRESS.index("static __attribute__((noinline)) void publish_radio"))+2] + r"""
void tick(unsigned t, unsigned value, bool live, bool daily, bool busy) {
    static uint32_t p[64] = {0x32474254, 0x344d5553}, a[64], now[192];
    stream_enabled = live;
    p[2] = t;
    p[3] = t * 1000 + 1;
    p[4] = value;
    checksum(p);
    memcpy(a, p, 16);
    a[1] = 0x35585541;
    a[62] = p[63];
    checksum(a);
    __atomic_store_n(&snapshot_busy, (unsigned)busy, __ATOMIC_RELEASE);
    publish_radio(p, daily ? a : NULL);
    if (!live || !daily) return;
    if (busy) {
        assert(!tb321fu_ipados27_snapshot(now));
    } else {
        assert(tb321fu_ipados27_snapshot(now));
        assert(!memcmp(now, p, 256) && !memcmp(now + 64, a, 256));
        assert(now[129] == 0x31444152 && now[130] == t && now[190] == p[63]);
    }
}
"""

START = DIAG.index("static int sysctl_tb321fu_early SYSCTL_HANDLER_ARGS")
HANDLER = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
extern "C" volatile uint32_t tb321fu_autoreset_deadline_sec, tb321fu_autoreset_elapsed_sec;
extern "C" const uint32_t *tb321fu_ipados27_early(void);
extern "C" void tick(unsigned, unsigned, bool = true, bool = true, bool = false);
struct request { void *newptr; uint32_t out[5 * 192]; unsigned calls; };
#define SYSCTL_HANDLER_ARGS (int oidp, int arg1, int arg2, struct request *req)
static int output(request *req, const void *data, size_t n) {
    assert(n == sizeof(req->out) && !req->newptr);
    ++req->calls;
    memcpy(req->out, data, n);
    return 0;
}
#define SYSCTL_OUT(req, buf, n) output(req, buf, n)
""" + DIAG[START:DIAG.index("\n}", START) + 2] + r"""
static request req, concurrent;
static int get(request *r = &req) { return sysctl_tb321fu_early(0, 0, 0, r); }
static void *reader(void *) {
    while (get(&concurrent) == ENOENT) {}
    assert(concurrent.calls == 1);
    return nullptr;
}
int main(int argc, char **argv) {
    assert(argc == 2);
    bool sparse = argv[1][0] == 's';
    tick(5, 99, false);
    tick(30, 99, false);
    tick(30, 99, true, false);
    assert(get() == ENOENT && !req.calls);
    req.newptr = &req;
    assert(get() == EPERM && !req.calls);
    req.newptr = nullptr;
    pthread_t thread;
    assert(!pthread_create(&thread, nullptr, reader, nullptr));
    tick(0, 99);
    tick(7, 99);
    for (unsigned sec = 5; sec <= 25; sec += 5) {
        if (sparse && sec == 10) continue;
        tick(sec, sec + 10, true, true, sec == 15);
        tick(sec, 99);
        assert(get() == ENOENT && !req.calls);
    }
    tick(sparse ? 35 : 30, 0, true, true, true);
    assert(!pthread_join(thread, nullptr));
    assert(!get() && req.calls == 1 && !memcmp(req.out, concurrent.out, sizeof(req.out)));
    assert(fwrite(req.out, 1, sizeof(req.out), stdout) == sizeof(req.out));
    for (unsigned t = 5; t <= 90; t += 5) tick(t, 99);
    assert(!get() && req.calls == 2 && !memcmp(req.out, concurrent.out, sizeof(req.out)));
    req.newptr = &req;
    assert(get() == EPERM && req.calls == 2);
    req.newptr = nullptr;
    for (unsigned limit : (unsigned[]){0, 74, 75, 95, 96}) {
        tb321fu_autoreset_deadline_sec = limit;
        tb321fu_autoreset_elapsed_sec = 25;
        assert(get() == ENOENT);
        tb321fu_autoreset_elapsed_sec = 30;
        assert(get() == (limit == 75 || limit == 95 ? 0 : ENOENT));
        tb321fu_autoreset_elapsed_sec = limit;
        assert(get() == ENOENT);
    }
}
"""


class Early27(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        cls.exe = work / "early"
        flags = ["-Wall", "-Wextra", "-Werror", "-Wframe-larger-than=512", "-O2", "-pthread",
                 "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
        (work / "sampler.c").write_text(SAMPLER)
        (work / "handler.cpp").write_text(HANDLER)
        subprocess.run(["clang", "-std=c11", *flags, "-I", PACKAGE, "-c", "sampler.c", "-o", "sampler.o"],
                       cwd=work, env=ENV, check=True)
        subprocess.run(["clang++", "-std=c++17", *flags, "handler.cpp", "sampler.o", "-o", cls.exe],
                       cwd=work, env=ENV, check=True)

    def test_oid_is_read_only_and_ipados_only(self):
        start = DIAG.index("tb321fu_early_oid.oid_parent =")
        self.assertGreater(DIAG.rindex("#if defined(TB321FU_IPADOS27)", 0, start),
                           DIAG.rindex("#endif", 0, start))
        block = DIAG[start:DIAG.index("#endif", start)]
        self.assertIn('tb321fu_early_oid.oid_name = "early27"', block)
        self.assertIn("tb321fu_early_oid.oid_handler = sysctl_tb321fu_early", block)
        self.assertIn("sysctl_register_oid(&tb321fu_early_oid)", block)
        self.assertIn("tb321fu_early_oid.oid_kind = int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_LOCKED | CTLFLAG_OID2)", block)

    def check_prefix(self, mode):
        raw = subprocess.check_output([self.exe, mode], env=ENV, timeout=8)
        self.assertEqual(len(raw), 3840)
        for slot in range(5):
            t = 5 * (slot + 1)
            frame = raw[768 * slot:768 * (slot + 1)]
            if mode == "sparse" and t == 10:
                self.assertEqual(frame, bytes(768))
                continue
            for i, magic in enumerate((b"TBG2SUM4", b"TBG2AUX5", b"TBG2RAD1")):
                record = frame[256 * i:256 * (i + 1)]
                self.assertEqual(struct.unpack_from("<8sII", record), (magic, t, t * 1000 + 1))
                self.assertEqual(struct.unpack_from("<I", record, 252)[0], zlib.crc32(record[:252]))
                if i:
                    self.assertEqual(record[248:252], frame[252:256])
                else:
                    self.assertEqual(struct.unpack_from("<I", record, 16)[0], t + 10)

    def test_full_prefix_and_contended_live_slot(self):
        self.check_prefix("full")

    def test_sparse_first_publication_after_30_and_immutable_missing_slot(self):
        self.check_prefix("sparse")
