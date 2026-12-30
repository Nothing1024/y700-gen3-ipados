// SPDX-License-Identifier: BSD-2-Clause-Patent
// dtb_6.dts qcom,pcie-sm-seq and qcom,pcie-sm-branch-seq, checked
// alongside all CRM table offsets by scripts/check-tb321fu-pcie.py.
#pragma once
#include <stdint.h>
namespace tb_pcie {
constexpr uint32_t stateCode[]={0x1c018081,0x70074002,0x50028000,0x28007003,
   0x80804002,0x70021c01,0x18001802,0x70005000,0x10004000,0x80814002,0x18001c01,0x1c018080,0x100};
constexpr uint32_t stateBranches[]={4,0x1c,0x24,0x2c,0,0,0};
static_assert(sizeof(stateCode)==13*4 && sizeof(stateBranches)==7*4,"SM8650 PCIe0");
}
