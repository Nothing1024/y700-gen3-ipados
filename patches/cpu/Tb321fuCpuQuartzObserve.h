// SPDX-License-Identifier: MIT
// Observation-only support for the six known functions. The normal resolver
// performs a single lookup per cold request, then posts outside the lock.
#pragma once
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

struct tb_quartz_event {
    uint32_t slot;
    uint32_t count;
    uint64_t start;
    uint64_t elapsed;
    bool copied;
};

static inline struct tb_quartz_event
tb_quartz_begin(const char *program, const uint8_t *digest, size_t length, const char *function)
{
    struct tb_quartz_event event={0};
    if (length!=tb_cpu_quartz_length || !digest || !function || !program ||
        strcmp(program,"backboardd")!=0 ||
        memcmp(digest,tb_cpu_quartz_digest,sizeof(tb_cpu_quartz_digest))!=0)
        return event;
    for (uint32_t i=0;i<6u;i++) {
        if (strcmp(function,tb_cpu_quartz_table[i].function)==0) {
            static atomic_uint seen=0;
            unsigned bit=1u<<i;
            if (!(atomic_fetch_or_explicit(&seen,bit,memory_order_relaxed)&bit)) {
                event.slot=i+1u;
                event.start=m2a_mono_us_now();
            }
            break;
        }
    }
    return event;
}

static inline void
tb_quartz_end(struct tb_quartz_event *event, uint32_t count, bool copied)
{
    if (!event->slot)
        return;
    uint64_t end=m2a_mono_us_now();
    event->elapsed=end>=event->start ? end-event->start : UINT64_MAX;
    event->count=count;
    event->copied=copied;
}

static inline bool
tb_quartz_format(const struct tb_quartz_event *event, char *text, size_t length)
{
    if (!event->slot)
        return false;
    int n=snprintf(text,length,"TB_R9_QUARTZ pid=%d v=%u i=%u n=%u copied=%u us=%llu",
                   (int)getpid(),(unsigned)TB_QUARTZ_OBSERVE_FAST,event->slot,event->count,
                   (unsigned)event->copied,(unsigned long long)event->elapsed);
    return n>0 && (size_t)n<length;
}
