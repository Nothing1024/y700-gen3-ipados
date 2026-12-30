// SPDX-License-Identifier: BSD-2-Clause-Patent
// Same five labels as the confirmed power samples. Only anonymous increments leave this tool.
#pragma once

static bool app_event115_success(const struct AppEvent115 *event, unsigned index)
{
    return event->stage && !strcmp(event->stage, index ? "ok" : "base");
}

static bool app_events115_complete(const struct AppPowerPoint points[AppPowerCount],
                                   const struct AppEvent115 events[AppPowerCount])
{
    for (unsigned i = 0; i < AppPowerCount; ++i)
        if (points[i].t != 60 + 5 * i || !app_event115_success(&events[i], i)) return false;
    return true;
}

static bool append_events115(char *out, size_t size, const struct AppEvent115 events[AppPowerCount])
{
    size_t used = strnlen(out, size);
    if (used == size) return false;
    int n = snprintf(out + used, size - used, ",\"cpu_events\":[");
    if (n <= 0 || (size_t)n >= size - used) return false;
    used += (size_t)n;
    for (unsigned i = 0; i < AppPowerCount; ++i) {
        const struct AppEvent115 *p = &events[i];
        const char *tail = i + 1 < AppPowerCount ? "," : "]";
        n = p->stage ? snprintf(out + used, size - used, "[\"%s\",%u,%u,%llu,%llu,%llu,%u]%s",
                               p->stage, p->query_us, p->span_us, (unsigned long long)p->irq,
                               (unsigned long long)p->ipi, (unsigned long long)p->timer, p->max_irq, tail)
                     : snprintf(out + used, size - used, "null%s", tail);
        if (n <= 0 || (size_t)n >= size - used) return false;
        used += (size_t)n;
    }
#if TB_APP_IRQ_OBSERVE157
    // Four anonymous Q12 values, each at most four digits, or JSON null.
    n = snprintf(out + used, size - used, ",\"joint_q12\":[");
    if (n <= 0 || (size_t)n >= size - used) return false;
    used += (size_t)n;
    for (unsigned i = 1; i < AppPowerCount; ++i) {
        const struct AppEvent115 *p = &events[i];
        const char *tail = i + 1 < AppPowerCount ? "," : "]";
        bool valid = app_event115_success(p, i) && p->irq && p->ipi && p->timer;
        if (valid ? p->joint < 512 || p->joint > 4096 : p->joint != 0) return false;
        n = valid ? snprintf(out + used, size - used, "%u%s", p->joint, tail)
                  : snprintf(out + used, size - used, "null%s", tail);
        if (n <= 0 || (size_t)n >= size - used) return false;
        used += (size_t)n;
    }
#endif
    return true;
}
