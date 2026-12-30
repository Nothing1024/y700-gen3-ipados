// SPDX-License-Identifier: MIT
// Only consulted on a first named-constant request in a library. The normal
// per-library cache still owns and releases a private copy of every entry.
#pragma once
#include "m2a/m2a_compiler.h"
#include <stdlib.h>
#include <string.h>

struct tb_cpu_quartz_name { const char *name; uint32_t index; };
struct tb_cpu_quartz_map {
    const char *function;
    const struct tb_cpu_quartz_name *items;
    uint32_t count;
};
#include "Tb321fuCpuQuartzTable.generated.h"

static bool
tb_cpu_quartz_copy(const uint8_t *digest, size_t bytes, const char *function,
                   struct m2a_fc_name_entry **entries, uint32_t *count)
{
    if (!digest || !function || !entries || !count || *entries || *count ||
        bytes!=tb_cpu_quartz_length || M2A_SHADER_CACHE_ABI_VER!=tb_cpu_quartz_abi ||
        memcmp(digest,tb_cpu_quartz_digest,sizeof(tb_cpu_quartz_digest))!=0)
        return false;
    for (size_t k=0;k<sizeof(tb_cpu_quartz_table)/sizeof(tb_cpu_quartz_table[0]);k++) {
        const struct tb_cpu_quartz_map *row=&tb_cpu_quartz_table[k];
        if (strcmp(row->function,function)!=0)
            continue;
        struct m2a_fc_name_entry *copy=calloc(row->count,sizeof(*copy));
        if (!copy)
            return false;
        for (uint32_t i=0;i<row->count;i++) {
            size_t length=strlen(row->items[i].name)+1;
            copy[i].name=malloc(length);
            if (!copy[i].name) {
                m2a_metallib_free_fc_names(copy,row->count);
                return false;
            }
            memcpy(copy[i].name,row->items[i].name,length);
            copy[i].index=row->items[i].index;
        }
        *entries=copy;
        *count=row->count;
        return true;
    }
    return false;
}
