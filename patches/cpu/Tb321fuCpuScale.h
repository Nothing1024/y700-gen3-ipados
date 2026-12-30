// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>

// The iOS object has the observation entry only. The Mac test drives the
// private pixel workload. No display object, surface or register is needed.
enum TbCpuScaleStop {
    TB_SCALE_OK, TB_SCALE_NO_SENSORS, TB_SCALE_HEAT, TB_SCALE_POWER,
    TB_SCALE_THROTTLE, TB_SCALE_TIMEOUT, TB_SCALE_QOS, TB_SCALE_CLOCK,
    TB_SCALE_THREAD, TB_SCALE_MEMORY, TB_SCALE_PIXELS, TB_SCALE_CANCELLED
};
typedef struct {
    int thermal, low_power, active, configured;
    int published, speed_limit, scheduler_limit, available;
    unsigned stop;
} TbCpuScaleObservation;

#ifdef __cplusplus
extern "C" {
#endif

// Asynchronous, at most once per process. Callback runs at background QoS.
// The caller must copy the observation if it wants to keep it.
void tb_cpu_scale_observe(void (^callback)(TbCpuScaleObservation observation));

#ifdef __cplusplus
}
#endif
