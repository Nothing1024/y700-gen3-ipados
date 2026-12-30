# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in first-frame CPU diagnostics. Synthetic data, no media, app link or device."""
import contextlib
import io
import os
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


TESTS = Path(__file__).resolve().parent
APP = TESTS.parent / "tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP / "delivery_cpu186_build.py"))
BASE = TOOL["BASE"]
FLAG = "-DCHECK27_PROCESS_CPU186=1"
HOST = sys.platform == "darwin" and shutil.which("xcrun")
APPLE = unittest.skipUnless(HOST, "requires the macOS host SDK")
UI = (APP / "Check27Delivery.m").read_text(encoding="utf-8")


def configs(files, tool):
    project = plistlib.loads(files[tool["PBX"]])
    objects = project["objects"]
    target, = (objects[k] for k in objects[project["rootObject"]]["targets"])
    keys = objects[target["buildConfigurationList"]]["buildConfigurations"]
    return {objects[k]["name"]: objects[k]["buildSettings"] for k in keys}


def host_case(source, *flags, reject=False):
    """Compile a tiny local host test. All clocks, rusage and scheduling are doubles."""
    with tempfile.TemporaryDirectory() as path:
        tmp = Path(path)
        env = dict(os.environ, HOME=path, TMPDIR=path, XCRUN_NO_CACHE="1",
                   CLANG_MODULE_CACHE_PATH=str(tmp / "modules"))
        env.pop("SDKROOT", None)
        cc = ["xcrun", "--sdk", "macosx", "clang", "-I", APP, "-std=gnu11", "-fno-modules", *flags]
        if reject:
            check = subprocess.run([*cc, "-fsyntax-only", "-x", "c", "-"], input=source,
                                   text=True, cwd=tmp, env=env, capture_output=True, timeout=45)
            if not check.returncode:
                raise AssertionError("incompatible CPU186 mode compiled")
            return check.stderr
        src = tmp / "check.m"
        src.write_text(source, encoding="utf-8")
        binary = tmp / "check"
        subprocess.run([*cc, "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                        "-fobjc-arc", "-fblocks", "-Os", "-framework", "Foundation",
                        "-framework", "CoreFoundation", src, "-o", binary],
                       cwd=tmp, env=env, check=True, timeout=45)
        return subprocess.check_output([binary], cwd=tmp, env=env, text=True, timeout=15)


