// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#if TARGET_OS_IOS
// One read of the original application thermal gate. Callers limit cadence.
static bool app_image_snapshot(void)
{
    uint32_t data[3][64];
    size_t size = sizeof data;
    struct TbSample sample;
    if (sysctlbyname("kern.tb321fu.snapshot27", data, &size, NULL, 0) ||
        !tb_sample(data, size, &sample)) return false;
    const uint32_t *p = data[0], *aux = data[1];
    if (sample.t < 45 || (sample.t > 55 && sample.t < 75) || sample.t > 85) return false;
    return (p[34] & 1) && p[35] && p[35] < 80000 && sample.gpu > 0 && tb_cool(sample) &&
           !aux[50] && aux[52] == 100 && (!(p[34] & 4) || (p[37] && p[37] < 43000));
}
#endif
