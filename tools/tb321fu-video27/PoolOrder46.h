// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional single-IDR comparison using the synchronous negotiation verifier.
#pragma once

#if TB_VIDEO_RASTER
// Called immediately after a successful thermal recheck. Never publish a
// short, failed or late read. Missing counters do not change the VT verdict.
static const char *read_raster(char out[96], struct Gate *gate, uint64_t start) {
    out[0] = 0;
    if (tb_video_us(start) >= 10000000) return "deadline";
#if TARGET_OS_IOS
    uint32_t words[8] = {0};
    size_t size = sizeof words;
    if (!sysctlbyname("kern.tb321fu.vtraster27", words, &size, NULL, 0) && size == sizeof words) {
        int used = snprintf(out, 96, "[%u,%u,%u,%u,%u,%u,%u,%u]",
                            words[0], words[1], words[2], words[3], words[4], words[5], words[6], words[7]);
        if (used <= 0 || used >= 96) out[0] = 0;
    }
#endif
    const char *stop = recheck(gate);
    if (!stop && tb_video_us(start) >= 10000000) stop = "deadline";
    if (stop) out[0] = 0;
    return stop;
}
#endif

static bool order_report(struct Report *report, const struct Negotiation *n, const char *mode,
                         const struct Gate *gate, unsigned us) {
    char query[32] = "null", step[128] = "";
    if (n->submitted > 1 || report->size >= sizeof report->data) return false;
    if (n->attempted) {
        int used = snprintf(query, sizeof query, "[%d,%u]", (int)n->poolStatus, n->poolKind);
        if (used <= 0 || (size_t)used >= sizeof query) return false;
    }
    if (n->submitted) {
        int used = negotiation_step_json(step, sizeof step, n->steps);
        if (used <= 0 || (size_t)used >= sizeof step) return false;
    }
    const struct tb_video_run *r = &n->verifier.common;
#if TB_VIDEO_RASTER
    const unsigned version = 2;
    char extra[224];
    int used = snprintf(extra, sizeof extra, "%s%s,\"raster\":%s",
        report->lines ? "" : ",\"baseline\":",
        report->lines ? "" : (report->baseline[0] ? report->baseline : "null"),
        !n->skip && report->raster[0] ? report->raster : "null");
    if (used <= 0 || (size_t)used >= sizeof extra) return false;
#else
    const unsigned version = 1;
    const char *extra = "";
#endif
    const size_t room = sizeof report->data - report->size;
    int length = snprintf(report->data + report->size, room,
        "{\"version\":%u,\"probe\":\"pool_order\",\"platform\":\"" PLATFORM "\",\"mode\":\"%s\",\"codec\":%u,"
        "\"t\":%u,\"us\":%u,\"query\":%s,\"hardware\":%s,\"stage\":%u,\"status\":%d,\"skip\":%s%s%s,"
        "\"steps\":[%s]%s}\n",
        version, mode, r->codec, gate ? gate->tick : 0, us, query,
        r->hw == 2 ? "true" : r->hw == 1 ? "false" : "null", r->stage, r->status,
        n->skip ? "\"" : "", n->skip ? n->skip : "null", n->skip ? "\"" : "", step, extra);
    if (length <= 0 || (size_t)length >= room) return false;
    report->size += (size_t)length;
    ++report->lines;
    return true;
}

static bool negotiate_clips(struct Report *report, struct Gate *gate) {
    // Counterbalance both halves of the run. Each codec has two independent
    // comparisons, in opposite orders. All eight sessions are fresh.
    static const char *const names[] = {
        "none1", "read1", "read1", "none1", "read2", "none2", "none2", "read2"
    };
    const uint64_t start = tb_video_clock();
    struct tb_video_api api = {0};
    const char *stop = recheck(gate);
#if TB_VIDEO_RASTER
    if (!stop) stop = read_raster(report->baseline, gate, start);
#endif
    const int error = stop ? 0 : tb_video_open(&api);
    bool ok = true;
    for (unsigned i = 0; i < 8; ++i) {
        struct Negotiation n = {.readPool = names[i][0] == 'r', .skip = stop};
        struct tb_video_run *run = &n.verifier.common;
        run->a = &api;
        run->codec = 264 + (i & 1);
        const struct tb_hd_clip *clip = NULL;
        for (unsigned k = 0; k < TB_HD_CLIPS; ++k)
            if (tb_hd[k].h == 720 && tb_hd[k].codec == run->codec) clip = &tb_hd[k];
        if (stop) tb_video_fail(run, 16, 0);
        else if (error) tb_video_fail(run, (unsigned)error, 0);
        else negotiate_session(&n, clip, true, gate, start);
        if (!n.skip) n.skip = recheck(gate);
#if TB_VIDEO_RASTER
        if (!n.skip) n.skip = read_raster(report->raster, gate, start);
#endif
        const unsigned us = tb_video_us(start);
        if (!n.skip && us >= 10000000) n.skip = "deadline";
        stop = n.skip;
        if (!order_report(report, &n, names[i], gate, us)) return false;
        if (stop || run->stage || n.submitted != 1 || !n.steps[0].verified ||
            (n.readPool && (!n.attempted || n.poolStatus || n.poolKind != 1))) ok = false;
    }
    return ok;
}
