# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the optional CPU1 suffix using the original Darwin loopback harness."""
import errno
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

STREAM = runpy.run_path(str(Path(__file__).with_name('test_ipados27_stream25.py')))
TOOL, ENV, frame = (STREAM[k] for k in ('TOOL', 'ENV', 'frame'))
build = runpy.run_path(str(TOOL / 'build.py'))['build']
SNS = runpy.run_path(str(TOOL.parents[1] / 'scripts/tb321fu_ipados27_sensor_stats.py'))

# The legacy harness already enforces loopback binding, MSG_DONTWAIT and 73-byte
# short sends. Its R mode keeps the initial and repeated frames at the same tick.
EXTRA = r"""
static unsigned sensor_calls, load_calls;
static int extended_oid(const char *name, void *out, size_t *len, void *input, size_t n) {
    assert(out && !input && !n);
    if (!strcmp(name, "kern.tb321fu.sensorcounts27")) {
        assert(*len == 60);
        ++sensor_calls;
        if (mode == 'b') fake_ms = 12000; // Sample expires during the first suffix.
        if (sensor_calls == 6) { errno = EIO; return -1; }
        uint32_t primary[64];
        memcpy(primary, frames[0], sizeof(primary));
        uint32_t words[15] = {primary[2], primary[3], primary[63], 1,2,3,4,0,31,15,0,0,0,0,1};
        memcpy(out, words, sizeof(words));
        return 0;
    }
    if (strcmp(name, "kern.tb321fu.loadhistory27"))
        return snapshot_oid(name, out, len, input, n);
    ++load_calls;
    assert(sensor_calls == load_calls && *len == 3456);
    unsigned char *history_bytes = out;
    for (unsigned i = 0; i < *len; ++i) assert(history_bytes[i] == 0);
    if (mode == 't') fake_ms = 4000; // Hard deadline expires inside this read.
    if (load_calls == 2) {
        memset(out, 0xA5, *len); errno = ENOENT;
        return -1;
    }
    if (load_calls == 3) {
        *len -= 1; memset(out, 0x7B, *len);
        return 0;
    }
    if (load_calls == 4) {
        memset(out, 0xCC, *len); ++*len;
        return 0;
    }
    // Deliberately opaque bytes, including an empty slot and non-CPU1 patterns.
    for (unsigned i = 0; i < *len; ++i)
        if (i / 192u != 2u) history_bytes[i] = (unsigned char)(i * 29u + load_calls);
    return 0;
}
static int check_accept(int fd, struct sockaddr *peer, socklen_t *len) {
    assert(mode == 'R'); // Expired reads must leave without accepting a client.
    return accept(fd, peer, len);
}
#define accept check_accept
#define sysctlbyname extended_oid
"""
HARNESS = (STREAM['HARNESS']
           .replace('#define sysctlbyname snapshot_oid', EXTRA)
           .replace('    fake_ms += timeout;', '''
    if ((mode == 'b' || mode == 't') && attempts == 1) {
        assert(count == 1);
        fds[0].revents = POLLIN;
        return 1;
    }
    fake_ms += timeout;''')
           .replace('    if (mode == \'m\') assert(fake_ms == 25000);', '''
    if (mode == 'm') assert(fake_ms == 25000 && !sensor_calls && !load_calls);
    if (mode == 'b') assert(fake_ms == 12000 && sensor_calls == 1 && !load_calls);
    if (mode == 't') assert(fake_ms == 4000 && sensor_calls == 1 && load_calls == 1);'''))


def sensor_bytes(sample, error=0):
    words = [0] * 63
    words[:4] = struct.unpack('<4I', b'TBG2SNS1' + sample[8:16])
    words[4] = error
    if not error:
        words[5:17] = [1, 2, 3, 4, 0, 31, 15, 0, 0, 0, 0, 1]
    words[62] = int.from_bytes(sample[252:256], 'little')
    data = struct.pack('<63I', *words)
    return data + struct.pack('<I', zlib.crc32(data))


def receive(port, size):
    with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
        with sock.makefile('rb') as stream:
            return stream.read(size + 1)  # Require immediate EOF after the payload.


class BuildOptions(unittest.TestCase):
    def test_requires_sensor_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            for sensors, load in ((False, True), (1, True), (True, 1), (True, 'false')):
                with self.assertRaises(ValueError):
                    build(tmp, sensors=sensors, load_stats=load)
            self.assertFalse(list(Path(tmp).iterdir()))


