# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay real AV and VT workers together using only synthetic, non-dereferenceable media tokens."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
AV = HERE.parent / "tools/tb321fu-av27"
APP = HERE.parent / "tools/tb321fu-check27"


# Reuse the standalone delivery cases, property getter, late callbacks,
# ownership checks and original status oracle. No page or UI formatters.
def harness():
    source = runpy.run_path(str(HERE / "test_ipados27_delivery_pool120.py"))["HARNESS"]
    pool, sep, replay = source.partition("// PAGE_FORMATTERS")
    if not sep or "static void replay(void)" not in replay:
        raise ValueError("Missing standalone VT fixture")
    oracle = replay.split("static void replay(void)", 1)[0]
    return pool + oracle + AV_CONTROL


AV_CONTROL = r'''
enum Extra126 { Ordinary126, BadPacket126, Missing126, ReleaseLimit126 };
static enum Extra126 extra;
static unsigned counters, packets, images, reads;

// As in test_ipados27_av_handoff_worker109, only the counter header sees
// this branch. Every read is in memory. The AV entry stays on the Mac path.
static uint64_t now_ns(void);
static int counters126(const char *key, void *buf, size_t *size, const void *set, size_t n) {
    BOOL raster = counters % 2;
    VERIFY(counters < 4 && !packets && !images && !set && !n && reads == 1);
    VERIFY(counters < 2 ? !created : closed && disposed);
    VERIFY(*size == (raster ? 32u : 96u));
    VERIFY(!strcmp(key, raster ? "kern.tb321fu.vtraster27" : "kern.tb321fu.vtdelivery27"));
    memset(buf,0,*size);
    ++counters;
    return extra == Missing126 && counters == 4 ? -1 : 0;
}
#pragma push_macro("TARGET_OS_IOS")
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define NSProcessInfo Temperature120
#define sysctlbyname counters126
#include "AvHandoff109.h"
#undef sysctlbyname
#undef NSProcessInfo
#pragma pop_macro("TARGET_OS_IOS")

CMSampleBufferRef HD97CopyIDR(uint64_t deadline, HD97Gate gate, NSDictionary **facts) {
    VERIFY(!NSThread.isMainThread && !reads++ && !created && deadline == limit);
    if (!gate()) { *facts = @{@"status":@"cancelled"}; return NULL; }
    BOOL ok = extra != BadPacket126;
    now += 12000;
    *facts = @{@"status":ok ? @"ok" : @"packet", @"error":@0, @"tracks":@YES, @"samples":@1,
               @"timing":@YES, @"file_bytes":@92580, @"markers":@0, @"packet_bytes":@(ok ? 12095 : 0)};
    return ok ? INPUT : NULL;
}
static void release126(CFTypeRef value) {
    if (value == OUTPUT) { VERIFY(wrapped && !images++ && !packets); return; }
    VERIFY(value == INPUT && !packets++ && images == wrapped && closed == created);
    if (extra == ReleaseLimit126) now = limit;
}
#define main unused_cli126
#define CFRelease release126
#define clock_gettime_nsec_np(id) now120()
#import "TbAvHD89.m"
#undef clock_gettime_nsec_np
#undef CFRelease
#undef main

static void one126(enum Trial kind, enum Extra126 variant) {
    trial = kind;
    extra = variant;
#if TB_AV_SHARED126
    const BOOL enabled = YES;
#else
    const BOOL enabled = NO;
#endif
    const BOOL packet = trial != CancelEntry && extra != BadPacket126;
    // Only these four faults are injected by the extra getter itself.
    const BOOL conditional = trial >= CancelShared && trial <= ClockShared;
    now = 100;
    active = trial != CancelEntry;
    heat = NSProcessInfoThermalStateFair;
    reads = counters = packets = images = 0;
    created = submitted = hardware = observed = closed = disposed = checked = wrapped = 0;
    NSDictionary *row = nil;
    const char *status = read_idr(limit, ^BOOL{ return active; }, &row);
    VERIFY(reads == 1 && created == packet && packets == packet && images == wrapped);
    VERIFY(submitted == (packet && trial != SessionFail) && closed == created && disposed == created);
    VERIFY(hardware == (submitted && trial != HotSubmit && trial != TimeoutSubmit));
    VERIFY(observed == (enabled && packet && trial >= SharedYes));
    VERIFY(checked == (packet && trial == Good) && wrapped == checked);
    VERIFY(!outstanding && !retained && !formats);

    const char *expected = "vt";
    if (extra == BadPacket126) expected = "reader";
    else if (!active) expected = "snapshot";
    else if (now >= limit || trial == ClockHW || (enabled && trial == ClockShared)) expected = "timeout";
    else if (heat != NSProcessInfoThermalStateFair) expected = "thermal";
    else if (trial == ThrowClose) expected = "reader_exception";
    else if (trial == Good) expected = extra == Missing126 ? "counters" : "ok";
    VERIFY(!strcmp(status,expected));
    BOOL keep = !strcmp(status,"ok") || !strcmp(status,"reader") ||
                !strcmp(status,"vt") || !strcmp(status,"counters");
    VERIFY((row != nil) == keep);
    if (!packet) {
        VERIFY(!counters);
        if (row) VERIFY(row[@"vt"] == NSNull.null);
    } else if (keep) {
        VERIFY(counters == 4 && [row[@"reader_us"] isEqual:@12]);
        NSDictionary *vt = row[@"vt"];
        VERIFY([vt[@"status"] isEqual:originalStatus()]);
        NSNumber *rc = vt[@"shared_status"], *shared = vt[@"shared"];
        VERIFY(!!rc == (observed && trial <= SharedError));
        VERIFY(!!shared == (observed && (trial == SharedYes || trial == SharedNo)));
        if (rc) {
            VERIFY(CFGetTypeID((__bridge CFTypeRef)rc) == CFNumberGetTypeID());
            VERIFY(rc.intValue == (trial == SharedError ? -12900 : 0));
        }
        if (shared) VERIFY(CFGetTypeID((__bridge CFTypeRef)shared) == CFBooleanGetTypeID() &&
                           shared.boolValue == (trial == SharedYes));
        if (trial >= SharedYes) {
            VERIFY(!strcmp(status,"vt") && [vt[@"error"] isEqual:@(-12911)]);
            VERIFY([vt[@"callback"] isEqual:@(-12911)] && [vt[@"images"] isEqual:@0]);
            VERIFY(!vt[@"matched"] && !vt[@"pixel_status"]);
        }
        if (trial == LateHW || trial == LateShared || trial == LateClose)
            VERIFY([vt[@"late"] isEqual:@1] && !rc && !shared);
    }
    NSData *line = encode((struct Gate){0},status,row);
    VERIFY(line.length && line.length < 4096);
    if (saved) {
        NSDictionary *snapshot = [row[@"vt"] copy];
        saved(-12911,0,NULL,zero,duration);
        VERIFY((!row || [row[@"vt"] isEqual:snapshot]) && !outstanding && !retained);
        saved = nil;
    }
    printf("%d ",(int)conditional);
    VERIFY(fwrite(line.bytes,1,line.length,stdout)==line.length);
}

static void *worker126(void *arg) {
    (void)arg;
    for (enum Trial t=0; t<Count; ++t) @autoreleasepool { one126(t,Ordinary126); }
    @autoreleasepool {
        one126(Good,BadPacket126);
        one126(Good,Missing126);
        one126(SharedYes,Missing126);
        one126(Good,ReleaseLimit126);
        one126(SharedYes,ReleaseLimit126);
    }
    return NULL;
}
int main(void) {
    pthread_t thread;
    VERIFY(!pthread_create(&thread,NULL,worker126,NULL));
    VERIFY(!pthread_join(thread,NULL));
    return 0;
}
'''


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires macOS SDK")
class AVSharedWorker126(unittest.TestCase):
    def test_shared_receipts(self):
        common = runpy.run_path(str(HERE / "test_ipados27_av_idr_worker101.py"))["COMMON"]
        source = harness()
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "synthetic"
            env = dict(os.environ, HOME=tmp, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            controls = []
            for version in (12, 13):
                flags = ["-DTB_AV_SHARED126=1"] if version == 13 else []
                cmd = ["xcrun", "--sdk", "macosx", "clang", *common, "-fno-modules", "-DTB_AV_HANDOFF109=1",
                       *flags, "-I", AV, "-I", APP, "-x", "objective-c", "-", "-framework", "Foundation",
                       "-framework", "CoreFoundation", "-o", exe]
                subprocess.run(cmd, input=source, text=True, check=True, timeout=45, cwd=tmp, env=env)
                output = subprocess.check_output([exe], cwd=tmp, env=env, timeout=12)
                controls.append(self.normalize(output, version))
            self.assertEqual(*controls)

    def normalize(self, output, version):
        stable, conditional, readings = [], [], []
        for line in output.splitlines(keepends=True):
            extra, data = line.split(b" ", 1)
            self.assertLess(len(data), 4096)
            row = json.loads(data)
            self.assertEqual((row.pop("version"), row["platform"]), (version, "macos"))
            self.assertIs(row["ok"], row["status"] == "ok")
            if extra == b"1":
                conditional.append(row["status"])
                self.assertFalse(row["ok"])
                if version == 13:
                    self.assertEqual(row["results"], [])
                continue
            self.assertEqual(extra, b"0")
            if row["status"] not in ("ok", "reader", "vt", "counters"):
                self.assertEqual(row["results"], [])
            else:
                item, = row["results"]
                vt = item["vt"]
                if vt is not None:
                    if "shared" in vt:
                        self.assertIn("shared_status", vt)
                        self.assertIs(type(vt["shared"]), bool)
                    if "shared_status" in vt:
                        self.assertIs(type(vt["shared_status"]), int)
                        readings.append((vt.pop("shared_status"), vt.pop("shared", None)))
            # Compare all old fields including primitive types and both counter pairs.
            stable.append(json.dumps(row, sort_keys=True))
        self.assertEqual(len(stable), 39)
        self.assertEqual(conditional, ["snapshot", "thermal", "timeout", "timeout"] if version == 13 else ["vt"]*4)
        self.assertEqual(readings, [(0, True), (0, False), (0, None), (0, None), (-12900, None), (0, True)]
                         if version == 13 else [])
        return stable


if __name__ == "__main__":
    unittest.main()
