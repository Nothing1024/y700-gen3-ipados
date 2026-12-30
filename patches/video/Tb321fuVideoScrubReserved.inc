// SPDX-License-Identifier: BSD-2-Clause-Patent
// Offline experiment for the known one-key-frame fixtures only. The main
// eight-slot LRU follows the nonpredictive decoder. Two temporary images are
// owned by the current session and never displace an ordinary thumbnail.
static inline void tb_reserved_drop(struct tb_scrub *s) {
    s->side_key[0]=s->side_key[1]=s->side_next=s->capture=0;
    tb_scrub_drop(s);
}

static inline bool tb_reserved_gate(struct tb_scrub *s,struct tb_scrub_limit limit) {
    if (tb_scrub_ok(s,limit)) return true;
    // A partial request cannot be committed to the logical cursor.
    // End this test session on supersession as well as cancellation.
    if (!s->stats.stage) tb_scrub_fail(s,18,0);
    return false;
}

static inline bool tb_reserved_promote(struct tb_scrub *s,unsigned pos) {
    for (unsigned k=0;k<2;++k) if (s->side_key[k]==pos+1) {
        unsigned slot=0;
        for (unsigned j=1;j<s->capacity;++j) if (s->age[j]<s->age[slot]) slot=j;
        memcpy(s->images[slot],s->side[k],TB_PREVIEW_SIZE);
        s->key[slot]=pos;
        s->age[slot]=++s->tick;
        s->side_key[k]=0;
        ++s->promoted;
        return true;
    }
    return false;
}

static inline bool tb_reserved_read(struct tb_scrub *s,unsigned position,uint8_t *dest,
                                    size_t size,struct tb_scrub_limit limit) {
    if (!s || s->stats.stage || s->stats.delivered>=30 || position>=30 || s->capacity!=8 ||
        size<TB_PREVIEW_SIZE || !tb_video_separate(
            s,sizeof *s+s->capacity*TB_PREVIEW_SIZE,dest,TB_PREVIEW_SIZE)) return false;
    if (!tb_reserved_gate(s,limit)) return false;
    unsigned slot=tb_scrub_lookup(s,position);
    if (slot<s->capacity) {
        s->age[slot]=++s->tick;
        ++s->stats.hits;
    } else {
        struct tb_movie_window *q=&s->window;
        const unsigned physical=q->stats.submitted,target=s->decode[position];
        if (target>=30 || physical<s->logical || (physical && !s->session))
            return tb_scrub_fail(s,16,0);
        const bool reverse=s->stats.delivered && s->previous>position &&
                           s->previous-position<s->capacity;
        const unsigned stride=s->stats.delivered && position>s->previous?position-s->previous:0;
        const unsigned first=reverse?(position>7?position-7:0):position;
        const unsigned begin=target<s->logical?0:s->logical;
        s->reference_sessions+=!begin;
        s->reference_packets+=target+1-begin;
        if (!reverse && target<physical && tb_reserved_promote(s,position)) {
            // Logical decoding may now trail physical decoding. The saved
            // submissions cover a future replay of the entire logical prefix.
            s->logical=target+1;
        } else {
            // Reproduce the full reverse backfill from the same logical
            // boundary, even if using a stored future frame avoided a seek.
            if (s->session && (target<physical || (reverse && physical!=begin)))
                tb_reserved_drop(s);
            if (!s->session && !tb_scrub_session(s)) return false;
            while (q->stats.submitted<=target) {
                if (!tb_reserved_gate(s,limit)) return false;
                const struct tb_movie_window_stats before=q->stats;
                const unsigned display=(unsigned)s->index.picture[before.submitted].pts/1000;
                const bool ordinary=before.submitted>=begin && display>=first && display<=position;
                const bool ahead=before.submitted>=begin && s->step && stride && stride<=3 &&
                    display>position && display-position<=3 && (display-position)%stride==0 &&
                    tb_scrub_lookup(s,display)==s->capacity;
                q->first=q->next=display;
                q->end=display+(unsigned)(ordinary || ahead);
                s->capture=ahead?1+s->side_next:0;
                tb_movie_submit(q,s->session,s->format,true);
                s->capture=0;
                const struct tb_movie_window_stats after=q->stats;
                s->stats.submitted+=after.submitted-before.submitted;
                s->stats.callbacks+=after.callbacks-before.callbacks;
                s->stats.images+=after.supplied+after.excluded_images-before.supplied-before.excluded_images;
                if (after.peak_held>s->stats.peak) s->stats.peak=after.peak_held;
                if (after.stage) return tb_scrub_fail(s,after.stage,after.status);
                if (after.submitted!=before.submitted+1 || after.callbacks!=after.submitted ||
                    after.excluded+after.supplied!=after.submitted || after.peak_held>1 ||
                    q->held || q->next!=q->end) return tb_scrub_fail(s,16,0);
            }
            s->logical=target+1;
            if (s->logical==30) {
                s->logical=0;
                tb_reserved_drop(s);
            }
        }
        slot=tb_scrub_lookup(s,position);
        if (slot>=s->capacity) return tb_scrub_fail(s,19,0);
    }
    if (s->window.stats.submitted<s->logical || s->reference_packets<s->stats.submitted ||
        s->reference_sessions<s->stats.sessions || (s->window.stats.submitted>s->logical &&
        (s->reference_packets-s->stats.submitted<s->logical || s->reference_sessions==s->stats.sessions)))
        return tb_scrub_fail(s,20,0);
    if (!tb_reserved_gate(s,limit)) return false;
    memcpy(dest,s->images[slot],TB_PREVIEW_SIZE);
    s->previous=position;
    ++s->stats.delivered;
    return true;
}
