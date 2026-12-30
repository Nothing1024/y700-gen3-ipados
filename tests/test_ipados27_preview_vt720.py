# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check27's real, silent Mac VT decode and private test-only fault cases."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-check27"
FIXTURES = runpy.run_path(str(TOOLS / "tb321fu-swdecode27/build.py"))["header"]

DRIVER = r"""
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#include <assert.h>
#include <unistd.h>

enum Fault { Real, FailSubmit, NoCallback, NullPicture, CallbackError, Dropped, Interrupted, Duplicate,
             BadPTS, BadDuration, BadFormat, BadLayout, BadPixel, BadTotal, Stop, Soft, Unknown };
static enum Fault fault;
static unsigned sent;
static VTDecompressionOutputHandler delayed;

static OSStatus testProperty(VTSessionRef s, CFStringRef k, CFAllocatorRef a, void *out) {
    if (fault == Real) return VTSessionCopyProperty(s, k, a, out);
    if (fault == Unknown) return -431;
    *(CFTypeRef *)out = CFRetain(fault == Soft ? kCFBooleanFalse : kCFBooleanTrue);
    return 0;
}

static OSStatus testDecode(VTDecompressionSessionRef s, CMSampleBufferRef sample, VTDecodeFrameFlags flags,
                           VTDecodeInfoFlags *info, VTDecompressionOutputHandler block) {
    assert(flags == 0 && info);
    if (++sent != 1) return VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,flags,info,block);
    if (fault == FailSubmit) return -441;
    if (fault == NoCallback) { delayed = [block copy]; return 0; }
    if (fault == Dropped) *info |= kVTDecodeInfo_FrameDropped;
    if (fault == NullPicture || fault == CallbackError || fault == Dropped || fault == Interrupted) {
        block(fault == CallbackError ? -442 : 0, fault == Interrupted ? kVTDecodeInfo_FrameInterrupted : 0,
              NULL, kCMTimeZero, CMTimeMake(1,30));
        return 0;
    }
    if (fault != BadPTS && fault != BadDuration && fault != Duplicate)
        return VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,flags,info,block);
    return VTDecompressionSessionDecodeFrameWithOutputHandler(s,sample,flags,info,
        ^(OSStatus status, VTDecodeInfoFlags f, CVImageBufferRef image, CMTime t, CMTime d) {
            if (fault == BadPTS) t = CMTimeMake(1,30);
            if (fault == BadDuration) d = kCMTimeInvalid;
            block(status,f,image,t,d);
            if (fault == Duplicate) block(status,f,image,t,d);
        });
}
static OSType testFormat(CVPixelBufferRef b) {
    return fault == BadFormat && sent == 1 ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange :
        CVPixelBufferGetPixelFormatType(b);
}
static size_t testStride(CVPixelBufferRef b, size_t p) {
    return fault == BadLayout && sent == 1 && p == 1 ? 1279 : CVPixelBufferGetBytesPerRowOfPlane(b,p);
}

// Local substitutions for this translation unit only. No runtime interposition.
#define VTDecompressionSessionDecodeFrameWithOutputHandler testDecode
#define VTSessionCopyProperty testProperty
#define CVPixelBufferGetPixelFormatType testFormat
#define CVPixelBufferGetBytesPerRowOfPlane testStride
#import "PreviewVT.m"

static void runCase(enum Fault scenario, NSString *reason) {
    @autoreleasepool {
        fault = scenario;
        sent = 0;
        __block unsigned rows = 0, stops = 0;
        if (fault == BadPixel) clips[0].crc[5] ^= 1;
        if (fault == BadTotal) clips[0].all ^= 1;
        BOOL ok = scenario == Real || scenario == Soft || scenario == Unknown;
        PreviewVTStatus status = RunPreviewVT(^BOOL {
            return !(scenario == Stop && sent == 3 && ++stops == 1);
        }, ^(unsigned row, NSString *detail, BOOL passed) {
            assert(row == rows++ && row < 2 && passed == (row == 1 || ok));
            assert([detail hasPrefix:row ? @"HEVC" : @"H.264"]);
            if (passed) {
                assert([detail containsString:@"提交 30，回调 30，有图 30，丢帧标记 0"]);
                assert([detail containsString:@"时间戳与帧时长 30，420v 布局 30，核验 30/30"]);
#if CHECK27_PREVIEW_MOTION
                assert([detail containsString:row ? @"整段 CRC32 da738e29" : @"整段 CRC32 bf7f79b6"]);
#else
                assert([detail containsString:row ? @"整段 CRC32 ced04a05" : @"整段 CRC32 7fc98ce4"]);
#endif
            }
            if (scenario == NullPicture) assert([detail containsString:@"报告硬解"]);
            if (!row && reason) assert([detail containsString:reason]);
            if (!row && scenario == Stop) assert([detail containsString:@"核验 2/30"]);
            if (scenario == Real) puts(detail.UTF8String);
        });
        if (fault == BadPixel) clips[0].crc[5] ^= 1;
        if (fault == BadTotal) clips[0].all ^= 1;
        if (scenario == Stop) assert(status == PreviewVTStopped && sent == 3 && rows == 1 && stops == 1);
        else assert(status == (ok ? PreviewVTOK : PreviewVTFailed) && rows == 2);
        if (scenario == NoCallback) {
            assert(delayed);
            delayed(0,0,NULL,kCMTimeZero,CMTimeMake(1,30));
            delayed = nil;
            assert(rows == 2);
        }
        printf("case %u OK, submissions %u\n",scenario,sent);
    }
}

int main(void) {
    alarm(24);
    CheckResult never = ^(unsigned row, NSString *text, BOOL ok) {
        (void)row; (void)text; (void)ok;
        abort();
    };
    assert(RunPreviewVT(^BOOL{return YES;},never) == PreviewVTFailed && !sent);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        assert(RunPreviewVT(^BOOL{return NO;},never) == PreviewVTStopped && !sent);
        runCase(Real,nil);
        runCase(FailSubmit,@"提交失败 -441");
        runCase(NoCallback,@"未收到回调");
        runCase(NullPicture,@"回调无图");
        runCase(CallbackError,@"回调错误 -442");
        runCase(Dropped,@"丢帧标记 1");
        runCase(Interrupted,@"图像输出中断");
        runCase(Duplicate,@"回调 2 次");
        runCase(BadPTS,@"时间戳异常");
        runCase(BadDuration,@"帧时长异常");
        runCase(BadFormat,@"格式异常");
        runCase(BadLayout,@"UV 布局异常");
        runCase(BadPixel,@"第 6 帧，像素 CRC32");
        runCase(BadTotal,@"整段 CRC32 不符");
        runCase(Stop,@"已停止");
        runCase(Soft,@"报告软解");
        runCase(Unknown,@"硬解未知 -431");
        exit(0);
    });
    dispatch_main();
}
"""


