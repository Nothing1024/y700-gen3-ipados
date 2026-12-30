// SPDX-License-Identifier: BSD-2-Clause-Patent
// One flow per round. The worker alone owns posted and consumed. The UI
// confirms each publication once, by its 1-based ordinal, before signalling.
#pragma once
#include <stdbool.h>
#include <stdatomic.h>
#include <limits.h>

enum { P107Clip = 30, P107Total = 60 };
typedef struct {
    atomic_uint phase;     // 2*n-1 published, 2*n confirmed, UINT_MAX terminal error
    unsigned posted, consumed;
} PreviewFlow107;

typedef bool (^P107Action)(void);

static inline void p107Init(PreviewFlow107 *p) {
    atomic_init(&p->phase, 0);
    p->posted = p->consumed = 0;
}
static inline bool p107Stop(PreviewFlow107 *p) {
    atomic_store(&p->phase, UINT_MAX);
    return false;
}
// iPhoneOS clang enables LSE by default, even on a plain arm64 target.
// Keep this transition on baseline load-exclusive/store-exclusive, including
// when linked into the relocated Xcode project. Ordering stays seq_cst.
#if defined(__clang__) && defined(__aarch64__)
__attribute__((target("no-lse"), noinline))
#endif
static bool p107Advance(atomic_uint *phase, unsigned from, unsigned to) {
    return atomic_compare_exchange_strong(phase, &from, to);
}
static inline bool p107Ack(PreviewFlow107 *p, unsigned ordinal) {
    if (!ordinal || ordinal > P107Total) return p107Stop(p);
    unsigned expected = ordinal * 2 - 1;
    if (!p107Advance(&p->phase, expected, ordinal * 2)) return p107Stop(p);
    return true;
}
static inline bool p107Wait(PreviewFlow107 *p, P107Action live, P107Action waitUntilDeadline) {
    if (p->posted != p->consumed + 1 || atomic_load(&p->phase) == UINT_MAX ||
        !live() || !waitUntilDeadline() || !live() ||
        atomic_load(&p->phase) != p->posted * 2) return p107Stop(p);
    ++p->consumed;
    return true;
}
// All blocks are synchronous. The publisher owns any retained image passed
// to the UI. The wait must use the round's existing absolute deadline.
static inline bool p107Push(PreviewFlow107 *p, unsigned clip, unsigned frame, bool ahead,
                            P107Action live, P107Action publish, P107Action waitUntilDeadline) {
    if (!live || !publish || !waitUntilDeadline || clip >= 2 || frame >= P107Clip ||
        clip * P107Clip + frame != p->posted || atomic_load(&p->phase) == UINT_MAX ||
        !live()) return p107Stop(p);
    if (p->posted != p->consumed && !p107Wait(p, live, waitUntilDeadline)) return false;
    unsigned expected = p->posted * 2;
    if (!live() || !p107Advance(&p->phase, expected, expected + 1))
        return p107Stop(p);
    ++p->posted;
    if (!publish() || !live() || atomic_load(&p->phase) == UINT_MAX) return p107Stop(p);
    if (!ahead || frame + 1 == P107Clip) return p107Wait(p, live, waitUntilDeadline);
    return true;
}
// Worker only, after successful decoder drain. Does not imply presentation.
static inline bool p107Complete(const PreviewFlow107 *p) {
    return p->posted == P107Total && p->consumed == P107Total &&
           atomic_load(&p->phase) == P107Total * 2;
}
