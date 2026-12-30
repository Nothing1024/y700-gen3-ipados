// SPDX-License-Identifier: BSD-2-Clause-Patent
// No filesystems, media, or network operations in this harness.
#include <assert.h>
#include <string.h>
#include <sys/mount.h>

static unsigned calls, variant;
static int simulated_statfs(const char *name, struct statfs *stats)
{
    assert(!strcmp(name, "/private/var"));
    ++calls;
    *stats = (struct statfs){.f_bsize = 4096, .f_blocks = 4096, .f_bavail = 0,
                            .f_flags = MNT_LOCAL | (variant == 1 ? MNT_RDONLY : 0)};
    if (variant == 2) stats->f_bavail = stats->f_blocks + 1;
    return variant == 3 ? -1 : 0;
}

#define statfs(...) simulated_statfs(__VA_ARGS__)
#define main unused_probe_main
#include "TbApp27.m"
#undef main
#undef statfs

static void emit(struct AppAnim114 a, struct Capacity c)
{
    char line[512] = "{}";
    const char *prefix = "{\"probe\":1";
    strcpy(line, prefix);
    assert(append_apng(line, sizeof line, &a, &c));
    const size_t n = strlen(line);
    assert(n > strlen(prefix) && n + 1 < sizeof line);
    char limited[sizeof line];
    for (size_t k = 0; k <= n + 1; ++k) {
        memset(limited, 0x5a, sizeof limited);
        strcpy(limited, prefix);
        char original[sizeof limited];
        memcpy(original, limited, sizeof original);
        assert(append_apng(limited, k, &a, &c) == (k > n));
        assert(!memcmp(limited + k, original + k, sizeof limited - k));
        if (k > n) assert(!strcmp(line, limited));
    }
    printf("%s}\n", line);
}

int main(void)
{
    assert(Version == 22 && LineLimit == 4095);
    for (variant = 0; variant < 4; ++variant) {
        struct Capacity c = capacity();
        assert(calls == variant + 1);
        assert(c.availableMiB == 0 && c.totalMiB == (variant < 2 ? 16 : 0));
        assert(!strcmp(c.status, variant < 2 ? "ok" : "unavailable"));
        assert(c.read_only == (variant == 1));
        emit((struct AppAnim114){0}, c);
        emit(app114_empty("budget"), c);
        struct AppAnim114 r = app114_empty("render");
        r.frames = 1;
        r.elapsed_us = 1;
        r.delay_us[0] = 0;
        emit(r, c);
        emit((struct AppAnim114){.stage = "pixels", .frames = 3, .elapsed_us = 100000,
              .delay_us = {10000000, 10000000, 10000000}, .copy_errors = 1536, .over_errors = 1536}, c);
        emit((struct AppAnim114){.stage = "ok", .frames = 3, .elapsed_us = 1,
              .delay_us = {80000, 130000, 210000}}, c);
    }
}
