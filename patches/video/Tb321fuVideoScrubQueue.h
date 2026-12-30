// SPDX-License-Identifier: BSD-2-Clause-Patent
// C interface for one serial UI owner. No file, network or screen inputs.
#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

struct tb_scrub_queue;

enum {
    TB_SCRUB_PREVIEW_BYTES=21600,
    TB_SCRUB_WAIT=0, TB_SCRUB_READY=1, TB_SCRUB_STALE=2, TB_SCRUB_ERROR=3, TB_SCRUB_INVALID=4
};

struct tb_scrub_result {
    unsigned movie,position,stage;
    int32_t status;
    uint64_t elapsed_ns;
};

// The decoder uses its built-in silent movie 0..3. Position is a display
// frame index 0..29. Each new valid request supersedes all older images,
// including any ready image the owner has not collected yet.
struct tb_scrub_queue *tb_scrub_queue_open(void);
uint64_t tb_scrub_queue_request(struct tb_scrub_queue *q,unsigned movie,unsigned position);

// Poll from the same owner without waiting for the decoder. The destination
// changes only on READY, and receives exactly one 160 x 90 NV12 thumbnail.
// Result metadata is returned once on READY or ERROR. An older request,
// a cancelled request or a repeated collection always returns STALE.
unsigned tb_scrub_queue_take(struct tb_scrub_queue *q,uint64_t ticket,
                             uint8_t *dest,size_t capacity,struct tb_scrub_result *result);

// Cancel also drops cached thumbnails. Close requests asynchronous teardown.
// No further calls or references are allowed after close.
void tb_scrub_queue_cancel(struct tb_scrub_queue *q);
void tb_scrub_queue_close(struct tb_scrub_queue *q);

#ifdef __cplusplus
}
#endif
