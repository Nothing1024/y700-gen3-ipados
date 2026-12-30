# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the one-shot Metal probe and its temperature gate."""
import json
import os
from pathlib import Path
import runpy
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-gpu27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
parse = runpy.run_path(str(TOOL / 'protocol.py'))['parse_gpu']


def report(**overrides):
    r = dict(platform='ipados', version=1, ok=True, status='ok', t=40, gpu_mc=77900,
             init_us=124, commit_us=777, command=4, checked=65536,
             mismatches=0, clear_errors=0, blit_errors=0)
    return (json.dumps({**r, **overrides}) + '\n').encode()


def stage(name, **overrides):
    r = dict(platform='ipados', version=2, t=40, gpu_mc=77900, stage=name)
    return (json.dumps({**r, **overrides}) + '\n').encode()


class Protocol(unittest.TestCase):
    def test_supervised_exit_requires_final_parent_and_full_readback(self):
        start = stage('spawn', version=5)
        prefix = b''.join(stage(n, version=4, mode='poll', work='full', command=-1) for n in
                          'load device queue buffer command render blit ready commit status'.split())
        pending = prefix + stage('observed', version=4, mode='poll', work='full', command=2)
        success = pending + b''.join(stage(n, version=4, mode='poll', work='full', command=4) for n in
                                     ('observed', 'error', 'readback'))
        success += report(version=4, work='full', mode='poll', error_code=0)
        done = b'{"child":"exit_ok"}\n'
        killed = b'{"child":"SIGKILL"}\n'
        refused = b'{"child":"spawn_denied"}\n'
        failed = b'{"child":"exit_nonzero"}\n'
        self.assertTrue(parse(start + success + done)['ok'])
        self.assertEqual(parse(start + refused)['status'], 'spawn_denied')
        row = parse(start + pending + killed)
        self.assertEqual((row['status'], row['child'], row['command']), ('child_signal', 'SIGKILL', 2))
        self.assertEqual(parse(start + failed)['status'], 'child_exit')
        self.assertEqual(parse(start + success)['status'], 'interrupted')
        self.assertFalse(parse(start + success + killed)['ok'])
        self.assertFalse(parse(start + success)['ok'])
        for bad in (start + done, start + pending + done, start + success + failed,
                    start + prefix + refused, start + killed + killed, prefix + killed,
                    start + b'{"child":"SIGTERM","extra":1}\n', start + b'{"child":"unknown"}\n',
                    start + b'{"child":null}\n', start + start, start + stage('load'),
                    start + pending.replace(b'full', b'copy') + killed,
                    start + pending.replace(b'poll', b'callback') + killed,
                    start + pending.replace(b'77900', b'77500') + killed):
            with self.subTest(bad=bad[-110:]), self.assertRaises(ValueError):
                parse(bad)

    def test_v4_fault_allowlist_and_copy_workload(self):
        def mark(name, cmd=-1, work='copy'):
            return stage(name, command=cmd, work=work, version=4, mode='poll')

        names = 'load device queue buffer command blit ready commit status'.split()
        prefix = b''.join(mark(n) for n in names) + mark('observed', 2)
        fault = b'{"fault":"SIGBUS","image":"native"}\n'
        failure = parse(prefix + fault)
        self.assertEqual((failure['status'], failure['fault'], failure['image'], failure['command']),
                         ('fault', 'SIGBUS', 'native', 2))
        self.assertFalse(failure['ok'])
        self.assertNotIn('checked', failure)
        self.assertEqual(parse(prefix)['status'], 'interrupted')
        done = prefix + b''.join(mark(n, 4) for n in ('observed', 'error', 'readback'))
        success = report(version=4, work='copy', mode='poll', error_code=0, checked=32768)
        self.assertTrue(parse(done + success)['ok'])
        for bad in (fault, prefix + fault * 2, prefix + fault + success, done + success + fault,
                    stage('load') + fault, stage('load', version=3, mode='poll', command=-1) + fault,
                    prefix + fault.replace(b'SIGBUS', b'SIGKILL'),
                    prefix + fault.replace(b'native', b'app.dylib'),
                    prefix + fault.replace(b'}', b',"extra":0}'),
                    prefix + mark('observed', 3, 'full'),
                    prefix.replace(b'poll', b'callback'), prefix.replace(b'copy', b'full'),
                    done + report(version=4, work='copy', mode='poll', error_code=0),
                    done + report(version=4, work='copy', mode='poll', error_code=0, checked=32768,
                                  ok=False, status='verify', clear_errors=1, mismatches=1)):
            with self.subTest(bad=bad[-100:]), self.assertRaises(ValueError):
                parse(bad)

    def test_v3_status_progress_and_callback_comparison(self):
        def mark(name, command=-1, mode='poll'):
            return stage(name, version=3, mode=mode, command=command)

        setup = 'load device queue buffer command render blit ready commit'.split()
        poll = b''.join(mark(n) for n in [*setup, 'status'])
        callback = b''.join(mark(n, mode='callback') for n in [*setup, 'wait', 'status'])
        submitted = mark('observed', 2)
        scheduled = mark('observed', 3)
        completed = mark('observed', 4)
        failed = mark('observed', 5)
        tail = mark('error', 4) + mark('readback', 4)
        success = report(version=3, mode='poll', error_code=0)
        for changes in (b'', submitted, scheduled, submitted + scheduled):
            prefix = poll + changes + completed
            self.assertFalse(parse(prefix)['ok'])
            self.assertEqual(parse(prefix)['command'], 4)
            self.assertTrue(parse(prefix + tail + success)['ok'])
        cb = callback + b''.join(mark(n, 4, mode='callback') for n in ('observed', 'error', 'readback'))
        self.assertTrue(parse(cb + report(version=3, mode='callback', error_code=0))['ok'])
        failure = report(version=3, mode='poll', ok=False, status='command', command=5,
                         error_code=-18, checked=0)
        self.assertEqual(parse(poll + failed + mark('error', 5) + failure)['error_code'], -18)
        timeout = report(version=3, mode='poll', ok=False, status='timeout', command=2,
                         error_code=0, checked=0, commit_us=3000001)
        self.assertEqual(parse(poll + submitted + timeout)['status'], 'timeout')
        for bad in (poll + mark('wait'), poll + mark('observed', 1), poll + mark('observed', True),
                    poll + scheduled + submitted, poll + submitted * 2, poll + completed + failed,
                    poll + submitted + tail, poll + completed + mark('readback', 4),
                    poll + scheduled + timeout, poll + completed + tail + failure,
                    poll + failed + mark('error', 5) + mark('readback', 5),
                    callback + completed, cb + success, poll + completed + tail + report(version=2),
                    poll + completed + tail + report(version=3, mode='poll', error_code=1),
                    mark('load') + stage('device'), stage('load') + mark('device')):
            with self.subTest(bad=bad[-140:]), self.assertRaises(ValueError):
                parse(bad)

    def test_checked_prefix_and_terminal(self):
        names = 'load device queue buffer command render blit handler commit wait readback'.split()
        seq = b''
        for name in names:
            seq += stage(name)
            interrupted = parse(seq)
            self.assertEqual((interrupted['stage'], interrupted['status'], interrupted['ok']),
                             (name, 'interrupted', False))
            self.assertNotIn('checked', interrupted)
        success = report(version=2)
        self.assertEqual(parse(seq + success)['status'], 'ok')
        seq2 = b''.join(stage(n, t=40 if i < 8 else 45) for i, n in enumerate(names))
        self.assertTrue(parse(seq2 + report(version=2, t=45))['ok'])
        for invalid in (success, seq + report(), success + seq, seq + success * 2, seq[:-1],
                        stage('device'), stage('load') * 2, stage('load') + success,
                        stage('load', gpu_mc=80000), stage('load', t=0), stage('load', ok=True),
                        stage('load') + stage('device', t=45), seq + report(version=2, t=45),
                        stage('load') + stage('device', gpu_mc=77901),
                        seq2 + report(version=2, t=40), seq + stage('readback'),
                        b' ' * 4096 + seq, seq + b'{}\n'):
            with self.subTest(invalid=invalid[-100:]), self.assertRaises(ValueError):
                parse(invalid)

    def test_readback_and_failures(self):
        self.assertTrue(parse(report())['ok'])
        self.assertFalse(parse(report(status='verify', ok=False, clear_errors=1, mismatches=1))['ok'])
        for key, value in (('platform', 'macos'), ('t', 0), ('t', 43), ('version', True),
                           ('status', []), ('gpu_mc', 80000), ('gpu_mc', None), ('gpu_mc', False),
                           ('command', 5), ('commit_us', 3_000_001), ('init_us', -1), ('ok', 1),
                           ('checked', 32768), ('blit_errors', 1), ('mismatches', 1), ('extra', 0)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                parse(report(**{key: value}))
        for payload in (None, b'', b'[]\n', b'\xff\n', report()[:-1], report() * 2, b' ' * 1024 + report(),
                        report().replace(b'"ok":', b'"ok":true,"ok":'),
                        report(status='verify', ok=False), report(status='thermal', ok=False)):
            with self.assertRaises(ValueError):
                parse(payload)


def frame(t, gpu, *, valid=7, critical=0, samples=None, link=0, cpu=62500, battery=25000,
          alarm=0, speed=100, skew=0):
    data = b''
    for i, tag in enumerate((b'TBG2SUM4', b'TBG2AUX5', b'TBG2RAD1')):
        row = bytearray(256)
        struct.pack_into('<8sII', row, 0, tag, t, t * 1000 + skew)
        if not i:
            struct.pack_into('<I', row, 5 * 4, t // 5)
            struct.pack_into('<IIiI', row, 34 * 4, valid, cpu, gpu, battery)
        else:
            if i == 1:
                struct.pack_into('<IIIII', row, 48 * 4, 2, samples or t * 10, alarm, critical, speed)
            struct.pack_into('<I', row, 62 * 4, int.from_bytes(data[252:256], 'little') ^ link)
        struct.pack_into('<I', row, 252, zlib.crc32(row[:252]))
        data += row
    return data


# Run the same iPadOS branch against a mock snapshot source and the real Mac
# Metal device. Virtualize the initial wait, never the command completion.
HARNESS = r'''
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/sysctl.h>
#include <assert.h>
#include <poll.h>
#include <dlfcn.h>
#include <signal.h>
#include <sys/resource.h>
#include <errno.h>
#include <spawn.h>

static uint64_t offset;
static unsigned attempts;
static unsigned char snapshots[4][768];
static void check_image_ranges(void);
static unsigned pretend_sleep(unsigned sec) {
    assert(sec == 8);
    offset += (uint64_t)sec*1000000000;
    return 0;
}
static int pretend_usleep(useconds_t us) {
    if (us == 1000) return usleep(us);
    assert(us == 250000 || us == 750000);
    offset += (uint64_t)us*1000;
    return 0;
}
static uint64_t clock_ns(clockid_t c) { return offset + clock_gettime_nsec_np(c); }
static int mock_read(const char *name, void *dst, size_t *len, void *in, size_t count) {
    assert(!strcmp(name, "kern.tb321fu.snapshot27") && !in && !count && dst && *len == 768);
    if (attempts == 1 && getenv("MOCK_DELAY")) offset += 1100000000;
    if (attempts == 2 && getenv("MOCK_STALE")) offset += 5001000000;
    if (attempts == 3 && getenv("MOCK_STALE_COMMIT")) offset += 5001000000;
    memcpy(dst, snapshots[attempts > 2 ? 3 : attempts], *len);
    ++attempts;
    return 0;
}
static void *test_dlopen(const char *path, int mode) {
    assert(!strcmp(path, "/System/Library/Frameworks/Metal.framework/Metal"));
    if (getenv("MOCK_IMAGES")) check_image_ranges();
    if (getenv("MOCK_TERMINATE")) raise(SIGTERM);
    if (getenv("MOCK_ABORT")) {
        raise(SIGABRT);
        _exit(79);
    }
    if (getenv("MOCK_EXIT")) _exit(77);
    if (getenv("MOCK_MISSING")) return NULL;
    return dlopen(path, mode);
}
static int bind_loopback(int fd, const struct sockaddr *addr, socklen_t len) {
    assert(len == sizeof(struct sockaddr_in));
    struct sockaddr_in a = *(const struct sockaddr_in *)addr;
    assert(a.sin_family == AF_INET && a.sin_addr.s_addr == htonl(INADDR_LOOPBACK));
    assert(a.sin_port == htons(43274));
    a.sin_port = 0;
    return bind(fd,(const struct sockaddr *)&a,len);
}
static int start_listening(int fd, int n) {
    struct sockaddr_in a;
    socklen_t len = sizeof a;
    assert(listen(fd, n) == 0 && getsockname(fd, (struct sockaddr *)&a, &len) == 0);
    printf("%u\n", ntohs(a.sin_port));
    fflush(stdout);
    return 0;
}
#if TB_GPU_SUPERVISE
static const char *test_binary;
static int only_once;
static int test_spawn(pid_t *pid, const char *path, const posix_spawn_file_actions_t *files,
                      const posix_spawnattr_t *attr, char *const argv[], char *const env[]) {
    assert(!only_once++);
    assert(!strcmp(path, "/usr/libexec/tb321fu-gpu27") && !strcmp(argv[0], path));
    assert(!strcmp(argv[1], "--single-worker") && argv[2] == NULL && env[0] == NULL);
    short flags;
    assert(!posix_spawnattr_getflags(attr,&flags) && flags == POSIX_SPAWN_CLOEXEC_DEFAULT);
    if (getenv("MOCK_DENIED")) return EPERM;
    if (getenv("MOCK_UNAVAILABLE")) return ENOSYS;
    char *const signal_env[] = {"MOCK_TERMINATE=1",NULL};
    char *const thermal_env[] = {"MOCK_CHILD_HOT=1",NULL};
    char *const exit_env[] = {"MOCK_EXIT=1",NULL};
    return posix_spawn(pid, test_binary, files, attr, argv,
                       getenv("MOCK_SIGNAL") ? signal_env : getenv("MOCK_HOT") ? thermal_env :
                       getenv("MOCK_CHILD_EXIT") ? exit_env : env);
}
static int test_local(int fd, struct sockaddr *addr, socklen_t *len) {
    assert(fd == 32);
    int rc = getsockname(fd,addr,len);
    if (!rc) ((struct sockaddr_in *)addr)->sin_port = htons(43274);
    return rc;
}
#define posix_spawn test_spawn
#define getsockname test_local
#define getuid() (getenv("MOCK_UID") ? 0u : 501u)
#define geteuid() getuid()
#endif
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define sleep pretend_sleep
#define usleep pretend_usleep
#define clock_gettime_nsec_np clock_ns
#define sysctlbyname mock_read
#define dlopen test_dlopen
#define bind bind_loopback
#define listen start_listening
#define main probe_entry
#include "TbGpu27.m"
#undef main
static void check_image_ranges(void) {
    assert(atomic_load(&tb_text[TbProbe].low));
    assert(atomic_load(&tb_text[TbObjC].low));
    assert(atomic_load(&tb_text[TbDispatch].low));
    struct __darwin_mcontext64 registers = {0};
    ucontext_t context = {.uc_mcontext = &registers};
#if defined(__arm64__)
    __darwin_arm_thread_state64_set_pc_fptr(registers.__ss, &check_image_ranges);
#else
    registers.__ss.__rip = (uintptr_t)&check_image_ranges;
#endif
    assert(tb_fault_image(SIGBUS, &context) == TbProbe);
    assert(tb_fault_image(SIGABRT, &context) == TbOther);
}
static void old_handler(int sig) { _exit(sig == SIGABRT ? 78 : 79); }
int main(int argc, char **argv) {
    struct rlimit core = {0, 0};
    assert(setrlimit(RLIMIT_CORE, &core) == 0);
    if (getenv("MOCK_PRIOR")) assert(signal(SIGABRT, old_handler) != SIG_ERR);
#if TB_GPU_SUPERVISE
    if (argc == 2 && !strcmp(argv[1], "--single-worker")) {
        static const unsigned char cool[768] = {TB_TEST_COOL};
        static const unsigned char hot[768] = {TB_TEST_HOT};
        for (unsigned i = 0; i < 4; ++i)
            memcpy(snapshots[i], getenv("MOCK_CHILD_HOT") ? hot : cool, sizeof cool);
        return probe_entry(argc, argv);
    }
    test_binary = argv[0];
#endif
    assert(fread(snapshots,sizeof snapshots,1,stdin)==1);
    return probe_entry(argc, argv);
}
'''


@unittest.skipUnless(sys.platform == 'darwin', 'requires Xcode and Apple frameworks')
class HardwareControl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        for mode in ('poll', 'callback', 'copy', 'signal', 'supervise'):
            sanitizers = [] if mode in ('signal', 'supervise') else [
                '-fsanitize=address,undefined', '-fno-sanitize-recover=all']
            source = HARNESS.replace('TB_TEST_COOL', ','.join(map(str, frame(55, 75000))))
            source = source.replace('TB_TEST_HOT', ','.join(map(str, frame(55, 82000))))
            subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                            '-fobjc-arc', '-I', TOOL, '-x', 'objective-c', '-', '-o', cls.root / mode,
                            '-fno-autolink', '-Wl,-dead_strip_dylibs', '-lz',
                            '-DTB_GPU_CALLBACK=' + str(int(mode == 'callback')),
                            '-DTB_GPU_SUPERVISE=' + str(int(mode == 'supervise')),
                            '-DTB_GPU_COPY=' + str(int(mode == 'copy')), *sanitizers],
                           input=source.encode(), check=True, env=ENV)

    def run_probe(self, blobs, expected, mode='poll', **extra):
        if len(blobs) == 3:
            blobs = (*blobs, blobs[-1])
        with subprocess.Popen([self.root / mode, '--timed-probe'], env={**ENV, **extra}, cwd=self.root,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            try:
                p.stdin.write(b''.join(blobs))
                p.stdin.close()
                self.assertTrue(select.select([p.stdout], [], [], 8)[0])
                port = int(p.stdout.readline())
                with socket.create_connection(('127.0.0.1', port), timeout=3) as client:
                    with client.makefile('rb') as stream:
                        row = parse(stream.read(4097))
                self.assertEqual((row['status'], row['mode'], row['version']),
                                 (expected, 'callback' if mode == 'callback' else 'poll',
                                  5 if mode == 'supervise' else 4))
                self.assertEqual(row['work'], 'copy' if mode == 'copy' else 'full')
                code = 77 if 'MOCK_EXIT' in extra else int(expected != 'ok')
                if 'MOCK_ABORT' in extra:
                    code = 78 if 'MOCK_PRIOR' in extra else -signal.SIGABRT
                self.assertEqual(p.wait(timeout=5), code)
                return row
            finally:
                if p.poll() is None:
                    p.kill()

    def test_thermal_missing_stale_corrupt_and_hot(self):
        start, cool, hot = frame(45, 73000), frame(50, 75000), frame(50, 80000)
        for bad in (start, frame(50, 0, valid=0), frame(50, 42000, link=1),
                    frame(50, 42000, samples=450), frame(40, 45000),
                    cool[:-1] + bytes([cool[-1] ^ 1])):
            row = self.run_probe((start, bad, bad), 'snapshot')
            self.assertEqual((row['t'], row['gpu_mc'], row['command']), (0, None, -1))
        for bad in (hot, frame(50, 57000, critical=1)):
            self.assertEqual(self.run_probe((start, bad, bad), 'thermal')['command'], -1)
        rise = frame(55, 85000)
        self.assertNotIn('stage', self.run_probe((start, cool, rise), 'thermal'))
        self.assertEqual(self.run_probe((start, cool, cool, rise), 'thermal')['stage'], 'ready')
        self.assertEqual(self.run_probe((start, cool, cool, start), 'snapshot')['stage'], 'ready')

    def test_no_submission_under_unfavourable_system_conditions(self):
        start, cool = frame(45, 62000), frame(50, 65000)
        for overrides in (dict(valid=2), dict(cpu=0), dict(cpu=80000), dict(alarm=1),
                          dict(speed=99), dict(speed=0), dict(battery=43000), dict(battery=0),
                          dict(critical=1), dict(cpu=88800, speed=84)):
            with self.subTest(overrides=overrides):
                bad = frame(50, 65000, **overrides)
                rise = frame(55, 67000, **overrides)
                self.assertNotIn('stage', self.run_probe((start, bad, rise), 'thermal'))
                self.assertNotIn('stage', self.run_probe((start, cool, rise), 'thermal'))
                row = self.run_probe((start, cool, cool, rise), 'thermal')
                self.assertEqual((row['stage'], row['command'], row['checked']), ('ready', -1, 0))
        for gpu in (0, -1):
            bad = frame(50, gpu)
            self.assertNotIn('stage', self.run_probe((start, bad, bad), 'thermal'))
        # In a quiet image the battery word is reused for display history.
        quiet = frame(50, 79999, cpu=79999, valid=3, battery=0xffffffff)
        self.assertTrue(self.run_probe((start, quiet, quiet), 'ok')['ok'])

    def test_window_expiry_gaps_and_rechecks(self):
        start, cool, last = frame(45, 62000), frame(50, 65000), frame(55, 66000)
        for bad in (frame(50, 65000, skew=-1), frame(50, 65000, skew=6001),
                    frame(50, 65000, skew=2001), last, frame(60, 65000)):
            self.assertNotIn('stage', self.run_probe((start, bad, bad), 'snapshot'))
        self.assertNotIn('stage', self.run_probe((start, cool, cool), 'snapshot', MOCK_DELAY='1'))
        self.assertNotIn('stage', self.run_probe((start, cool, cool), 'snapshot', MOCK_STALE='1'))
        row = self.run_probe((start, cool, cool), 'snapshot', MOCK_STALE_COMMIT='1')
        self.assertEqual(row['stage'], 'ready')
        for bad in (frame(50, 66000), frame(50, 65000, cpu=63000), frame(50, 65000, samples=501),
                    frame(55, 66000, samples=500), frame(60, 66000)):
            self.assertNotIn('stage', self.run_probe((start, cool, bad), 'snapshot'))
            self.assertEqual(self.run_probe((start, cool, cool, bad), 'snapshot')['stage'], 'ready')
        self.assertEqual(self.run_probe((start, cool, cool, last), 'ok')['t'], 55)
        self.assertEqual(self.run_probe((frame(40, 60000), start, cool), 'ok')['t'], 50)
        self.assertEqual(self.run_probe((start, frame(50, 61000, speed=84), last), 'ok')['t'], 55)
        self.assertNotIn('stage', self.run_probe((cool, last, frame(60, 60000)), 'snapshot'))

    def test_stage_survives_failed_load_and_process_exit(self):
        blobs = frame(45, 73000), frame(50, 75000), frame(55, 77000)
        self.assertEqual(self.run_probe(blobs, 'framework', MOCK_MISSING='yes')['stage'], 'load')
        row = self.run_probe(blobs, 'interrupted', MOCK_EXIT='yes')
        self.assertEqual((row['stage'], row['t'], row['gpu_mc']), ('load', 55, 77000))

    def test_one_supervised_worker_and_unavailable_outcomes(self):
        blobs = frame(45, 73000), frame(50, 75000), frame(50, 75000)
        for override, expected in (('MOCK_DENIED', 'spawn_denied'), ('MOCK_UNAVAILABLE', 'spawn_unavailable'),
                                   ('MOCK_UID', 'identity_error'), ('MOCK_SIGNAL', 'child_signal'),
                                   ('MOCK_HOT', 'thermal'), ('MOCK_CHILD_EXIT', 'child_exit')):
            with self.subTest(override=override):
                row = self.run_probe(blobs, expected, 'supervise', **{override: '1'})
                self.assertFalse(row['ok'])
                if expected == 'child_signal':
                    self.assertEqual((row['child'], row['stage']), ('SIGTERM', 'load'))
        row = self.run_probe(blobs, 'ok', 'supervise')
        self.assertEqual((row['child'], row['checked'], row['t']), ('exit_ok', 65536, 55))
        worker = subprocess.run([self.root / 'supervise', '--single-worker'], cwd=self.root,
                                env=ENV, timeout=3, capture_output=True)
        self.assertEqual((worker.returncode, worker.stdout), (2, b''))

    def test_signal_exit_and_existing_handler_in_isolated_child(self):
        blobs = frame(45, 73000), frame(50, 75000), frame(55, 77000)
        self.run_probe(blobs, 'framework', 'signal', MOCK_IMAGES='1', MOCK_MISSING='1')
        row = self.run_probe(blobs, 'fault', 'signal', MOCK_ABORT='1')
        self.assertEqual((row['fault'], row['image'], row['stage']), ('SIGABRT', 'other', 'load'))
        prior = self.run_probe(blobs, 'interrupted', 'signal', MOCK_ABORT='1', MOCK_PRIOR='1')
        self.assertNotIn('fault', prior)

    def test_cooled_then_offscreen_metal(self):
        for mode in ('poll', 'callback', 'copy'):
            row = self.run_probe((frame(45, 85000), frame(50, 80000), frame(55, 79999)), 'ok', mode)
            size = 32768 if mode == 'copy' else 65536
            self.assertEqual((row['t'], row['checked'], row['mismatches']), (55, size, 0))

    def test_build_and_host_control(self):
        builder = runpy.run_path(str(TOOL / 'build.py'))
        exe = builder['build'](self.root)
        self.assertEqual(exe, self.root / 'bin/tb321fu-gpu27')
        self.assertEqual(subprocess.check_output(['lipo', '-archs', exe], env=ENV).strip(), b'arm64e')
        self.assertNotIn(b'.framework/', subprocess.check_output(['otool', '-L', exe], env=ENV))
        self.assertNotIn(b'addCompletedHandler:', exe.read_bytes())
        cb = builder['build'](self.root / 'control', callback=True)
        self.assertIn(b'addCompletedHandler:', cb.read_bytes())
        copy = builder['build'](self.root / 'copy-only', copy_only=True)
        self.assertNotIn(b'renderCommandEncoderWithDescriptor:', copy.read_bytes())
        self.assertNotIn(b'MTLTextureDescriptor', copy.read_bytes())
        self.assertIn(b'copyFromBuffer:sourceOffset:toBuffer:destinationOffset:size:', copy.read_bytes())
        self.assertIn(b'"fault":"SIGSEGV"', copy.read_bytes())
        supervised = builder['build'](self.root / 'supervised', supervise=True)
        self.assertIn(b'/usr/libexec/tb321fu-gpu27', supervised.read_bytes())
        self.assertNotIn(b'_posix_spawn', exe.read_bytes())
        for option in ('callback', 'copy_only'):
            with self.assertRaises(ValueError):
                builder['build'](self.root, supervise=True, **{option: True})
        mac = builder['build_executable'](self.root / 'mac', host=True)
        self.assertEqual(subprocess.run([mac, '--timed-probe'], env=ENV, timeout=4).returncode, 2)
        row = json.loads(subprocess.check_output([mac, '--host-test'], env=ENV, timeout=10))
        self.assertEqual((row['platform'], row['ok'], row['checked']), ('macos', True, 65536))


if __name__ == '__main__':
    unittest.main()
