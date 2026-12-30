# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Strict CPU27 report parsing and a host replay of the actual sensor gate."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-cpu27"
protocol = runpy.run_path(str(TOOL / "protocol.py"))
parse_cpu = protocol["parse_cpu"]
APPLE = sys.platform == "darwin" and shutil.which("xcrun")
GOOD = dict(platform="ipados", status="ok", t=45, cpu_mc=74200,
            int_us=18305, copy_us=1150, check=57099291, ok=True)


def encoded(**changes):
    return (json.dumps({**GOOD, **changes}) + "\n").encode()


GATE_TEST = r"""
#include <assert.h>
#include <time.h>
#include <stdint.h>
static uint64_t fake_time;
static uint64_t fake_ns(void) { return fake_time += 125000000ull; }
#define clock_gettime_nsec_np(clock) fake_ns()
#define main hidden_main
#include "TbCpu27.c"
#undef main
static struct snapshot s;
static struct history h;
static struct report r;
static void seal(void) {
    s.rows[0][63] = checksum(s.rows[0]);
    for (unsigned i = 1; i < 3; ++i) {
        s.rows[i][62] = s.rows[0][63];
        s.rows[i][63] = checksum(s.rows[i]);
    }
}
static void sample(uint32_t t, uint32_t temp) {
    memset(&s, 0, sizeof s);
    const char *tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
    for (unsigned i = 0; i < 3; ++i) {
        memcpy(s.rows[i], tags[i], 8);
        s.rows[i][2] = t;
        s.rows[i][3] = t * 1000 + 345;
    }
    uint32_t *p = s.rows[0], *a = s.rows[1];
    p[5] = t / 5;
    p[34] = 2047;
    p[35] = temp;
    p[36] = 61000;
    p[37] = 28000;
    a[48] = 2;
    a[49] = 14 * t;
    a[52] = 100;
    seal();
}
static enum decision step(void) {
    return observe(&s, &h, h.last_poll + 250000000ull, &r);
}
static void prime(uint32_t t) {
    h = (struct history){0};
    r = (struct report){.status = "skip_snapshot"};
    sample(t, 72000);
    assert(step() == WAIT);
}
int main(void) {
    // Round 25 full-service trajectory: two hot windows before a cooler one.
    prime(40);
    sample(45, 83200); assert(step() == WAIT);
    sample(50, 89900); assert(step() == WAIT);
    sample(55, 76500); assert(step() == MEASURE && r.t == 55 && r.cpu_mc == 76500);
    prime(40);
    sample(45, 79999);
    s.rows[0][34] = 0x80000783u; // quiet mode uses the battery words for display history
    s.rows[0][37] = 327745536;
    seal(); assert(step() == MEASURE);
    for (unsigned hot = 0; hot < 2; ++hot) {
        prime(40);
        for (unsigned t = 45; t < 85; t += 5) {
            sample(t, (t > 55 && t < 75) ? 60000 : 80000);
            assert(step() == WAIT);
        }
        sample(85, hot ? 80000 : 65000);
        assert(step() == (hot ? SKIP : MEASURE));
        assert(r.t == 85);
        if (hot) assert(!strcmp(r.status, "skip_thermal"));
    }
    for (unsigned i = 0; i < 12; ++i) {
        prime(80);
        sample(85, 58000);
        uint32_t *p = s.rows[0], *a = s.rows[1];
        switch (i) {
        case 0: p[34] &= ~1u; break;
        case 1: p[36] = 80000; break;
        case 2: p[37] = 43000; break;
        case 3: a[48] = 1; break;
        case 4: a[49] = h.samples; break;
        case 5: a[50] = 1; break;
        case 6: a[51] = 1; break;
        case 7: a[52] = 99; break;
        case 8: p[35] = 0; break;
        case 9: s.rows[2][2] = 80; break;
        case 10: a[1] = 0; break;
        case 11: p[35] = UINT32_MAX; break;
        }
        seal();
        assert(step() == SKIP);
    }
    prime(80);
    sample(85, 70000); s.rows[0][35]++;
    assert(step() == SKIP);
    sample(85, 70000); s.rows[1][62] ^= 1; s.rows[1][63] = checksum(s.rows[1]);
    assert(step() == SKIP);
    sample(85, 70000);
    assert(observe(&s, &h, h.last_poll + 1100000000ull, &r) == SKIP);
    assert(!strcmp(measure(&r), "timeout") && !r.int_us && !r.copy_us);
}
"""


