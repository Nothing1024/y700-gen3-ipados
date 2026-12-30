// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <limits.h>
#include <math.h>
#include <stdbool.h>

// Zero-initialize once per foreground run. All times are seconds.
// First observations use wall time since the tap. Test their saw flags for absence.
// longestGap requires two ticks and measures polling cadence, not presentation.
typedef struct {
    unsigned ticks, gaps50, waits, requestMask;
    bool sawReady, sawPlaying, wasWaiting, invalid;
    double firstReady, firstPlaying, longestGap;
    double requestMedia[2], lastTick, lastMedia;
} PlayerClock128;

// Main thread only. -1 permanently ends timing eligibility, 0 makes no request.
// 1 and 2 name the media windows and double as bits in requestMask. Consuming a
// window records a request, even when no buffer or no distinct picture arrives.
static inline int playerTick128(PlayerClock128 *c, double sinceStart, double media,
                                bool ready, bool playing, bool waiting, bool pending) {
    if (!c) return -1;
    if (c->invalid || c->ticks == UINT_MAX ||
        !isfinite(sinceStart) || sinceStart < 0 || sinceStart >= 6.0 ||
        !isfinite(media) || media < 0 || media > 1.0 ||
        (c->ticks && (sinceStart < c->lastTick || media < c->lastMedia))) {
        c->invalid = true;
        return -1;
    }

    if (c->ticks) {
        double gap = sinceStart - c->lastTick;
        if (gap > c->longestGap) c->longestGap = gap;
        // Round only the interval count to ns, never a deadline or media boundary.
        if (round(gap * 1e9) >= 50000000.0) ++c->gaps50;
    }
    ++c->ticks;
    c->lastTick = sinceStart;
    c->lastMedia = media;
    if (ready && !c->sawReady) {
        c->sawReady = true;
        c->firstReady = sinceStart;
    }
    if (playing && !waiting && !c->sawPlaying) {
        c->sawPlaying = true;
        c->firstPlaying = sinceStart;
    }
    if (waiting && !c->wasWaiting) ++c->waits;
    c->wasWaiting = waiting;

    if (!ready || !playing || waiting || pending) return 0;
    unsigned window;
    if (media >= 0.10 && media < 0.45) window = 1;
    else if (media >= 0.55 && media < 0.93) window = 2;
    else return 0;
    if (c->requestMask & window) return 0;
    c->requestMask |= window;
    c->requestMedia[window - 1] = media;
    return (int)window;
}
