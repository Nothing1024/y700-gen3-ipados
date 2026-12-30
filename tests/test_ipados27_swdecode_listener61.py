# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the device listener and thermal wait with synthetic calls and packets only."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
SW = TESTS.parent / "tools" / "tb321fu-swdecode27"
WIRE = runpy.run_path(str(TESTS / "test_ipados27_swdecode_progress61.py"))
RAW = WIRE["RAW"]


def samples():
    return [RAW["snapshot"](t, aux=dict(thermalStage=2, thermalSamples=t*8, speedLimitPct=100))
            for t in range(5, 91, 5)]


STUBS = r"""
#define _DARWIN_C_SOURCE
#include <TargetConditionals.h>
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#include "../tb321fu-gpu27/Thermal27.h"

#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define TB_SWDECODE_NEON 1
#define TB_SWDECODE_HD 1
#define TB_SWDECODE_PROGRESS 1
#define PLATFORM "ipados"
struct Gate { unsigned t, cpu; };
struct Result { unsigned frames, crc; };
enum Fault { OK, CREATE, FLAGS, ADDRESS, QUEUE, LENGTH, FAMILY, SOURCE, ACCEPT, ZERO, AGAIN, BROKEN };
static enum Fault fault;
static int live[2];
static uint64_t ns, when;
static unsigned sent, calls, polls, thermal, packets[18][3][64];
static char bytes[4097];
static int fake_socket(int af, int kind, int proto) {
    assert(!live[0] && !live[1] && af == AF_INET && kind == SOCK_STREAM && proto == 0);
    if (fault == CREATE) return -1;
    live[0] = 1;
    return 100;
}
static int fake_close(int fd) {
    assert((fd == 100 || fd == 101) && live[fd - 100]);
    live[fd - 100] = 0;
    return 0;
}
static int fake_flags(int fd, int cmd, int flags) {
    assert(fd == 100 && live[0] && cmd == F_SETFL && flags == O_NONBLOCK);
    return fault == FLAGS ? -1 : 0;
}
static int fake_bind(int fd, const struct sockaddr *p, socklen_t n) {
    const struct sockaddr_in *a = (const struct sockaddr_in *)p;
    assert(fd == 100 && live[0] && n == sizeof *a && a->sin_len == n);
    assert(a->sin_family == AF_INET && a->sin_port == htons(43280));
    assert(a->sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    return fault == ADDRESS ? -1 : 0;
}
static int fake_listen(int fd, int count) {
    assert(fd == 100 && live[0] && count == 1);
    return fault == QUEUE ? -1 : 0;
}
static int fake_accept(int fd, struct sockaddr *p, socklen_t *n) {
    struct sockaddr_in *a = (struct sockaddr_in *)p;
    assert(fd == 100 && live[0] && !live[1] && *n == sizeof *a);
    ++polls;
    if (fault == ACCEPT) { errno = EBADF; return -1; }
    if (ns < when) { errno = polls % 2 ? EAGAIN : EINTR; return -1; }
    if (fault == LENGTH) *n -= 1;
    a->sin_family = fault == FAMILY ? AF_UNSPEC : AF_INET;
    a->sin_addr.s_addr = htonl(fault == SOURCE ? INADDR_ANY : INADDR_LOOPBACK);
    live[1] = 1;
    return 101;
}
static ssize_t fake_send(int fd, const void *p, size_t n, int flags) {
    assert(!live[0] && live[1] && fd == 101 && flags == (MSG_NOSIGNAL | MSG_DONTWAIT));
    ++calls;
    if (fault == ZERO) return 0;
    if (fault == AGAIN || (fault == BROKEN && calls > 1)) {
        errno = fault == AGAIN ? EAGAIN : EPIPE;
        return -1;
    }
    if (n > 7) n = 7;
    assert(sent + n < sizeof bytes);
    memcpy(bytes + sent, p, n);
    sent += n;
    return (ssize_t)n;
}
static int fake_sleep(unsigned us) {
    assert(us == 250000 && ns < 27000000000ULL);
    ns += 1000ULL * us;
    return 0;
}
static int fake_sysctl(const char *key, void *out, size_t *size, void *in, size_t len) {
    assert(!strcmp(key, "kern.tb321fu.snapshot27") && *size == 768 && !in && !len);
    if (thermal == 2) return -1;
    uint32_t (*p)[64] = out;
    memcpy(out, packets[6 + ns / 5000000000ULL], *size);
    if (thermal == 1) {
        p[1][52] = 68;
        p[1][63] = (uint32_t)crc32(0, (Bytef *)p[1], 252);
    }
    return 0;
}
#define socket fake_socket
#define fcntl fake_flags
#define bind fake_bind
#define listen fake_listen
#define accept fake_accept
#define close fake_close
#define send fake_send
#define sysctlbyname fake_sysctl
#define usleep fake_sleep
#define clock_gettime_nsec_np(arg) (ns)
#include "Progress27.h"
"""

