// SPDX-License-Identifier: BSD-2-Clause-Patent
// Serial Reader control with its own fixed source, never a substitute for HEVC.
#pragma once
#import "../tb321fu-check27/HD97.h"
#if TB_AV_PLAIN377 != 1 || TB_AV_READER329 != 1
#error "The 2vuy control requires the independent fixed 720p decoded Reader"
#endif

// The observation callback brackets only the first Reader. All hard stops
// return just {status}, so the caller must discard both reports and counters.
NSDictionary *HD97ReadPair377(uint64_t deadlineNS, HD97Gate gate, HD97Observe329 observeHEVC);
BOOL HD97CheckPlain377(CVPixelBufferRef image, uint64_t deadlineNS,
                       HD97Gate gate, NSDictionary **facts);