class DeliveryCPU186(unittest.TestCase):
    def test_requires_exact_opt_in(self):
        self.assertEqual(TOOL["FLAG"], FLAG)
        self.assertEqual(BASE["flags"](False, False), ())
        self.assertNotIn(TOOL["HEADER"], BASE["HEADERS"])
        for tool, args in ((TOOL, []), (TOOL, ["--process-cpu18"]),
                           (TOOL, ["--process-cpu186", "--pool-shared"]),
                           (TOOL, ["--process-cpu186", "--main720"]),
                           (BASE, ["--process-cpu186"])):
            main = tool["main"]
            with self.subTest(args=args), patch.object(sys, "argv", ["test", *args]), \
                    patch.dict(main.__globals__, sources=self.fail, build=self.fail, export=self.fail), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main()
            self.assertEqual(error.exception.code, 2)
        calls = []
        main = TOOL["main"]
        with patch.object(sys, "argv", ["test", "--process-cpu186"]), \
                patch.dict(main.__globals__, sources=lambda: calls.append(1),
                           build=self.fail, export=self.fail), contextlib.redirect_stdout(io.StringIO()):
            main()
        self.assertEqual(calls, [1])
        build = TOOL["build"]
        steps = []
        with patch.dict(build.__globals__,
                        verify=lambda folder: steps.append(("verify", folder)),
                        audit=lambda product: steps.append(("audit", product))), \
                patch.dict(TOOL["SYSTEM"], run=lambda *args: steps.append(("link", args))):
            # All three operations are inert doubles. No files are created.
            product = build(Path("mock-source"), Path("mock-output"))
        self.assertEqual([step for step, _ in steps], ["verify", "link", "audit"])
        self.assertEqual(steps[0][1], Path("mock-source"))
        self.assertEqual(steps[1][1].count(FLAG), 1)
        self.assertIn("-Wl,-no_adhoc_codesign", steps[1][1])
        self.assertEqual(steps[1][1][-2:], ("-o", product))
        self.assertEqual(steps[2][1], product)

    def test_audit_rejects_wrong_mode_or_missing_marker(self):
        imports = BASE["delivery_imports"]() | {"_AVMediaTypeAudio", "_fstat", "_clock_gettime", "_getrusage"}
        marker = TOOL["STAMP"]

        def audit(names, data):
            binary = SimpleNamespace(read_bytes=lambda: data)
            with patch.dict(TOOL["SYSTEM"], sdk_imports=lambda *args: list(names)):
                TOOL["audit"](binary)

        audit(imports, marker)
        for removed in ("_getrusage", "_clock_gettime", "_clock_gettime_nsec_np", "_AVMediaTypeAudio"):
            with self.subTest(removed=removed), self.assertRaises(ValueError):
                audit(imports - {removed}, marker)
        for data in (b"", marker + marker):
            with self.subTest(data=data), self.assertRaises(ValueError):
                audit(imports, data)
        with self.assertRaises(ValueError):
            audit(imports | {"_AVPlayer"}, marker)

    def test_no_unconditional_sampler_or_new_tasks(self):
        guarded = re.compile(r"^#if defined\(CHECK27_PROCESS_CPU186\)\n(.*?)^#endif$", re.M | re.S)
        default = guarded.sub("", UI)
        self.assertNotRegex(default, r"CPU186|DeliveryCost186|_?cost(?:Label)?186|frozen186|text186")
        additions = "\n".join(guarded.findall(UI))
        header = (APP / TOOL["HEADER"]).read_text(encoding="utf-8")
        self.assertEqual(header.count("getrusage("), 1)
        self.assertIn("getrusage(RUSAGE_SELF,", header)
        self.assertEqual(header.count("CLOCK_THREAD_CPUTIME_ID"), 1)
        self.assertEqual(header.count("CLOCK_MONOTONIC_RAW"), 2)
        for token in ("RUSAGE_CHILDREN", "host_processor", "task_info(", "proc_pid", "thread_info(",
                      "dispatch_", "NSTimer", "NSLog", "sleep(", "fopen(", "clock_gettime_nsec_np("):
            self.assertNotIn(token, additions + header)
        self.assertEqual(UI.count("CPU186Now()"), 2)
        self.assertEqual(UI.count("CPU186Put("), 3)
        self.assertEqual(UI.count("CPU186Text("), 1)

        def ordered(start, end, *events):
            section = UI[UI.index(start):UI.index(end, UI.index(start) + 1)]
            offsets = [section.index(event) for event in events]
            self.assertEqual(offsets, sorted(offsets))

        ordered("- (void)dispatchWork:", "- (void)pulse:", "dispatch_group_async(group,_queue,",
                "if (job.now)", "CPU186Point before186 = CPU186Now();", "[job prepare]",
                "[job send]", "[job read:generation until:end]", "CPU186Diff(before186, CPU186Now())",
                "dispatch_group_notify(group,dispatch_get_main_queue()", "[weak receive:facts")
        ordered("- (void)finish:", "- (void)cancel:", "_job = nil", "_canAnswer = observe && first",
                "CPU186Close(_cost186, _canAnswer && _policy.returned)", "dispatch_group_async(drained",
                "[job clear]", "CPU186Text(frozen186, decoded186)", "dispatch_group_notify(drained",
                "if (activeTicket != job) return;", "activeTicket = nil", "page->_costLabel186.text")
        ordered("- (void)begin:", "- (void)answer:", "_cost186 = (CPU186Run){0};",
                "_costLabel186.hidden = YES;", "_job = activeTicket = job;")

    @APPLE
    def test_isolated_project_settings(self):
        off, on = BASE["sources"](), TOOL["sources"]()
        self.assertEqual(off.keys() - on.keys(), {BASE["PBX"]})
        self.assertEqual(on.keys() - off.keys(), {TOOL["PBX"], TOOL["HEADER"]})
        self.assertEqual({k for k in off.keys() & on.keys() if off[k] != on[k]}, {"Info.plist"})
        original = plistlib.loads(off["Info.plist"])
        original["CFBundleDisplayName"] = "首帧计时"
        self.assertEqual(original, plistlib.loads(on["Info.plist"]))
        before, after = configs(off, BASE), configs(on, TOOL)
        self.assertEqual(set(before), {"Debug", "Release"})
        self.assertEqual(set(before), set(after))
        for mode in before:
            with self.subTest(mode=mode):
                settings = before[mode]
                self.assertFalse(any("CPU186" in x for x in settings["OTHER_CFLAGS"]))
                settings["OTHER_CFLAGS"].append(FLAG)
                settings["PRODUCT_BUNDLE_IDENTIFIER"] += "CPU186"
                self.assertEqual(settings, after[mode])

    @APPLE
    def test_header_rejects_incompatible_modes(self):
        flags = [(), ("-DCHECK27_PROCESS_CPU186=0",)]
        flags.extend((FLAG, "-D" + extra + "=1") for extra in
                     ("CHECK27_VIDEO_HUB", "CHECK27_DELIVERY_ACCESS168",
                      "CHECK27_DELIVERY_SHARED120", "CHECK27_DELIVERY_MAIN720147"))
        for case in flags:
            with self.subTest(flags=case):
                err = host_case('#include "DeliveryCost186.h"\n', *case, reject=True)
                self.assertIn("CPU186 is for the opt-in", err)

    @APPLE
    def test_api_errors_counters_and_independent_availability(self):
        self.assertIn("ok synthetic", host_case(BOUNDARY, FLAG))

    @APPLE
    def test_two_routes_preserve_dispatch_order_and_receipts(self):
        # Reuse the existing renderer/decoder doubles. Keep the production worker, policy,
        # receipt and dispatch methods intact, with a synchronous mock queue in this test only.
        kit = runpy.run_path(str(TESTS / "test_ipados27_delivery_ui97.py"))
        enum = UI[UI.index("typedef NS_ENUM(unsigned, D97Work)"):UI.index("@interface Check27Delivery :")]
        methods = UI[UI.index("- (void)receive:"):UI.index("- (void)pulse:")]
        fixture = kit["WORKER_TESTS"].split("int main(void)", 1)[0]
        self.assertEqual(ROUTES.count("// INSERT_PRODUCTION_METHODS"), 1)
        source = "\n".join([kit["DOUBLES"], kit["POLICY"], kit["JOB"], fixture, enum,
                            ROUTES.replace("// INSERT_PRODUCTION_METHODS", methods)])
        default = host_case(source)
        enabled = host_case(source, FLAG)
        self.assertEqual(default, enabled)
        rows = [line.split() for line in enabled.splitlines()]
        self.assertEqual([(int(r[0]), int(r[1])) for r in rows],
                         [(a, b) for a in range(2) for b in range(15)])
        for route in range(2):
            good = rows[route * 15]
            self.assertEqual(good[2:], ["WwMWwMmmWwMm", "1", str(route), "1", str(route + 1),
                                        "1", "1", "1", "0", "1"])
            for failed_clock in (11, 13, 14):
                self.assertEqual(rows[route * 15 + failed_clock][2:], good[2:])


