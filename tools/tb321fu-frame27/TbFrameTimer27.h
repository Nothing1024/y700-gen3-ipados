// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdbool.h>
#include <stdint.h>

// Offsets are measured on the calling process's monotonic raw clock.
struct TbFrameWake { unsigned requested, fired, resumed; };
bool tb_frame_wait_until(uint64_t dueUs, uint64_t endUs, struct TbFrameWake *result);
