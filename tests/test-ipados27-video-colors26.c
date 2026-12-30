// SPDX-License-Identifier: BSD-2-Clause-Patent
// Mac only. Exercise the exact gate and callback with synthetic inputs.
#define TB_VIDEO_COLORS 1
#define main tb_colors_entry
#include "TbVideo27.c"
#undef main
#include <assert.h>

static unsigned limit, checks;
static const char *reason;
static const char *check(struct Gate *gate) {
    assert(gate && gate->tick == 45 && !gate->stop);
    return ++checks == limit ? reason : NULL;
}

int main(void) {
    alarm(40);
    const char *const reasons[] = {"snapshot", "thermal", "deadline"};
    for (unsigned i = 0; i < 3; ++i) {
        reason = reasons[i];
        for (limit = 1; limit <= 23; ++limit) {
            struct Gate gate = {.check = check, .tick = 45};
            struct Report report = {0};
            checks = 0;
            bool ok = color_clips(&report, &gate);
            assert(ok == (limit == 23));
            assert(checks == (ok ? 22 : limit));
            assert(report.lines == 6 && report.size < sizeof report.data);
            assert(fwrite(report.data, 1, report.size, stdout) == report.size);
        }
    }
    for (unsigned codec = 264; codec <= 265; ++codec) {
        struct ColorRun r = {.submitted = true, .codec = codec};
        color_callback(&r, &r, -12911, 0, NULL, kCMTimeZero, CMTimeMake(1, 30));
        color_verdict(&r);
        assert(r.calls == 1 && r.timing == 7 && !r.image && r.stage == 8 && r.status == -12911);
        color_callback(&r, &r, 0, 0, NULL, kCMTimeZero, CMTimeMake(1, 30));
        assert(r.calls == 2 && r.callback == -12911);
        struct ColorRun bad = {.submitted = true, .codec = codec};
        color_callback(&bad, NULL, 0, 0, NULL, CMTimeMake(1, 30), kCMTimeInvalid);
        color_verdict(&bad);
        assert(bad.calls == 1 && !bad.timing && !bad.image && bad.stage == 9);
    }
    return 0;
}
