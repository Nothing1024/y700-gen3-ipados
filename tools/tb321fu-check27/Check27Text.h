// SPDX-License-Identifier: BSD-2-Clause-Patent
#import "Checks.h"

// Only this fixed sample is examined. The owner can show it beside the report.
NSString *Check27TextSample(void);
// Synchronous worker-only check. nil means stopped. A non-passing report can be inconclusive.
NSString *Check27TextTest(CheckAllowed allowed, BOOL *passed);
