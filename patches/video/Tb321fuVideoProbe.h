// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#ifdef __cplusplus
extern "C" {
#endif
// Call only from a background worker, once per timed boot. Emits two
// synchronous numeric notes (264, 265). The callbacks do not own the strings.
void tb_video_probe(void (*emit)(void *ctx, const char *line), void *ctx);
#ifdef __cplusplus
}
#endif
