# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The Reader's own failed branches may export numeric codes, never NSError payloads."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r"""
#import "HD97Reader.m"
#import "HD97Pixel.m"
#import <AVFoundation/AVError.h>
#include <assert.h>

static unsigned reads, errors;
static NSError *failure;
static BOOL start;
@interface ErrorFixture399 : NSObject
@end
@implementation ErrorFixture399
- (BOOL)startReading { return start; }
- (AVAssetReaderStatus)status { return AVAssetReaderStatusFailed; }
- (CMSampleBufferRef)copyNextSampleBuffer CF_RETURNS_RETAINED { ++reads; return NULL; }
- (NSError *)error { ++errors; return failure; }
@end

@interface Cycle399 : NSError
@end
@implementation Cycle399
- (NSDictionary *)userInfo { return @{NSUnderlyingErrorKey:self}; }
@end

static NSError *make399(NSString *name, NSInteger code, id next) {
    return [NSError errorWithDomain:name code:code userInfo:@{
        NSLocalizedDescriptionKey:@"private description",NSUnderlyingErrorKey:next ?: NSNull.null,
        NSFilePathErrorKey:@"/private/clip.mov"}];
}
static void simulate399(BOOL begin, BOOL raw, NSError *err, NSArray *expected) {
    uint64_t now=HD97NowNS();
    struct Read97 r={.begin=now,.deadline=now+6000000000ull,.plain377=raw,.terminal=-1};
    start=begin;errors=reads=0;failure=err;
    id target=[ErrorFixture399 new];
    decoded329(&r,target,target,^BOOL {return YES;});
    assert(!strcmp(r.status,begin?"read":"start") && r.terminal==3);
    assert(r.error==err.code && reads==(unsigned)begin && errors==1);
    assert([(r.errors399 ?: @[]) isEqual:expected]);
    if (raw) {
        NSDictionary *out=nativeReport389(&r,^BOOL {return YES;});
        assert([out[@"errors"] isEqual:expected]);
        assert([NSJSONSerialization isValidJSONObject:out]);
    }
    failure=nil;
}
int main(void) {
    @autoreleasepool {
        NSError *end=make399(@"unlisted domain",-999,nil);
        NSError *posix=make399(NSPOSIXErrorDomain,22,end);
        NSError *ns=make399(NSCocoaErrorDomain,1,posix);
        NSError *os=make399(NSOSStatusErrorDomain,-12911,ns);
        NSError *av=make399(AVFoundationErrorDomain,-11800,os);
        simulate399(YES,YES,av,@[@[@"av",@(-11800)],@[@"osstatus",@(-12911)],@[@"cocoa",@1],@[@"posix",@22]]);
        simulate399(NO,NO,end,@[@[@"other",@(-999)]]);
        simulate399(YES,NO,nil,@[]);
        simulate399(NO,YES,make399(NSPOSIXErrorDomain,0,@"wrong type"),@[@[@"posix",@0]]);
        NSError *cycle=[[Cycle399 alloc] initWithDomain:NSCocoaErrorDomain code:42 userInfo:nil];
        simulate399(YES,YES,cycle,@[@[@"cocoa",@42]]);
        puts("read/start, both sources, nil, wrong type, cycle and depth verified");
    }
}
"""

@unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "macOS SDK required")
class Errors399(unittest.TestCase):
    def test_reader_failures_use_bounded_public_codes(self):
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / "fixture"
            env = {k:v for k,v in os.environ.items() if k != "SDKROOT"}
            flags = ["-DTB_AV_" + name + "=1" for name in
                     ("LOCAL", "HD89", "HEVC90", "READER329", "PLAIN377", "NATIVE389", "ERROR399")]
            args = ["xcrun", "--sdk", "macosx", "clang", "-mmacosx-version-min=14.4", "-fobjc-arc",
                    "-fblocks", "-Wall", "-Wextra", "-Werror", "-O1", *flags,
                    "-I", ROOT/"tools/tb321fu-check27", "-x", "objective-c", "-", "-framework", "Foundation",
                    "-framework", "AVFoundation", "-framework", "CoreMedia", "-framework", "CoreVideo",
                    "-framework", "VideoToolbox", "-lz", "-o", exe]
            subprocess.run(args, input=SOURCE.encode(), cwd=root, env=env, timeout=25, check=True)
            got = subprocess.run([exe], cwd=root, env=env, timeout=9, check=True, stdout=subprocess.PIPE)
            self.assertIn(b"cycle and depth verified", got.stdout)

if __name__ == "__main__":
    unittest.main()
