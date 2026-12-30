# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the v13 main/worker handoff and the real time serializer without media."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'tools/tb321fu-swdecode27'


def program():
    src = (ROOT / 'EarlyAsset85.m').read_text()
    wire = (ROOT / 'Progress27.h').read_text()
    job = src[src.index('@interface TbEarlyAssetJob85'):src.index('static NSURL *verified_url')]
    run = src[src.index('#if TB_SWDECODE_PIXEL_PREP121\nstatic uint64_t worker_cpu121'):]
    emit = wire[wire.index('static int emit_prep121'):wire.index('#endif\nstatic unsigned measured;')]
    return PRELUDE + job + DOUBLE + run + '\n' + emit + CHECK


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64', 'needs arm64 macOS')
class PreparationClock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.td = Path(tmp.name)
        cls.env = dict(os.environ, TMPDIR=tmp.name, HOME=tmp.name, CLANG_MODULE_CACHE_PATH=tmp.name + '/modules')
        cls.env.pop('SDKROOT', None)
        (cls.td / 'trial.m').write_text(program())
        (cls.td / 'EarlyAsset85.h').write_bytes((ROOT / 'EarlyAsset85.h').read_bytes())
        cls.exe = cls.td / 'clock'
        extra = []
        if os.getenv('TB_SW_MAP113_SANITIZE') == '1':
            extra = ['-fsanitize=address,undefined', '-fno-sanitize-recover=all']
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-std=gnu17', '-fobjc-arc', '-fblocks',
                        '-Wall', '-Wextra', '-Werror', '-O2', *extra, 'trial.m', '-o', cls.exe,
                        '-framework', 'Foundation', '-framework', 'CoreFoundation'],
                       check=True, env=cls.env, cwd=cls.td, timeout=30)
        imports = subprocess.check_output(['nm', '-u', cls.exe], text=True, env=cls.env, cwd=cls.td, timeout=5)
        for name in ('_OBJC_CLASS_$_AVURLAsset', '_AVAsset', '_AVURLAsset', '_VTDecompression'):
            if name in imports:
                raise AssertionError('unexpected media dependency ' + name)

    def run_trial(self, key):
        p = subprocess.run([self.exe, key], capture_output=True, text=True,
                           env=self.env, cwd=self.td, timeout=12)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, key + '\n')

    def test_endpoints(self):
        self.run_trial('clock')

    def test_report(self):
        self.run_trial('emit')

    def test_handoff(self):
        self.run_trial('handoff')

    def test_late_worker(self):
        self.run_trial('late')


PRELUDE = r'''
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <dispatch/dispatch.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#define TB_SWDECODE_PIXEL_PREP121 1
#define TB_SWDECODE_PIXEL_HEVC118 1
#define TB_SWDECODE_EARLY_ASSET 1
#include "EarlyAsset85.h"

#define CHECK121(expr) do { if (!(expr)) { fprintf(stderr, "failed %d %s\n", __LINE__, #expr); exit(21); } } while (0)
enum path121 { Good, Missing, NoAsset, Exception, Late, Expired };
static enum path121 route;
static dispatch_group_t jobs;
static dispatch_semaphore_t reached, resume;
static atomic_uint created, cancelled, cpu_calls, enqueued;
static atomic_uint_fast64_t now;
static int bad_cpu;
static struct timespec cpu;
static uint64_t wall121(clockid_t which) {
    CHECK121(which == CLOCK_MONOTONIC_RAW);
    return atomic_fetch_add(&now, 10000);
}
static int clock121(clockid_t which, struct timespec *out) {
    CHECK121(which == CLOCK_THREAD_CPUTIME_ID);
    *out = cpu;
    out->tv_nsec += atomic_fetch_add(&cpu_calls, 1) * 1000;
    return bad_cpu;
}
static void enqueue121(dispatch_queue_t q, dispatch_block_t block) {
    ++enqueued;
    dispatch_group_async(jobs, q, block);
}
static dispatch_time_t limit121(void) { return dispatch_time(DISPATCH_TIME_NOW, 3*NSEC_PER_SEC); }
#define clock_gettime_nsec_np wall121
#define clock_gettime clock121
#define dispatch_async enqueue121
'''

