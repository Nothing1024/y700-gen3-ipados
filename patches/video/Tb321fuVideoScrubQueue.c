// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile as C. Public Core Media, VideoToolbox, Dispatch and libSystem.
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include "Tb321fuVideoScrubQueue.h"
#include "Tb321fuVideoScrub.h"

_Static_assert((int)TB_SCRUB_PREVIEW_BYTES==(int)TB_PREVIEW_SIZE,"thumbnail size");
_Static_assert(ATOMIC_LLONG_LOCK_FREE==2,"lock-free 64-bit request publication required");

struct tb_scrub_queue {
    dispatch_source_t wake;
    _Atomic uint64_t wanted,started,drop_through;
    // Owner only.
    uint64_t serial,taken;
    // Decoder queue only.
    uint64_t running,decoder_generation;
    unsigned movie;
    struct tb_scrub *decoder;
    uint8_t scratch[TB_PREVIEW_SIZE];
    // Latest completed result. The owner only ever tries the lock.
    pthread_mutex_t lock;
    uint64_t ready;
    struct tb_scrub_result result;
    uint8_t preview[TB_PREVIEW_SIZE];
};

#ifdef TB_SCRUB_QUEUE_TEST
static void tb_scrub_test_hook(struct tb_scrub_queue *q,unsigned point);
#define TB_SCRUB_HOOK(q,point) tb_scrub_test_hook((q),(point))
#else
#define TB_SCRUB_HOOK(q,point) ((void)0)
#endif

static void tb_scrub_queue_reset(struct tb_scrub_queue *q) {
    tb_scrub_destroy(q->decoder);
    q->decoder=NULL;
    q->decoder_generation=0;
}

static bool tb_scrub_superseded(void *ctx) {
    struct tb_scrub_queue *q=ctx;
    TB_SCRUB_HOOK(q,1);
    return atomic_load(&q->wanted)!=q->running;
}

static void tb_scrub_queue_work(void *ctx) {
    struct tb_scrub_queue *q=ctx;
    const uint64_t ticket=atomic_load(&q->wanted);
    if (!ticket) {
        tb_scrub_queue_reset(q);
        return;
    }
    if (ticket==q->running) return;
    q->running=ticket;
    const uint64_t start=atomic_load(&q->started);
    const unsigned movie=(unsigned)(ticket>>5)&3u;
    const unsigned position=(unsigned)ticket&31u;
    if (q->decoder && (movie!=q->movie || q->decoder_generation<=atomic_load(&q->drop_through)))
        tb_scrub_queue_reset(q);
    if (atomic_load(&q->wanted)!=ticket) return;
    const struct tb_scrub_limit limit={start+2000000000ull,tb_scrub_superseded,q};
    struct tb_scrub_result result={.movie=movie,.position=position};
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)>=limit.deadline) result.stage=17;
    else {
        if (!q->decoder) {
            q->movie=movie;
            q->decoder_generation=ticket>>7;
            q->decoder=tb_scrub_open(movie,TB_SCRUB_DIRECTIONAL);
        }
        if (!q->decoder) result.stage=1;
        else if (!tb_scrub_read(q->decoder,position,q->scratch,sizeof q->scratch,limit)) {
            result.stage=q->decoder->stats.stage?q->decoder->stats.stage:19;
            result.status=q->decoder->stats.status;
        }
    }
    TB_SCRUB_HOOK(q,2);
    const uint64_t now=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    if (now>=limit.deadline && !result.stage) result.stage=17;
    result.elapsed_ns=now-start;
    if (result.stage) tb_scrub_queue_reset(q);
    if (atomic_load(&q->wanted)!=ticket) return;
    pthread_mutex_lock(&q->lock);
    if (atomic_load(&q->wanted)==ticket) {
        q->ready=ticket;
        q->result=result;
        if (!result.stage) memcpy(q->preview,q->scratch,TB_PREVIEW_SIZE);
    }
    pthread_mutex_unlock(&q->lock);
    TB_SCRUB_HOOK(q,3);
}

