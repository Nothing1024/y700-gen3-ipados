// SPDX-License-Identifier: BSD-2-Clause-Patent
// Single-run numeric report for the foreground test program only.
#import <Foundation/Foundation.h>
#include <TargetConditionals.h>
#include "Tb321fuVideoProbe.h"

static NSString *const TBInlineName=@"Y700Seeks-v1.json";
static NSString *const TBInlineApp=@"org.unixnu.tb321fu.VideoInline";

static NSString *TBInlineRuntime(void) {
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR && !TARGET_OS_MACCATALYST
    return NSProcessInfo.processInfo.iOSAppOnMac?@"host-test":@"ios";
#else
    return @"host-test";
#endif
}

struct TBInlineSink {
    unsigned count;
    char rows[6][116];
};

static void TBInlineCollect(void *context,const char *line) {
    struct TBInlineSink *sink=context;
    if (!sink || sink->count>6) return;
    const size_t n=line?strnlen(line,116):0;
    if (sink->count>=6 || !n || n>=116) {
        sink->count=7;
        return;
    }
    memcpy(sink->rows[sink->count++],line,n+1);
}

static BOOL TBInlineParse(NSString *line,unsigned index,int64_t *fields) {
    if (![line isKindOfClass:NSString.class] || !line.length || line.length>=116 || index>=6) return NO;
    const BOOL small=index<2;
    NSArray<NSString *> *p=[line componentsSeparatedByString:@" "];
    if (p.count!=(small?12:13) || ![p[0] isEqual:small?@"M2A_TVD":@"M2A_TVE"]) return NO;
    for (NSUInteger i=1;i<p.count;++i) {
        NSString *item=p[i];
        if (!item.length || item.length>11) return NO;
        long long value=item.longLongValue;
        if (![[NSString stringWithFormat:@"%lld",value] isEqualToString:item]) return NO;
        if (i==(small?3u:4u) ? (value<INT32_MIN || value>INT32_MAX) : (value<0 || value>UINT32_MAX))
            return NO;
        fields[i-1]=value;
    }
    if (fields[0]!=(int64_t)(264+index%2)) return NO;
    if (small) return fields[1]<=15 && fields[3]<=2 && fields[4]<=3 && fields[5]<=276480 &&
                      fields[6]<=255;
    return fields[1]==(index<4?1280:1920) && fields[2]<=55 && fields[4]<=8 &&
           fields[5]<=255 && fields[6]<=255 && fields[7]<=255 && fields[9]<=255 && fields[10]<=8192;
}

static BOOL TBInlineValid(NSDictionary *report) {
    if (![report isKindOfClass:NSDictionary.class] || report.count!=5 ||
        ![report[@"schema"] isEqual:@1] || ![report[@"app"] isEqual:TBInlineApp] ||
        ![report[@"runtime"] isEqual:TBInlineRuntime()] ||
        ![report[@"run"] isKindOfClass:NSNumber.class] ||
        [report[@"run"] longLongValue]<10000000 || [report[@"run"] longLongValue]>99999999) return NO;
    NSArray *rows=report[@"lines"];
    if (![rows isKindOfClass:NSArray.class] || rows.count<3 || rows.count>6) return NO;
    int64_t fields[12]={0};
    for (unsigned i=0;i<rows.count;++i) {
        if (!TBInlineParse(rows[i],i,fields)) return NO;
        if (i>=2 && fields[2] && i+1!=rows.count) return NO;
    }
    return rows.count==6 || fields[2]!=0;
}

static NSDictionary *TBInlineRun(void) {
    if ([NSThread isMainThread]) return nil;
    struct TBInlineSink sink={0};
    tb_video_probe(TBInlineCollect,&sink);
    if (sink.count<3 || sink.count>6) return nil;
    NSMutableArray *rows=[NSMutableArray arrayWithCapacity:sink.count];
    for (unsigned i=0;i<sink.count;++i) {
        NSString *line=[NSString stringWithCString:sink.rows[i] encoding:NSASCIIStringEncoding];
        if (!line) return nil;
        [rows addObject:line];
    }
    NSDictionary *report=@{@"schema":@1,@"app":TBInlineApp,@"runtime":TBInlineRuntime(),
                            @"run":@(10000000u+arc4random_uniform(90000000u)),@"lines":rows.copy};
    return TBInlineValid(report)?report:nil;
}

static NSString *TBInlineSummary(NSDictionary *report) {
    if (!TBInlineValid(report)) return @"没有可核对的本次记录。";
    static const uint32_t hash[]={2931918277u,1369928389u,2324525835u,1992928403u,1312824781u,1766480352u};
    static const unsigned bytes[]={3559,2735,4767,3735};
    NSArray *rows=report[@"lines"];
    uint64_t total=0;
    for (unsigned i=0;i<rows.count;++i) {
        int64_t f[12]={0};
        if (!TBInlineParse(rows[i],i,f)) return @"本次记录格式错误。";
        const unsigned s=i<2?1:2;
        NSString *name=i<2 ? [NSString stringWithFormat:@"H.%u 基准",(unsigned)f[0]] :
            [NSString stringWithFormat:@"H.%u · %up 暂停取帧",(unsigned)f[0],i<4?720:1080];
        if (f[s] || f[s+1]) return [NSString stringWithFormat:@"%@\n第 %lld 步停止，返回 %lld。",
                                     name,(long long)f[s],(long long)f[s+1]];
        BOOL good;
        if (i<2) {
            good=f[4]==3 && f[5]==276480 && f[6]==i && f[7]==hash[i] && f[8]>0 &&
                 f[8]<UINT32_MAX && f[10]>0 && f[10]<=f[9] && f[9]<=3*f[10] && f[9]<UINT32_MAX;
        } else {
            good=f[4]==8 && f[5]==255 && f[6]==255 && f[7]==255 && f[8]==hash[i] &&
                 f[9]==255 && f[10]==bytes[i-2] && f[11]>0 && f[11]<=8000000;
            total+=(uint64_t)f[11];
        }
        if (!good) return [name stringByAppendingString:@"\n本次测量与样本预期不符。"];
    }
    return [NSString stringWithFormat:@"基准解码 6 帧正确\n暂停定位 32 次，时间与像素均正确\n四段定位共 %.1f 毫秒",
            (double)total/1000.0];
}

static BOOL TBInlineSave(NSDictionary *report,NSURL *directory) {
    if (!directory.isFileURL || !TBInlineValid(report)) return NO;
    NSData *data=[NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingSortedKeys error:NULL];
    if (!data || data.length>2048) return NO;
    NSURL *target=[directory URLByAppendingPathComponent:TBInlineName isDirectory:NO];
    return [data writeToURL:target options:NSDataWritingAtomic error:NULL];
}
