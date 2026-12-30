// SPDX-License-Identifier: BSD-2-Clause-Patent
// CPU-only Mac test. No display, renderer, external assets or commands.
#import "Samples135.h"
#import <QuartzCore/QuartzCore.h>
#include <stdio.h>
#include <stdlib.h>

#define NEED(x) do { if (!(x)) { fprintf(stderr,"failed line %d\n",__LINE__); exit(1); } } while (0)

static void complete135(BOOL hevc) {
    __block unsigned count = 0;
    __block CMSampleBufferRef last = NULL;
    __block const uint8_t *before = NULL;
    NSString *detail = nil;
    CheckAllowed live = ^BOOL { return YES; };
    SampleSink135 sink = ^BOOL(unsigned n, CMSampleBufferRef s, const uint8_t *storage) {
        NEED(n == count++ && n < 30 && s && storage);
        NEED(CMSampleBufferGetNumSamples(s) == 1 && CMSampleBufferDataIsReady(s));
        NEED(!CMTimeCompare(CMSampleBufferGetPresentationTimeStamp(s),CMTimeMake(n,30)));
        NEED(!CMTimeCompare(CMSampleBufferGetDuration(s),CMTimeMake(1,30)));
        NEED(CMTIME_IS_INVALID(CMSampleBufferGetDecodeTimeStamp(s)));
        CVPixelBufferRef p = CMSampleBufferGetImageBuffer(s);
        CVPixelBufferRef prev = last ? CMSampleBufferGetImageBuffer(last) : NULL;
        BOOL same = NO;
        unsigned tags = 0;
        NEED(readback135(hevc,p,p,storage,prev,before,live,&same,&tags) == (int)n && same && tags == 7);
        if (prev) {
            NEED(prev != p && storage != before);
            NEED(readback135(hevc,prev,p,storage,prev,before,live,&same,&tags) == (int)n-1 && same && tags == 7);
            CFRelease(last);
        } else {
            NEED(readback135(!hevc,p,p,storage,NULL,NULL,live,&same,&tags) == -3 && same && tags == 7);
            NEED(readback135(hevc,NULL,p,storage,NULL,NULL,live,&same,&tags) == -1 && !same && !tags);
            NEED(readback135(hevc,p,p,NULL,NULL,NULL,live,&same,&tags) == -2 && !same && !tags);
            NEED(readback135(hevc,p,p,storage,NULL,NULL,^BOOL { return NO; },&same,&tags) == -4 && !same && !tags);
        }
        last = (CMSampleBufferRef)CFRetain(s);
        before = storage;
        return YES;
    };
    PreviewHDStatus status = RunSamples135(hevc,CACurrentMediaTime()+HDSeconds,live,nil,sink,&detail);
    if (status != PreviewHDOK) fprintf(stderr,"%s\n",detail.UTF8String);
    NEED(status == PreviewHDOK && count == 30 && last && [detail containsString:@"已排空"]);
    NEED([detail containsString:hevc ? @"77217939" : @"C23D2372"]);
    NEED([detail containsString:@"420v 样本核验 30/30"]);
    CVPixelBufferRef held = CVPixelBufferRetain(CMSampleBufferGetImageBuffer(last));
    CFRelease(last);
    BOOL same = NO;
    unsigned tags = 0;
    NEED(readback135(hevc,held,held,before,NULL,NULL,live,&same,&tags) == 29 && same && tags == 7);
    CVPixelBufferRelease(held);
    printf("%s 30/30, current + previous + post-drain OK\n",hevc ? "HEVC" : "H.264");
}

static void stops135(void) {
    __block BOOL allowed = YES;
    __block unsigned count = 0;
    CMSampleBufferRef items[4], *retained = items;
    CheckAllowed live = ^BOOL { return allowed; };
    NSString *detail;
    PreviewHDStatus status = RunSamples135(NO,CACurrentMediaTime()+HDSeconds,live,nil,
        ^BOOL(unsigned n, CMSampleBufferRef s, const uint8_t *b) {
            NEED(n == count && n < 4 && b);
            retained[count++] = (CMSampleBufferRef)CFRetain(s);
            return YES;
        },&detail);
    NEED(status == PreviewHDFailed && count == 4 && [detail containsString:@"4 张未释放"]);
    for (unsigned i=0; i<count; ++i) CFRelease(retained[i]);
    for (int trial=0; trial<3; ++trial) {
        count = 0;
        allowed = YES;
        status = RunSamples135(YES,CACurrentMediaTime()+HDSeconds,live,nil,
            ^BOOL(unsigned n, CMSampleBufferRef s, const uint8_t *b) {
                NEED(!n && !count++ && s && b);
                if (trial == 2) @throw [NSException exceptionWithName:@"test" reason:nil userInfo:nil];
                if (trial == 1) allowed = NO;
                return trial != 0;
            },&detail);
        NEED(status == (trial == 2 ? PreviewHDFailed : PreviewHDStopped) && count == 1);
    }
    puts("four-live ceiling, decline, cancel and exception OK");
}

int main(void) {
    @autoreleasepool {
        NSOperationQueue *q = [NSOperationQueue new];
        [q addOperationWithBlock:^{
            stops135();
            complete135(NO);
            complete135(YES);
        }];
        [q waitUntilAllOperationsAreFinished];
    }
    return 0;
}
