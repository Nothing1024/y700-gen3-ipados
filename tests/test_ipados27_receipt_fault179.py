# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real Check27 Access receipt with a fake VT session. No playback or UI."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "tools/tb321fu-check27"
CLIPS = ROOT / "patches/video/Tb321fuVideoClips.json"

HOST = r"""
#import <Foundation/Foundation.h>
#import <VideoToolbox/VideoToolbox.h>
#import <CommonCrypto/CommonDigest.h>
#import "HD97.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "fixture.h"

// No real VT object. The fake session is owned CF data, also checked on release.
static const char *scenario;
static VTDecompressionOutputCallbackRecord cb;
static CFDataRef token;
static unsigned made, freed, created, submitted, waited, queried, invalidated, released, checked, wrapped;
static uint64_t nowNS = 1000000000, endNS = 7000000000;
static BOOL active = YES, hot, fired;
static BOOL isCase(const char *s) { return !strcmp(scenario,s); }
#if defined(CHECK27_DELIVERY_PAIR199)
static unsigned choice;
static BOOL onSubmit, tie204;
static void emit(OSStatus, VTDecodeInfoFlags, BOOL);
#endif
static void fail(void) { @throw [NSException exceptionWithName:@"mock" reason:nil userInfo:nil]; }
static uint64_t tick(void) {
#if defined(CHECK27_DELIVERY_PAIR199)
    // Run once inside the first post-submit timestamp read. Time strictly advances.
    if (submitted && isCase("sent_gap") && !fired) { fired=YES; emit(0,0,YES); }
    if (submitted && tie204) {
        // Inline: firstAt, sent. Gap: sent, firstAt. Wait: sent, gate, firstAt.
        static unsigned reads;
        if (++reads==2 || (reads==3 && !isCase("sync") && !isCase("sync_late"))) return nowNS;
    }
#endif
    return ++nowNS;
}
@interface HostThermal : NSObject
@end
@implementation HostThermal
+ (instancetype)processInfo { static HostThermal *p; if (!p) p=[HostThermal new]; return p; }
- (NSProcessInfoThermalState)thermalState {
    return hot ? NSProcessInfoThermalStateSerious : NSProcessInfoThermalStateNominal;
}
@end

static CMSampleBufferRef sample(void) {
    const uint8_t *p[] = {vps,sps,pps};
    size_t sizes[] = {sizeof vps,sizeof sps,sizeof pps}, n=sizeof idr;
    CMVideoFormatDescriptionRef fmt=NULL;
    CMBlockBufferRef data=NULL;
    CMSampleBufferRef result=NULL;
    CMSampleTimingInfo t={CMTimeMake(1,30),CMTimeMake(0,30),CMTimeMake(0,30)};
    assert(!CMVideoFormatDescriptionCreateFromHEVCParameterSets(NULL,3,p,sizes,4,NULL,&fmt));
    assert(!CMBlockBufferCreateWithMemoryBlock(NULL,NULL,n,NULL,NULL,0,n,0,&data));
    assert(!CMBlockBufferReplaceDataBytes(idr,data,0,n));
    assert(!CMSampleBufferCreateReady(NULL,data,fmt,1,1,&t,1,&n,&result));
    CFRelease(data); CFRelease(fmt); return result;
}

static void releasePlanes(void *ctx,const void *ptr,size_t len,size_t count,const void *planes[]) {
    (void)ptr; (void)len; (void)planes;
    assert(ctx && count==2); free(ctx); ++freed;
}
static void emit(OSStatus status, VTDecodeInfoFlags flags, BOOL withImage) {
    CVPixelBufferRef image=NULL;
    if (withImage) {
        const size_t w=1280,h=720; size_t widths[]={w,w/2},heights[]={h,h/2},strides[]={w,w};
        uint8_t *raw=calloc(1,w*h*3/2); assert(raw);
        void *planes[]={raw,raw+w*h};
        assert(!CVPixelBufferCreateWithPlanarBytes(NULL,w,h,kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
                NULL,0,2,planes,widths,heights,strides,releasePlanes,raw,NULL,&image));
        ++made;
    }
    cb.decompressionOutputCallback(cb.decompressionOutputRefCon,NULL,status,flags,image,
        CMTimeMake(isCase("bad_pts") ? 1 : 0,30),CMTimeMake(1,30));
    if (image) CFRelease(image);
}

static OSStatus create179(CFAllocatorRef a, CMVideoFormatDescriptionRef f, CFDictionaryRef spec,
                          CFDictionaryRef attr, const VTDecompressionOutputCallbackRecord *record,
                          VTDecompressionSessionRef *out) {
    (void)a; assert(++created==1 && f && attr && record && !*out);
    assert((spec!=NULL)==HD168Has(HD168EmptySpec));
    assert(CFDictionaryContainsKey(attr,kCVPixelBufferIOSurfacePropertiesKey)==HD168Has(HD168Surface));
#if defined(CHECK27_DELIVERY_PAIR199)
    // Independently check actual arguments, not just the production bit helpers.
    NSDictionary *attrs=(__bridge NSDictionary *)attr;
    id pixel=attrs[(__bridge NSString *)kCVPixelBufferPixelFormatTypeKey];
    id surface=attrs[(__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey];
    assert(!spec && [pixel isEqual:@(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange)]);
    assert(choice==15 ? (attrs.count==2 && [surface isEqual:@{}]) : (attrs.count==1 && !surface));
    assert(record->decompressionOutputCallback && record->decompressionOutputRefCon);
#endif
    cb=*record;
    if (isCase("create_empty")) return -12900;
    token=CFDataCreate(NULL,(const UInt8 *)"mock",4); assert(token);
    *out=(VTDecompressionSessionRef)token;
    if (isCase("early")) emit(0,0,YES);
    if (isCase("create_throw")) fail();
    return isCase("partial") ? -12900 : 0;
}
static OSStatus property179(CFTypeRef s, CFStringRef k, CFAllocatorRef a, CFTypeRef *value) {
    (void)k; (void)a;
    assert(s==token && !invalidated && ++queried<=2);
    if (isCase("query_throw") && submitted) fail();
    if (isCase("query_error") && submitted) return -12904;
    *value=CFRetain(submitted ? kCFBooleanTrue : kCFBooleanFalse);
    return 0;
}
static void deliver179(VTDecodeInfoFlags flags) {
    if (isCase("callback_async")) flags|=kVTDecodeInfo_Asynchronous;
    if (isCase("modifiable")) flags|=kVTDecodeInfo_ImageBufferModifiable;
    if (isCase("skipped")) flags|=kVTDecodeInfo_SkippedLeadingFrameDropped;
    OSStatus e=(isCase("minus12911") || isCase("error_image") || isCase("error_late")) ? -12911 : 0;
    if (isCase("dropped")) flags|=kVTDecodeInfo_FrameDropped;
    if (isCase("interrupted")) flags|=kVTDecodeInfo_FrameInterrupted;
    if (isCase("unknown_flags")) flags|=32;
    emit(e,flags,!isCase("minus12911") && !isCase("no_image") && !isCase("error_late"));
    if (isCase("duplicate")) emit(0,flags,YES);
    if (isCase("second_error")) emit(-12911,flags,NO);
}
static OSStatus submit179(VTDecompressionSessionRef s,CMSampleBufferRef input,VTDecodeFrameFlags flags,
                           void *source,VTDecodeInfoFlags *out) {
    assert((CFTypeRef)s==token && !source && ++submitted==1 && !invalidated);
    assert(CMSampleBufferGetTotalSampleSize(input)==660 && CMSampleBufferIsValid(input));
    assert((flags!=0)==HD168Has(HD168AllowAsync));
    *out=isCase("drop_submit") ? kVTDecodeInfo_FrameDropped : 0;
#if defined(CHECK27_DELIVERY_PAIR199)
    assert(flags==((choice==7 || choice==15) ? kVTDecodeFrame_EnableAsynchronousDecompression : 0));
    if (isCase("submit_async")) *out=kVTDecodeInfo_Asynchronous;
    if (onSubmit) deliver179(0);
#endif
    if (isCase("submit_throw")) { emit(0,0,YES); fail(); }
    if (isCase("submit_fail")) return -12900;
    if (isCase("sync") || isCase("skip_wait") || isCase("submit_cancel")) emit(0,0,YES);
    if (isCase("skip_wait")) nowNS=endNS;
    if (isCase("submit_cancel")) active=NO;
    return 0;
}
static OSStatus wait179(VTDecompressionSessionRef s) {
    assert((CFTypeRef)s==token && submitted && !invalidated && ++waited==1);
#if defined(CHECK27_DELIVERY_PAIR199)
    assert(choice!=1);
    if (onSubmit || isCase("sent_gap")) return 0;
#endif
    if (isCase("sync") || isCase("no_callback") || isCase("sync_late") || isCase("late_only")) return 0;
    deliver179(isCase("wait_plain") ? 0 : kVTDecodeInfo_Asynchronous);
    if (isCase("wait_throw")) fail();
    if (isCase("wait_error")) return -12904;
    if (isCase("deadline")) nowNS=endNS-1;
    if (isCase("room")) nowNS=endNS-1500000000-2;
    if (isCase("rewind")) nowNS=1;
    if (isCase("hot")) hot=YES;
    if (isCase("background")) active=NO;
    return 0;
}
static void invalidate179(VTDecompressionSessionRef s) {
    assert((CFTypeRef)s==token && ++invalidated==1 && !released);
    if (isCase("late") || isCase("late_only") || isCase("error_late")) emit(0,0,YES);
    if (isCase("invalidate_throw")) fail();
}
static void release179(CFTypeRef p) {
    BOOL session=(p==token);
    if (session) {
        assert(invalidated==1 && ++released==1);
        if (isCase("release_late")) emit(0,0,YES);
        token=NULL;
    }
    CFRelease(p);
    if (session && isCase("release_throw")) fail();
}
static OSStatus wrap179(CFAllocatorRef a,CVImageBufferRef image,CMVideoFormatDescriptionRef f,
                        const CMSampleTimingInfo *t,CMSampleBufferRef *out) {
    ++wrapped;
    OSStatus rc=CMSampleBufferCreateReadyWithImageBuffer(a,image,f,t,out);
    assert(!rc && *out);
    return isCase("wrap_partial") ? -12904 : rc;
}
BOOL HD97Check420(CVPixelBufferRef image,uint64_t end,HD97Gate gate,NSDictionary **facts) {
    assert(!token && released && ++checked==1 && end==endNS && gate());
    assert(CVPixelBufferGetWidth(image)==1280 && CVPixelBufferGetHeight(image)==720);
    if (isCase("pixel_throw")) fail();
    if (isCase("detached")) emit(0,0,YES);
    *facts=@{@"status":isCase("pixel_status")?@"length":@"ok", @"matched":@(!isCase("pixel_fact"))};
    return !isCase("pixel_bool");
}
static BOOL gate179(void) {
    if (isCase("sync_late") && submitted && !waited && !fired) {
        fired=YES; emit(0,0,YES);
    }
    if (wrapped && isCase("final_throw")) {
        if (fired) fail();
        fired=YES;
    }
    return active;
}

// Use SDK declarations above, then substitute only framework boundaries.
#define HD97NowNS tick
#define NSProcessInfo HostThermal
#define VTIsHardwareDecodeSupported(codec) ((Boolean)0)
#define kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder CFSTR("mock")
#define VTDecompressionSessionCreate create179
#define VTSessionCopyProperty property179
#define VTDecompressionSessionDecodeFrame submit179
#define VTDecompressionSessionWaitForAsynchronousFrames wait179
#define VTDecompressionSessionInvalidate invalidate179
#define CMSampleBufferCreateReadyWithImageBuffer wrap179
#define CFRelease release179
#include "HD97VT.m"
#undef CFRelease

static NSData *one(void) {
    assert(!NSThread.isMainThread);
    NSDictionary *facts=nil;
    CMSampleBufferRef input=sample();
    CMSampleBufferRef output=HD97CopyVTImage(input,endNS,^BOOL{return gate179();},&facts);
#if defined(CHECK27_DELIVERY_PAIR199)
    if (!choice) {
        assert(!output && [facts[@"status"] isEqual:@"input"] && !facts[@"mode"]);
        assert(!created && !submitted && !waited && !released && !HD168Single()->spent && !HD168CanSend());
        CFRelease(input);
        return [NSJSONSerialization dataWithJSONObject:facts options:0 error:NULL];
    }
    assert(HD199Matches(facts[@"mode"]) && !HD199Choose(choice==1 ? 3 : 1));
    if (isCase("sync")) {
        NSDictionary *again=nil;
        assert(!HD97CopyVTImage(input,endNS,^BOOL{return gate179();},&again));
        assert([again[@"status"] isEqual:@"port"] && HD199Matches(again[@"mode"]));
    }
#endif
    assert(facts && created==1 && !token && HD168Single()->spent && HD168Single()->retired);
    assert(!HD168Single()->receiver && !HD168Single()->running);
    assert(invalidated==released && released==!isCase("create_empty"));
    assert((output!=NULL)==[facts[@"status"] isEqual:@"ok"]);
    if (output) { assert(checked && wrapped && HD168CanSend()); CFRelease(output); }
    CFRelease(input);
    if (isCase("after_return")) { emit(0,0,YES); assert(!HD168CanSend()); }
    return [NSJSONSerialization dataWithJSONObject:@{@"facts":facts, @"checked":@(checked), @"wrapped":@(wrapped),
        @"wait_calls":@(waited), @"queries":@(queried), @"submitted":@(submitted), @"released":@(released),
        @"can_send":@(HD168CanSend()), @"made":@(made)} options:0 error:NULL];
}
int main(int argc,char **argv) {
#if defined(CHECK27_DELIVERY_PAIR199)
    assert(argc==4 && !HD199Mode());
    choice=(unsigned)atoi(argv[2]);
    if (choice) assert(HD199Choose(choice));
    onSubmit=!strcmp(argv[3],"submit");
    tie204=!strcmp(argv[3],"tie");
#else
    assert(argc==2);
#endif
    scenario=argv[1];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            NSData *report=one();
            assert(report.length && fwrite(report.bytes,1,report.length,stdout)==report.length);
        }
        assert(made==freed); fflush(stdout); exit(0);
    });
    dispatch_main();
}
"""


