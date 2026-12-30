// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mac-only comparison. The caller commits the position only after a
// successful request. Reset this history when switching clips.
#pragma once
#include <stdbool.h>
#include <stdint.h>

struct tb_preview_stride {
    unsigned delivered,previous,stride,consecutive;
};

static inline struct tb_preview_stride tb_preview_move(struct tb_preview_stride s,
                                                       unsigned position) {
    if (position>=30) return (struct tb_preview_stride){0};
    const unsigned step=s.delivered && position>s.previous?position-s.previous:0;
    const bool near=step && step<=3;
    if (near && step==s.stride) ++s.consecutive;
    else s.consecutive=near?1:0;
    s.stride=step;
    s.previous=position;
    if (s.delivered<UINT32_MAX) ++s.delivered;
    return s;
}

static inline unsigned tb_preview_predict(struct tb_preview_stride s,unsigned method) {
    if (!s.consecutive) return 0;
    const bool from_zero=s.delivered==s.consecutive+1 && s.previous==s.stride*s.consecutive;
    if (method==1 || (method==2 && (from_zero || s.consecutive>=3))) return 4;
    return 0;
}
