// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#import <UIKit/UIKit.h>

#if !defined(CHECK27_VIDEO_HUB) || CHECK27_VIDEO_HUB != 1
#error "Only the combined video application can use this entry point"
#endif

typedef NS_ENUM(NSInteger, VideoRoute117) {
    VideoRouteHome117 = 0,
    VideoRouteDelivery117 = 1,
    VideoRouteReader117 = 2,
    VideoRoutePlay117 = 3,
    VideoRouteSummary119 = 4,
};

// Keep each instrument as the actual root of its foreground window. Its
// existing view, exposure, thermal and shutdown checks still own all work.
@protocol VideoPage117 <NSObject>
- (void)inactive;
@end

UIViewController *VideoMenu117(void);
void VideoChoose117(UIViewController *menu, VideoRoute117 route);
void VideoMenuWait119(UIViewController *menu, VideoRoute117 route);
UIButton *VideoBack117(UIViewController<VideoPage117> *owner);
UIViewController<VideoPage117> *VideoDelivery117(void);
UIViewController<VideoPage117> *VideoReader117(void);
UIViewController<VideoPage117> *VideoPlay117(void);

// Main thread. These include the interval after cancellation while a
// page still owns its worker, renderer or outstanding cleanup.
BOOL VideoDeliveryBusy117(void);
BOOL VideoReaderBusy117(void);
BOOL VideoPlayBusy117(void);

// Optional process-only summary. Only the original page can accept a result
// or an observation. The token is zero unless retention was manually enabled.
UIViewController<VideoPage117> *VideoSummary119(void);
typedef NS_ENUM(unsigned, VideoEnd119) {
    VideoInterrupted119 = 0, VideoChecked119, VideoPartial119, VideoFailed119
};
typedef struct { VideoEnd119 end; unsigned count; int64_t field[18]; } VideoResult119;
uint64_t VideoBegin119(unsigned slot);
void VideoCommit119(uint64_t token, VideoResult119 result);
void VideoAnswer119(uint64_t token, unsigned answer);
int64_t VideoNumber119(NSNumber *n);
