# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the actual one-way telemetry service with a deterministic snapshot source."""
import os
from pathlib import Path
import plistlib
import runpy
import select
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-telemetry27"
ENV = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
HARNESS = r"""
#include <assert.h>
#include <stdio.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <netinet/in.h>
#include <poll.h>
#include <time.h>
#include <errno.h>
#include <string.h>
#include <stdint.h>

static char mode;
static unsigned char frames[2][768];
static unsigned char history[3840];
static unsigned early_calls;
static int early_test, real_clock, transient_live, transient_used;
static unsigned attempts;
static size_t delivered;
static uint64_t fake_ms;

static int snapshot_oid(const char *name, void *out, size_t *len, void *input, size_t n) {
    if (!strcmp(name, "kern.tb321fu.early27")) {
        assert(early_test && out && *len == sizeof(history) && !input && !n);
        ++early_calls;
        if (mode == 'M') { errno = ENOENT; return -1; }
        if ((mode == 'Y' && early_calls == 1) || (mode == 'P' && early_calls == 2)) {
            errno = EAGAIN;
            return -1;
        }
        if (mode == 'L') --*len;
        if (mode == 'D') fake_ms = 12000;
        memcpy(out, history, *len);
        if (mode == 'C' && early_calls > 1) ((unsigned char *)out)[255] ^= 1;
        return 0;
    }
    assert(!strcmp(name, "kern.tb321fu.snapshot27") && out && *len == 768 && !input && n == 0);
    ++attempts;
    if (transient_live) { transient_live = 0; errno = EAGAIN; return -1; }
    if (mode == 'm' || (mode == 'w' && attempts <= 2)) {
        errno = attempts % 2 ? EAGAIN : ENOENT;
        return -1;
    }
    if (mode == 'd') { errno = EPERM; return -1; }
    if (mode == 'l') *len = 767;
    memcpy(out, frames[(mode == 'r' && delivered >= 768) ||
                       ((mode == 'b' || early_test) && attempts > 1)], *len);
    return 0;
}
static int checked_listen(int fd, int backlog) {
    struct sockaddr_in address;
    socklen_t n = sizeof(address);
    assert(early_test || mode == 'r' || mode == 'w' || mode == 'b' || mode == 't');
    assert(mode != 'w' || attempts >= 3);
    assert(getsockname(fd, (struct sockaddr *)&address, &n) == 0);
    assert(address.sin_family == AF_INET && address.sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    int rc = listen(fd, backlog);
    assert(!rc);
    printf("%u\n", ntohs(address.sin_port));
    fflush(stdout);
    return rc;
}
static ssize_t partial(int fd, const void *data, size_t n, int flags) {
    assert(flags & MSG_DONTWAIT);
    if (mode == 'A' && n == sizeof(history)) { errno = EAGAIN; return -1; }
    ssize_t done = send(fd, data, n > 73 ? 73 : n, flags);
    if (done > 0) delivered += (size_t)done;
    return done;
}
static uint64_t ticks(clockid_t clock_id) {
    return real_clock ? clock_gettime_nsec_np(clock_id) : fake_ms * 1000000;
}
static int wait_for_client(struct pollfd *fds, nfds_t count, int timeout) {
    if (real_clock) {
        int rc = poll(fds, count, timeout);
        if (mode == 'P' && count == 2 && (fds[1].revents & POLLIN) &&
            early_calls == 2 && !transient_used) transient_used = transient_live = 1;
        return rc;
    }
    assert(timeout > 0 && timeout <= 500);
    if (mode == 'X') assert(count == (attempts == 1 ? 2u : 1u));
    fake_ms += timeout;
    return 0;
}
#define sysctlbyname snapshot_oid
#define listen checked_listen
#define send partial
#define clock_gettime_nsec_np ticks
#define poll wait_for_client
#define main service_main
#include "telemetry.c"
#undef main
int main(int argc, char **argv) {
    assert(argc == 2);
    mode = argv[1][0];
    early_test = mode >= 'A' && mode <= 'Z';
    real_clock = strchr("rRPAC", mode) != NULL;
    assert(fread(frames, sizeof(frames), 1, stdin) == 1);
    if (early_test) assert(fread(history, sizeof(history), 1, stdin) == 1);
    int rc = serve(0, 0, mode == 't' ? 4000 : 120000, 25000, 12000);
    if (mode == 'X' || mode == 'M') assert(early_calls == 1);
    if (mode == 'Y') assert(early_calls == 2);
    if (mode == 'O') assert(early_calls == 0);
    if (mode == 'm') assert(fake_ms == 25000);
    if (mode == 'w') assert(fake_ms == 13000);
    if (mode == 't') assert(fake_ms == 4000);
    return rc;
}
"""


