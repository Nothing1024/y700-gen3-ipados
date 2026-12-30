// SPDX-License-Identifier: BSD-2-Clause-Patent
// GPIO95 is CLKREQ#. The observed idle high level is required on both sides
// of the pulse. While Wi-Fi is enabled it must request a clock (sample 66170319).
#pragma once
#include <stdint.h>
namespace tb_wcn {
constexpr bool sideband(bool enabled,uint32_t clkConfig,uint32_t clkIo,
                        uint32_t wakeConfig,uint32_t wakeIo) {
    return clkConfig==3 && clkIo==(enabled?0u:1u) && wakeConfig==1 && wakeIo==1;
}
}
