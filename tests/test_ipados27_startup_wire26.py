# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay fixed telemetry replies with simulated time, sysctls and all transport calls."""
import os
from pathlib import Path
import plistlib
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-telemetry27'
build = runpy.run_path(str(TOOL / 'build.py'))['build']
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
MODES = ((0, 0, 0, 768), (1, 0, 0, 1024), (1, 1, 0, 4480), (1, 1, 1, 6784))


class StartupWireOptions(unittest.TestCase):
    def test_dependencies(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sensor, load, startup in ((False, False, True), (True, False, True),
                                          (False, True, True), (True, True, 1), (True, True, '0')):
                with self.assertRaises(ValueError):
                    build(tmp, sensors=sensor, load_stats=load, startup_stats=startup)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_build_options_and_job(self):
        flags = []

        def fake_run(args, **kwargs):
            if args[0] == 'xcrun' and args[1] == 'clang':
                flags.append([x for x in args if str(x).startswith('-DTB_')])
                Path(args[-1]).write_bytes(b'mock')
            return subprocess.CompletedProcess(args, 0, stdout='/mock-sdk\n',
                                               stderr='Page size=4096\nIdentifier=org.unixnu.tb321fu.telemetry27\n')

        with patch('subprocess.run', side_effect=fake_run):
            for sensor, load, startup, _ in MODES:
                with tempfile.TemporaryDirectory() as tmp:
                    opts = {k: True for k, v in zip(('sensors', 'load_stats', 'startup_stats'),
                                                     (sensor, load, startup)) if v}
                    job = plistlib.loads(build(tmp, **opts)['plist'].read_bytes())
                    self.assertEqual(flags[-1], [f'-DTB_SENSOR_STATS={sensor}', f'-DTB_LOAD_STATS={load}',
                                                f'-DTB_STARTUP_STATS={startup}'])
                    self.assertEqual(job['ProgramArguments'], ['/usr/libexec/tb321fu-telemetry27'])
                    self.assertEqual(job['UserName'], 'mobile')
                    self.assertTrue(job['RunAtLoad'])
                    self.assertFalse(job['KeepAlive'])


HARNESS = r"""
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <netinet/in.h>
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { Listener = 41, Peer = 42, CpuBytes = 3456, SystemBytes = 2304 };
static unsigned tick, accepts, completed, sensors, loads, early, opened;
static uint8_t bytes[6784], archive[5760];
static size_t used;
static int fake_oid(const char *, void *, size_t *, void *, size_t);
static int fake_socket(int domain, int type, int protocol) {
    assert(domain == AF_INET && type == SOCK_STREAM && !protocol && ++opened == 1);
    return Listener;
}
static int fake_bind(int fd, const struct sockaddr *p, socklen_t n) {
    const struct sockaddr_in *a = (const struct sockaddr_in *)p;
    assert(fd == Listener && n == sizeof(*a) && a->sin_family == AF_INET);
    assert(a->sin_port == htons(43271) && a->sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    return 0;
}
static int fake_poll(struct pollfd *fds, nfds_t n, int ms) {
    assert(n == 1 && fds[0].fd == Listener && ms > 0 && ms <= 500);
    ++tick; // Simulate a delayed wake, still short of the existing stale deadline.
    assert(tick <= 12);
    fds[0].revents = POLLIN;
    return 1;
}
static int fake_accept(int fd, struct sockaddr *p, socklen_t *len) {
    struct sockaddr_in *peer = (struct sockaddr_in *)p;
    assert(fd == Listener && *len == sizeof(*peer) && ++accepts == tick);
    peer->sin_family = AF_INET;
    peer->sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    used = 0;
    return Peer;
}
static ssize_t fake_send(int fd, const void *data, size_t n, int flags) {
    assert(fd == Peer && flags == MSG_DONTWAIT && used + n == FRAME);
    if (n > 73) n = 73;
    memcpy(bytes + used, data, n);
    used += n;
    return (ssize_t)n;
}
static int fake_close(int);
#define clock_gettime_nsec_np(clock) (tick * 10000000000ull)
#define socket fake_socket
#define fcntl(fd, cmd, option) ((fd) == Listener && (cmd) == F_SETFL && (option) == O_NONBLOCK ? 0 : -1)
#define bind fake_bind
#define listen(fd, slots) ((fd) == Listener && (slots) == 2 ? 0 : -1)
#define poll fake_poll
#define accept fake_accept
#define setsockopt(fd, level, opt, p, n) ((fd) == Peer && (level) == SOL_SOCKET && (opt) == SO_NOSIGPIPE && *(p) && (n) == sizeof(int) ? 0 : -1)
#define send fake_send
#define close fake_close
#define sysctlbyname fake_oid
#define main telemetry_main
#include "telemetry.c"
#undef main

static struct snapshot current;
static int fake_oid(const char *name, void *p, size_t *size, void *input, size_t n) {
    assert(!input && !n && p && size);
    if (!strcmp(name, "kern.tb321fu.snapshot27")) {
        assert(*size == sizeof(current));
        const char *tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
        for (unsigned i = 0; i < 3; ++i) {
            uint32_t *row = current.words[i];
            memcpy(row, tags[i], 8);
            row[2] = (tick + 1) * 5;
            row[3] = row[2] * 1000;
            row[5] = tick + 1;
            if (i) row[62] = current.words[0][63];
            row[63] = crc32_record(row);
        }
        memcpy(p, &current, *size);
        return 0;
    }
    if (!strcmp(name, "kern.tb321fu.early27")) {
        assert(*size == 3840 && ++early <= 3);
        errno = ENOENT;
        return -1;
    }
    if (!strcmp(name, "kern.tb321fu.sensorcounts27")) {
        assert(*size == 60 && ++sensors == tick);
        if (tick == 8) { errno = EIO; return -1; }
        uint32_t data[15] = {current.words[0][2], current.words[0][3], current.words[0][63], tick};
        memcpy(p, data, *size);
        return 0;
    }
    assert(!strcmp(name, "kern.tb321fu.loadhistory27") && ++loads == tick && loads == sensors);
    assert(*size + 1024 == FRAME && *size <= sizeof(archive));
    for (size_t i = 0; i < *size; ++i) assert(!((uint8_t *)p)[i]);
    // Opaque per-slot patterns, with different boundaries and one empty slot.
    for (size_t i = 0; i < *size; ++i) {
        unsigned slot = i < CpuBytes ? i / 192 : (i - CpuBytes) / 128;
        archive[i] = slot == 3 ? 0 : (uint8_t)(tick + slot + (i < CpuBytes ? 20 : 100));
    }
    memcpy(p, archive, *size);
    if (tick == 2) { errno = EIO; return -1; }
    if (tick == 3) --*size;
    if (tick == 4) *size = FRAME == 6784 ? CpuBytes : 0; // legacy kernel
    if (tick == 5) *size = 0;
    if (tick == 6) ++*size;
    return 0;
}
static int fake_close(int fd) {
    if (fd == Listener) return 0;
    assert(fd == Peer && ++completed == tick && used == FRAME);
    assert(!memcmp(bytes, &current, sizeof(current)));
    if (FRAME >= 1024) {
        uint32_t row[64];
        memcpy(row, bytes + 768, sizeof(row));
        assert(!memcmp(row, "TBG2SNS1", 8) && row[2] == current.words[0][2] && row[3] == current.words[0][3]);
        assert(row[4] == (tick == 8 ? EIO : 0) && row[5] == (tick == 8 ? 0 : tick));
        assert(row[62] == current.words[0][63] && row[63] == crc32_record(row));
    }
    if (FRAME > 1024) {
        if (tick >= 2 && tick <= 6) {
            for (unsigned i = 1024; i < FRAME; ++i) assert(!bytes[i]);
        } else {
            assert(!memcmp(bytes + 1024, archive, CpuBytes));
            if (FRAME == 6784) assert(!memcmp(bytes + 4480, archive + CpuBytes, SystemBytes));
        }
    }
    return 0;
}
int main(void) {
    assert(telemetry_main() == 0);
    assert(tick == (FRAME > 1024 ? 10 : 12) && opened == 1 && early == 3);
    assert(accepts == tick - 1 && completed == accepts);
    assert(sensors == (FRAME >= 1024 ? completed : 0));
    assert(loads == (FRAME > 1024 ? completed : 0));
}
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires Darwin public headers')
class StartupWireReplay(unittest.TestCase):
    def test_frames_and_failed_history(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'replay'
            for sensor, load, startup, size in MODES:
                with self.subTest(size=size):
                    flags = [f'-DTB_SENSOR_STATS={sensor}', f'-DTB_LOAD_STATS={load}', f'-DFRAME={size}']
                    if startup:
                        flags.append('-DTB_STARTUP_STATS=1')
                    subprocess.run(['xcrun', 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-I', TOOL,
                                    *flags, '-x', 'c', '-', '-o', exe], env=ENV, input=HARNESS.encode(), check=True)
                    imports = set(subprocess.check_output(['nm', '-u', exe], text=True, env=ENV).split())
                    self.assertFalse(imports & {'_sysctlbyname', '_bind', '_socket', '_connect', '_send', '_accept'})
                    subprocess.run([exe], check=True, env=ENV, timeout=5)


if __name__ == '__main__':
    unittest.main()