static void tb_scrub_queue_release(void *ctx) {
    struct tb_scrub_queue *q=ctx;
    tb_scrub_queue_reset(q);
    pthread_mutex_destroy(&q->lock);
    TB_SCRUB_HOOK(q,4);
    free(q);
}

struct tb_scrub_queue *tb_scrub_queue_open(void) {
    struct tb_scrub_queue *q=calloc(1,sizeof *q);
    if (!q) return NULL;
    atomic_init(&q->wanted,0);
    atomic_init(&q->started,0);
    atomic_init(&q->drop_through,0);
    if (pthread_mutex_init(&q->lock,NULL)) {
        free(q);
        return NULL;
    }
    dispatch_queue_attr_t attr=dispatch_queue_attr_make_with_qos_class(
        DISPATCH_QUEUE_SERIAL,QOS_CLASS_UTILITY,0);
    dispatch_queue_t worker=dispatch_queue_create("org.unixnu.video.scrub",attr);
    if (worker) {
        q->wake=dispatch_source_create(DISPATCH_SOURCE_TYPE_DATA_ADD,0,0,worker);
        dispatch_release(worker);
    }
    if (!q->wake) {
        pthread_mutex_destroy(&q->lock);
        free(q);
        return NULL;
    }
    dispatch_set_context(q->wake,q);
    dispatch_source_set_event_handler_f(q->wake,tb_scrub_queue_work);
    dispatch_source_set_cancel_handler_f(q->wake,tb_scrub_queue_release);
    dispatch_activate(q->wake);
    return q;
}

uint64_t tb_scrub_queue_request(struct tb_scrub_queue *q,unsigned movie,unsigned position) {
    if (!q || movie>=4 || position>=30 || q->serial==UINT64_MAX>>7) return 0;
    const uint64_t ticket=(++q->serial<<7)|(movie<<5)|position;
    atomic_store(&q->started,clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW));
    atomic_store(&q->wanted,ticket);
    dispatch_source_merge_data(q->wake,1);
    return ticket;
}

unsigned tb_scrub_queue_take(struct tb_scrub_queue *q,uint64_t ticket,
                             uint8_t *dest,size_t capacity,struct tb_scrub_result *result) {
    if (!q || !ticket || capacity<TB_PREVIEW_SIZE ||
        !tb_video_separate(q,sizeof *q,result,sizeof *result) ||
        !tb_video_separate(q,sizeof *q,dest,TB_PREVIEW_SIZE) ||
        !tb_video_separate(result,sizeof *result,dest,TB_PREVIEW_SIZE)) return TB_SCRUB_INVALID;
    if (ticket==q->taken || ticket!=atomic_load(&q->wanted)) return TB_SCRUB_STALE;
    if (pthread_mutex_trylock(&q->lock)) return TB_SCRUB_WAIT;
    unsigned state=TB_SCRUB_WAIT;
    if (q->ready==ticket) {
        *result=q->result;
        q->taken=ticket;
        state=result->stage?TB_SCRUB_ERROR:TB_SCRUB_READY;
        if (state==TB_SCRUB_READY) memcpy(dest,q->preview,TB_PREVIEW_SIZE);
    }
    pthread_mutex_unlock(&q->lock);
    return state;
}

void tb_scrub_queue_cancel(struct tb_scrub_queue *q) {
    if (!q) return;
    atomic_store(&q->drop_through,q->serial);
    atomic_store(&q->wanted,0);
    dispatch_source_merge_data(q->wake,1);
}

void tb_scrub_queue_close(struct tb_scrub_queue *q) {
    if (!q) return;
    dispatch_source_t source=q->wake;
    atomic_store(&q->wanted,0);
    dispatch_source_cancel(source);
    dispatch_release(source);
}

#undef TB_SCRUB_HOOK
