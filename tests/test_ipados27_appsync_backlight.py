#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Unit and Mach-O verification tests for TB321FU iPadOS 27 BacklightMode / UniXNUAppSync."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

DEVICE = Path(__file__).resolve().parents[1]
TB_BACKLIGHT_M = DEVICE / "scripts/appsync/Tb321fuBacklightMode.m"
APPSYNC_DIR = DEVICE / ".cache/ipados27-runtime/appsync"

HARNESS_OBJC = r"""
#import <Foundation/Foundation.h>
#import <CoreFoundation/CoreFoundation.h>
#import <assert.h>

extern void unixnu_tb321fu_install_backlight_hooks(void);
extern void unixnu_tb321fu_apply_cimips_override(const char *bootargs);

static Boolean gMockFrameSyncSupported = false;

Boolean MGGetBoolAnswer(CFStringRef question) {
    if (question && CFEqual(question, CFSTR("DeviceSupportsFrameSynchronousBrightness"))) {
        return gMockFrameSyncSupported;
    }
    return false;
}

@interface BrightnessSystemInternal : NSObject
@property(nonatomic, assign) long long recordedMode;
- (BOOL)initBLControl:(long long)mode;
@end

@implementation BrightnessSystemInternal
- (BOOL)initBLControl:(long long)mode {
    self.recordedMode = mode;
    return YES;
}
@end

static int gReturnMode = 0; // 0 = normal self, 1 = substitute new instance, 2 = return nil

@interface CBDisplayModuleiOS : NSObject
@property(nonatomic, assign) unsigned int recordedBacklight;
@property(nonatomic, strong) id recordedContext;
@property(nonatomic, strong) NSMutableDictionary *props;
- (instancetype)initWithBacklight:(unsigned int)backlight andContext:(id)context;
- (BOOL)setProperty:(id)property forKey:(id)key;
@end

@implementation CBDisplayModuleiOS
- (instancetype)initWithBacklight:(unsigned int)backlight andContext:(id)context {
    if (gReturnMode == 2) {
        return nil;
    }
    if (gReturnMode == 1) {
        CBDisplayModuleiOS *alt = [[CBDisplayModuleiOS alloc] init];
        alt.recordedBacklight = backlight;
        alt.recordedContext = context;
        alt.props = [NSMutableDictionary dictionary];
        alt.props[@"DisplaySyncBrightnessTransactions"] = (id)kCFBooleanTrue;
        return alt;
    }
    self = [super init];
    if (self) {
        _recordedBacklight = backlight;
        _recordedContext = context;
        _props = [NSMutableDictionary dictionary];
        // Mirror 24A446 CoreBrightness unconditional init setting:
        _props[@"DisplaySyncBrightnessTransactions"] = (id)kCFBooleanTrue;
    }
    return self;
}

- (BOOL)setProperty:(id)property forKey:(id)key {
    if (!key || !property) return NO;
    self.props[key] = property;
    return YES;
}
@end

int main(void) {
    unixnu_tb321fu_install_backlight_hooks();

    // 1. VMBLControl (3) -> physical BLControl (1), other modes preserved.
    @autoreleasepool {
        BrightnessSystemInternal *bsi = [[BrightnessSystemInternal alloc] init];
        assert([bsi initBLControl:3] == YES);
        assert(bsi.recordedMode == 1);
        assert([bsi initBLControl:2] == YES);
        assert(bsi.recordedMode == 2);
    }

    // 2. Without CBFrameLink (DeviceSupportsFrameSynchronousBrightness == false):
    //    DisplaySyncBrightnessTransactions must be flipped from True to False,
    //    and ARC retain count must remain 1 (no leak / no over-release).
    gMockFrameSyncSupported = false;
    gReturnMode = 0;
    @autoreleasepool {
        NSObject *ctx = [[NSObject alloc] init];
        CBDisplayModuleiOS *mod = [[CBDisplayModuleiOS alloc] initWithBacklight:0x55aau andContext:ctx];
        assert(mod != nil);
        assert(mod.recordedBacklight == 0x55aau);
        assert(mod.recordedContext == ctx);
        assert([mod.props[@"DisplaySyncBrightnessTransactions"] isEqual:@NO]);
        assert(CFGetRetainCount((__bridge CFTypeRef)mod) == 1);
    }

    // 3. Reassigned self and nil-return paths under ARC must stay memory-safe.
    gReturnMode = 1;
    @autoreleasepool {
        NSObject *ctx = [[NSObject alloc] init];
        CBDisplayModuleiOS *mod = [[CBDisplayModuleiOS alloc] initWithBacklight:0x77u andContext:ctx];
        assert(mod != nil);
        assert(mod.recordedBacklight == 0x77u);
        assert([mod.props[@"DisplaySyncBrightnessTransactions"] isEqual:@NO]);
        assert(CFGetRetainCount((__bridge CFTypeRef)mod) == 1);
    }
    gReturnMode = 2;
    @autoreleasepool {
        NSObject *ctx = [[NSObject alloc] init];
        CBDisplayModuleiOS *mod = [[CBDisplayModuleiOS alloc] initWithBacklight:0x88u andContext:ctx];
        assert(mod == nil);
    }

    // 4. When DeviceSupportsFrameSynchronousBrightness == true, leave property untouched.
    gMockFrameSyncSupported = true;
    gReturnMode = 0;
    @autoreleasepool {
        NSObject *ctx = [[NSObject alloc] init];
        CBDisplayModuleiOS *mod = [[CBDisplayModuleiOS alloc] initWithBacklight:0x99u andContext:ctx];
        assert(mod != nil);
        assert([mod.props[@"DisplaySyncBrightnessTransactions"] isEqual:@YES]);
        assert(CFGetRetainCount((__bridge CFTypeRef)mod) == 1);
    }

    // 5. ci-mps=0 boot-arg sets CI_ENABLE_MPS=0 without overriding existing value.
    unsetenv("CI_ENABLE_MPS");
    unixnu_tb321fu_apply_cimips_override("vsync=165 ci-mps=1");
    assert(getenv("CI_ENABLE_MPS") == NULL);
    unixnu_tb321fu_apply_cimips_override("vsync=165 ci-mps=0 ca-free-wakeup=1");
    assert(getenv("CI_ENABLE_MPS") != NULL && strcmp(getenv("CI_ENABLE_MPS"), "0") == 0);
    setenv("CI_ENABLE_MPS", "1", 1);
    unixnu_tb321fu_apply_cimips_override("ci-mps=0");
    assert(strcmp(getenv("CI_ENABLE_MPS"), "1") == 0);

    return 0;
}
"""