def fixture():
    raw = CLIPS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b":
        raise ValueError("unrecognized source fixture")
    clip, = [e for e in json.loads(raw) if (e["codec"], e["width"], e["height"]) == (265, 1280, 720)]
    data = [base64.b64decode(s, validate=True) for s in clip["units"][:4]]
    data[-1] = len(data[-1]).to_bytes(4, "big") + data[-1]
    return "".join(f"static const uint8_t {k}[]={{" + ",".join(map(str, v)) + "};\n"
                   for k, v in zip(("vps", "sps", "pps", "idr"), data))


def build(root, mode, env):
    (root / "fixture.h").write_text(fixture())
    src, exe = root / "fault.m", root / f"fault-{mode}"
    src.write_text(HOST)
    profile = (["-DCHECK27_DELIVERY_PAIR199=1", CHECK / "HD199Selection.m"] if mode == "pair"
               else [f"-DCHECK27_DELIVERY_ACCESS168={mode}"])
    subprocess.run(["clang", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks", "-fno-modules",
                    "-DCHECK27_DELIVERY_MAIN720147=1", *profile,
                    "-Wall", "-Wextra", "-Werror", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                    "-framework", "Foundation", "-framework", "CoreMedia", "-framework", "CoreVideo",
                    "-I", CHECK, src, "-o", exe], cwd=root, env=env, timeout=40, check=True)
    names = subprocess.check_output(["nm", "-u", exe], text=True, cwd=root, env=env, timeout=10)
    if any(symbol in names for symbol in ("_VTDecompressionSession", "_VTSession", "_VTIsHardwareDecodeSupported")):
        raise AssertionError("mock must not import a decoder")
    return exe


