// SPDX-License-Identifier: BSD-2-Clause-Patent
// A fixed timeline in front of the ordinary application-owned preview queue.
// The controller starts with a new engine and can keep it for subsequent taps.
#pragma once
#include "Tb321fuVideoScrubEngine.inc"

static const unsigned TBTimelinePositions[8]={0,4,8,12,16,20,24,29};

@interface TBVideoTimeline : NSObject {
    TBPreviewEngine *_engine;
    unsigned _movie,_count,_stage,_run;
    uint64_t _start,_elapsed;
    BOOL _cancelled,_done;
    CGImageRef _images[8];
    NSDictionary *_record;
}
- (instancetype)initWithMovie:(unsigned)movie;
- (unsigned)poll;
- (void)cancel;
- (CGImageRef)imageAtSlot:(unsigned)slot CF_RETURNS_NOT_RETAINED;
@property(nonatomic,readonly) unsigned tileCount;
@property(nonatomic,readonly) unsigned stage;
@property(nonatomic,readonly) NSDictionary *report;
@property(nonatomic,readonly) TBPreviewEngine *engine;
@end

@implementation TBVideoTimeline
- (instancetype)initWithMovie:(unsigned)movie {
    self=[super init];
    if (!self || movie>=4) return nil;
    _start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    _movie=movie;
    _run=10000000u+arc4random_uniform(90000000u);
    _engine=[[TBPreviewEngine alloc] initWithAudit:NO];
    if (![_engine requestMovie:movie position:TBTimelinePositions[0]]) return nil;
    return self;
}
- (void)dealloc {
    for (unsigned i=0;i<8;++i)
        if (_images[i]) CGImageRelease(_images[i]);
}
- (void)cancel {
    if (_cancelled || _done) return;
    _cancelled=YES;
    [_engine invalidate];
    _engine=nil;
}
- (unsigned)tileCount { return _count; }
- (unsigned)stage { return _stage; }
- (NSDictionary *)report { return _record; }
- (TBPreviewEngine *)engine { return _done && !_stage?_engine:nil; }
- (CGImageRef)imageAtSlot:(unsigned)slot {
    return _done && !_stage && slot<8?_images[slot]:NULL;
}
- (unsigned)finish:(unsigned)stage {
    _elapsed=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-_start;
    if (!stage && _elapsed>=5500000000ull) stage=60;
    NSDictionary *snapshot=_engine.report;
    NSDictionary *expected=@{@"sessions":@1,@"submitted":@30,@"callbacks":@30,
                              @"previews":@8,@"hits":@0,@"retargets":@0};
    if (!stage && (_count!=8 || [snapshot[@"rows"] count]!=8 || ![snapshot[@"work"] isEqual:expected]))
        stage=63;
    _done=YES;
    _stage=stage;
    _record=@{@"engine":@"VideoTimeline",@"runtime":TBPreviewRuntime(),@"mode":@"timeline",
              @"schema":@1,@"run":@(_run),@"movie":@(_movie),@"stage":@(_stage),@"count":@(_count),
              @"elapsed_us":@(_elapsed/1000+(_elapsed%1000!=0)),
              @"rows":snapshot[@"rows"]?:@[],@"work":snapshot[@"work"]?:@{}};
    if (stage) {
        [_engine invalidate];
        _engine=nil;
    }
    return stage?TB_SCRUB_ERROR:TB_SCRUB_READY;
}
- (unsigned)poll {
    if (_done || _cancelled || !_engine || _count>=8) return TB_SCRUB_INVALID;
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-_start>=5500000000ull)
        return [self finish:60];
    CGImageRef cg=NULL;
    const unsigned state=[_engine pollImage:&cg];
    if (state==TB_SCRUB_WAIT) return state;
    NSArray<NSNumber *> *row=_engine.last;
    if (state!=TB_SCRUB_READY || !cg || row.count!=7 || row[0].unsignedIntValue!=_movie ||
        row[1].unsignedIntValue!=TBTimelinePositions[_count] || row[2].unsignedIntValue ||
        row[3].longLongValue || row[5].unsignedIntValue!=tb_preview_nv12[_movie][TBTimelinePositions[_count]] ||
        row[6].unsignedIntValue!=tb_preview_rgba[_movie][TBTimelinePositions[_count]]) {
        if (cg) CGImageRelease(cg);
        return [self finish:state==TB_SCRUB_ERROR?64:61];
    }
    _images[_count++]=cg;
    if (_count==8) return [self finish:0];
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-_start>=5500000000ull)
        return [self finish:60];
    if (![_engine requestMovie:_movie position:TBTimelinePositions[_count]]) return [self finish:62];
    return TB_SCRUB_WAIT;
}
@end