EXERCISE = r"""
static void reset(enum Fault scenario) {
    stream_close();
    stream_close();
    assert(!live[0] && !live[1]);
    stream_size = stream_markers = sent = calls = polls = thermal = 0;
    ns = when = 0;
    fault = scenario;
    memset(bytes, 0, sizeof bytes);
}
int main(void) {
    struct Gate g = {0};
    assert(fread(packets, 1, sizeof packets, stdin) == sizeof packets);
    for (enum Fault x = CREATE; x <= QUEUE; ++x) {
        reset(x);
        assert(!stream_open() && !live[0] && !live[1]);
    }
    for (enum Fault x = LENGTH; x <= BROKEN; ++x) {
        reset(x);
        assert(stream_open() && !strcmp(qualify(&g), "transport"));
        assert(ns == 0 && !stream_markers && sent == (x == BROKEN ? 7 : 0));
    }
    for (unsigned i = 0; i < 4; ++i) {
        reset(OK);
        when = (uint64_t[]){500, 10250, 15250, 20250}[i] * 1000000ULL;
        assert(stream_open());
        const char *status = qualify(&g);
        if (i == 3) {
            assert(status && !strcmp(status, "transport") && !sent && !stream_markers);
            assert(ns == 20000000000ULL);
            continue;
        }
        assert(!status && g.t == 45+5*i && g.cpu == 55000 && ns == (10+5*i)*1000000000ULL);
        assert(polls == 1 + when / 250000000 && stream_markers == 1 && calls > 1);
        assert(step("gate", &g, 0, NULL));
        if (!i) assert(fwrite(bytes, 1, sent, stdout) == sent);
        assert(!strcmp(check(&g, now_ms()), "timeout") && !check(&g, now_ms()+1));
        thermal = 1;
        assert(!strcmp(check(&g, now_ms()+1), "thermal"));
        thermal = 2;
        assert(!strcmp(check(&g, now_ms()+1), "snapshot"));
    }
    reset(OK);
    thermal = 1;
    assert(stream_open() && !strcmp(qualify(&g), "thermal") && g.t == 55 && stream_markers == 1);
    reset(OK);
    thermal = 2;
    assert(stream_open() && !strcmp(qualify(&g), "snapshot") && ns == 27000000000ULL);
    reset(OK);
    assert(stream_open() && stream_accept());
    ns = 40000000000ULL;
    assert(!step("gate", &g, 0, NULL));
    --ns;
    struct Result r = {30, UINT32_MAX};
    for (unsigned j = 1; j < SWMarkers; ++j) assert(step("receive", &g, 265, &r));
    assert(!step("done", &g, 265, &r) && sent == stream_size);
    char buf[SWStreamBytes] = {0};
    assert(!stream_send(buf, sizeof buf - sent + 1));
    assert(stream_send(buf, sizeof buf - sent) && sent == sizeof buf && !stream_send(buf, 1));
    reset(OK);
    return 0;
}
"""