def pair_cases():
    yield 0, "none", "unselected", "input"
    for mode in (1, 3, 7, 15):
        asynchronous = mode in (7, 15)
        late = "ok" if asynchronous else "late"
        yield mode, "first_read", "sent_gap", late
        yield mode, "tie", "sync", "ok"
        yield mode, "tie", "sync_late", late
        if mode != 1:
            for name, status in [("wait_plain", late), ("async", late), ("minus12911", "callback"),
                                 ("error_image", "callback"), ("wait_error", "wait")]:
                yield mode, "tie", name, status
        for expected, names in [
            ("ok", "plain modifiable after_return"),
            ("ok" if asynchronous else "async", "submit_async callback_async"),
            ("callback", "minus12911 error_image error_late second_error"),
            ("no_image", "no_image"), ("duplicate", "duplicate"),
            ("dropped", "dropped drop_submit skipped"), ("interrupted", "interrupted"),
            ("flags", "unknown_flags"), ("late", "late release_late"),
            ("port", "detached"), ("wrap", "wrap_partial"),
        ]:
            for name in names.split():
                yield mode, "submit", name, expected
        for name, expected in [("sync", "ok"), ("submit_cancel", "cancelled"), ("skip_wait", "deadline"),
                               ("no_callback", "no_callback"), ("sync_late", "ok" if asynchronous else "late")]:
            yield mode, "control", name, expected
        for name in ("wait_plain", "async"):
            yield mode, "wait", name, "no_callback" if mode == 1 else "ok" if asynchronous else "late"
        if mode != 1:
            for name in ("minus12911", "error_image"):
                yield mode, "wait", name, "callback"
            yield mode, "wait", "background", "cancelled"
            yield mode, "wait", "wait_error", "wait"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("clang") and shutil.which("nm"),
                     "Needs macOS CoreMedia and clang")
