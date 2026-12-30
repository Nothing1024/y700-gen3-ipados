# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic 500 ms event-loop replay. No real Mach, sysctl or transport calls."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

wire = runpy.run_path(str(Path(__file__).with_name('test_ipados27_hostsched_wire26.py')))
TOOL, ENV, FLAGS = (wire[name] for name in ('TOOL', 'ENV', 'FLAGS'))
CASES = ('delayed', 'no_client', 'no_more', 'accept_error', 'partial', 'late_first',
         'hangup', 'poll_error', 'closed', 'stale', 'invalid', 'unavailable',
         'no_host', 'stats_error', 'expired_denied', 'vm_denied', 'late_page', 'late_vm', 'late_name', 'late_stats')

POLL = r"""
static const char *scenario;
static unsigned at[6], listener_closed;
static int mode(const char *s) { return !strcmp(s, scenario); }
static int fake_poll(struct pollfd *f, nfds_t n, int ms) {
    assert(n == 1 && f[0].fd == Listener && ms > 0 && ms <= 500);
    elapsed = 0;
    assert(++tick <= 40);
    f[0].revents = 0;
    if (tick == 10) {
        if (mode("hangup")) f[0].revents = POLLHUP;
        if (mode("closed")) f[0].revents = POLLNVAL;
        if (mode("poll_error")) f[0].revents = POLLERR;
    }
    if (mode("no_client")) return 0;
    if (tick == 2 && !mode("late_first")) f[0].revents = POLLIN;
    if (!mode("no_more") && !mode("stale") && !mode("accept_error") && !mode("partial") &&
            (tick == 15 || tick == 16 || tick == 26 || tick == 27 || tick == 30))
        f[0].revents = POLLIN;
    return f[0].revents != 0;
}
"""

REPLY = r"""
static struct snapshot current;
static int fake_oid(const char *name, void *out, size_t *size, void *input, size_t n) {
    assert(!input && !n);
    if (!strcmp(name, "kern.tb321fu.snapshot27")) {
        assert(*size == sizeof(current));
        if (mode("unavailable") && tick >= 10 && tick < 13) { errno = EAGAIN; return -1; }
        unsigned g = mode("stale") && tick < 24 ? 1 : group();
        const char *tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
        for (unsigned i = 0; i < 3; ++i) {
            uint32_t *r = current.words[i];
            memcpy(r,tags[i],8);
            r[2] = (5+g)*5;
            r[3] = 1000*r[2];
            r[5] = 5+g;
            if (i) r[62] = current.words[0][63];
            r[63] = crc32_record(r);
        }
        if (tick == 10 && mode("invalid")) current.words[1][63] ^= 1;
        memcpy(out, &current, sizeof(current));
        return 0;
    }
    if (!strcmp(name, "kern.tb321fu.early27")) {
        ++early; errno = ENOENT; return -1;
    }
    if (!strcmp(name, "kern.tb321fu.sensorcounts27")) {
        assert(*size == 60);
        ++sensors;
        if (tick == 16) { errno = EIO; return -1; }
        uint32_t s[15] = {current.words[0][2], current.words[0][3], current.words[0][63], tick};
        memcpy(out,s,*size);
        return 0;
    }
    assert(!strcmp(name, "kern.tb321fu.loadhistory27") && *size == sizeof(archive));
    ++loads;
    memset(archive,(int)tick,*size);
    memcpy(out,archive,*size);
    return 0;
}
static int fake_close(int fd) {
    if (fd == Listener) { assert(++listener_closed == 1); return 0; }
    assert(fd == Peer);
    if (mode("partial")) { assert(used == 73); return 0; }
    assert(used == FRAME && !memcmp(bytes,&current,sizeof(current)));
    ++completed;
    uint32_t r[64];
    memcpy(r,bytes+768,sizeof(r));
    assert(!memcmp(r,"TBG2SNS3",8) && r[2] == current.words[0][2] && r[3] == current.words[0][3]);
    assert(r[62] == current.words[0][63] && r[63] == crc32_record(r));
    assert(r[4] == (tick == 16 ? EIO : 0) && r[5] == (tick == 16 ? 0 : tick));
    assert(r[17] == 500*at[group()] && r[18] == 1234);
    assert(r[20] == (fault("no_host") ? KERN_FAILURE : fault("vm_denied") ? KERN_PROTECTION_FAILURE : 0));
    assert(r[21] == (fault("no_host") ? KERN_FAILURE : fault("expired_denied") ? KERN_PROTECTION_FAILURE : 0));
    assert(r[49] == (fault("no_host") ? KERN_FAILURE : fault("stats_error") ? (uint32_t)-303 : 0));
    assert(r[50] == (r[49] ? 0 : group()));
    assert(r[54] == (r[21] ? 0 : UINT32_MAX));
    for (unsigned i=1024; i<FRAME; i++) assert(bytes[i] == tick);
    return 0;
}
int main(int argc, char **argv) {
    assert(argc == 2);
    scenario = argv[1];
    int result = serve(43271,43279,20000,25000,12000);
    int invalid = mode("hangup") || mode("closed") || mode("poll_error") || mode("invalid");
    assert(result == invalid);
    assert(opened == 1 && listener_closed == 1 && early >= 1 && early <= 3);
    unsigned cutoff = ALIGNED && (mode("late_page") || mode("late_vm"));
    assert(granted == releases && returned == pages && expired_reads + cutoff == pages);
    assert(at[5] == 0 && vm_reads + (ALIGNED && mode("late_page")) == pages && bases <= expired_reads);
    if (mode("no_client")) assert(!hosts && !loads && !sensors && !accepts);
    else if (mode("accept_error") || mode("partial")) assert(!completed && hosts == 1 && at[1] == 2);
    else if (invalid || mode("stale")) assert(hosts == 1 && completed == 1 && tick == (invalid ? 10 : 24));
    else if (mode("late_page") || mode("late_vm")) {
        assert(hosts == 2 && completed == 1 && loads == 1 && releases == 1);
        assert(defaults == 1 && stats == 1);
    } else if (mode("late_name") || mode("late_stats")) {
        assert(hosts == 2 && completed == 1 && loads == 1 && releases == 2);
        assert(stats == 1u + mode("late_stats"));
    } else if (mode("no_more")) {
        assert(completed == 1 && sensors == 1 && loads == 1 && at[1] == 2);
        assert(hosts == (ALIGNED ? 4 : 1));
    } else {
        assert(sensors == completed && loads == completed && accepts == completed);
        assert(completed == 6u - mode("late_first"));
        assert(hosts == 4u - mode("late_first"));
        assert(at[1] == (mode("late_first") ? 0 : 2));
        assert(at[2] == ((!ALIGNED || mode("late_first")) ? 15 : mode("unavailable") ? 13 : 10));
        assert(at[3] == (ALIGNED ? 20 : 26) && at[4] == 30);
    }
    printf("%u %u %u %u\n",at[1],at[2],at[3],at[4]);
    return 0;
}
"""