@unittest.skipUnless(sys.platform == 'darwin', 'Needs Darwin socket APIs and the iPhoneOS toolchain')
class LoadWire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.host = Path(cls.tmp.name) / 'host'
        cls.legacy = Path(cls.tmp.name) / 'legacy'
        for load, exe in ((1, cls.host), (0, cls.legacy)):
            subprocess.run(['xcrun', 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-O1', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-DTB_SENSOR_STATS=1', f'-DTB_LOAD_STATS={load}', '-I', TOOL,
                            '-x', 'c', '-', '-o', exe], env=ENV, input=HARNESS.encode(), check=True)

    def test_original_sensor_framing(self):
        sample = frame(30)
        with subprocess.Popen([self.legacy, 'R'], env=ENV, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as process:
            try:
                process.stdin.write(sample * 2 + bytes(3840))
                process.stdin.close()
                self.assertTrue(select.select([process.stdout], [], [], 4)[0])
                port = int(process.stdout.readline())
                self.assertEqual(receive(port, 1024), sample + sensor_bytes(sample))
            finally:
                if process.poll() is None:
                    process.terminate()

    def test_opaque_history_clear_and_early_isolation(self):
        sample = frame(30)
        early = frame() + bytes(768) + frame(15) + frame(20) + frame(25)
        with subprocess.Popen([self.host, 'R'], env=ENV, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0) as process:
            try:
                process.stdin.write(sample * 2 + early)
                process.stdin.close()
                ports = []
                for _ in range(2):
                    self.assertTrue(select.select([process.stdout], [], [], 4)[0])
                    ports.append(int(process.stdout.readline()))
                live_port, early_port = ports
                for call in range(1, 7):
                    if call == 2:
                        self.assertEqual(receive(early_port, 3840), early)
                    actual = receive(live_port, 4480)
                    self.assertEqual(len(actual), 4480)
                    error = errno.EIO if call == 6 else 0
                    self.assertEqual(actual[:1024], sample + sensor_bytes(sample, error))
                    self.assertEqual(SNS['decode'](actual[768:1024], sample)['read_errno'], error)
                    history = bytes(3456) if call in (2, 3, 4) else bytes(
                        0 if i // 192 == 2 else (i * 29 + call) % 256 for i in range(3456))
                    self.assertEqual(actual[1024:], history)
                with self.assertRaises(ConnectionRefusedError):
                    receive(early_port, 3840)
            finally:
                if process.poll() is None:
                    process.terminate()

    def test_startup_stale_and_hard_deadlines(self):
        for mode in ('m', 'b', 't'):
            with self.subTest(mode=mode):
                out = subprocess.check_output([self.host, mode], env=ENV, input=frame() * 2, timeout=4)
                self.assertEqual(len(out.splitlines()), 0 if mode == 'm' else 1)

    def test_cross_build_and_legacy_modes(self):
        for sensors, load in ((False, False), (True, False), (True, True)):
            with self.subTest(sensors=sensors, load=load), tempfile.TemporaryDirectory() as tmp:
                staged = build(tmp, sensors=sensors, load_stats=load)
                binary = staged['binary']
                image = binary.read_bytes()
                self.assertEqual(b'kern.tb321fu.sensorcounts27' in image, sensors)
                self.assertEqual(b'kern.tb321fu.loadhistory27' in image, load)
                job = plistlib.loads(staged['plist'].read_bytes())
                self.assertEqual(job['UserName'], 'mobile')
                self.assertTrue(job['RunAtLoad'])
                self.assertFalse(job['KeepAlive'])
                details = subprocess.run(['codesign', '-d', '--verbose=4', binary], env=ENV, check=True,
                                         text=True, capture_output=True).stderr
                for marker in ('Page size=4096', 'Signature=adhoc', 'VersionPlatform=2', 'arm64e'):
                    self.assertIn(marker, details)
                imports = subprocess.check_output(['xcrun', 'nm', '-u', binary], env=ENV, text=True).split()
                self.assertFalse(set(imports) & {'_read', '_recv', '_recvfrom', '_open', '_connect', '_execve'})


if __name__ == '__main__':
    unittest.main()