PAIR_TEST = r"""
#include <assert.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdint.h>
#include <time.h>
#include <string.h>
static qos_class_t current = QOS_CLASS_UTILITY;
static unsigned writes, reads, fault, copied;
static uint64_t ticks;
static uint64_t fake_ns(void) {
    return ticks += (fault == 3 && writes > 2) ? 250000000 : 1000;
}
static int request(qos_class_t q, int p) {
    ++writes;
    if (q == QOS_CLASS_UTILITY) assert(p == -1);
    else {
        assert(!p && writes <= 8);
        assert(q == ("BUUBUBBU"[writes - 1] == 'B' ? QOS_CLASS_BACKGROUND : QOS_CLASS_USER_INITIATED));
    }
    if (fault == 1 && writes == 5) return 1;
    current = q;
    return 0;
}
static int readback(pthread_t t, qos_class_t *q, int *p) {
    assert(pthread_equal(t, pthread_self()));
    ++reads;
    *q = (fault == 2 && reads == 7) ? QOS_CLASS_UNSPECIFIED : current;
    *p = current == QOS_CLASS_UTILITY ? -1 : 0;
    return 0;
}
static void *copy_bytes(void *dst, const void *src, size_t n) {
    memcpy(dst, src, n);
    if (n == (1u << 20) && ++copied == 15 && fault == 4) ((unsigned char *)dst)[73]++;
    return dst;
}
#define clock_gettime_nsec_np(x) fake_ns()
#define pthread_set_qos_class_self_np request
#define pthread_get_qos_class_np readback
#define memcpy copy_bytes
#define TB_CPU_QOS_PAIR 1
#define main hidden_main
#include "TbCpu27.c"
#undef main
int main(void) {
    const char *expected[] = {"ok", "qos", "qos", "timeout", "verify"};
    for (fault = 0; fault < 5; ++fault) {
        struct report r = {0};
        reads = writes = copied = ticks = 0;
        const char *status = measure(&r);
        assert(current == QOS_CLASS_UTILITY && r.q0 == QOS_CLASS_UTILITY);
        assert(!strcmp(status, expected[fault]));
        if (!fault) {
            assert(reads == 18 && writes == 9 && copied == 16);
            assert(r.check == 41986675 && r.elapsed_us > 0 && r.elapsed_us < 250000);
        } else {
            assert(!r.check && !r.elapsed_us);
            for (int i = 0; i < 8; ++i)
                assert(!r.ints_us[i] && !r.copies_us[i] && !r.thread_us[i]);
        }
    }
}
"""


