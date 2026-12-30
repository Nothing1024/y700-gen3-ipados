// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private Mac fixture build only. A position is a display index. The
// decoder always advances in compressed sample order, including B frames.
// The MP4 index has validated a complete permutation of 30 timestamps.
static inline bool tb_scrub_read(struct tb_scrub *s,unsigned position,uint8_t *dest,
                                 size_t size,struct tb_scrub_limit limit) {
    if (!s || s->stats.stage || position>=30 || s->capacity!=8 ||
        size<TB_PREVIEW_SIZE || !tb_video_separate(
            s,sizeof *s+s->capacity*TB_PREVIEW_SIZE,dest,TB_PREVIEW_SIZE)) return false;
    if (!tb_scrub_ok(s,limit)) return false;
    unsigned slot=tb_scrub_lookup(s,position);
    if (slot<s->capacity) {
        s->age[slot]=++s->tick;
        ++s->stats.hits;
    } else {
        const unsigned target=s->decode[position];
        struct tb_movie_window *q=&s->window;
        if (target>=30) return tb_scrub_fail(s,16,0);
        if (s->session && target<q->stats.submitted) tb_scrub_drop(s);
        if (!s->session && !tb_scrub_session(s)) return false;
        const bool reverse=s->stats.delivered && s->previous>position &&
                           s->previous-position<s->capacity;
        const unsigned stride=s->stats.delivered && position>s->previous?position-s->previous:0;
        const bool forward=stride && stride<=(s->step==4?3:s->step);
        const unsigned first=reverse?(position>7?position-7:0):position;
        while (q->stats.submitted<=target) {
            if (!tb_scrub_ok(s,limit)) return false;
            const struct tb_movie_window_stats before=q->stats;
            const unsigned display=(unsigned)s->index.picture[before.submitted].pts/1000;
            // Hold only thumbnails. Do not submit anything beyond target.
            const bool ahead=forward && display>position && display-position<=3 &&
                             (s->step!=4 || (display-position)%stride==0);
            const bool show=(display>=first && display<=position) || ahead;
            q->first=q->next=display;
            q->end=display+(unsigned)show;
            tb_movie_submit(q,s->session,s->format,true);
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
        if (q->stats.submitted==30) tb_scrub_drop(s);
        slot=tb_scrub_lookup(s,position);
        if (slot>=s->capacity) return tb_scrub_fail(s,19,0);
    }
    if (!tb_scrub_ok(s,limit)) return false;
    memcpy(dest,s->images[slot],TB_PREVIEW_SIZE);
    s->previous=position;
    ++s->stats.delivered;
    return true;
}
