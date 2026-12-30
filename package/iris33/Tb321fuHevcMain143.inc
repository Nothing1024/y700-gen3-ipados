// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only present in the laboratory build. Unlisted switches do not select the experiment.
static bool tb321fu_hevc_main_lab()
{
    constexpr int absent = -1;
    static constexpr struct { char key[16]; int expected; } settings[] = {
        {"tb-hc143", 1}, {"tb-live", 1}, {"tb-g2", 2}, {"tb-fb", 3}, {"autoreset", 95},
        {"audio", 0}, {"adsp", 2}, {"battery", 1}, {"tb321fu-iris33", 1}, {"vt-paravirt", 1},
        {"data-reset", absent}, {"tb-vf", absent}, {"vt-direct", absent},
        {"vt-hevc", absent}, {"tb-sf", absent},
    };
    for (const auto &entry : settings) {
        int actual = -1;
        const bool present = PE_parse_boot_argn(entry.key, &actual, sizeof actual);
        if (entry.expected == absent ? present : (!present || actual != entry.expected)) return false;
    }
    return true;
}