class Cpu27Tests(unittest.TestCase):
    def test_protocol(self):
        for t in (45, 50, 55, 75, 80, 85):
            self.assertTrue(parse_cpu(encoded(t=t))["ok"])
        empty = dict(ok=False, int_us=0, copy_us=0, check=0)
        for payload in (encoded(**empty, status="skip_snapshot", t=0, cpu_mc=0),
                        encoded(**empty, status="skip_thermal", t=85, cpu_mc=80000),
                        encoded(**empty, status="timeout"), encoded(**empty, status="verify")):
            self.assertFalse(parse_cpu(payload)["ok"])
        for payload in (None, b"", b"[]\n", encoded()[:-1], 2 * encoded(), b"\xff\n",
                        encoded().replace(b'"ok":', b'"ok":true,"ok":'), encoded(extra=True),
                        encoded(platform="macos"), encoded(t=60), encoded(t=45.0),
                        encoded(cpu_mc=80000), encoded(cpu_mc=0), encoded(check=0), encoded(ok=1),
                        encoded(status="skip_thermal", ok=False, t=85), encoded(copy_us=True),
                        encoded(int_us=0), encoded(int_us=249999), encoded(copy_us=2**32)):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                parse_cpu(payload)

    def test_qos_protocol_and_paired_order(self):
        report = dict(v=2, platform="ipados", status="ok", t=75, cpu_mc=72000, ok=True,
                      order="BUUBUBBU", check=41986675, q0=9, elapsed_us=12000,
                      ints_us=[800, 400, 400, 800, 400, 800, 800, 400],
                      thread_us=[300] * 8, copies_us=[100, 200, 200, 100, 200, 100, 100, 200])

        def read(**kw):
            return parse_cpu((json.dumps({**report, **kw}) + "\n").encode())

        self.assertEqual(read(), report)
        ratios = protocol["compare_pair"](read())
        for key, factor in (("ints_us", 2), ("thread_us", 1), ("copies_us", 0.5)):
            self.assertEqual(ratios[key]["background_over_user"], [factor] * 4)
            self.assertEqual(ratios[key]["median_ratio"], factor)
            self.assertEqual(ratios[key]["user_faster_pairs"], 4 if factor == 2 else 0)
        self.assertNotIn("thread_us", protocol["compare_pair"](read(thread_us=[0] * 8)))
        empty = dict(ok=False, elapsed_us=0, check=0, ints_us=[0]*8, copies_us=[0]*8, thread_us=[0]*8)
        for status in ("qos", "timeout", "verify"):
            self.assertIsNone(protocol["compare_pair"](read(**empty, status=status)))
        read(**empty, status="skip_snapshot", q0=0, cpu_mc=0, t=0)
        read(**empty, status="skip_thermal", q0=0, cpu_mc=80000, t=85)
        for field, value in (("v", 2.0), ("v", 3), ("platform", "macos"), ("t", 60),
                             ("cpu_mc", 80000), ("order", "UBBUUBBU"), ("q0", 12),
                             ("check", 57099291), ("elapsed_us", 250000), ("elapsed_us", 5999),
                             ("thread_us", [401] * 8), ("ints_us", [False] * 8),
                             ("copies_us", [1] * 7), ("ints_us", [0] * 8), ("status", "qos")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                read(**{field: value})
        with self.assertRaises(ValueError):
            read(status="timeout", ok=False)

    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_qos_faults_and_restoration(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "qos"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-std=c11", "-Wall", "-Wextra",
                            "-Werror", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", TOOL, "-x", "c", "-", "-o", exe], text=True, input=PAIR_TEST,
                           env=env, check=True)
            subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=8)

    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_qos_control(self):
        build = runpy.run_path(str(TOOL / "build.py"))["build_executable"]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "control"
            build(exe, host=True, qos_pair=True)
            data = subprocess.run([exe, "--control"], capture_output=True, check=True, timeout=3).stdout
            self.assertEqual(json.loads(data)["platform"], "macos")
            with self.assertRaises(ValueError):
                parse_cpu(data)
            # Fill the host-only missing sensor fields to exercise wire validation.
            sample = dict(json.loads(data), platform="ipados", t=45, cpu_mc=76500)
            self.assertTrue(parse_cpu((json.dumps(sample) + "\n").encode())["ok"])

    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_thermal_gate_and_timeout(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "cpu-gate"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-std=c11", "-Wall", "-Wextra",
                            "-Werror", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", TOOL, "-x", "c", "-", "-o", exe], text=True, input=GATE_TEST,
                           env=env, check=True)
            subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=8)

    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_control(self):
        build = runpy.run_path(str(TOOL / "build.py"))["build_executable"]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "control"
            build(exe, host=True)
            invalid = subprocess.run([exe], capture_output=True, timeout=3)
            self.assertEqual((invalid.returncode, invalid.stdout), (2, b""))
            control = subprocess.run([exe, "--control"], capture_output=True, check=True, timeout=3)
            data = json.loads(control.stdout)
            self.assertEqual(data["platform"], "macos")
            self.assertTrue(data["ok"])
            self.assertEqual(data["check"], GOOD["check"])
            self.assertLess(data["int_us"] + data["copy_us"], 250000)
            with self.assertRaises(ValueError):
                parse_cpu(control.stdout)


if __name__ == "__main__":
    unittest.main()