def frame(t=5, *, magic=b"TBG2RAD1", elapsed_offset=0, link_offset=0, count_offset=0, iris=0, ms=None):
    out = b""
    for index, tag in enumerate((b"TBG2SUM4", b"TBG2AUX5", magic)):
        words = [t, (ms if ms is not None else t * 1000) + (elapsed_offset if index == 2 else 0)] + [0] * 59
        if index == 0:
            words[3] = t // 5 + count_offset
        elif index == 1:
            words[12] = iris
        if index:
            words[-1] = int.from_bytes(out[252:256], "little") ^ link_offset
        raw = struct.pack("<8s61I", tag, *words)
        out += raw + struct.pack("<I", zlib.crc32(raw))
    return out


@unittest.skipUnless(sys.platform == "darwin", "Darwin socket and iPhoneOS toolchain tests")
class StreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.host = Path(cls.tmp.name) / "host"
        subprocess.run(["xcrun", "clang", "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                        "-I", TOOL, "-x", "c", "-", "-o", cls.host],
                       env=ENV, input=HARNESS.encode(), check=True)

    def run_mock(self, mode, first, second=None, expected=0, history=b""):
        process = subprocess.run([self.host, mode], env=ENV, input=first + (second or first) + history,
                                 stdout=subprocess.PIPE, timeout=5)
        self.assertEqual(process.returncode, expected)
        return process.stdout

    def test_sysctl_can_return_to_the_poll_interval(self):
        # XNU's userland_sysctl repeats sysctl_root on EAGAIN without
        # returning to the caller. An unavailable sample must end that call.
        diag = (TOOL.parents[1] / "package/Tb321fuDiagSysctl.cpp").read_text()
        begin = diag.index("static int sysctl_tb321fu_snapshot SYSCTL_HANDLER_ARGS")
        handler = diag[begin:diag.index("\n}", begin) + 2]
        harness = r"""
#include <stdint.h>
#include <errno.h>
struct request { void *newptr; };
#define SYSCTL_HANDLER_ARGS (int oidp, int arg1, int arg2, struct request *req)
static bool available;
static unsigned calls;
static bool tb321fu_ipados27_snapshot(uint32_t *words) {
    ++calls;
    if (available) words[191] = 42;
    return available;
}
#define SYSCTL_OUT(req, buf, size) ((size) == 768 && (buf)[191] == 42 ? 0 : EINVAL)
""" + handler + r"""
int main() {
    request req = {};
    int error;
    do {
        error = sysctl_tb321fu_snapshot(0, 0, 0, &req);
        if (calls > 1) return 1;
    } while (error == EAGAIN);
    if (error != ENOENT || calls != 1) return 2;
    available = true;
    if (sysctl_tb321fu_snapshot(0, 0, 0, &req) || calls != 2) return 3;
    req.newptr = &req;
    return sysctl_tb321fu_snapshot(0, 0, 0, &req) != EPERM || calls != 2;
}
"""
        exe = Path(self.tmp.name) / "oid"
        subprocess.run(["xcrun", "clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-x", "c++", "-", "-o", exe], env=ENV, input=harness.encode(), check=True)
        subprocess.run([exe], env=ENV, timeout=2, check=True)

    def test_delivery_requires_live_snapshot(self):
        diag = (TOOL.parents[1] / "package/Tb321fuDiagSysctl.cpp").read_text()
        begin = diag.index("static int sysctl_tb321fu_vtdelivery SYSCTL_HANDLER_ARGS")
        handler = diag[begin:diag.index("\n}", begin) + 2]
        harness = r"""
#include <stdint.h>
#include <errno.h>
struct request { void *newptr; };
#define SYSCTL_HANDLER_ARGS (int oidp, int arg1, int arg2, struct request *req)
static bool live;
static unsigned calls;
static bool tb321fu_ipados27_snapshot(uint32_t *words) {
    words[191] = 1;
    return live;
}
static void tb321fu_vt_delivery(uint32_t out[24]) {
    ++calls;
    out[23] = 42;
}
#define SYSCTL_OUT(req, buf, size) ((size) == 96 && !(buf)[0] && (buf)[23] == 42 ? 0 : EINVAL)
""" + handler + r"""
int main() {
    request req = {};
    if (sysctl_tb321fu_vtdelivery(0, 0, 0, &req) != ENOENT || calls) return 1;
    live = true;
    req.newptr = &req;
    if (sysctl_tb321fu_vtdelivery(0, 0, 0, &req) != EPERM || calls) return 2;
    req.newptr = nullptr;
    return sysctl_tb321fu_vtdelivery(0, 0, 0, &req) || calls != 1;
}
"""
        exe = Path(self.tmp.name) / "delivery"
        subprocess.run(["xcrun", "clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        "-x", "c++", "-", "-o", exe], env=ENV, input=harness.encode(), check=True)
        subprocess.run([exe], env=ENV, timeout=2, check=True)

    def test_loopback_exact_record_then_eof_and_refresh(self):
        decode = runpy.run_path(str(TOOL.parents[1] / "scripts/decode-tb321fu-ipados27.py"))["decode_live"]
        with subprocess.Popen([self.host, "r"], env=ENV, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            try:
                process.stdin.write(frame() + frame(10))
                process.stdin.close()
                self.assertTrue(select.select([process.stdout], [], [], 4)[0])
                port = int(process.stdout.readline())
                for t in (5, 10):
                    with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                        with client.makefile("rb") as stream:
                            payload = stream.read(769)
                            self.assertEqual(payload, frame(t))
                            snapshot = decode(payload)
                            self.assertEqual(snapshot["compact"]["sampleCount"], t // 5)
                            self.assertEqual(snapshot["radio_samples"][0]["t"], t)
            finally:
                if process.poll() is None:
                    process.terminate()

    def test_timeouts_and_late_publication(self):
        self.assertFalse(self.run_mock("m", frame()))
        self.assertTrue(self.run_mock("w", frame()))
        self.assertTrue(self.run_mock("t", frame()))
        self.assertTrue(self.run_mock("b", frame(10), frame(), expected=1))

    def test_early_window_and_invalid_archives_leave_live_available(self):
        good = b"".join(frame(t) for t in range(5, 30, 5))
        def ports(mode, first=30, second=30, history=good):
            return len(self.run_mock(mode, frame(first), frame(second), history=history).splitlines())
        self.assertEqual(ports("O", 25, 60), 1)  # never in the optional window
        self.assertEqual(ports("X", 55, 60), 2)  # second socket closes at 60
        self.assertEqual(ports("Y", 30, 35), 2)  # transient miss before a new tick
        for mode in ("M", "L", "D"):  # absent OID, wrong size, stale while reading
            self.assertEqual(ports(mode), 1)
        self.assertEqual(ports("V", history=bytes(3840)), 1)
        for bad in (frame(15), frame(10, ms=5000), frame(10, ms=30000),
                    frame(10, link_offset=1), frame(10, elapsed_offset=1),
                    frame(10, count_offset=1), frame(10, iris=2), frame(10, magic=b"TBG2AUX4"),
                    bytes(767) + b"\x01"):
            self.assertEqual(ports("V", history=good[:768] + bad + good[1536:]), 1)
        for offset in (251, 768 + 511, 3840 - 1):
            damaged = bytearray(good)
            damaged[offset] ^= 1
            self.assertEqual(ports("V", history=damaged), 1)

    def test_early_loopback_oneshot_retry_and_live_independence(self):
        history = frame() + bytes(768) + frame(15) + frame(20) + frame(25)
        def receive(port, limit):
            with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                with client.makefile("rb") as stream:
                    return stream.read(limit + 1)
        # Short sends, transient early/live reads, send failure budget, CRC
        # damage on re-read. Each attempt ends in EOF without a client request.
        for mode, expected in (("R", [history]), ("P", [b"", b"", history]),
                               ("A", [b""] * 3), ("C", [b""])):
            with self.subTest(mode=mode), subprocess.Popen(
                    [self.host, mode], env=ENV, stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, bufsize=0) as process:
                try:
                    process.stdin.write(frame(30) * 2 + history)
                    process.stdin.close()
                    ports = []
                    for _ in range(2):
                        self.assertTrue(select.select([process.stdout], [], [], 3)[0])
                        ports.append(int(process.stdout.readline()))
                    live, early = ports
                    self.assertEqual(receive(live, 768), frame(30))
                    for data in expected:
                        self.assertEqual(receive(early, 3840), data)
                    self.assertEqual(receive(live, 768), frame(30))
                    with self.assertRaises(ConnectionRefusedError):
                        receive(early, 3840)
                finally:
                    if process.poll() is None:
                        process.terminate()

    def test_fail_closed_before_listening(self):
        for mode in ("d", "l"):
            self.assertFalse(self.run_mock(mode, frame(), expected=1))
        for bad in (frame(0), frame(12), frame(185), frame(magic=b"TBG2AUX4"),
                    frame(link_offset=1), frame(elapsed_offset=1), frame(count_offset=1), frame(iris=2)):
            self.assertFalse(self.run_mock("i", bad, expected=1))
        for offset in (55, 290, 767):
            bad = bytearray(frame())
            bad[offset] ^= 1
            self.assertFalse(self.run_mock("i", bad, expected=1))

    def test_ios_artifacts(self):
        with tempfile.TemporaryDirectory() as td:
            staged = runpy.run_path(str(TOOL / "build.py"))["build"](td)
            job = plistlib.loads(staged["plist"].read_bytes())
            self.assertTrue(job["RunAtLoad"])
            self.assertFalse(job["KeepAlive"])
            self.assertEqual(job["Label"], "org.unixnu.tb321fu.telemetry27")
            self.assertEqual(job["ProgramArguments"], ["/usr/libexec/tb321fu-telemetry27"])
            self.assertEqual(staged["binary"], Path(td) / "bin/tb321fu-telemetry27")
            self.assertEqual(staged["plist"], Path(td) / "daemons/org.unixnu.tb321fu.telemetry27.plist")
            details = subprocess.run(["codesign", "-d", "--verbose=4", staged["binary"]],
                                     check=True, env=ENV, capture_output=True, text=True).stderr
            for line in ("Page size=4096", "Signature=adhoc", "VersionPlatform=2", "arm64e"):
                self.assertIn(line, details)
            imports = subprocess.check_output(["xcrun", "nm", "-u", staged["binary"]],
                                              env=ENV, text=True).split()
            self.assertIn("_sysctlbyname", imports)
            self.assertIn("_send", imports)
            self.assertFalse(set(imports) & {"_read", "_recv", "_recvfrom", "_open", "_connect", "_execve"})


if __name__ == "__main__":
    unittest.main()
