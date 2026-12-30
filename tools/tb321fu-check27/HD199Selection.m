// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exactly one definition, shared by UIKit and the serial VT worker. No reset.
#import "HD97.h"
#include <stdatomic.h>
#if !defined(CHECK27_DELIVERY_PAIR199)
#error "Only the standalone Pair199 target uses this file"
#endif

static atomic_uint chosen;
unsigned HD199Mode(void) { return atomic_load(&chosen); }

NSString *HD199Label(unsigned mode) {
    switch (mode) {
        case 1:  return @"1 · 记录式回调";
        case 3:  return @"3 · 提交后等待";
        case 7:  return @"7 · 允许异步";
        case 15: return @"15 · 请求共享表面";
        default: return nil;
    }
}

BOOL HD199Choose(unsigned mode) {
    unsigned unset = 0;
    return HD199Label(mode) != nil && atomic_compare_exchange_strong(&chosen, &unset, mode);
}

BOOL HD199Matches(id value) {
    unsigned mode = HD199Mode();
    if (!mode || ![value isKindOfClass:NSNumber.class]) return NO;
    CFTypeRef v = (__bridge CFTypeRef)value;
    return CFGetTypeID(v) == CFNumberGetTypeID() && !CFNumberIsFloatType((CFNumberRef)v) &&
           [(NSNumber *)value isEqualToNumber:@(mode)];
}
