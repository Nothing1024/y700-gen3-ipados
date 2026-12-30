// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#ifdef __cplusplus
extern "C" {
#endif
// Synchronous in-memory software conversion on a background thread. The
// emitter receives two temporary, numeric-only strings. No audio I/O session.
void tb_audio_codec_probe(void (*emit)(void *ctx,const char *line),void *ctx);
#ifdef __cplusplus
}
#endif
