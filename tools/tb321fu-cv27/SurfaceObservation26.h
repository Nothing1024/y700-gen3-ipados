// SPDX-License-Identifier: BSD-2-Clause-Patent
#pragma once

#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/sysctl.h>

// Keep the wire order in sync with tb26_field in the optional XNU patch.
enum { CvTimes = 5, CvCounters = 13 };
struct CvObservation {
    uint32_t stats[CvTimes][CvCounters];
    int errors[CvTimes];
    int32_t metal[8];
};

static void cv_snapshot(struct CvObservation *o, unsigned i) {
    uint32_t data[CvCounters] = {0};
    size_t size = sizeof data;
    errno = 0;
    if (sysctlbyname("kern.tb321fu_cvself26", data, &size, NULL, 0) != 0)
        o->errors[i] = errno ? errno : EIO;
    else if (size != sizeof data)
        o->errors[i] = EMSGSIZE;
    else
        memcpy(o->stats[i], data, sizeof data);
}

static bool cv_observe_report(const struct CvObservation *o, char *line, size_t *used,
                              size_t cap, const char **overall) {
#define CV_APPEND(...) do { \
    if (*used >= cap) return false; \
    int n = snprintf(line + *used, cap - *used, __VA_ARGS__); \
    if (n <= 0 || (size_t)n >= cap - *used) return false; \
    *used += (size_t)n; \
} while (0)
    CV_APPEND("},\"observe\":{\"read_errno\":[");
    for (unsigned i = 0; i < CvTimes; ++i) {
        if (o->errors[i] && !strcmp(*overall, "ok")) *overall = "observe";
        CV_APPEND("%s%d", i ? "," : "", o->errors[i]);
    }
    CV_APPEND("],\"stats\":[");
    for (unsigned i = 0; i < CvTimes; ++i) {
        CV_APPEND("%s[", i ? "," : "");
        for (unsigned j = 0; j < CvCounters; ++j)
            CV_APPEND("%s%u", j ? "," : "", o->stats[i][j]);
        CV_APPEND("]");
    }
    CV_APPEND("],\"metal\":[");
    for (unsigned i = 0; i < 8; ++i)
        CV_APPEND("%s%d", i ? "," : "", o->metal[i]);
    CV_APPEND("]");
    for (unsigned i = 0; i < 8; i += 4) {
        const int32_t *m = o->metal + i;
        if ((m[0] || !m[1] || (i && !m[2]) || !m[3]) && !strcmp(*overall, "ok"))
            *overall = "metal";
    }
#undef CV_APPEND
    return true;
}