class ReceiptFault179(unittest.TestCase):
    def test_pair204(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as td:
            env["TMPDIR"] = td
            exe = build(Path(td), "pair", env)
            for mode, phase, name, expected in pair_cases():
                with self.subTest(mode=mode, phase=phase, name=name):
                    run = subprocess.run([exe, name, str(mode), phase], cwd=td, env=env, timeout=8,
                                         capture_output=True)
                    self.assertEqual(run.returncode, 0, run.stderr[-1000:])
                    self.check_pair(json.loads(run.stdout), mode, phase, name, expected)

    def check_return_count(self, f, name, phase=None):
        if "submit" not in f:
            self.assertNotIn("callbacks_at_return", f)
            return
        inline = phase == "submit" or name in {"sync", "skip_wait", "submit_cancel"}
        expected = 2 if inline and name in {"duplicate", "second_error"} else int(inline)
        self.assertIs(type(f["callbacks_at_return"]), int)
        self.assertEqual(f["callbacks_at_return"], expected)
        self.assertLessEqual(expected, f["callbacks"])

    def check_pair(self, result, mode, phase, name, expected):
        if not mode:
            self.assertEqual(result, {"hardware": "unknown", "error": 0, "status": "input"})
            return
        f = result["facts"]
        self.check_return_count(f, name, phase)
        self.assertEqual((f["mode"], f["status"], f["wire_bytes"]), (mode, expected, 660))
        self.assertEqual((f["source_time"], f["wire_sha256"]), (f["input_time"], f["idr_sha256"]))
        self.assertTrue(f["format_same_object"] and f["same_vcl_and_parameters"])
        self.assertFalse(f["new_block"] or f["prefix_bytes"])
        self.assertEqual((result["submitted"], result["released"]), (1, 1))
        wait = mode != 1 and name not in {"submit_cancel", "skip_wait"}
        self.assertEqual((result["wait_calls"], "wait" in f), (int(wait), wait))
        self.assertEqual(result["queries"], int(name not in {"submit_cancel", "skip_wait", "background"}))
        self.assertNotIn("before_submit", f)
        begin, sent, first, done = f["timings_ns"]
        self.assertLess(begin, sent)
        self.assertLess(sent, done)
        if f["callbacks"]:
            self.assertLess(begin, first)
            self.assertLess(first, done)
            if phase == "tie":
                self.assertEqual(first, sent)
            elif phase == "wait" or name == "sync_late":
                self.assertGreater(first, sent)
            else:
                self.assertLess(first, sent)
        else:
            self.assertEqual((first, f["images"]), (0, 0))
            self.assertNotIn("callback", f)
        if expected == "callback":
            self.assertEqual((f["error"], f["callback"], f["images"]),
                             (-12911, -12911, int(name in {"error_image", "second_error"})))
        if name in {"duplicate", "second_error"}:
            self.assertEqual(f["callbacks"], 2)
        if name == "no_image":
            self.assertEqual((f["callbacks"], f["images"], f["callback"]), (1, 0, 0))
        if name in {"submit_async", "callback_async", "wait_plain", "async"} and f["callbacks"]:
            self.assertEqual((f["submit_flags"], f["callback_flags"]),
                             (int(name == "submit_async"), int(name in {"callback_async", "async"})))
        self.assertEqual(f["late"], int(name in {"late", "release_late", "error_late"}))
        self.assertEqual(f["detached_late"], int(name == "detached"))
        self.assertEqual(result["can_send"], name not in {"detached", "after_return"})
        packaged = expected == "ok" or name in {"detached", "wrap_partial"}
        self.assertEqual((result["checked"], result["wrapped"]), (int(packaged), int(packaged)))
        if packaged:
            # A dictionary requested in mode 15 does not endow our local planes with a surface.
            self.assertIs(f["has_surface"], False)

    def test_production_receipt(self):
        cases = {
            "ok": "async query_error after_return",
            "callback": "minus12911 error_image error_late second_error",
            "no_image": "no_image", "no_callback": "no_callback", "duplicate": "duplicate",
            "dropped": "dropped drop_submit", "interrupted": "interrupted",
            "flags": "unknown_flags", "timing": "bad_pts", "late": "late late_only release_late",
            "wait": "wait_error", "deadline": "deadline skip_wait", "room": "room",
            "clock": "rewind", "thermal": "hot", "cancelled": "background submit_cancel",
            "port": "early detached", "session": "create_empty partial", "submit": "submit_fail",
            "pixels": "pixel_bool pixel_fact pixel_status", "wrap": "wrap_partial",
            "exception": "create_throw submit_throw wait_throw invalidate_throw release_throw "
                         "query_throw pixel_throw final_throw",
        }
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            env["TMPDIR"] = td
            for mode, table in [(3599, cases), (3, {"ok": "sync", "late": "sync_late async"})]:
                exe = build(cwd, mode, env)
                for expected, names in table.items():
                    for name in names.split():
                        with self.subTest(mode=mode, name=name):
                            # One real process-wide port per process, never reset for another case.
                            run = subprocess.run([exe, name], cwd=cwd, env=env, timeout=8, capture_output=True)
                            self.assertEqual(run.returncode, 0, run.stderr[-1000:])
                            self.check_case(json.loads(run.stdout), mode, name, expected)

    def check_case(self, result, mode, name, expected):
        f = result["facts"]
        self.check_return_count(f, name)
        self.assertEqual((f["mode"], f["status"], f["wire_bytes"]), (mode, expected, 660))
        self.assertTrue(f["same_vcl_and_parameters"])
        self.assertEqual(result["released"], int(name != "create_empty"))
        no_submit = {"early", "partial", "create_empty", "create_throw"}
        self.assertEqual(result["submitted"], int(name not in no_submit))
        skip = no_submit | {"skip_wait", "submit_cancel", "submit_fail", "submit_throw"}
        self.assertEqual(result["wait_calls"], int(name not in skip))
        if name in skip or name == "wait_throw":
            self.assertNotIn("wait", f)
        else:
            self.assertEqual(f["wait"], -12904 if name == "wait_error" else 0)
        if expected == "callback":
            self.assertEqual((f["error"], f["callback"]), (-12911, -12911))
            self.assertEqual(f["images"], int(name in {"error_image", "second_error"}))
        if name in {"late", "late_only", "release_late", "error_late"}:
            self.assertEqual(f["late"], 1)
        if name in {"duplicate", "second_error"}:
            self.assertEqual(f["callbacks"], 2)
        if name in {"no_callback", "late_only", "early"}:
            self.assertEqual((f["callbacks"], f["images"]), (0, 0))
        if name == "no_image":
            self.assertEqual((f["callbacks"], f["images"], f["callback"]), (1, 0, 0))
        if name == "early":
            self.assertFalse(f["retired_clean"])
        if name in {"detached", "after_return"}:
            self.assertEqual(f["detached_late"], int(name == "detached"))
            self.assertFalse(result["can_send"])
        wrapped = expected == "ok" or name in {"wrap_partial", "detached", "final_throw"}
        self.assertEqual(result["wrapped"], int(wrapped))
        self.assertEqual(result["checked"], int(wrapped or expected == "pixels" or name in {"pixel_throw", "bad_pts"}))
        if name == "query_error":
            self.assertEqual((f["hardware_status"], f["hardware"]), (-12904, "unknown"))
        if name in {"async", "sync_late", "sync"}:
            begin, sent, first, done = f["timings_ns"]
            self.assertLess(begin, sent)
            self.assertLess(first, done)
            self.assertEqual(first > sent, name != "sync")
            self.assertEqual(f["after_submit"]["answer"], "hardware")
            self.assertLessEqual(done, f["after_submit"]["begin"])
            if mode == 3599:
                self.assertEqual(result["queries"], 2)
                self.assertLessEqual(f["before_submit"]["end"], begin)
                self.assertEqual(f["before_submit"]["answer"], "software")
                self.assertEqual(f["callback_flags"], 1)
            else:
                self.assertEqual(result["queries"], 1)
                self.assertNotIn("before_submit", f)


if __name__ == "__main__":
    unittest.main()