class Ipados27AppsyncBacklightTests(unittest.TestCase):
    def test_backlight_hooks_runtime_and_arc_ownership(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tb321fu-blmode-test-") as td:
            work = Path(td)
            harness = work / "harness.m"
            exe = work / "harness"
            harness.write_text(HARNESS_OBJC, encoding="utf-8")
            subprocess.run(
                [
                    "xcrun", "clang",
                    "-fobjc-arc", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-DUNIXNU_BACKLIGHT_UNIT_TEST=1",
                    "-framework", "Foundation",
                    "-framework", "CoreFoundation",
                    str(TB_BACKLIGHT_M),
                    str(harness),
                    "-o", str(exe),
                ],
                check=True,
            )
            subprocess.run([str(exe)], check=True)

    def test_staged_appsync_dylib_signature_and_symbols(self) -> None:
        report_path = APPSYNC_DIR / "report.json"
        dylib_path = APPSYNC_DIR / "lib/UniXNUAppSync.dylib"
        if not report_path.is_file() or not dylib_path.is_file():
            self.skipTest("Staged appsync runtime cache not present")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        meta = report["files"]["lib/UniXNUAppSync.dylib"]
        raw = dylib_path.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), meta["sha256"])
        self.assertIn(b"DisplaySyncBrightnessTransactions", raw)
        self.assertIn(b"DeviceSupportsFrameSynchronousBrightness", raw)
        self.assertIn(b"initWithBacklight:andContext:", raw)
        self.assertIn(b"CI_ENABLE_MPS", raw)

        subprocess.run(["codesign", "--verify", "--strict", str(dylib_path)], check=True)
        cs = subprocess.run(
            ["codesign", "-d", "--verbose=4", str(dylib_path)],
            check=True, capture_output=True, text=True,
        ).stderr
        self.assertIn("Page size=4096", cs)
        self.assertIn("Identifier=org.unixnu.appsync", cs)
        self.assertIn(f"CDHash={meta['cdhash']}", cs)


if __name__ == "__main__":
    unittest.main()
