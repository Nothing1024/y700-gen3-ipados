// SPDX-License-Identifier: BSD-2-Clause-Patent
// Bracket only the Reader attempt, just before startReading and after the
// last inspected output, before cleanup. A point is not a frame identity.
#pragma once
#if TB_AV_READER329 != 1
#error "This is the independent decoded Reader"
#endif
static const char marker329[] __attribute__((used)) = "TB321FU_AV_READER_329";

static const char *read_329(uint64_t deadline, HD97Gate eligible, NSDictionary *__strong *row) {
    uint64_t start = now_ns();
    if (!start || start >= deadline || deadline-start > 6ull*NSEC_PER_SEC) return "timeout";
    __block uint64_t last = start;
    __block const char *stop = NULL;
    __block struct {
        struct AvPoint109 point[2];
        struct AvSync271 sync[2];
        unsigned next;
    } counters = {0};
#if defined(TB_AV_PLAIN377)
    NSDictionary *pair = HD97ReadPair377(deadline,eligible,^BOOL(unsigned i) {
#else
    NSDictionary *reader = HD97Read329(deadline,eligible,^BOOL(unsigned i) {
#endif
        if (stop || i != counters.next || i >= 2) { stop = "reader_exception"; return NO; }
        stop = observe109(&counters.point[i],deadline,&last,eligible);
        if (!stop) stop = observeSync271(&counters.sync[i],deadline,&last,eligible);
        if (stop) return NO;
        ++counters.next;
        return YES;
    });
    if (stop) return stop;
#if defined(TB_AV_PLAIN377)
    // A hard stop is terminal for the entire command, including any earlier image.
    if (pair[@"status"]) return idr_stop(pair[@"status"]) ?: "reader_exception";
    NSDictionary *reader = pair[@"reader"], *plain = pair[@"plain377"];
    NSString *control = plain[@"status"];
    stop = idr_stop(control);
    if (stop) return stop;
#endif
    NSString *stage = reader[@"status"];
    stop = idr_stop(stage);
    if (stop) return stop;
    if (counters.next != (reader[@"terminal"] == NSNull.null ? 0u : 2u)) return "reader_exception";
    if (!eligible()) return "snapshot";
    uint64_t finish = now_ns();
    if (finish < last || finish >= deadline) return "timeout";
    struct AvPoint109 *p = counters.point;
    struct AvSync271 *s = counters.sync;
#if defined(TB_AV_PLAIN377)
    uint64_t first = [pair[@"reader_us"] unsignedLongLongValue];
    uint64_t second = [pair[@"plain_us"] unsignedLongLongValue];
    if (!pair[@"reader_us"] || !pair[@"plain_us"] || first >= 6000000 || second >= 6000000 ||
        first + second > (finish-start)/1000) return "reader_exception";
#if defined(TB_AV_NATIVE389)
    *row = @{@"reader":reader, @"reader_us":@(first), @"native389":plain, @"plain_us":@(second),
#else
    *row = @{@"reader":reader, @"reader_us":@(first), @"plain377":plain, @"plain_us":@(second),
#endif
#else
    *row = @{@"reader":reader, @"reader_us":@((finish-start)/1000),
#endif
             @"handoff":@[pair109(&p[0]),pair109(&p[1])],
             @"sync271":@[values109(s[0].words,SyncWords271,s[0].present),
                          values109(s[1].words,SyncWords271,s[1].present)],
             @"format305":@[values109(s[0].words+SyncWords271,FormatWords305,s[0].present),
                            values109(s[1].words+SyncWords271,FormatWords305,s[1].present)]};
    if (![stage isEqual:@"ok"] && ![stage isEqual:@"decoded_pts"]) return "reader";
#if defined(TB_AV_NATIVE389)
    if (![control isEqual:@"ok"] || ![plain[@"transfer"] isKindOfClass:NSDictionary.class] ||
        ![plain[@"transfer"][@"status"] isEqual:@"ok"]) return "native389";
#elif defined(TB_AV_PLAIN377)
    if (![control isEqual:@"ok"] && ![control isEqual:@"decoded_pts"]) return "plain377";
#endif
    if (!consistent109(p) || !consistentSync271(s,p) || !consistentFormat305(s)) return "counters";
#if defined(TB_AV_PLAIN377) && !defined(TB_AV_NATIVE389)
    if ([control isEqual:@"decoded_pts"]) return "decoded_pts";
#endif
    return [stage isEqual:@"ok"] ? "ok" : "decoded_pts";
}
