# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Real CoreMedia buffers from Check27's two fixed pairs. No decoder or playback."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
APP = TOOLS / "tb321fu-check27"

HARNESS = r"""
#import "PreviewVT.h"
#import <VideoToolbox/VideoToolbox.h>
#define CHECK(a) do { if (!(a)) { fprintf(stderr, "check failed at line %d\n", __LINE__); exit(2); } } while (0)

static unsigned calls, droppedSamples, droppedBlocks, fault, expectedN, nonSync;
static const uint8_t *expectedBytes;
static size_t expectedSize;
static void inspect(CMSampleBufferRef sample) {
    CHECK(CMSampleBufferIsValid(sample) && CMSampleBufferDataIsReady(sample));
    CHECK(CMSampleBufferGetNumSamples(sample) == 1);
    CHECK(CMSampleBufferGetSampleSize(sample, 0) == expectedSize + 4);
    CMTime pts = CMTimeMake(expectedN, 30);
    CHECK(!CMTimeCompare(CMSampleBufferGetPresentationTimeStamp(sample), pts));
    CHECK(!CMTimeCompare(CMSampleBufferGetDecodeTimeStamp(sample), pts));
    CHECK(!CMTimeCompare(CMSampleBufferGetDuration(sample), CMTimeMake(1, 30)));
    CMBlockBufferRef block = CMSampleBufferGetDataBuffer(sample);
    uint32_t size;
    uint8_t payload[16384];
    CHECK(block && expectedSize <= sizeof payload);
    CHECK(!CMBlockBufferCopyDataBytes(block, 0, 4, &size));
    CHECK(CFSwapInt32BigToHost(size) == expectedSize);
    CHECK(!CMBlockBufferCopyDataBytes(block, 4, expectedSize, payload));
    CHECK(!memcmp(payload, expectedBytes, expectedSize));
    CFArrayRef array = CMSampleBufferGetSampleAttachmentsArray(sample, false);
    CHECK(!array || CFArrayGetCount(array) == 1);
    CFDictionaryRef dict = array ? CFArrayGetValueAtIndex(array, 0) : NULL;
    const void *v = dict ? CFDictionaryGetValue(dict, kCMSampleAttachmentKey_NotSync) : NULL;
    CHECK(expectedN ? v == kCFBooleanTrue : !v);
    nonSync += v == kCFBooleanTrue;
    CHECK(!dict || !CFDictionaryContainsKey(dict, kCMSampleAttachmentKey_PartialSync));
}
static OSStatus examine(VTDecompressionSessionRef s, CMSampleBufferRef sample, VTDecodeFrameFlags f,
                        VTDecodeInfoFlags *info, VTDecompressionOutputHandler ignored) {
    CHECK(!s && !f && info && ignored && !fault);
    ++calls;
    inspect(sample);
    return -8200; // Stop at the compressed input. Never invoke the decoder.
}
static void drop(CFTypeRef value) {
    droppedSamples += CFGetTypeID(value) == CMSampleBufferGetTypeID();
    droppedBlocks += CFGetTypeID(value) == CMBlockBufferGetTypeID();
    CFRelease(value);
}
static CFArrayRef attachments(CMSampleBufferRef sample, Boolean create) {
    return fault == 1 ? NULL : CMSampleBufferGetSampleAttachmentsArray(sample, create);
}
static void writeFlag(CFMutableDictionaryRef d, const void *k, const void *v) {
    if (fault != 2) CFDictionarySetValue(d, k, v);
}
#define VTDecompressionSessionDecodeFrameWithOutputHandler examine
#define CMSampleBufferGetSampleAttachmentsArray attachments
#define CFDictionarySetValue writeFlag
#define CFRelease drop
#import "PreviewVT.m"
#undef CFRelease

int main(void) { @autoreleasepool {
    for (unsigned index = 0; index < 2; ++index) {
        const struct Clip *clip = &clips[index];
        const uint8_t *sets[3] = {0};
        size_t sizes[3] = {0};
        Slice pictures[VTFrames] = {0};
        CHECK(split(clip, index != 0, sets, sizes, pictures));
        uint32_t crc = 0;
        CMSampleBufferRef idr = Check27CopyRendererIDR(index != 0, &crc);
        expectedN = 0;
        expectedBytes = pictures[0].bytes;
        expectedSize = pictures[0].size;
        CHECK(idr && crc == clip->crc[0]);
        inspect(idr);
        CMVideoFormatDescriptionRef format = CMSampleBufferGetFormatDescription(idr);
        CHECK(format);
        nonSync = 0;
        for (unsigned i = 0; i < VTFrames + 2; ++i) {
            fault = i < VTFrames ? 0 : i - VTFrames + 1;
            expectedN = fault ? 1 : i;
            expectedBytes = pictures[expectedN].bytes;
            expectedSize = pictures[expectedN].size;
            calls = droppedSamples = droppedBlocks = 0;
            VTCounts counts = {0};
            NSString *result = decodeSlice(NULL, format, pictures[expectedN], expectedN,
                clip->crc[expectedN], &counts, ^BOOL { return YES; });
            CHECK([result containsString:fault ? @"无法标记非同步样本" : @"-8200"]);
            CHECK(calls == !fault && counts.submitted == calls);
            CHECK(droppedSamples == 1 && droppedBlocks == 1);
        }
        CHECK(nonSync == 29);
        fault = 0;
        CFRelease(idr);
    }
    return 0;
} }
"""


class SyncSamples(unittest.TestCase):
    def test_pinned_pairs_and_attachment_failure(self):
        for reordered in (False, True):
            with self.subTest(reordered=reordered), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                builder = "tb321fu-frame27/motion.py" if reordered else "tb321fu-swdecode27/build.py"
                fixture = root / ("PreviewVTFixtures.h" if reordered else "Fixtures.h")
                fixture.write_text(runpy.run_path(str(TOOLS / builder))["header"]())
                env = dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=str(root / "modules"))
                env.pop("SDKROOT", None)
                binary = root / "samples"
                subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fblocks",
                                "-Wall", "-Wextra", "-Werror", "-O2", "-I", APP, "-I", root,
                                "-DCHECK27_PREVIEW=1", "-DCHECK27_PREVIEW_RENDERER=1",
                                f"-DCHECK27_PREVIEW_REORDER={int(reordered)}",
                                "-framework", "Foundation", "-framework", "CoreMedia",
                                "-framework", "CoreVideo", "-framework", "VideoToolbox", "-lz",
                                "-x", "objective-c", "-", "-o", binary],
                               input=HARNESS.encode(), env=env, check=True, timeout=30)
                subprocess.run([binary], env=env, check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