DOUBLE = r'''
static NSURL *verified_url(TbEarlyAssetJob85 *job, uint64_t until_ns) {
    if (route == Missing || !active(job, until_ns)) return nil;
    return [NSURL fileURLWithPath:@"/synthetic.mp4"];
}
#define AVAssetReferenceRestrictionForbidAll 1
#define AVURLAssetReferenceRestrictionsKey @"reference"
#define AVURLAssetOverrideMIMETypeKey @"mime"
#define AVURLAssetAllowsCellularAccessKey @"cell"
#define AVURLAssetAllowsExpensiveNetworkAccessKey @"expensive"
#define AVURLAssetAllowsConstrainedNetworkAccessKey @"constrained"
#define AVURLAsset FixtureAsset121
@interface FixtureAsset121 : NSObject
-(instancetype)initWithURL:(NSURL *)url options:(NSDictionary *)options;
-(void)cancelLoading;
@end
@implementation FixtureAsset121
-(instancetype)initWithURL:(NSURL *)url options:(NSDictionary *)options {
    CHECK121(![NSThread isMainThread] && url.isFileURL);
    CHECK121([options[@"mime"] isEqual:@"video/mp4"] && [options[@"reference"] intValue] == 1);
    for (NSString *key in @[@"cell", @"expensive", @"constrained"])
        CHECK121([options[key] isEqual:@NO]);
    ++created;
    if (route == NoAsset) return nil;
    if (route == Exception) @throw [NSException exceptionWithName:@"fixture" reason:nil userInfo:nil];
    if (route == Late) {
        dispatch_semaphore_signal(reached);
        CHECK121(!dispatch_semaphore_wait(resume, limit121()));
    }
    if (route == Expired) atomic_store(&now, 3000000000ULL);
    return [super init];
}
-(void)cancelLoading { ++cancelled; }
@end
'''

