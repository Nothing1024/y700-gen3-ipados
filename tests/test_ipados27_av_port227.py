# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v19 and v20 share one receipt port per process and differ only in VT's callback API."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
NATIVE = runpy.run_path(str(TESTS / "test_ipados27_av_wait_native215.py"))
SESSION = runpy.run_path(str(TESTS / "test_ipados27_av_wait_session219.py"))
AV, CHECK, BUILD, SDK = (NATIVE[k] for k in ("AV", "CHECK", "BUILD", "SDK"))
BASE = dict(NATIVE["BASE"], wait215=True, async215=True)
DEFS = [*NATIVE["DEFS"], NATIVE["WAIT"], NATIVE["ASYNC"]]
PORT = "-DTB_AV_PORT227=1"
RECORD = "-DTB_AV_RECORD227=1"
SELECT = ("Input Session Inline OtherThread NoReply DecoderDuring DecoderWaitFail ErrorImage "
          "FlaggedError WaitFail SubmitEmpty TwiceDuring LateClose LateShared LateWrap "
          "CancelSubmit CancelWait SubmitThrow WaitThrow").split()
CASES = [next(case for case in SESSION["CASES"] if case.name == name) for name in SELECT]

# Hold an actual HD168Deliver call open while its standalone test port retires.
# The one-shot production singleton is still pristine when the real worker starts.
RACE = r'''
static void portRace227(void) {
    HD168Port *p = [HD168Port new];
    dispatch_semaphore_t started = dispatch_semaphore_create(0);
    dispatch_semaphore_t resume = dispatch_semaphore_create(0);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block unsigned calls = 0;
    VTDecompressionOutputHandler sink = ^(OSStatus status, VTDecodeInfoFlags flags,
                                          CVImageBufferRef image, CMTime pts, CMTime length) {
        (void)status; (void)flags; (void)image; (void)pts; (void)length;
        dispatch_semaphore_signal(started);
        VERIFY(!dispatch_semaphore_wait(resume, dispatch_time(DISPATCH_TIME_NOW, 2*NSEC_PER_SEC)));
        ++calls;
    };
    VTDecompressionOutputCallbackRecord cb={0}, second={0};
    VERIFY(HD168Attach(p,sink,&cb) && HD168Arm(p) && !HD168Arm(p));
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        cb.decompressionOutputCallback(cb.decompressionOutputRefCon,NULL,0,0,NULL,zero,duration);
        dispatch_semaphore_signal(done);
    });
    VERIFY(!dispatch_semaphore_wait(started,dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC)));
    VERIFY(!HD168Retire(p) && !HD168Attach(p,sink,&second));
    dispatch_semaphore_signal(resume);
    VERIFY(!dispatch_semaphore_wait(done,dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC)));
    unsigned late=0;
    VERIFY(!HD168Final(p,&late) && !late && p->fault && !p->running && !p->receiver && calls==1);
    cb.decompressionOutputCallback(cb.decompressionOutputRefCon,NULL,0,0,NULL,zero,duration);
    VERIFY(!HD168Final(p,&late) && late==1 && calls==1);
}
'''


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def stub():
    s = SESSION["harness"](CASES)
    s = once(s, 'static OSStatus create(','''#if defined(TB_AV_RECORD227)
static VTDecompressionOutputCallbackRecord record227;
#endif
static OSStatus create(''')
    s = once(s, '    VERIFY(!a && desc==DESC && !spec && !cb && !created++ && active && now<limit);','''    VERIFY(!a && desc==DESC && !spec && !created++ && active && now<limit);
#if defined(TB_AV_RECORD227)
    VERIFY(cb && cb->decompressionOutputCallback && cb->decompressionOutputRefCon);
    record227=*cb;
#else
    VERIFY(!cb);
#endif''')
    s = once(s, '#define VTDecompressionSessionDecodeFrameWithOutputHandler decode', '''#if defined(TB_AV_RECORD227)
static OSStatus decode227(VTDecompressionSessionRef s, CMSampleBufferRef idr, VTDecodeFrameFlags flags,
                          void *source, VTDecodeInfoFlags *info) {
    VERIFY(!source && record227.decompressionOutputCallback && record227.decompressionOutputRefCon);
    return decode(s, idr, flags, info, ^(OSStatus status, VTDecodeInfoFlags raw,
                    CVImageBufferRef image, CMTime pts, CMTime duration) {
        record227.decompressionOutputCallback(record227.decompressionOutputRefCon, NULL, status, raw, image, pts, duration);
    });
}
#define VTDecompressionSessionDecodeFrame decode227
#else
#define VTDecompressionSessionDecodeFrameWithOutputHandler decode
#endif''')
    s = once(s, '    if (saved) {','''    HD168Port *port=HD168Single();
    unsigned before227=0,after227=0;
    BOOL clean227before=HD168Final(port,&before227);
    VERIFY(port && !port->fault && !port->running && !port->receiver);
    VERIFY(port->spent==(created!=0) && port->retired==(created!=0) && port->armed==(submitted!=0));
    VERIFY(before227==is219("LateWrap") && clean227before==(created && !before227));
    VERIFY(HD97PortCanPublish227()==clean227before);
    if (is219("Inline") || is219("Session")) {
        // A stale session must never share a port with the next attempt.
        NSDictionary *other=nil;
        CMSampleBufferRef second=HD97CopyVTImage(INPUT, limit, ^BOOL {return YES;}, &other);
        VERIFY(!second && [other[@"status"] isEqual:@"worker"] && !other[@"submit"]);
        VERIFY(created==1 && !port->receiver && HD97PortCanPublish227());
    }
    if (saved) {''')
    s = once(s, '        saved=nil;', '''        VERIFY(!HD97PortCanPublish227() && !HD168Final(port,&after227) && after227==before227+1 && !port->receiver);
        saved=nil;''')
    s = once(s, '@"name":@(item->name), @"facts":facts', '''@"name":@(item->name), @"facts":facts,
        @"port_clean":@(clean227before), @"detached_before":@(before227), @"detached_after":@(after227),
        @"retired":@(port->retired), @"armed":@(port->armed)''')
    s = once(s, '        item=&cases219[i];','''        if (strcmp(getenv("CASE227"),cases219[i].name)) continue;
        item=&cases219[i];''')
    s = once(s, "static void replay(void) {",RACE + "\nstatic void replay(void) {")
    s = once(s, "        item=&cases219[i];",'''        item=&cases219[i];
        if (!strcmp(item->name, "Inline")) portRace227();''')
    return s


