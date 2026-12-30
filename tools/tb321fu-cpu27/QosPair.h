// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional CPU27 v2. Exactly one workload thread; no core binding, helper
// thread, real-time policy, thread override or process-wide QoS changes.
#pragma once
#include <pthread.h>
#include <pthread/qos.h>

static const char sequence[] = "BUUBUBBU"; // ABBA + BAAB, two pairs in each direction

static bool matches_qos(qos_class_t wanted, int offset) {
    qos_class_t got = QOS_CLASS_UNSPECIFIED;
    int priority = 0;
    return !pthread_get_qos_class_np(pthread_self(), &got, &priority) &&
        got == wanted && priority == offset;
}

static const char *pair_work(struct report *r, uint64_t deadline) {
    static unsigned char src[1u << 20], dst[1u << 20];
    // Touch both buffers before the comparison so first faults are not
    // charged only to B. Count preparation and validation against the budget.
    if (now_ns() >= deadline) return "timeout";
    for (unsigned i = 0; i < sizeof src; ++i) src[i] = (unsigned char)(i ^ (i >> 13) ^ 0x73);
    if (now_ns() >= deadline) return "timeout";
    memset(dst, 0, sizeof dst);
    __asm__ volatile("" ::: "memory");
    for (unsigned j = 0; j < 8; ++j) {
        if (now_ns() >= deadline) return "timeout";
        const qos_class_t wanted = sequence[j] == 'B' ? QOS_CLASS_BACKGROUND : QOS_CLASS_USER_INITIATED;
        if (pthread_set_qos_class_self_np(wanted, 0) || !matches_qos(wanted, 0)) return "qos";
        const uint64_t begin = now_ns();
        const uint64_t cpu0 = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
        uint32_t value = 0x12345678u;
        // Force each independent run to execute even with interprocedural optimization.
        __asm__ volatile("" : "+r"(value));
        for (unsigned base = 0; base < 262144; base += 16384) {
            if (now_ns() >= deadline) return "timeout";
            for (unsigned i = base; i < base + 16384; ++i)
                value += (value << 5) ^ (value >> 7) ^ i;
        }
        __asm__ volatile("" : "+r"(value));
        const uint64_t cpu1 = clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID);
        const uint64_t int_ns = now_ns() - begin;
        if (value != 41986675u || int_ns < 1000) return "verify";
        r->ints_us[j] = (uint32_t)(int_ns / 1000);
        // An unavailable or coarse per-thread clock is supplemental only.
        if (cpu1 > cpu0 && cpu1 - cpu0 <= int_ns)
            r->thread_us[j] = (uint32_t)((cpu1 - cpu0) / 1000);
        uint64_t copy_ns = 0;
        for (unsigned pass = 0; pass < 2; ++pass) {
            if (now_ns() >= deadline) return "timeout";
            memset(dst, 2 * j + pass, sizeof dst);
            __asm__ volatile("" ::: "memory");
            const uint64_t start = now_ns();
            if (start >= deadline) return "timeout";
            memcpy(dst, src, sizeof src);
            __asm__ volatile("" ::: "memory");
            const uint64_t end = now_ns();
            if (end >= deadline) return "timeout";
            copy_ns += end - start;
            if (memcmp(dst, src, sizeof src)) return "verify";
        }
        if (!matches_qos(wanted, 0)) return "qos";
        if (copy_ns < 1000) return "verify";
        r->copies_us[j] = (uint32_t)(copy_ns / 1000);
    }
    return "ok";
}

static const char *measure(struct report *r) {
    const uint64_t start = now_ns(), deadline = start + 250000000ull;
    qos_class_t original = QOS_CLASS_UNSPECIFIED;
    int offset = 0;
    if (pthread_get_qos_class_np(pthread_self(), &original, &offset)) return "qos";
    struct report tmp = {0};
    const char *status = pair_work(&tmp, deadline);
    // UNSPECIFIED is not a valid request. End at background in that case;
    // this process has no further workload, only its short-lived listener.
    if (original == QOS_CLASS_UNSPECIFIED) {
        original = QOS_CLASS_BACKGROUND;
        offset = 0;
    } else r->q0 = (uint32_t)original;
    if (pthread_set_qos_class_self_np(original, offset) || !matches_qos(original, offset))
        status = "qos";
    const uint64_t elapsed = now_ns() - start;
    if (elapsed >= 250000000ull) return "timeout";
    if (strcmp(status, "ok")) return status;
    r->elapsed_us = (uint32_t)(elapsed / 1000);
    r->check = 41986675u;
    memcpy(r->ints_us, tmp.ints_us, sizeof r->ints_us);
    memcpy(r->thread_us, tmp.thread_us, sizeof r->thread_us);
    memcpy(r->copies_us, tmp.copies_us, sizeof r->copies_us);
    return "ok";
}

#define EIGHT "[%u,%u,%u,%u,%u,%u,%u,%u]"
#define VALUES(a) (a)[0], (a)[1], (a)[2], (a)[3], (a)[4], (a)[5], (a)[6], (a)[7]
static int pair_json(char *line, size_t size, const struct report *r, bool ok) {
    return snprintf(line, size, "{\"platform\":\"%s\",\"v\":2,\"status\":\"%s\",\"t\":%u,\"cpu_mc\":%u,"
        "\"q0\":%u,\"order\":\"%s\",\"ints_us\":" EIGHT ",\"copies_us\":" EIGHT ",\"thread_us\":" EIGHT
        ",\"elapsed_us\":%u,\"check\":%u,\"ok\":%s}\n", PLATFORM, r->status, r->t, r->cpu_mc,
        r->q0, sequence, VALUES(r->ints_us), VALUES(r->copies_us), VALUES(r->thread_us),
        r->elapsed_us, r->check, ok ? "true" : "false");
}
#undef VALUES
#undef EIGHT
