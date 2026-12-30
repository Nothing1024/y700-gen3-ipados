// SPDX-License-Identifier: MIT
// Desktop measurement only. Keep this entire header out of the ordinary driver.
#pragma once
#include <stdatomic.h>
#include <time.h>
#include <unistd.h>
#include "Tb321fuCpuQuartz.h"

struct tb_qdesk_event {
    uint32_t slot, count, copy_first, equal, original_us, copy_us;
};

static inline uint64_t tb_qdesk_clock(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC,&t)!=0 || t.tv_sec<0 || t.tv_nsec<0 ||
        t.tv_nsec>=1000000000 || (uint64_t)t.tv_sec>(UINT64_MAX-999999999u)/1000000000u)
        return UINT64_MAX;
    return (uint64_t)t.tv_sec*1000000000u+(uint64_t)t.tv_nsec;
}

static inline uint32_t tb_qdesk_elapsed(uint64_t begin,uint64_t end) {
    if (begin>end || end==UINT64_MAX || end-begin>=10000000000ull)
        return UINT32_MAX;
    return (uint32_t)((end-begin)/1000u);
}

static bool tb_qdesk_equal(const struct m2a_fc_name_entry *a,uint32_t na,
                           const struct m2a_fc_name_entry *b,uint32_t nb,uint32_t expected) {
    if (!a || !b || na!=nb || na!=expected)
        return false;
    for (uint32_t k=0;k<na;k++) {
        if (a[k].index!=b[k].index || !a[k].name || !b[k].name || strcmp(a[k].name,b[k].name)!=0)
            return false;
    }
    return true;
}

// No second lookup except for the first exact match of each of the two observed names.
// Returns true if the caller already has the selected result, including an empty original.
static bool tb_qdesk_lookup(const uint8_t *digest,const void *bytes,size_t len,const char *name,
                            struct m2a_fc_name_entry **entries,uint32_t *count,
                            struct tb_qdesk_event *event) {
    if (!digest || !bytes || !name || !entries || !count || *entries || *count || !event ||
        len!=tb_cpu_quartz_length || M2A_SHADER_CACHE_ABI_VER!=tb_cpu_quartz_abi ||
        memcmp(digest,tb_cpu_quartz_digest,sizeof(tb_cpu_quartz_digest))!=0)
        return false;
    uint32_t slot=0;
    if (!strcmp(name,tb_cpu_quartz_table[0].function))
        slot=1;
    else if (!strcmp(name,tb_cpu_quartz_table[4].function))
        slot=5;
    if (!slot)
        return tb_cpu_quartz_copy(digest,len,name,entries,count);
    static atomic_uint seen=0;
    const unsigned bit=1u<<(slot-1);
    if (atomic_fetch_or_explicit(&seen,bit,memory_order_relaxed)&bit)
        return tb_cpu_quartz_copy(digest,len,name,entries,count);
    struct m2a_fc_name_entry *original=NULL,*copy=NULL;
    uint32_t original_count=0,copy_count=0;
    bool parsed=false,copied=false;
    event->slot=slot;
    event->copy_first=(slot==5);
    for (unsigned k=0;k<2;k++) {
        if (k==event->copy_first) {
            uint64_t start=tb_qdesk_clock();
            parsed=m2a_metallib_list_fc_names(bytes,len,name,&original,&original_count)==M2A_OK;
            event->original_us=tb_qdesk_elapsed(start,tb_qdesk_clock());
        } else {
            uint64_t start=tb_qdesk_clock();
            copied=tb_cpu_quartz_copy(digest,len,name,&copy,&copy_count);
            event->copy_us=tb_qdesk_elapsed(start,tb_qdesk_clock());
        }
    }
    event->count=original_count;
    event->equal=parsed && copied && event->original_us!=UINT32_MAX && event->copy_us!=UINT32_MAX &&
        tb_qdesk_equal(original,original_count,copy,copy_count,tb_cpu_quartz_table[slot-1].count);
    if (event->equal) {
        m2a_metallib_free_fc_names(original,original_count);
        *entries=copy;
        *count=copy_count;
    } else {
        m2a_metallib_free_fc_names(copy,copy_count);
        *entries=original;
        *count=original_count;
    }
    return true;
}

static inline bool tb_qdesk_format(const struct tb_qdesk_event *event,char *message,size_t capacity) {
    if (!event || !event->slot || !message || !capacity)
        return false;
    int n=snprintf(message,capacity,"TB_R9_QDESK pid=%d i=%u n=%u first=%u ok=%u a=%u b=%u",
                   (int)getpid(),event->slot,event->count,event->copy_first,event->equal,
                   event->original_us,event->copy_us);
    return n>0 && (size_t)n<capacity;
}
