// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compiled only into the lab kernel. Called by the winner of the start CAS.
#if defined(TB321FU_VT_SEQUENCE)
extern "C" void tb321fu_vt_sequence_enable(void);
static constexpr unsigned fixtureMode = 2;
#else
extern "C" void tb321fu_vt_fixture_enable(void);
static constexpr unsigned fixtureMode = 1;
#endif
static uint32_t tb_vt_fixture_active;
extern "C" bool tb321fu_vt_fixture_armed(void)
{
    return __atomic_load_n(&tb_vt_fixture_active, __ATOMIC_ACQUIRE) != 0;
}
static void tb321fu_vt_fixture_arm(void)
{
    auto matches = [](const char *key, unsigned expected) {
        unsigned value = ~0u;
        return PE_parse_boot_argn(key, &value, sizeof value) && value == expected;
    };
    unsigned reset = 0;
    if (!matches("tb-vf", fixtureMode) || !matches("tb-live", 1) || !matches("tb-g2", 2) ||
        !matches("autoreset", 95) || !matches("vt-direct", 2) || !matches("vt-paravirt", 1) ||
        !matches("tb321fu-iris33", 1) || !matches("audio", 0) ||
        PE_parse_boot_argn("data-reset", &reset, sizeof reset)) return;
#if defined(TB321FU_VT_SEQUENCE)
    tb321fu_vt_sequence_enable();
#else
    tb321fu_vt_fixture_enable();
#endif
    __atomic_store_n(&tb_vt_fixture_active, 1u, __ATOMIC_RELEASE);
}
