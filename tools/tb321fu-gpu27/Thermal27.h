// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include <zlib.h>

struct TbSample {
    uint32_t t, elapsed, samples;
    int32_t gpu;
    bool critical;
};

static bool tb_sample(const uint32_t words[3][64], size_t size, struct TbSample *out)
{
    const uint32_t *primary = words[0], *aux = words[1];
    static const char *const tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
    if (size != 768 || !primary[2] || primary[2] > 180 || !primary[3] ||
        primary[2] != (primary[5] & 0xffffu) * 5 || !(primary[34] & 2u) ||
        aux[48] != 2 || !aux[49] || aux[14] > 1) return false;
    for (unsigned i = 0; i < 3; ++i) {
        const uint32_t *r = words[i];
        if (memcmp(r, tags[i], 8) || crc32(0, (const Bytef *)r, 252) != r[63] ||
            r[2] != primary[2] || r[3] != primary[3] || (i && r[62] != primary[63]))
            return false;
    }
    int32_t gpu = (int32_t)primary[36];
    if (gpu < -40000 || gpu > 150000) return false;
    *out = (struct TbSample){primary[2], primary[3], aux[49], gpu, aux[51] != 0};
    return true;
}

static bool tb_fresh(struct TbSample prev, struct TbSample next)
{
    return prev.t && next.t > prev.t && next.elapsed > prev.elapsed && next.samples > prev.samples;
}

static bool tb_cool(struct TbSample s)
{
    return s.t && !s.critical && s.gpu >= -40000 && s.gpu < 80000;
}