def replay(directory, version):
    path = Path(directory)
    exe = path / ("case" + str(version))
    env = dict(os.environ, TMPDIR=directory, HOME=directory, CLANG_MODULE_CACHE_PATH=str(path / "cache"))
    env.pop("SDKROOT", None)
    cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fobjc-arc-exceptions",
           "-fblocks", "-fno-modules", "-Wall", "-Wextra", "-Werror", "-O1",
           *DEFS, PORT, *([RECORD] if version == 20 else []), "-DWANT_WAIT=1", "-DWANT_ASYNC=1",
           "-I", CHECK, "-x", "objective-c", "-", "-framework", "Foundation", "-framework", "CoreFoundation",
           "-o", exe]
    subprocess.run(cmd, input=stub(), text=True, cwd=directory, env=env, check=True, timeout=35)
    rows = []
    for case in CASES:
        data = subprocess.check_output([exe], cwd=directory, env=dict(env, CASE227=case.name), timeout=8)
        rows.append(json.loads(data))
    return rows


class PortWorker(unittest.TestCase):
    def test_build_options(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda path, **kw: kw):
            old = build("unused", **BASE)
            self.assertNotIn("port227", old)
            self.assertNotIn("record227", old)
            self.assertEqual(build("unused", **BASE, port227=True), dict(old, port227=True))
            self.assertEqual(build("unused", **BASE, port227=True, record227=True),
                             dict(old, port227=True, record227=True))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "absent"
            for api in ("build", "build_executable"):
                full = dict(BASE, port227=True, record227=True)
                for key in full:
                    for value in [1, 0, None, "true", [], {}] + ([] if key == "record227" else [False]):
                        with self.subTest(api=api, key=key, value=value), self.assertRaises(ValueError):
                            BUILD[api](out, **(full | {key: value}))
            for flag, required in [("--record227", "--port227"), ("--port227", "--async215")]:
                p = subprocess.run([sys.executable, "-B", AV / "build.py", "--host", "--output", out, flag],
                                   capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 2)
                self.assertIn(f"{flag} requires {required}".encode(), p.stderr)
            self.assertFalse(out.exists())

    @SDK
    def test_control_dependencies(self):
        # Stop at preprocessing for the deliberately incomplete configurations.
        for source in (CHECK / "HD97VT.m", AV / "TbAvHD89.m"):
            for args in ([PORT, "-UTB_AV_ASYNC215"], [RECORD], ["-DTB_AV_PORT227=0"],
                         [PORT, "-DTB_AV_RECORD227=0"]):
                with self.subTest(source=source.name, args=args):
                    cmd = ["xcrun", "--sdk", "macosx", "clang", "-E", "-fblocks", "-fobjc-arc",
                           *DEFS, *args, source]
                    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=25)
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn(b"requires", p.stderr)

    @SDK
    def test_host_versions_and_only_decode_import_changes(self):
        decode = b"_VTDecompressionSessionDecodeFrame"
        block = decode + b"WithOutputHandler"
        imports = []
        with tempfile.TemporaryDirectory() as tmp:
            for version in (19, 20):
                exe = Path(tmp) / f"v{version}"
                BUILD["build_executable"](exe, host=True, **BASE, port227=True, record227=version == 20)
                symbols = set(subprocess.check_output(["xcrun", "nm", "-uj", exe], timeout=10).splitlines())
                vt = {s for s in symbols if s.startswith((b"_VT", b"_kVT"))}
                self.assertEqual({decode, block} & vt, {decode if version == 20 else block})
                self.assertIn(b"_VTDecompressionSessionWaitForAsynchronousFrames", vt)
                self.assertNotIn(b"_VTDecompressionSessionFinishDelayedFrames", vt)
                imports.append(vt)
                binary = exe.read_bytes()
                for marker in (b"SURFACE_185", b"WAIT_215", b"ASYNC_215", b"PORT_227", b"RECORD_227"):
                    self.assertEqual(binary.count(b"TB321FU_AV_" + marker + b"\0"),
                                     int(marker != b"RECORD_227" or version == 20))
                # This temporary folder intentionally contains no movie.
                p = subprocess.run([exe, "--host-test"], cwd=tmp, capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 1)
                result = json.loads(p.stdout)
                self.assertEqual((result["version"], result["platform"], result["status"], result["ok"]),
                                 (version, "macos", "reader", False))
                self.assertIsNone(result["results"][0]["vt"])
        self.assertEqual(imports[0] ^ imports[1], {decode, block})

    @SDK
    def test_publish_only_after_final_check(self):
        # Host-only outer command with retained opaque tokens in place of frames.
        # Use the real encoder. A query exception must leave no previously
        # encoded successful row available for publication.
        outer = r'''
#import "HD97.h"
static const char *mode(void) { return getenv("CASE227"); }
CMSampleBufferRef HD97CopyIDR(uint64_t end, HD97Gate gate, NSDictionary **facts) {
    if (!gate() || HD97NowNS() >= end) exit(9);
    *facts = @{@"status":@"ok"};
    return (CMSampleBufferRef)CFRetain(CFSTR("input-token"));
}
CMSampleBufferRef HD97CopyVTImage(CMSampleBufferRef idr, uint64_t end, HD97Gate gate, NSDictionary **facts) {
    if (!idr || !gate() || HD97NowNS() >= end) exit(9);
    if (!strcmp(mode(), "error")) {
        *facts = @{@"status":@"callback", @"error":@(-12911)};
        return NULL;
    }
    *facts = @{@"status":@"ok", @"pixel_status":@"ok", @"matched":@YES};
    return (CMSampleBufferRef)CFRetain(CFSTR("image-token"));
}
BOOL HD97PortCanPublish227(void) {
    if (!strcmp(mode(), "error")) exit(9);
    if (!strcmp(mode(), "exception"))
        @throw [NSException exceptionWithName:@"check" reason:nil userInfo:nil];
    return strcmp(mode(), "late") != 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "outer"
            cmd = ["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fblocks", "-fno-modules",
                   "-Wall", "-Wextra", "-Werror", "-O2", *DEFS, PORT, "-I", CHECK, AV / "TbAvHD89.m",
                   "-x", "objective-c", "-", "-framework", "Foundation", "-framework", "CoreFoundation", "-o", exe]
            subprocess.run(cmd, input=outer, text=True, cwd=tmp, check=True, timeout=35)
            for mode, expected in (("normal", "counters"), ("error", "vt"), ("late", "reader_exception"),
                                   ("exception", "reader_exception")):
                p = subprocess.run([exe, "--host-test"], cwd=tmp, env=dict(os.environ, CASE227=mode),
                                   capture_output=True, timeout=10)
                self.assertEqual(p.returncode, 1)
                row = json.loads(p.stdout)
                self.assertEqual((row["version"], row["ok"], row["status"]), (19, False, expected))
                if expected == "reader_exception":
                    self.assertEqual(row["results"], [])
                elif mode == "error":
                    self.assertEqual(row["results"][0]["vt"], {"status": "callback", "error": -12911})

    @SDK
    def test_callbacks_are_isolated_once_and_retire(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = (replay(tmp, version) for version in (19, 20))
        self.assertEqual(a, b)
        self.assertEqual([r["name"] for r in a], SELECT)
        for case, row in zip(CASES, a):
            with self.subTest(name=case.name):
                # v18 receipt shape and verdicts are unchanged for both entry points.
                SESSION["WaitSession"]().check_case(18, case, row)
                self.assertEqual(row["detached_before"], int(case.name == "LateWrap"))
                self.assertEqual(row["detached_after"], row["detached_before"] + int(row["armed"]))
                if case.name == "LateWrap":
                    self.assertFalse(row["output"])
                    self.assertEqual((row["facts"]["status"], row["facts"]["late"]), ("late", 1))


if __name__ == "__main__":
    unittest.main()
