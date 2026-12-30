// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#import <Foundation/Foundation.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#include <stdint.h>
#include <time.h>
#if defined(CHECK27_DELIVERY_PAIR199)
#if CHECK27_DELIVERY_PAIR199 != 1 || CHECK27_DELIVERY_MAIN720147 != 1 || \
    defined(CHECK27_DELIVERY_ACCESS168) || defined(CHECK27_PROCESS_CPU186) || \
    defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_VIDEO_HUB) || defined(TB_AV_SURFACE185)
#error "Pair199 requires only the standalone Main 720p foreground client"
#endif
// Enable the common record-based implementation. Zero is never a static profile.
#define CHECK27_DELIVERY_ACCESS168 0
#endif
#if defined(TB_AV_SURFACE185)
#if TB_AV_SURFACE185 != 1 || TB_AV_MAIN720145 != 1 || defined(CHECK27_DELIVERY_ACCESS168) || \
    defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_DELIVERY_MAIN720147) || defined(CHECK27_VIDEO_HUB)
#error "AV surface observation requires only the timed HEVC Main 720p mode"
#endif
#endif
#if defined(CHECK27_DELIVERY_ACCESS168)
#import "HD168Plan.h"
#endif

#if defined(TB_AV_READER329)
#if TB_AV_READER329 != 1 || TB_AV_LOCAL != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || \
    defined(TB_AV_SEQUENCE) || defined(TB_AV_DELIVERY92) || defined(TB_AV_IDR101) || \
    defined(TB_AV_HANDOFF109) || defined(TB_AV_SHARED126) || defined(TB_AV_ELIGIBILITY136) || \
    defined(TB_AV_MAIN720145) || defined(TB_AV_SURFACE185) || defined(TB_AV_WAIT215) || \
    defined(TB_AV_ASYNC215) || defined(TB_AV_PORT227) || defined(TB_AV_RECORD227) || \
    defined(TB_AV_SYNC271) || defined(TB_AV_FORMAT305) || defined(CHECK27_DELIVERY_MAIN720147) || \
    defined(CHECK27_DELIVERY_ACCESS168) || defined(CHECK27_DELIVERY_SHARED120) || defined(CHECK27_VIDEO_HUB)
#error "The timed decoded Reader is independent of VT and the foreground app"
#endif
#endif

// The app reads its bundled 25m clip. Never select the timed worker's file path or counters.
#if defined(CHECK27_DELIVERY_MAIN720147)
#if CHECK27_DELIVERY_MAIN720147 != 1 || defined(CHECK27_VIDEO_HUB) || defined(TB_AV_MAIN720145) || \
    defined(TB_AV_ELIGIBILITY136) || defined(TB_AV_SHARED126) || defined(TB_AV_HANDOFF109) || \
    defined(TB_AV_IDR101) || defined(TB_AV_HD89) || defined(TB_AV_HEVC90) || defined(TB_AV_LOCAL) || \
    defined(TB_AV_SEQUENCE) || defined(TB_AV_DELIVERY92)
#error "Bundled Main 720p requires the standalone delivery app"
#endif
#endif
#if defined(TB_AV_MAIN720145)
#if TB_AV_MAIN720145 != 1 || TB_AV_ELIGIBILITY136 != 1 || TB_AV_SHARED126 != 1 || \
    TB_AV_HANDOFF109 != 1 || TB_AV_IDR101 != 1 || TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1 || \
    TB_AV_LOCAL != 1 || TB_AV_SEQUENCE || TB_AV_DELIVERY92
#error "Main 720p requires the complete timed HEVC eligibility mode"
#endif
#endif

#if defined(TB_AV_MAIN720145) || defined(CHECK27_DELIVERY_MAIN720147) || defined(TB_AV_READER329)
enum { HD97Width = 1280, HD97Height = 720, HD97PacketBytes = 660 };
#else
enum { HD97Width = 1920, HD97Height = 1080, HD97PacketBytes = 12095 };
#endif

typedef NS_ENUM(unsigned, HD97Route) {
    HD97RouteCompressed = 0,
    HD97RouteVT = 1
};
typedef BOOL (^HD97Gate)(void);

static inline uint64_t HD97NowNS(void) {
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
}

// Serial worker only. The deadline includes the queue delay from the tap.
// Inputs are borrowed. Release each non-NULL Copy result once. Callbacks must
// not capture the facts output pointer. A successful step reports status = ok.
#if defined(TB_AV_READER329)
typedef BOOL (^HD97Observe329)(unsigned point);
NSDictionary *HD97Read329(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observe);
#else
CMSampleBufferRef HD97CopyIDR(uint64_t deadlineNS, HD97Gate gate,
                              NSDictionary **facts) CF_RETURNS_RETAINED;
CMSampleBufferRef HD97CopyVTImage(CMSampleBufferRef idr, uint64_t deadlineNS,
                                  HD97Gate gate, NSDictionary **facts) CF_RETURNS_RETAINED;
#endif
BOOL HD97Check420(CVPixelBufferRef image, uint64_t deadlineNS,
                  HD97Gate gate, NSDictionary **facts);
#if defined(TB_AV_PORT227)
// Last read-only check for the single-session timed process.
BOOL HD97PortCanPublish227(void);
#endif
