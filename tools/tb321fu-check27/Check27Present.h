// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#import <UIKit/UIKit.h>

NS_ASSUME_NONNULL_BEGIN
// Main thread only. Keep a fresh instance for one user-initiated sample.
// Provide a dedicated visible host (at least 128 x 32 pt). A refusal can
// complete synchronously. Never run another check until completion.
@interface Check27Present : NSObject
- (void)startInView:(UIView *)host completion:(void (^)(NSString *report))completion;
- (void)stop:(NSString *)reason;
@end
NS_ASSUME_NONNULL_END
