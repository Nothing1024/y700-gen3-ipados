// SPDX-License-Identifier: GPL-3.0-or-later
// TB321FU iPadOS 27 (24A446) CoreBrightness adapter for backboardd:
// 1. MobileGestalt reports IsVirtualDevice=true (ADT vmm-present for AMFI), which causes
//    BrightnessSystemInternal to select VMBLControl (mode 3, a no-op). Force physical mode 1.
// 2. -[CBDisplayModuleiOS initWithBacklight:andContext:] skips CBFrameLink creation when
//    MGGetBoolAnswer("DeviceSupportsFrameSynchronousBrightness") is false, leaving
//    display->frameLink == nil, yet still enables DisplaySyncBrightnessTransactions=true.
//    Without CBFrameLink, ___DisplayEvaluateClocking stops the GCD fade timer instead of
//    scheduling 60 Hz ticks, stalling every DisplayBrightnessFactorWithFade wake ramp at
//    factor=0.0 (black screen on wake and dead post-wake slider). Disable
//    DisplaySyncBrightnessTransactions when frame-synchronous brightness is unsupported so
//    CoreBrightness drives sleep/wake and slider fades via its native 60 Hz GCD timer.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <dlfcn.h>
#import <stdint.h>
#import <stdlib.h>
#import <string.h>
#import <sys/sysctl.h>

@interface NSObject (UniXNUCBDisplayModule)
- (BOOL)setProperty:(id)property forKey:(id)key;
@end

static bool bootArgsHaveToken(const char *bootargs, const char *token) {
    if (!bootargs || !token || !token[0]) return false;
    const size_t tlen = strlen(token);
    const char *p = bootargs;
    while (*p) {
        while (*p == ' ' || *p == '\t') ++p;
        if (!*p) break;
        const char *end = p;
        while (*end && *end != ' ' && *end != '\t') ++end;
        if ((size_t)(end - p) == tlen && memcmp(p, token, tlen) == 0) return true;
        p = end;
    }
    return false;
}

static void applyCiMpsBootArgOverride(const char *bootargs) {
    if (bootArgsHaveToken(bootargs, "ci-mps=0")) {
        setenv("CI_ENABLE_MPS", "0", 0);
    }
}

static void maybeDisableCiMpsFromSysctl(void) {
    char buf[1024] = "";
    size_t len = sizeof(buf) - 1;
    if (sysctlbyname("kern.bootargs", buf, &len, NULL, 0) == 0 && len < sizeof(buf)) {
        buf[len] = '\0';
        applyCiMpsBootArgOverride(buf);
    }
}

static BOOL (*originalInitBLControl)(id, SEL, long long);
static void *(*originalInitDisplayModule)(void *, SEL, uintptr_t, void *);

static BOOL initBLControl(id self, SEL command, long long mode) {
    return originalInitBLControl(self, command, mode == 3 ? 1 : mode);
}

static bool deviceSupportsFrameSyncBrightness(void) {
    dlopen("/usr/lib/libMobileGestalt.dylib", RTLD_LAZY);
    Boolean (*mgGetBoolAnswer)(CFStringRef) =
        (Boolean (*)(CFStringRef))dlsym(RTLD_DEFAULT, "MGGetBoolAnswer");
    if (!mgGetBoolAnswer) return false;
    return mgGetBoolAnswer(CFSTR("DeviceSupportsFrameSynchronousBrightness")) != 0;
}

static void *initWithBacklightAndContext(void *self, SEL command, uintptr_t backlight, void *context) {
    void *instance = originalInitDisplayModule(self, command, backlight, context);
    if (instance && !deviceSupportsFrameSyncBrightness()) {
        BOOL ok = [(__bridge id)instance setProperty:(id)kCFBooleanFalse
                                              forKey:@"DisplaySyncBrightnessTransactions"];
        NSLog(@"[UniXNU backlight] disabled DisplaySyncBrightnessTransactions without CBFrameLink (ok=%d)",
              (int)ok);
    }
    return instance;
}

static void installBacklightHooks(void) {
    Method blMethod = class_getInstanceMethod(
        objc_getClass("BrightnessSystemInternal"),
        sel_registerName("initBLControl:"));
    char blType[16] = "";
    if (blMethod) method_getArgumentType(blMethod, 2, blType, sizeof(blType));
    if (!blMethod || method_getNumberOfArguments(blMethod) != 3 ||
        !blType[0] || !strchr("qQlL", blType[0])) {
        NSLog(@"[UniXNU backlight] initBLControl: ABI mismatch; inactive");
    } else if (!originalInitBLControl) {
        originalInitBLControl = (BOOL (*)(id, SEL, long long))method_setImplementation(
            blMethod, (IMP)initBLControl);
        NSLog(@"[UniXNU backlight] physical brightness control selected");
    }

    Class displayClass = objc_getClass("CBDisplayModuleiOS");
    Method initMethod = class_getInstanceMethod(
        displayClass,
        sel_registerName("initWithBacklight:andContext:"));
    Method setPropMethod = class_getInstanceMethod(
        displayClass,
        sel_registerName("setProperty:forKey:"));
    char arg2[16] = "";
    char arg3[16] = "";
    if (initMethod) {
        method_getArgumentType(initMethod, 2, arg2, sizeof(arg2));
        method_getArgumentType(initMethod, 3, arg3, sizeof(arg3));
    }
    if (!initMethod || !setPropMethod ||
        method_getNumberOfArguments(initMethod) != 4 ||
        method_getNumberOfArguments(setPropMethod) != 4 ||
        !arg2[0] || !strchr("iIqQlL^", arg2[0]) || arg3[0] != '@') {
        NSLog(@"[UniXNU backlight] CBDisplayModuleiOS ABI mismatch; timer-fade fix inactive");
    } else if (!originalInitDisplayModule) {
        originalInitDisplayModule =
            (void *(*)(void *, SEL, uintptr_t, void *))method_setImplementation(
                initMethod, (IMP)initWithBacklightAndContext);
        NSLog(@"[UniXNU backlight] installed CBDisplayModuleiOS timer-fade hook");
    }
}

#if defined(UNIXNU_BACKLIGHT_UNIT_TEST)
void unixnu_tb321fu_install_backlight_hooks(void) {
    @autoreleasepool {
        installBacklightHooks();
    }
}
void unixnu_tb321fu_apply_cimips_override(const char *bootargs) {
    applyCiMpsBootArgOverride(bootargs);
}
#endif

__attribute__((constructor)) static void start(void) {
    const char *prog = getprogname();
    if (!prog) return;
    const bool isBackboard = (strcmp(prog, "backboardd") == 0);
    const bool isSpringBoard = (strcmp(prog, "SpringBoard") == 0);
    if (!isBackboard && !isSpringBoard) return;
    maybeDisableCiMpsFromSysctl();
    if (!isBackboard) return;
    @autoreleasepool {
        dlopen("/System/Library/PrivateFrameworks/CoreBrightness.framework/CoreBrightness", RTLD_NOW);
        installBacklightHooks();
    }
}
