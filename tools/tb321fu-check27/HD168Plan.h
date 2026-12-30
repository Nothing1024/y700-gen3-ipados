// SPDX-License-Identifier: BSD-2-Clause-Patent
// Static apps select at build time. Pair199 locks once before either route.
#pragma once
#import <TargetConditionals.h>
#if defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_VIDEO_HUB) || \
    defined(TB_AV_IDR101) || defined(TB_AV_MAIN720145) || defined(TB_AV_HANDOFF109) || \
    defined(TB_AV_LOCAL) || defined(TB_AV_SHARED126) || defined(TB_AV_ELIGIBILITY136)
#error "The first access check is a standalone foreground client"
#endif
#if !TARGET_OS_OSX && !defined(CHECK27_DELIVERY_MAIN720147)
#error "The first access iPad app requires the fixed 720p clip"
#endif
#if defined(CHECK27_DELIVERY_PAIR199)
unsigned HD199Mode(void);
NSString *HD199Label(unsigned mode);
BOOL HD199Choose(unsigned mode);
BOOL HD199Matches(id value);
#define HD168Title HD199Label(HD199Mode())
#else
#if CHECK27_DELIVERY_ACCESS168 == 1
#define HD168Title @"1 · 记录式回调"
#elif CHECK27_DELIVERY_ACCESS168 == 3
#define HD168Title @"3 · 提交后等待"
#elif CHECK27_DELIVERY_ACCESS168 == 7
#define HD168Title @"7 · 允许异步"
#elif CHECK27_DELIVERY_ACCESS168 == 15
#define HD168Title @"15 · 请求共享表面"
#elif CHECK27_DELIVERY_ACCESS168 == 527
#define HD168Title @"527 · 重封原始首帧"
#elif CHECK27_DELIVERY_ACCESS168 == 1551
#define HD168Title @"1551 · 空解码规格"
#elif CHECK27_DELIVERY_ACCESS168 == 3599
#define HD168Title @"3599 · 提交前后查硬件"
#elif CHECK27_DELIVERY_ACCESS168 == 7695
#define HD168Title @"7695 · 仅提交前查硬件"
#elif CHECK27_DELIVERY_ACCESS168 == 7951
#define HD168Title @"7951 · 不带解码时间"
#elif CHECK27_DELIVERY_ACCESS168 == 16143
#define HD168Title @"16143 · 新建数据块"
#elif CHECK27_DELIVERY_ACCESS168 == 32527
#define HD168Title @"32527 · 从参数集建描述"
#elif CHECK27_DELIVERY_ACCESS168 == 65295
#define HD168Title @"65295 · 首包加参数集"
#elif CHECK27_DELIVERY_ACCESS168 == 130831
#define HD168Title @"130831 · 不传递附加属性"
#elif CHECK27_DELIVERY_ACCESS168 == 261903
#define HD168Title @"261903 · 时间基改为 30"
#elif CHECK27_DELIVERY_ACCESS168 == 524047
#define HD168Title @"524047 · 预查 HEVC 支持"
#elif CHECK27_DELIVERY_ACCESS168 == 48911
#define HD168Title @"48911 · 原描述加带内参数"
#else
#error "Unknown first access profile"
#endif
#endif

enum {
    HD168Wait = 2, HD168AllowAsync = 4, HD168Surface = 8, HD168NoDTS = 256,
    HD168Rewrap = 512, HD168EmptySpec = 1024, HD168Before = 2048, HD168OnlyBefore = 4096,
    HD168Block = 8192, HD168Format = 16384, HD168Inline = 32768, HD168Plain = 65536,
    HD168Times = 131072, HD168Support = 262144
};
static inline BOOL HD168Has(unsigned flag) {
#if defined(CHECK27_DELIVERY_PAIR199)
    const unsigned allowed = flag & (HD168Wait | HD168AllowAsync | HD168Surface);
    return allowed && (HD199Mode() & allowed) != 0;
#else
    return (CHECK27_DELIVERY_ACCESS168 & flag) != 0;
#endif
}
BOOL HD168CanSend(void);