CHECK = r'''
static void endpoints(void) {
    // Reset between calls. clock121 increments just once for each direct check.
    #define CASE(s, n, bad, want) do { \
        cpu = (struct timespec){(s), (n)}; bad_cpu = (bad); cpu_calls = 0; \
        CHECK121(worker_cpu121() == (want)); \
        CHECK121(cpu_calls == 1); \
    } while (0)
    CASE(0, 0, 0, 0);
    CASE(12, 999999999, 0, 12999999999ULL);
    CASE(1, 2, -1, UINT64_MAX);
    CASE(-1, 0, 0, UINT64_MAX);
    CASE(0, -1, 0, UINT64_MAX);
    CASE(0, 1000000000, 0, UINT64_MAX);
    CASE(18446744073LL, 709551614, 0, UINT64_MAX-1);
    CASE(18446744073LL, 709551616, 0, UINT64_MAX);
    CASE(18446744074LL, 0, 0, UINT64_MAX);
    #undef CASE
}
static void expect121(struct SWPrep121 p, uint64_t at, const char *value) {
    char line[96];
    int n = emit_prep121(line, sizeof line, &p, at);
    if (!value) { CHECK121(n == -1); return; }
    CHECK121(n == (int)strlen(value) && !strcmp(line, value));
    char tiny[10];
    CHECK121(emit_prep121(tiny, sizeof tiny, &p, at) == n && tiny[9] == 0);
}
static void reports(void) {
    struct SWPrep121 p = {.gate=1, .start=1000, .finish=43001,
        .asset={.submitted=2000,.entered=3999,.verified=6000,.begin=7100,.end=38099,
                .drained=42000,.cpu_begin=1000,.cpu_end=30999}};
    expect121(p, 43001, ",\"prep\":[42,1,2,30,3,29]}\n");
    expect121(p, 43000, NULL);
    #define REJECT(key, v) do { struct SWPrep121 q=p; q.key=v; expect121(q,43001,NULL); } while (0)
    REJECT(gate, 0);
    REJECT(start, 0);
    REJECT(asset.submitted, 999);
    REJECT(asset.entered, 1999);
    REJECT(asset.verified, 3998);
    REJECT(asset.begin, 5999);
    REJECT(asset.end, 7099);
    REJECT(asset.drained, 38098);
    REJECT(finish, 41999);
    #undef REJECT
    const char *missing = ",\"prep\":[42,1,2,30,3,null]}\n";
    p.asset.cpu_end=32000; expect121(p,43001,missing);
    p.asset.cpu_end=999; expect121(p,43001,missing);
    p.asset.cpu_end=UINT64_MAX; expect121(p,43001,missing);
    p.asset.cpu_begin=UINT64_MAX; expect121(p,43001,missing);
    p.asset.cpu_end=0; expect121(p,43001,missing);
    p.asset.cpu_begin=0;
    expect121(p,43001,",\"prep\":[42,1,2,30,3,0]}\n");
    p = (struct SWPrep121){.gate=1,.start=1,.finish=1500000000ULL,
        .asset={.submitted=1,.entered=1,.verified=1,.begin=1,.end=1500000000ULL,
                .drained=1500000000ULL,.cpu_begin=0,.cpu_end=1499999999ULL}};
    expect121(p,p.finish,",\"prep\":[1499999,0,0,1499999,0,1499999]}\n");
    ++p.finish;
    expect121(p,p.finish,NULL);
}
struct Gate121 { unsigned calls; bool deny; };
static bool allowed121(void *v) {
    struct Gate121 *g = v;
    CHECK121([NSThread isMainThread] && g && g->calls < 1500);
    ++g->calls;
    if (route == Late && g->calls == 2) {
        CHECK121(!dispatch_semaphore_wait(reached, limit121()));
        return false;
    }
    return !g->deny;
}
static void one_run(enum path121 key, int fail_clock) {
    route = key;
    now = 1000; created = cancelled = cpu_calls = enqueued = 0; bad_cpu = fail_clock;
    jobs = dispatch_group_create();
    reached = dispatch_semaphore_create(0);
    resume = dispatch_semaphore_create(0);
    struct Gate121 g = {0};
    struct SWAsset121 zero = {0}, out;
    memset(&out, 0xAA, sizeof out);
    const uint64_t limit = 2000000000ULL;
    bool ok = tb_sw_early_asset121(allowed121, &g, limit, &out);
    CHECK121(enqueued == 1 && ok == (key == Good) && g.calls >= 2);
    if (key != Good) CHECK121(!memcmp(&out, &zero, sizeof out));
    unsigned calls = g.calls;
    if (key == Late) {
        CHECK121(g.calls == 2 && created == 1 && !cancelled);
        // Reuse caller space while the worker is still holding its asset.
        memset(&out, 0xB4, sizeof out);
        g.deny = true;
        dispatch_semaphore_signal(resume);
    }
    CHECK121(!dispatch_group_wait(jobs, limit121()));
    CHECK121(g.calls == calls && created == (key != Missing));
    CHECK121(cancelled == (key == Good || key == Late || key == Expired));
    if (key == Late) {
        unsigned char expected[sizeof out]; memset(expected, 0xB4, sizeof expected);
        CHECK121(!memcmp(&out, expected, sizeof out));
    } else if (ok) {
        CHECK121(out.submitted == 1000 && out.entered == 11000 && out.verified == 31000);
        CHECK121(out.begin == 51000 && out.end == 61000 && out.drained == 81000);
        CHECK121(cpu_calls == 2);
        if (fail_clock) CHECK121(out.cpu_begin == UINT64_MAX && out.cpu_end == UINT64_MAX);
        else CHECK121(out.cpu_begin == 0 && out.cpu_end == 1000);
    }
}
static void handoff(void) {
    struct Gate121 g = {.deny = true};
    struct SWAsset121 out = {.begin = 30};
    CHECK121(!tb_sw_early_asset121(allowed121, &g, 30, NULL) && !g.calls);
    CHECK121(!tb_sw_early_asset121(NULL, &g, 30, &out) && !g.calls && !out.begin);
    CHECK121(!tb_sw_early_asset121(allowed121, &g, 30, &out) && g.calls == 1 && !enqueued);
    one_run(Good, 0);
    one_run(Good, -1);
    one_run(Missing, 0);
    one_run(NoAsset, 0);
    one_run(Exception, 0);
    one_run(Expired, 0);
}
int main(int argc, char **argv) {
    @autoreleasepool {
        CHECK121(argc == 2);
        if (!strcmp(argv[1],"clock")) endpoints();
        else if (!strcmp(argv[1],"emit")) reports();
        else if (!strcmp(argv[1],"handoff")) handoff();
        else if (!strcmp(argv[1],"late")) {
            for (int i=0;i<12;++i) one_run(Late, 0);
        } else return 2;
        puts(argv[1]);
    }
    return 0;
}
'''


if __name__ == '__main__':
    unittest.main()