class Listener(unittest.TestCase):
    def test_device_control_flow_with_no_device_or_socket(self):
        src = (SW / "TbSwDecode27.c").read_text()
        part = src[src.index("static uint64_t now_ms("):src.index("static bool publish(")]
        check = src[src.index("static const char *check("):src.index("static bool verify(")]
        self.assertIn("alarm(40);", src)
        self.assertLess(src.index("if (!stream_open())"), src.index("status = qualify("))
        with tempfile.TemporaryDirectory() as td:
            binary = Path(td) / "gate"
            subprocess.run(["clang", "-std=c17", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-I", SW, "-x", "c", "-",
                            "-o", binary, "-lz"], check=True, text=True, timeout=30,
                           input=STUBS + part + "\n#endif\n" + check + EXERCISE)
            output = subprocess.check_output([binary], input=b"".join(samples()), timeout=10)
            p = WIRE["parse"](output)
            self.assertFalse(p["ok"])
            self.assertEqual([row["us"] for row in p["progress"]], [500000, 10000000])
            self.assertEqual(p["t"], 45)
            self.assertEqual(p["cpu_mc"], 55000)

    def test_waiting_in_parallel_with_all_eighteen_snapshots(self):
        gates = WIRE["CLI"]["NegotiationGates"]()
        gates.setUpClass()
        live = gates.live
        payload = WIRE["full"]()
        raw = samples()
        route = Mock(phase=2, port=18)
        pool = Mock()
        progress = []
        count = 0

        def seen(node):
            nonlocal count
            count += 1
            if count > len(raw):
                route.phase = -1

        def read(r, kind):
            self.assertIs(r, route)
            self.assertEqual(kind, "snapshot")
            return raw[count-1]

        def submit(fn, r, kind, receipt, monitor):
            self.assertIs(fn, live.get_payload)
            self.assertIs(r, route)
            self.assertEqual(kind, "swdecode")
            self.assertEqual(receipt, {})
            self.assertEqual(monitor.kind, "swdecode")
            self.assertNotIn(monitor, progress)
            progress.append(monitor)
            future = Mock()
            if len(progress) == 1:
                future.done.return_value = True
                future.result.return_value = None
                return future
            lines = payload.splitlines(keepends=True)

            def poll():
                if count == 3:
                    monitor.queue.put(lines[0])
                if count == 9:
                    monitor.queue.put(b"".join(lines[1:5]))
                if count == 10:
                    monitor.queue.put(b"".join(lines[5:]))
                    receipt.update(WIRE["RECEIPT"])
                return count >= 10

            future.done.side_effect = poll
            future.result.return_value = payload
            return future

        route.seen.side_effect = seen
        pool.submit.side_effect = submit
        options = dict(WIRE["OPT"], video=False, perf=False)
        with (tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()) as log,
              patch.object(live, "records", return_value=[dict(locationID=18)]),
              patch.object(live, "get_payload", side_effect=read),
              patch.object(live.time, "monotonic", side_effect=range(1000)),
              patch.object(live.time, "sleep")):
            d = Path(tmp)
            report = live.observe_once(route, options, d, pool)
            self.assertEqual(len(progress), 2)
            self.assertEqual(log.getvalue().count("Software progress "), 18)
            self.assertEqual(report["read_diagnostics"], dict(swdecode_wait=1))
            self.assertEqual(report["transport"], dict(swdecode=WIRE["RECEIPT"]))
            self.assertEqual(report["probes"], dict(swdecode=WIRE["parse"](payload)))
            self.assertEqual((d/"swdecode.jsonl").read_bytes(), payload)
            self.assertEqual([f.read_bytes() for f in sorted(d.glob("t*.bin"))], raw)
            parsed = json.loads((d/"live.json").read_bytes())
            self.assertTrue(parsed["fresh"] and live.complete_swdecode_stream(parsed))
            self.assertTrue(live.swdecode_hd_matches(parsed["probes"]["swdecode"], parsed["snapshots"]))


if __name__ == "__main__":
    unittest.main()
