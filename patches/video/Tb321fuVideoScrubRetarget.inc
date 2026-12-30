// SPDX-License-Identifier: BSD-2-Clause-Patent
// Host queue trial. A different position within the same fixture may
// preserve decoded samples after the latest synchronous call returns.
static inline bool tb_reserved_gate(struct tb_scrub *s,struct tb_scrub_limit limit) {
    if (tb_scrub_ok(s,limit)) return true;
    if (!s->stats.stage) {
        if (s->window.held || s->capture) return tb_scrub_fail(s,16,0);
        if (!s->window.stats.submitted || s->window.stats.submitted==30)
            tb_reserved_drop(s);
        // The new comparison starts at this actual decoder position.
        // Discard guesses from the replaced request. No image is published.
        s->side_key[0]=s->side_key[1]=s->side_next=0;
        s->logical=s->window.stats.submitted;
        s->reference_sessions=s->stats.sessions;
        s->reference_packets=s->stats.submitted;
    }
    return false;
}

