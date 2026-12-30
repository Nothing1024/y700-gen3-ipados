# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The progress stream is diagnostic only, unless a complete verified report follows it."""
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path

BASE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame27.py")))
APPLE, BUILD, ENV, LAB, TOOL, WIRE, clip, line, sample = (
    BASE[k] for k in "APPLE BUILD ENV LAB TOOL WIRE clip line sample".split())
PARSE = WIRE["parse_frame_stream"]
STEPS = ("main qualify sample allocate metal device library pipeline target h264 h264-0 upload draw "
         "commit status readback h264-15 h264-29 hevc hevc-0 hevc-15 hevc-29 done").split()


def marks(end="done", t=45, cpu=74200, gpu=63100):
    result = []
    for i, step in enumerate(STEPS):
        item = dict(step=step, v=2, us=1000*i)
        if step == "main":
            item.update(p="ipados")
        if step == "sample":
            item.update(t=t, cpu_mc=cpu, gpu_mc=gpu)
        result.append(line(item))
        if step == end:
            break
    return b"".join(result)


class FrameProgress(unittest.TestCase):
    @unittest.skipUnless(APPLE, "Apple SDK required")
    def test_nonblocking_transport_with_fake_descriptors(self):
        src = (TOOL / "TbFrame27.c").read_text()
        transport = src[src.index("#if TB_FRAME_DEFERRED && !TB_FRAME_PROGRESS"):
                        src.index("#if TARGET_OS_IOS\nstatic uint64_t hardEnd;")]
        # Do not bind a real port or use the device. Force short writes and a delayed reader.
        code = r'''
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define TB_FRAME_PROGRESS 1
#define PLATFORM "ipados"
static struct { unsigned t, cpu; int gpu; } initial = {45, 74200, 63100};
static const char *stopped;
static uint64_t now_us(void) { return 1000; }
static int attempts, closed, mode;
static size_t sent;
static char captured[4096];
static int make_socket(int family, int type, int protocol) {
    assert(family == AF_INET && type == SOCK_STREAM && !protocol);
    return 3;
}
static int flags(int s, int cmd, int value) {
    assert(s == 3 && cmd == F_SETFL && value == O_NONBLOCK);
    return 0;
}
static int bind_local(int s, const struct sockaddr *addr, socklen_t len) {
    const struct sockaddr_in *a = (const struct sockaddr_in *)addr;
    assert(s == 3 && len == sizeof *a && a->sin_family == AF_INET && a->sin_port == htons(43281));
    assert(a->sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    return 0;
}
static int start_listening(int s, int count) { assert(s == 3 && count == 1); return 0; }
static int accept_one(int s, struct sockaddr *addr, socklen_t *length) {
    assert(s == 3 && !closed && *length == sizeof(struct sockaddr_in));
    if (!attempts++) { errno = EAGAIN; return -1; }
    struct sockaddr_in *peer = (struct sockaddr_in *)addr;
    peer->sin_family = AF_INET;
    peer->sin_addr.s_addr = htonl(mode == 1 ? INADDR_ANY : INADDR_LOOPBACK);
    return 4;
}
static int close_one(int s) { assert(s == 3 && !closed); ++closed; return 0; }
static ssize_t send_part(int s, const void *p, size_t n, int f) {
    assert(s == 4 && n && f == (MSG_DONTWAIT | MSG_NOSIGNAL));
    if (mode == 2) { errno = EWOULDBLOCK; return -1; }
    if (n > 5) n = 5;
    assert(sent + n <= sizeof captured);
    memcpy(captured + sent, p, n);
    sent += n;
    return n;
}
#define socket make_socket
#define fcntl flags
#define bind bind_local
#define listen start_listening
#define accept accept_one
#define close close_one
#define send send_part
''' + transport + r'''
int main(int argc, char **argv) {
    assert(argc == 2);
    mode = argv[1][0] - '0';
    assert(stream_open() && tb_frame_progress("main") && tb_frame_progress("qualify"));
    assert(pump() && !sent && client < 0 && !closed);
    if (mode == 1 || mode == 2) {
        assert(!pump() && !sent && closed == 1);
        return 0;
    }
    assert(pump() && pump() && attempts == 2 && closed == 1 && sent == total);
    assert(tb_frame_progress("sample") && sent == total);
    assert(fwrite(captured, 1, sent, stdout) == sent);
    if (mode == 3) {
        mode = 2;
        assert(!tb_frame_progress("allocate") && broken && !strcmp(stopped, "transport"));
        mode = 0;
        assert(!stream_write("x", 1));
    } else {
        char extra[4096] = {0};
        assert(stream_write(extra, 4096 - sent) && sent == 4096);
        assert(!stream_write("x", 1) && sent == 4096);
    }
}
'''
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "transport"
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-x", "c", "-",
                            "-fsanitize=address,undefined", "-Wall", "-Wextra", "-Werror", "-o", exe],
                           input=code.encode(), env=ENV, check=True)
            for mode in range(4):
                data = subprocess.check_output([exe, str(mode)], env=ENV, timeout=5)
                if mode in (1, 2):
                    self.assertEqual(data, b"")
                else:
                    self.assertEqual(PARSE(data)["stage"], "sample")

    def test_every_partial_record_fails_closed(self):
        for i, last in enumerate(STEPS):
            self.assertEqual(PARSE(marks(last)), dict(
                platform="ipados", version=2, ok=False, status="interrupted", stage=last,
                elapsed_us=1000*i, t=45 if i >= 2 else 0, cpu_mc=74200 if i >= 2 else 0,
                gpu_mc=63100 if i >= 2 else 0))
        report = dict(sample(), version=2)
        self.assertEqual(PARSE(marks()+line(report)), report)
        for last in STEPS[:-1]:
            with self.assertRaises(ValueError):
                PARSE(marks(last)+line(report))
        with self.assertRaises(ValueError):
            WIRE["parse_frame"](line(report))
        with self.assertRaises(ValueError):
            PARSE(marks()+line(sample()))

    def test_malformed_stream(self):
        data = marks()
        term = line(dict(sample(), version=2))
        for bad in (b"", b"\n", b"[]\n", b"{}\n", data[:-1], data+b"{}\n", term,
                    data+term[:-1], data+term+term, data+b" "*4096+term, data+data,
                    data.replace(b"\n", b"\r\n"), data.replace(b"ipados", b"macos"),
                    data.replace(b'"v":2', b'"v":2,"v":2'), data.replace(b'"v":2', b'"v":2.0'),
                    data.replace(b'"us":0', b'"us":false'), data.replace(b'"us":4000', b'"us":2'),
                    data.replace(b'"us":22000', b'"us":38000000'), data.replace(b"draw", b"upload"),
                    data.replace(b"commit", b"readback"), data.replace(b"status", b"done"),
                    data.replace(b'"t":45', b'"t":50')+term, data+term.replace(b"74200", b"74100"),
                    data+term.replace(b"921600", b"921599"), data+term.replace(b"2143915236", b"0")):
            with self.assertRaises(ValueError):
                PARSE(bad)

    def test_stopping_before_work(self):
        for t, cpu, gpu, status in ((0, 0, 0, "snapshot"), (55, 92000, 68900, "thermal")):
            report = dict(sample(), version=2, status=status, ok=False, stage="idle", elapsed_us=0,
                          t=t, cpu_mc=cpu, gpu_mc=gpu, clips=[clip(k, 0, "skipped") for k in range(2)])
            raw = marks("sample", t, cpu, gpu)
            self.assertEqual(PARSE(raw)["status"], "interrupted")
            self.assertEqual(PARSE(raw+line(report)), report)
            with self.assertRaises(ValueError):
                PARSE(marks("allocate", t, cpu, gpu))
        for t, cpu, gpu in ((40, 71900, 70100), (45, 80000, 70100), (50, 75400, 0),
                            (55, 75000, 150001), (55, None, 53000), (0, 0, False)):
            with self.assertRaises(ValueError):
                PARSE(marks("sample", t, cpu, gpu))

    def test_terminal_failure_at_first_draw_or_later(self):
        report = dict(sample(), version=2, status="metal", stage="driver", ok=False,
                      clips=[clip(0, 1, "metal"), clip(1, 0, "skipped")])
        report["clips"][0]["draws"][0].update(checked=0, readback_crc32=0)
        self.assertEqual(PARSE(marks("status")+line(report)), report)
        for last in ("h264", "h264-15", "hevc", "done"):
            with self.assertRaises(ValueError):
                PARSE(marks(last)+line(report))
        report.update(status="thermal", stage="gate", clips=[clip(0), clip(1, 16, "thermal")])
        report["clips"][1]["draws"][1].update(checked=0, readback_crc32=0)
        self.assertEqual(PARSE(marks("hevc-15")+line(report)), report)
        with self.assertRaises(ValueError):
            PARSE(marks("hevc-0")+line(report))

    @unittest.skipUnless(APPLE and (LAB / "decoder-macosx-neon/receipt.json").exists(), "No host cache")
    def test_mac_progress_and_terminal(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build_executable"](Path(temp) / "host", host=True, progress=True)
            raw = subprocess.check_output([exe, "--host-test"], env=ENV, timeout=10)
            self.assertLessEqual(len(raw), 4096)
            self.assertEqual(len(raw.splitlines()), len(STEPS)+1)
            report = WIRE["_parse_stream"](raw, host=True)
            self.assertTrue(report["ok"])
            self.assertEqual(report["clips"], sample()["clips"])
            with self.assertRaises(ValueError):
                PARSE(raw)
            self.assertEqual(subprocess.run([exe, "--timed-probe"], env=ENV, capture_output=True).stdout, b"")

    @unittest.skipUnless(APPLE and (LAB / "decoder-iphoneos-neon/receipt.json").exists(), "No iOS cache")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = BUILD["build"](temp, progress=True)
            imports = set(BUILD["DECODER"]["run"](["nm", "-u", exe]).split())
            self.assertTrue({"_accept", "_bind", "_listen", "_send", "_sysctlbyname"} <= imports)
            self.assertFalse(imports.intersection({"_connect", "_recv", "_execve", "_fopen", "_open"}))
            self.assertFalse(any(k.startswith(("_IOSurface", "_VTDecompression", "_CVPixel")) for k in imports))


if __name__ == "__main__":
    unittest.main()