BOUNDARY = r"""
// Inject known statuses into the same production code. No GPU/UI/media calls.
#import <Foundation/Foundation.h>
#include <assert.h>
#include <errno.h>
#include <sys/resource.h>
#include <time.h>

static int step, failAt;
static int hostClock(clockid_t id, struct timespec *out) {
    ++step;
    assert(step == 1 || step == 3 || step == 4);
    assert(id == (step == 3 ? CLOCK_THREAD_CPUTIME_ID : CLOCK_MONOTONIC_RAW));
    if (step == failAt) { errno = EIO; return -1; }
    *out = (struct timespec){.tv_sec=step};
    return 0;
}
static int hostUsage(int who, struct rusage *out) {
    ++step;
    assert(step == 2 && who == RUSAGE_SELF);
    if (step == failAt) { errno = EIO; return -1; }
    out->ru_utime.tv_sec = 7;
    out->ru_stime.tv_sec = 11;
    return 0;
}
#define getrusage hostUsage
#define clock_gettime hostClock
#include "DeliveryCost186.h"
#undef clock_gettime
#undef getrusage

int main(void) { @autoreleasepool {
    for (int bad = 0; bad <= 4; ++bad) {
        step = 0; failAt = bad;
        errno = EBUSY;
        CPU186Point p = CPU186Now();
        assert(errno == EBUSY && p.ok == (bad!=1 && bad!=4) && step == 4);
        assert(p.selfOK == (p.ok && bad!=2) && p.threadOK == (p.ok && bad!=3));
        if (!bad) assert(p.lo == 1000000000 && p.hi == 4000000000 &&
            p.threadNS == 3000000000 && p.userUS == 7000000 && p.systemUS == 11000000);
    }
    uint64_t u = 0;
    assert(!CPU186Scaled(-1,1,1000000,&u));
    assert(!CPU186Scaled(0,-1,1000000,&u));
    assert(!CPU186Scaled(1,1000000,1000000,&u));
    assert(!CPU186Scaled(1,1000000000,1000000000,&u));
    assert(!CPU186Scaled(1,0,0,&u));
    assert(!CPU186Scaled(INT64_MAX,0,1000000000,&u));
    assert(CPU186Scaled(18446744073,709551615,1000000000,&u) && u == UINT64_MAX);
    assert(!CPU186Scaled(18446744073,709551616,1000000000,&u));
    struct timespec lo = {0,100}, hi = {0,200}, worker = {0,500};
    struct rusage sample = {.ru_utime={1,999999},.ru_stime={2,5}};
    CPU186Point a = CPU186PointOf(0,0,0,lo,hi,worker,&sample);
    assert(a.ok && a.selfOK && a.threadOK && a.userUS == 1999999 && a.systemUS == 2000005);
    assert(!CPU186PointOf(-1,0,0,lo,hi,worker,&sample).ok);
    assert(!CPU186PointOf(0,0,0,lo,hi,worker,NULL).selfOK);
    assert(!CPU186PointOf(0,0,0,hi,lo,worker,&sample).ok);
    assert(!CPU186PointOf(0,0,0,(struct timespec){0},hi,worker,&sample).ok);
    assert(!CPU186PointOf(0,0,0,lo,hi,(struct timespec){0,-1},&sample).threadOK);
    sample.ru_stime.tv_usec = 1000000;
    assert(!CPU186PointOf(0,0,0,lo,hi,worker,&sample).selfOK);
    sample.ru_stime.tv_usec = 5; sample.ru_utime.tv_sec = -1;
    assert(!CPU186PointOf(0,0,0,lo,hi,worker,&sample).selfOK);
    CPU186Point b = a;
    b.lo = 1200; b.hi = 1400;
    CPU186Window zero = CPU186Diff(a,b);
    assert(zero.ok && zero.selfOK && zero.threadOK && !zero.userUS && !zero.systemUS && !zero.threadNS &&
           zero.wallNS == 1000 && zero.samplingNS == 300);
    b.userUS += 4; b.systemUS += 3; b.threadNS += 901;
    CPU186Window overlap = CPU186Diff(a,b);
    assert(overlap.ok && overlap.selfOK && overlap.threadOK && overlap.userUS == 4 && overlap.systemUS == 3 &&
           overlap.threadNS == 901 && overlap.wallNS == 1000);
    // The same CPU work can reach a process in split or combined API slots.
    for (int mode = 0; mode < 3; ++mode) {
        CPU186Point first = a, last = b;
        if (mode == 1) { first.systemUS = last.systemUS = 0; last.userUS = first.userUS + 7; }
        if (mode == 2) { first.userUS = last.userUS = 0; last.systemUS = first.systemUS + 7; }
        CPU186Run run = {0};
        CPU186Put(&run,0,CPU186Diff(first,last),CPU186Prepared);
        NSString *line = CPU186Text(run,NO);
        assert([line containsString:@"本进程 CPU 合计 / 当前工作线程合计 / 经过 / 两端采样跨度之和"]);
        assert([line containsString:@"准备 1 份　7 / <1 / 1 / <1"]);
        assert([line containsString:@"API 返回槽（用户 / 内核）"]);
        assert([line containsString:(mode==0 ? @"　4 / 3" : mode==1 ? @"　7 / 0" : @"　0 / 7")]);
        assert([line containsString:@"未确认分开计账"] && [line containsString:@"内核槽为 0 仍可能有系统活动"]);
    }
    for (int which = 0; which < 2; ++which) {
        struct rusage bad = {.ru_utime={1,999999},.ru_stime={2,5}};
        if (which) bad.ru_stime.tv_usec = 1000000;
        else bad.ru_utime.tv_sec = -1;
        CPU186Point first = CPU186PointOf(0,0,0,lo,hi,worker,&bad);
        CPU186Window invalid = CPU186Diff(first,b);
        assert(invalid.ok && invalid.threadOK && !invalid.selfOK);
        assert([CPU186Total(invalid) isEqual:@"—"]);
    }
    CPU186Window edge = overlap;
    edge.userUS = UINT64_MAX - 3;
    assert([CPU186Total(edge) isEqual:@"18446744073709551615"]);
    edge.userUS++;
    CPU186Run overflow = {0};
    CPU186Put(&overflow,0,edge,CPU186Prepared);
    NSString *overflowText = CPU186Text(overflow,YES);
    assert([overflowText containsString:@"准备 1 份　— / <1 / 1 / <1"]);
    assert([overflowText containsString:@"API 返回槽（用户 / 内核）　18446744073709551613 / 3"]);
    edge.systemUS = UINT64_MAX - 2; edge.userUS = 3;
    assert([CPU186Total(edge) isEqual:@"—"]);
    for (int i = 0; i < 7; ++i) {
        CPU186Point m = b;
        if (i == 0) m.lo = a.hi;
        if (i == 1) m.lo = a.hi - 1;
        if (i == 2) m.threadNS = a.threadNS - 1;
        if (i == 3) m.userUS = a.userUS - 1;
        if (i == 4) m.systemUS = a.systemUS - 1;
        if (i == 5) m.ok = false;
        if (i == 6) a.ok = false;
        CPU186Window failed = CPU186Diff(a,m);
        if (i==2) assert(failed.ok && failed.selfOK && !failed.threadOK);
        else if (i==3 || i==4) assert(failed.ok && !failed.selfOK && failed.threadOK);
        else assert(!failed.ok && !failed.selfOK && !failed.threadOK);
        assert([CPU186Total(failed) isEqual:(i==2 ? @"7" : @"—")]);
        a.ok = true;
    }
    CPU186Point start = a, stop = b;
    start.threadNS = stop.threadNS = 0;
    assert(!CPU186Diff(start,stop).threadOK && CPU186Diff(start,stop).selfOK);
    start = a; stop = b;
    start.userUS = start.systemUS = stop.userUS = stop.systemUS = 0;
    assert(!CPU186Diff(start,stop).selfOK && CPU186Diff(start,stop).threadOK);
    for (int mask = 1; mask < 16; ++mask) {
        CPU186Run partial = {0};
        start = a; stop = b;
        start.selfOK = !(mask & 1); stop.selfOK = !(mask & 2);
        start.threadOK = !(mask & 4); stop.threadOK = !(mask & 8);
        CPU186Window d = CPU186Diff(start,stop);
        assert(d.ok && d.selfOK == !(mask & 3) && d.threadOK == !(mask & 12));
        CPU186Put(&partial,0,d,CPU186Prepared);
        NSString *text = CPU186Text(partial,YES);
        if (d.selfOK) assert([text containsString:@"准备 1 份　7 / — / 1 / <1"]);
        else if (d.threadOK) assert([text containsString:@"准备 1 份　— / <1 / 1 / <1"]);
        else assert([text containsString:@"准备 1 份　— / — / 1 / <1"]);
        if (!d.selfOK) assert([text containsString:@"API 返回槽（用户 / 内核）　— / —"]);
    }
    CPU186Run run = {0};
    assert([CPU186Text(run,NO) containsString:@"缺测"]);
    CPU186Put(&run,0,zero,CPU186NoSample);
    assert([CPU186Text(run,NO) containsString:@"准备未通过　0 / 0 / 1 / <1"]);
    CPU186Put(&run,1,overlap,CPU186Submitted);
    assert(run.disordered && !run.count);
    CPU186Put(&run,0,zero,CPU186Prepared);
    assert(run.disordered && !run.count);
    for (unsigned i = 0; i < 6; ++i) {
        CPU186Run invalid = {0};
        if (i == 0) CPU186Put(&invalid,3,zero,CPU186Verified);
        if (i == 1) CPU186Put(&invalid,0,zero,CPU186Verified);
        if (i == 2) CPU186Put(&invalid,1,zero,CPU186Submitted);
        if (i >= 3) {
            CPU186Put(&invalid,0,zero,CPU186Prepared);
            if (i == 3) CPU186Put(&invalid,0,zero,CPU186Prepared);
            if (i == 4) CPU186Put(&invalid,1,zero,CPU186Verified);
            if (i == 5) {
                CPU186Put(&invalid,1,zero,CPU186Submitted);
                CPU186Put(&invalid,2,zero,CPU186Submitted);
            }
        }
        assert(invalid.disordered && !invalid.count && [CPU186Text(invalid,NO) containsString:@"缺测"]);
    }
    for (unsigned i = CPU186Empty; i <= CPU186Verified; ++i) {
        run = (CPU186Run){0};
        CPU186Put(&run,0,overlap,CPU186Prepared);
        CPU186Put(&run,1,(CPU186Window){0},CPU186Submitted);
        CPU186Put(&run,2,zero,(CPU186Result)i);
        CPU186Run closed = CPU186Close(run,true);
        NSString *line = CPU186Text(closed,YES);
        assert(closed.count == 3 && [line containsString:@"本路 B"] &&
            [line containsString:@"准备 1 份　7 / <1 / 1 / <1"] &&
            [line containsString:@"入层返回 1 次　缺测"] &&
            ![line containsString:@"入层返回 1 次　0"] &&
            [line containsString:(i == CPU186Empty ? @"回读 1 次 · 空" :
                                  i == CPU186Verified ? @"回读 1 张 · 已核准" : @"回读 1 张 · 未核准")]);
        CPU186Run stale = CPU186Close(run,false);
        assert(stale.count == 2 && !stale.windows[2].ok && ![CPU186Text(stale,NO) containsString:@"回读"]);
        assert(run.count == 3);
    }
    puts("ok synthetic API errors, counters, boundaries, disordered facts, stale copy, labels");
} return 0; }
"""


