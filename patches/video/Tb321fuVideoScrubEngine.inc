// SPDX-License-Identifier: BSD-2-Clause-Patent
// Shared by the iPad UI and host tests. The owner is a single serial thread.
#import <Foundation/Foundation.h>
#include <TargetConditionals.h>
#include <time.h>
#include "Tb321fuVideoScrubImage.h"
#include "Tb321fuVideoScrubExpected.h"

static NSString *const TBPreviewAuditName=@"Y700Preview-v1.json";
static NSString *const TBPreviewDragName=@"Y700Drag-v1.json";

static NSString *TBPreviewRuntime(void) {
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR && !TARGET_OS_MACCATALYST
    return NSProcessInfo.processInfo.iOSAppOnMac?@"host-test":@"ios";
#else
    return @"host-test";
#endif
}

static NSString *TBPreviewFilename(NSDictionary *record) {
    return [record[@"mode"] isEqual:@"audit"]?TBPreviewAuditName:TBPreviewDragName;
}

static BOOL TBPreviewSave(NSDictionary *record,NSURL *directory) {
    if (!record || !directory.isFileURL || [NSThread isMainThread]) return NO;
    NSData *data=[NSJSONSerialization dataWithJSONObject:record options:NSJSONWritingSortedKeys error:NULL];
    if (!data.length || data.length>16384) return NO;
    NSURL *file=[directory URLByAppendingPathComponent:TBPreviewFilename(record) isDirectory:NO];
    return [data writeToURL:file options:NSDataWritingAtomic error:NULL];
}

@interface TBPreviewEngine : NSObject {
    struct tb_scrub_queue *_queue;
    uint64_t _ticket,_started,_first;
    unsigned _movie,_position,_requested,_replaced,_trimmed,_run;
    NSMutableArray<NSArray<NSNumber *> *> *_rows;
    uint8_t _nv12[TB_SCRUB_PREVIEW_BYTES];
    BOOL _audit,_failed;
}
- (instancetype)initWithAudit:(BOOL)audit;
- (BOOL)requestMovie:(unsigned)movie position:(unsigned)position;
- (BOOL)nextAuditFrame;
- (unsigned)pollImage:(CGImageRef *)image;
- (void)invalidate;
@property(nonatomic,readonly) BOOL pending;
@property(nonatomic,readonly) BOOL failed;
@property(nonatomic,readonly) NSUInteger count;
@property(nonatomic,readonly) NSArray<NSNumber *> *last;
@property(nonatomic,readonly) NSDictionary *report;
@end

@implementation TBPreviewEngine
- (instancetype)initWithAudit:(BOOL)audit {
    self=[super init];
    if (!self) return nil;
    _queue=tb_scrub_queue_open();
    if (!_queue) return nil;
    _audit=audit;
    _rows=[NSMutableArray arrayWithCapacity:audit?120:64];
    _run=10000000u+arc4random_uniform(90000000u);
    return self;
}
- (void)dealloc { tb_scrub_queue_close(_queue); }
- (void)invalidate {
    tb_scrub_queue_close(_queue);
    _queue=NULL;
    _ticket=0;
}
- (BOOL)pending { return _ticket!=0; }
- (BOOL)failed { return _failed; }
- (NSUInteger)count { return _rows.count; }
- (NSArray<NSNumber *> *)last { return _rows.lastObject; }
- (BOOL)enqueueMovie:(unsigned)movie position:(unsigned)position {
    if (!_queue || _failed || _requested==UINT32_MAX || movie>=4 || position>=30) return NO;
    const uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    const uint64_t next=tb_scrub_queue_request(_queue,movie,position);
    if (!next) return NO;
    if (_ticket) ++_replaced;
    if (!_requested) _first=start;
    ++_requested;
    _movie=movie;
    _position=position;
    _started=start;
    _ticket=next;
    return YES;
}
- (BOOL)requestMovie:(unsigned)movie position:(unsigned)position {
    return !_audit && [self enqueueMovie:movie position:position];
}
- (BOOL)nextAuditFrame {
    if (!_audit || _ticket || _rows.count>=120) return NO;
    const unsigned i=(unsigned)_rows.count;
    return [self enqueueMovie:i/30 position:tb_preview_order[i%30]];
}
- (unsigned)pollImage:(CGImageRef *)image {
    if (!image || !_ticket || !_queue) return TB_SCRUB_INVALID;
    *image=NULL;
    struct tb_scrub_result result={0};
    const unsigned state=tb_scrub_queue_take(_queue,_ticket,_nv12,sizeof _nv12,&result);
    const uint64_t now=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    if (_audit && now-_first>=45000000000ull) result.stage=56;
    else if (state==TB_SCRUB_WAIT) {
        if (now-_started<2250000000ull) return TB_SCRUB_WAIT;
        result.stage=55;
    } else if ((state!=TB_SCRUB_READY && state!=TB_SCRUB_ERROR) || result.movie!=_movie ||
               result.position!=_position || !result.elapsed_ns || (!result.stage &&
               (state==TB_SCRUB_ERROR || result.status || result.elapsed_ns>=2000000000ull)))
        result.stage=54;
    if (result.stage==55 || result.stage==56) result.elapsed_ns=now-_started;
    _ticket=0;
    uint32_t source=0,rendered=0;
    if (!result.stage) {
        source=tb_preview_crc32(_nv12,sizeof _nv12);
        if (source!=tb_preview_nv12[_movie][_position]) result.stage=50;
    }
    if (!result.stage) {
        *image=tb_preview_image(_nv12,sizeof _nv12,&rendered);
        if (!*image) result.stage=51;
        else if (rendered!=tb_preview_rgba[_movie][_position]) result.stage=52;
    }
    if (result.stage) {
        _failed=YES;
        tb_scrub_queue_cancel(_queue);
        if (*image) {
            CGImageRelease(*image);
            *image=NULL;
        }
    }
    if (!_audit && _rows.count==64) {
        [_rows removeObjectAtIndex:0];
        ++_trimmed;
    }
    // Keep the same number for an immutable snapshot. A new frame in a
    // continuing drag must not be confused with the previously saved file.
    if (!_audit && _rows.count) {
        const unsigned previous=_run;
        _run=10000000u+arc4random_uniform(90000000u);
        if (_run==previous) _run=(_run==99999999u?10000000u:_run+1);
    }
    uint64_t us=result.elapsed_ns/1000+(result.elapsed_ns%1000!=0);
    [_rows addObject:@[@(_movie),@(_position),@(result.stage),@(result.status),@(us),
                       @(source),@(rendered)]];
    return _failed?TB_SCRUB_ERROR:TB_SCRUB_READY;
}
- (NSDictionary *)report {
    if (!_queue || _ticket || !_rows.count || (_audit && !_failed && _rows.count!=120) ||
        _requested!=_replaced+_trimmed+_rows.count) return nil;
    return @{@"schema":@1,@"engine":@"VideoScrub",@"runtime":TBPreviewRuntime(),
             @"mode":_audit?@"audit":@"drag",@"run":@(_run),@"requested":@(_requested),
             @"replaced":@(_replaced),@"trimmed":@(_trimmed),@"rows":_rows.copy};
}
@end