def harness():
    # Reuse the SNS3 transport and error-injection mocks with a different clock.
    src = wire['harness']()
    src = src.replace('static const char *scenario;', '')
    src = src[:src.index('static int fake_poll(')] + POLL + src[src.index('static int fake_accept('):]
    src = src[:src.index('static void check_vm(')] + src[src.index('#undef mach_task_self'):]
    src = '#include <stdio.h>\n' + src[:src.index('static struct snapshot current;')] + REPLY
    for a,b in (
        ('++vm_reads;', '++vm_reads; if (fault("late_vm")) elapsed = 12000000000ull;'),
        ('*size = fault("page_zero")', 'if (fault("late_page")) elapsed = 12000000000ull; *size = fault("page_zero")'),
        ('++accepts == tick);','++accepts); if (mode("accept_error")) return -1;'),
        ('if (n > 73)', 'if (mode("partial") && used) return -1; if (n > 73)'),
        ('(tick + 1) / 2','1 + tick / 10'),
        ('((1ull << 32) - 11000 + 5000ull * tick)', '(500ull * tick)'),
        ('assert(++hosts == group() && tick % 2);',
         'assert(tick && group() < 6 && !at[group()]); at[group()] = tick; ++hosts;'),
    ):
        assert src.count(a) == 1
        src = src.replace(a,b)
    return src


def simulate(folder, tool, aligned):
    obj = Path(folder)/'time'
    args = ['-std=c11','-O1','-Wall','-Wextra','-Werror','-I',tool,*FLAGS,'-DFRAME=6784',
            f'-DALIGNED={int(aligned)}','-DSIMULATE_REV3=0','-x','c','-','-o',obj]
    lli = shutil.which('lli')
    tools = Path(lli).resolve().parent if lli else None
    if tools and (tools/'clang').is_file() and (tools/'llvm-nm').is_file():
        sdk = subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'],env=ENV,text=True).strip()
        cc = [tools/'clang','-isysroot',sdk,'-emit-llvm','-c','-fsanitize=undefined,local-bounds','-fsanitize-trap=all']
        reader, execute = tools/'llvm-nm', [lli,obj]
    else:
        cc = ['xcrun','clang','-fsanitize=address,undefined','-fno-sanitize-recover=all']
        reader, execute = 'nm', [obj]
    subprocess.run([*cc,*args],env=ENV, input=harness().encode(),check=True)
    symbols = {s.lstrip('_') for s in subprocess.check_output([reader,'-u',obj],env=ENV,text=True).split()}
    assert not symbols & {'bind','socket','connect','poll','accept','send','sysctlbyname','mach_host_self',
        'mach_port_deallocate','host_page_size','host_statistics','host_statistics64',
        'processor_set_default','processor_set_statistics','clock_gettime_nsec_np'}
    return {case:list(map(int,subprocess.check_output([*execute,case],env=ENV,timeout=5).split()))
            for case in CASES}


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple public headers')
class Alignment(unittest.TestCase):
    def test_observe_after_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = simulate(tmp, TOOL, True)
        self.assertEqual(results['delayed'], [2,10,20,30])
        self.assertEqual(results['no_client'], [0,0,0,0])
        self.assertEqual(results['no_more'], [2,10,20,30])
        self.assertEqual(results['late_first'], [0,15,20,30])
        self.assertEqual(results['unavailable'], [2,13,20,30])


if __name__ == '__main__':
    unittest.main()