ROUTES = r"""
// Included after the existing Policy, D97Ticket, D97Work and doubles.
// The synchronous test scheduler only checks control flow, not GCD timing.
static int scenario, workDepth, steps, points;
static char order[64];
static D97Ticket *held;
static void trace(char ch) {
    assert(steps < 60);
    order[steps++] = ch; order[steps] = '\0';
}
static void fakeWorker(void (^block)(void)) {
    trace('W'); assert(!workDepth); workDepth++;
    block();
    workDepth--; trace('w');
}
static void fakeMain(void (^block)(void)) {
    trace('M'); assert(!workDepth);
    if (scenario == 8 && reads) [held changed];
    if (scenario == 9 && reads) now = 100 + D97ObserveNS;
    if (scenario == 10 && sends) [held seal:@"cancel"];
    block();
    trace('m');
}
#define dispatch_group_create() nil
#define dispatch_group_async(group,queue,...) do { (void)(group); fakeWorker((__VA_ARGS__)); } while(0)
#define dispatch_group_notify(group,queue,...) do { (void)(group); fakeMain((__VA_ARGS__)); } while(0)

#ifdef CHECK27_PROCESS_CPU186
#include "DeliveryCost186.h"
static CPU186Point fixturePoint(void) {
    assert(workDepth == 1);
    unsigned n = ++points;
    if (scenario == 11 && n == 1) return (CPU186Point){0};
    CPU186Point p = {n*10000, n*10000+20, n*500, n*3, n, true, true, true};
    if (scenario == 13 && n == 1) p.selfOK = false;
    if (scenario == 14 && n == 2) p.threadOK = false;
    return p;
}
#define CPU186Now() fixturePoint()
#endif

@interface Field186 : NSObject
@property(nonatomic,strong) NSString *text;
@property(nonatomic) BOOL isReadyForDisplay;
@end
@implementation Field186
@end
static NSString *D97InputLine(__unused NSDictionary *input) { return @"input"; }
static NSString *D97VTLine(__unused NSDictionary *vt) { return @"vt"; }
static NSString *D97Pixels(__unused NSDictionary *d, __unused NSString *s) { return @"pixel"; }

@interface Check27Delivery : NSObject {
    D97Policy _policy;
    Field186 *_layer, *_input, *_vt, *_status;
    BOOL _working, _sending, _mounted, _readOK, _enqueued;
    NSString *_readNote, *_route;
    BOOL stopped;
#ifdef CHECK27_PROCESS_CPU186
    CPU186Run _cost186;
#endif
}
@end
@implementation Check27Delivery
- (BOOL)current:(D97Ticket *)job {return !stopped && job == held && job.now;}
- (void)cancel:(__unused NSString *)why { stopped = YES; trace('X'); }

// INSERT_PRODUCTION_METHODS

- (void)exercise:(unsigned)route scenario:(int)which {
    scenario = which; steps = points = 0; order[0] = 0;
    held = ticket((HD97Route)route);
    _mounted = YES;
    _layer = [Field186 new];
    _input = [Field186 new]; _vt = [Field186 new]; _status = [Field186 new];
    _route = route ? @"B" : @"A";
    failInput = which == 1;
    failVT = which == 2;
    blockSend = which == 3;
    noImage = which == 4;
    badCRC = which == 5;
    blockCopy = which == 6;
    if (which == 7) held.renderer.isReadyForMoreMediaData = NO;
    assert(D97Start(&_policy,now));
    [self dispatchWork:D97Prepare job:held];
    if (!stopped && _policy.submitted) {
        _layer.isReadyForDisplay = YES;
        assert(D97Step(&_policy,now,true,true,held.generation) == D97Wait);
        now += D97StableNS;
        assert(D97Step(&_policy,now,true,true,held.generation) == D97Read);
        [self dispatchWork:D97Copy job:held];
    }
    if (which == 12) [held changed];
    BOOL first = [held seal:@"end" check:_policy.requested generation:_policy.generation];
    BOOL _canAnswer = !stopped && first && _policy.submitted != 0;
    BOOL accepted = _canAnswer && _policy.returned;
    int expect = !(which == 1 || (route && which == 2) || which == 3 ||
                   (which >= 6 && which <= 10) || which == 12);
    assert(accepted == expect);
    assert(inputs == 1 && decodes == (int)(route && which != 1) && reads <= 1 && sends <= 1);
#ifdef CHECK27_PROCESS_CPU186
    const CPU186Run frozen186 = CPU186Close(_cost186, _canAnswer && _policy.returned);
    unsigned got = frozen186.count;
    assert(!frozen186.disordered && got == 1u + !!_policy.submitted + !!accepted);
    assert(frozen186.windows[0].ok == (which != 11));
    assert(frozen186.windows[0].selfOK == (which != 11 && which != 13));
    assert(frozen186.windows[0].threadOK == (which != 11 && which != 14));
    assert(frozen186.results[0] == ((which == 1 || (route && which == 2)) ?
                                   CPU186NoSample : CPU186Prepared));
    assert(points == 2 * (1 + (int)!failInput * (int)!(failVT && route) + !!_policy.submitted));
    if (got > 1) assert(frozen186.windows[1].ok && frozen186.results[1] == CPU186Submitted);
    for (unsigned i=1; i<got; ++i) assert(frozen186.windows[i].selfOK && frozen186.windows[i].threadOK);
    if (accepted) assert(frozen186.results[2] == (which == 4 ? CPU186Empty :
                         which == 5 ? CPU186Unverified : CPU186Verified));
    else assert(!frozen186.windows[2].ok);
#else
    assert(!points);
#endif
    printf("%u %d %s %d %d %d %d %d %d %d %d %d\n",route,which,order,
           inputs,decodes,sends,object,reads,checks,_readOK,stopped,accepted);
    [held clear]; held = nil;
}
@end

int main(void) { @autoreleasepool {
    for (unsigned i=0; i<2; ++i) for (int j=0; j<15; ++j)
        [[Check27Delivery new] exercise:i scenario:j];
} return 0; }
"""


if __name__ == "__main__":
    unittest.main()
