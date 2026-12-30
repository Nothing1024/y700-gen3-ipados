// SPDX-License-Identifier: BSD-2-Clause-Patent
// Import in Main.m only. One synchronous, user-initiated observation.
// No timer, observer, queued work, retained window or stored result.
#pragma once
#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN

static inline BOOL Check27PowerActive(UIWindow *window, UIWindowScene * _Nullable scene) {
    return scene && window.windowScene == scene && window.isKeyWindow && !window.hidden &&
           scene.activationState == UISceneActivationStateForegroundActive;
}

static inline NSString *Check27PowerBattery(UIDeviceBatteryState state, float level) {
    NSString *status;
    switch (state) {
        case UIDeviceBatteryStateUnplugged: status = @"电池供电"; break;
        case UIDeviceBatteryStateCharging: status = @"正在充电"; break;
        case UIDeviceBatteryStateFull: status = @"已充满"; break;
        default: return @"电量 缺测    电池状态 缺测";
    }
    NSString *value = @"缺测";
    if (level >= 0.f && level <= 1.f && __builtin_isfinite(level))
        value = [NSString stringWithFormat:@"%u%%", (unsigned)(level * 100.f + .5f)];
    return [NSString stringWithFormat:@"电量 %@    电池状态 %@", value, status];
}

static inline NSString *Check27PowerThermal(NSProcessInfoThermalState state) {
    switch (state) {
        case NSProcessInfoThermalStateNominal: return @"正常";
        case NSProcessInfoThermalStateFair: return @"偏高";
        case NSProcessInfoThermalStateSerious: return @"严重";
        case NSProcessInfoThermalStateCritical: return @"危急";
        default: return @"缺测";
    }
}

// nil means the observation was interrupted and cannot replace a valid snapshot.
// A missing or changing battery reading stays unknown independently of the system flags.
static inline NSString * _Nullable Check27PowerSnapshot(UIWindow * _Nullable window) {
    static BOOL reading;
    if (![NSThread isMainThread] || !window || reading) return nil;
    reading = YES;
    @try {
        UIWindowScene *scene = window.windowScene;
        if (!Check27PowerActive(window, scene)) return nil;
        UIDevice *device = UIDevice.currentDevice;
        UIDeviceBatteryState state = UIDeviceBatteryStateUnknown;
        float level = -1.f;
        if (device && Check27PowerActive(window, scene)) {
            const BOOL borrowed = !device.batteryMonitoringEnabled;
            if (!Check27PowerActive(window, scene)) return nil;
            @try {
                if (borrowed) device.batteryMonitoringEnabled = YES;
                if (!Check27PowerActive(window, scene)) return nil;
                if (device.batteryMonitoringEnabled && Check27PowerActive(window, scene)) {
                    const UIDeviceBatteryState before = device.batteryState;
                    if (!Check27PowerActive(window, scene)) return nil;
                    level = device.batteryLevel;
                    if (!Check27PowerActive(window, scene)) return nil;
                    if (device.batteryState == before) state = before;
                }
            } @finally {
                // Never switch off monitoring already owned by another caller.
                if (borrowed) device.batteryMonitoringEnabled = NO;
            }
        }
        if (!Check27PowerActive(window, scene)) return nil;
        NSProcessInfo *info = NSProcessInfo.processInfo;
        if (!Check27PowerActive(window, scene)) return nil;
        NSString *low = info ? (info.lowPowerModeEnabled ? @"开启" : @"关闭") : @"缺测";
        if (!Check27PowerActive(window, scene)) return nil;
        NSString *thermal = info ? Check27PowerThermal(info.thermalState) : @"缺测";
        if (!Check27PowerActive(window, scene)) return nil;
        return [NSString stringWithFormat:@"%@\n低电量模式 %@    热状态 %@",
                Check27PowerBattery(state, level), low, thermal];
    } @finally {
        reading = NO;
    }
}

NS_ASSUME_NONNULL_END