@unittest.skipUnless(sys.platform == "darwin", "requires a Mac supporting the two system decoders")
class PreviewVT(unittest.TestCase):
    def test_system_decode_and_failures(self):
        self.exercise(FIXTURES(), False)

    def test_motion_system_decode_and_failures(self):
        motion = runpy.run_path(str(TOOLS / "tb321fu-frame27/motion.py"))
        self.exercise(motion["header"](), True)

    def test_reordered_preview_keeps_motion_system_check(self):
        motion = runpy.run_path(str(TOOLS / "tb321fu-frame27/motion.py"))
        self.exercise(motion["header"](), True, reorder=True)

    def exercise(self, header, motion, reorder=False):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            t = Path(folder)
            self.assertEqual(header.count("static const struct Clip clips[]"), 1)
            # Permit one-bit errors in the test-only reference table. Never edit stream bytes.
            name = "PreviewVTFixtures.h" if reorder else "Fixtures.h"
            (t / name).write_text(header.replace("static const struct Clip", "static struct Clip"))
            (t / "Driver.m").write_text(DRIVER)
            subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fmodules", "-fobjc-arc",
                            "-fmodules-cache-path=" + str(t / "Modules"), "-Wall", "-Wextra", "-Werror",
                            "-Os", "-DCHECK27_PREVIEW=1", f"-DCHECK27_PREVIEW_MOTION={int(motion)}",
                            f"-DCHECK27_PREVIEW_REORDER={int(reorder)}",
                            "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-I", t, "-I", APP,
                            t / "Driver.m", "-lz", "-o", t / "Driver"], env=env, timeout=60, check=True)
            subprocess.run([t / "Driver"], env=env, timeout=26, check=True)


if __name__ == "__main__":
    unittest.main()
