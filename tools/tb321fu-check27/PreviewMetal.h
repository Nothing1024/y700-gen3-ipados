// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Preview.h"

@interface PreviewMetal : NSObject
// Owned by one preview on its worker queue. Any failed submission ends this session.
- (PreviewStatus)prepareUntil:(double)deadline allowed:(CheckAllowed)allowed;
- (PreviewStatus)convert:(NSMutableData *)image planes:(uint8_t *const *)planes
                 strides:(const int *)strides allowed:(CheckAllowed)allowed;
@end
