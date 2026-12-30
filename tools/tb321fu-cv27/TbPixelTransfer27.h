// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum TbPixelCase { TbPlain420, TbPlainBGRA, TbPool420, TbPoolBGRA, TbTransfer420, TbTransferBGRA, TbPixelCases };
enum TbPixelStage {
    TbUnused, TbDone, TbProperties, TbPool, TbAllocate, TbLayout,
    TbSource, TbSourceLayout, TbSourceLock, TbSourceUnlock, TbDestinationLock,
    TbDestinationUnlock, TbMatrix, TbSession, TbTransfer, TbReadLock,
    TbReadUnlock, TbCompare, TbSourceChanged, TbStopped, TbDestinationLayout
};

struct TbPixelRow {
    enum TbPixelStage stage;             // first failure, done, stopped or unattempted
    int32_t status;                      // API result for the failed stage, otherwise zero
    bool destination, dstSurface;
    bool source, srcSurface;
    uint32_t checked, changed, maxError, errors; // active destination bytes only
    uint64_t elapsed_us;
};

// A non-NULL reason from the caller's original control gate cancels all later
// work. The reason remains owned by the caller. No I/O or external media.
typedef const char *(*TbPixelStop)(void *context);
struct TbPixelReport { struct TbPixelRow rows[TbPixelCases]; const char *stop; };
bool tb_pixel_transfer27(struct TbPixelReport *out, TbPixelStop stop, void *context);
