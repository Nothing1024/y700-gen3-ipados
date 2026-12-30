// SPDX-License-Identifier: MIT
#import <Foundation/Foundation.h>
#import <TargetConditionals.h>
#import <dispatch/dispatch.h>
#import <pthread/qos.h>
#import "Tb321fuCpuScale.h"

#if TARGET_OS_OSX
#import <IOKit/pwr_mgt/IOPM.h>
#import <IOKit/pwr_mgt/IOPMLib.h>

static int tb_scale_limit(CFDictionaryRef limits, CFStringRef key) {
    CFTypeRef n = CFDictionaryGetValue(limits, key);
    int value = -1;
    if (!n) return -1;
    if (CFGetTypeID(n) != CFNumberGetTypeID() ||
        !CFNumberGetValue(n, kCFNumberIntType, &value) || value < 0) return -2;
    return value;
}
#endif

static unsigned tb_scale_assess(TbCpuScaleObservation s, BOOL host) {
    if (s.thermal < 0 || s.thermal > NSProcessInfoThermalStateCritical ||
        s.configured <= 0 || s.active <= 0 || s.active > s.configured)
        return TB_SCALE_NO_SENSORS;
    if (s.thermal != NSProcessInfoThermalStateNominal) return TB_SCALE_HEAT;
    if (s.low_power) return TB_SCALE_POWER;
    if (s.active != s.configured || s.active < 8) return TB_SCALE_THROTTLE;
    // This board has no verified CPU temperature or throttling provider.
    // Neither a nominal ProcessInfo value nor a battery reading proves that
    // CPU stress is appropriate. All current iOS observations stop here.
    if (!host || s.published < 0) return TB_SCALE_NO_SENSORS;
    if (s.speed_limit < -1 || s.scheduler_limit < -1 || s.available < -1 ||
        s.speed_limit > 100 || s.scheduler_limit > 100 || s.available > s.configured)
        return TB_SCALE_NO_SENSORS;
    if ((s.speed_limit >= 0 && s.speed_limit < 100) ||
        (s.scheduler_limit >= 0 && s.scheduler_limit < 100) ||
        (s.available >= 0 && s.available < s.configured)) return TB_SCALE_THROTTLE;
    // The local Mac may have no IOPM limits published. The host test uses
    // thermal state, low power mode, active processors and change events too.
    return TB_SCALE_OK;
}

static TbCpuScaleObservation tb_scale_observe_now(void) {
    NSProcessInfo *p = NSProcessInfo.processInfo;
    TbCpuScaleObservation s = {
        .thermal = p ? (int)p.thermalState : -1, .low_power = (int)p.lowPowerModeEnabled,
        .active = (int)p.activeProcessorCount, .configured = (int)p.processorCount,
        .published = -1, .speed_limit = -1, .scheduler_limit = -1, .available = -1,
    };
#if TARGET_OS_OSX
    CFDictionaryRef limits = NULL;
    IOReturn status = IOPMCopyCPUPowerStatus(&limits);
    if (status == kIOReturnSuccess && limits) {
        s.published = 1;
        s.speed_limit = tb_scale_limit(limits, CFSTR(kIOPMCPUPowerLimitProcessorSpeedKey));
        s.scheduler_limit = tb_scale_limit(limits, CFSTR(kIOPMCPUPowerLimitSchedulerTimeKey));
        s.available = tb_scale_limit(limits, CFSTR(kIOPMCPUPowerLimitProcessorCountKey));
    } else if (status == kIOReturnNotFound && !limits) {
        s.published = 0;
    }
    if (limits) CFRelease(limits);
    s.stop = tb_scale_assess(s, YES);
#else
    s.stop = tb_scale_assess(s, NO);
#endif
    if (qos_class_self() != QOS_CLASS_BACKGROUND || NSThread.isMainThread)
        s.stop = TB_SCALE_QOS;
    return s;
}

void tb_cpu_scale_observe(void (^callback)(TbCpuScaleObservation observation)) {
    if (!callback) return;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 35LL * NSEC_PER_SEC),
                       dispatch_get_global_queue(QOS_CLASS_BACKGROUND, 0), ^{
            @autoreleasepool { callback(tb_scale_observe_now()); }
        });
    });
}
