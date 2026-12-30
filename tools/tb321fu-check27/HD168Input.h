// SPDX-License-Identifier: BSD-2-Clause-Patent
// Fixed silent movie only. Re-read the exact NAL bytes from the outgoing block.
#pragma once
#import <CommonCrypto/CommonDigest.h>

static NSString *HD168Digest(NSData *data) {
    unsigned char result[CC_SHA256_DIGEST_LENGTH];
    if (!data.length || data.length > 16384 ||
        !CC_SHA256(data.bytes, (CC_LONG)data.length, result)) return nil;
    NSMutableString *s = [NSMutableString stringWithCapacity:64];
    for (size_t i = 0; i < sizeof(result); ++i) [s appendFormat:@"%02x", (unsigned)result[i]];
    return s;
}

static NSData *HD168Bytes(CMBlockBufferRef block) {
    size_t n = block ? CMBlockBufferGetDataLength(block) : 0;
    if (!n || n > 16384) return nil;
    NSMutableData *data = [NSMutableData dataWithLength:n];
    if (!data || CMBlockBufferCopyDataBytes(block, 0, n, data.mutableBytes)) return nil;
    return data;
}

static NSArray *HD168Time(CMTime t) {
    return @[@(t.value), @(t.timescale), @(t.flags), @(t.epoch)];
}

static NSArray *HD168Timing(CMSampleTimingInfo t) {
    return @[HD168Time(t.duration), HD168Time(t.presentationTimeStamp), HD168Time(t.decodeTimeStamp)];
}

static BOOL HD168SameParameters(CMVideoFormatDescriptionRef a, CMVideoFormatDescriptionRef b) {
    if (!a || !b || CMFormatDescriptionGetMediaSubType(a) != kCMVideoCodecType_HEVC ||
        CMFormatDescriptionGetMediaSubType(b) != kCMVideoCodecType_HEVC) return NO;
    CMVideoDimensions p = CMVideoFormatDescriptionGetDimensions(a), q = CMVideoFormatDescriptionGetDimensions(b);
    if (p.width != HD97Width || p.height != HD97Height || p.width != q.width || p.height != q.height) return NO;
    for (size_t i = 0; i < 3; i++) {
        const uint8_t *x = NULL, *y = NULL;
        size_t nx = 0, ny = 0, cx = 0, cy = 0;
        int ax = 0, ay = 0;
        if (CMVideoFormatDescriptionGetHEVCParameterSetAtIndex(a, i, &x, &nx, &cx, &ax) ||
            CMVideoFormatDescriptionGetHEVCParameterSetAtIndex(b, i, &y, &ny, &cy, &ay) ||
            !x || !y || !nx || nx != ny || cx != 3 || cy != 3 || ax != 4 || ay != 4 ||
            memcmp(x, y, nx)) return NO;
    }
    return YES;
}

static BOOL HD168Metadata(CMSampleBufferRef source, CMSampleBufferRef result, NSMutableDictionary *facts) {
    CFArrayRef a = CMSampleBufferGetSampleAttachmentsArray(source, NO);
    if (a && CFArrayGetCount(a) > 1) return NO;
#if defined(CHECK27_DELIVERY_PAIR199)
    BOOL copy = NO;
#else
    BOOL copy = HD168Has(HD168Rewrap) && !HD168Has(HD168Plain);
    if (copy) {
        CMPropagateAttachments(source, result);
        if (a && CFArrayGetCount(a)) {
            CFArrayRef target = CMSampleBufferGetSampleAttachmentsArray(result, YES);
            if (!target || CFArrayGetCount(target) != 1) return NO;
            NSDictionary *old = (__bridge NSDictionary *)CFArrayGetValueAtIndex(a, 0);
            NSMutableDictionary *dest = (__bridge NSMutableDictionary *)CFArrayGetValueAtIndex(target, 0);
            [dest addEntriesFromDictionary:old];
            if (![dest isEqual:old]) return NO;
        }
    }
#endif
    CFArrayRef b = CMSampleBufferGetSampleAttachmentsArray(result, NO);
    if (b && CFArrayGetCount(b) > 1) return NO;
    NSUInteger x = a && CFArrayGetCount(a) ? [(__bridge NSDictionary *)CFArrayGetValueAtIndex(a, 0) count] : 0;
    NSUInteger y = b && CFArrayGetCount(b) ? [(__bridge NSDictionary *)CFArrayGetValueAtIndex(b, 0) count] : 0;
    facts[@"sample_metadata_counts"] = @[@(x), @(y)];
    facts[@"propagate_invoked"] = @(copy);
    return HD168Has(HD168Plain) ? y == 0 : x == y;
}

static CMSampleBufferRef HD168CopyPacket(CMSampleBufferRef source, NSMutableDictionary *facts) CF_RETURNS_RETAINED;
static CMSampleBufferRef HD168CopyPacket(CMSampleBufferRef source, NSMutableDictionary *facts) {
    CMVideoFormatDescriptionRef format = CMSampleBufferGetFormatDescription(source);
    CMBlockBufferRef original = CMSampleBufferGetDataBuffer(source);
    NSData *idr = HD168Bytes(original);
    if (!format || !original || idr.length != HD97PacketBytes ||
        CMSampleBufferGetSampleSize(source, 0) != HD97PacketBytes) return NULL;
#if defined(CHECK27_DELIVERY_MAIN720147)
    NSString *expected = @"4a97c291ab839a5ac2f4ea8d2768e9aaa8c459126123042ea6be8e8163310482";
    NSString *withSets = @"7526343848c1525907d9739a7d2272e6dd1c2a9044026256c4111a388140a36e";
#else
    NSString *expected = @"7ce2b1c91fff8b152a75fed04924cbc84636ad9269ba6c6cc4853f802c75d6b5";
    NSString *withSets = @"4b88d47eea8df6d97485144d5ca6d3b5edf97c6ef274002b18842f4ecedb7684";
#endif
    if (![HD168Digest(idr) isEqual:expected]) return NULL;
    const uint8_t *ptr[3] = {0};
    size_t sizes[3] = {0};
    NSMutableData *wire = [NSMutableData data];
    for (size_t i = 0; i < 3; ++i) {
        size_t count = 0;
        int width = 0;
        if (CMVideoFormatDescriptionGetHEVCParameterSetAtIndex(format, i, &ptr[i], &sizes[i], &count, &width) ||
            count != 3 || width != 4 || !ptr[i] || sizes[i] < 2 || sizes[i] > 1024 ||
            ((ptr[i][0] >> 1) & 63U) != 32U + i) return NULL;
        if (HD168Has(HD168Inline)) {
            uint32_t be = CFSwapInt32HostToBig((uint32_t)sizes[i]);
            [wire appendBytes:&be length:sizeof(be)];
            [wire appendBytes:ptr[i] length:sizes[i]];
        }
    }
    if (wire.length != (HD168Has(HD168Inline) ? (HD97Height == 720 ? 82U : 86U) : 0)) return NULL;
    [wire appendData:idr];
    size_t n = wire.length;
    CMSampleTimingInfo time;
    if (CMSampleBufferGetSampleTimingInfo(source, 0, &time)) return NULL;
    facts[@"source_time"] = HD168Timing(time);
    if (HD168Has(HD168Times)) {
        time.duration = CMTimeMake(1, 30);
        time.presentationTimeStamp = CMTimeMake(0, 30);
    }
    if (HD168Has(HD168NoDTS)) time.decodeTimeStamp = kCMTimeInvalid;

    CMVideoFormatDescriptionRef created = NULL;
    CMBlockBufferRef data = NULL;
    CMSampleBufferRef result = NULL;
    @try {
#if defined(CHECK27_DELIVERY_PAIR199)
        // This client always submits the original sample and attachments.
        result = (CMSampleBufferRef)CFRetain(source);
#else
        if (HD168Has(HD168Format)) {
            OSStatus rc = CMVideoFormatDescriptionCreateFromHEVCParameterSets(kCFAllocatorDefault,
                                          3, ptr, sizes, 4, NULL, &created);
            facts[@"parameter_description_status"] = @(rc);
            if (rc || !HD168SameParameters(format, created)) return NULL;
        }
        CMVideoFormatDescriptionRef selected = created ?: format;
        if (HD168Has(HD168Block)) {
            if (CMBlockBufferCreateWithMemoryBlock(kCFAllocatorDefault, NULL, n, kCFAllocatorDefault,
                    NULL, 0, n, kCMBlockBufferAssureMemoryNowFlag, &data) || !data || data == original ||
                CMBlockBufferReplaceDataBytes(wire.bytes, data, 0, n)) return NULL;
        }
        if (HD168Has(HD168Rewrap)) {
            if (CMSampleBufferCreateReady(kCFAllocatorDefault, data ?: original, selected,
                                          1, 1, &time, 1, &n, &result) || !result) return NULL;
        } else result = (CMSampleBufferRef)CFRetain(source);
#endif
        if (!CMSampleBufferIsValid(result) || !CMSampleBufferDataIsReady(result) ||
            CMSampleBufferGetNumSamples(result) != 1 || CMSampleBufferGetImageBuffer(result) ||
            CMSampleBufferGetSampleSize(result, 0) != n || CMSampleBufferGetTotalSampleSize(result) != n ||
            !HD168Metadata(source, result, facts)) return NULL;
        CMSampleTimingInfo actual;
        if (CMSampleBufferGetSampleTimingInfo(result, 0, &actual) ||
            ![HD168Timing(time) isEqual:HD168Timing(actual)]) return NULL;
        CMBlockBufferRef block = CMSampleBufferGetDataBuffer(result);
        NSData *checked = HD168Bytes(block);
        NSString *digest = HD168Digest(checked);
        CMVideoFormatDescriptionRef final = CMSampleBufferGetFormatDescription(result);
        if (block != (data ?: original) || ![checked isEqualToData:wire] ||
            ![digest isEqual:(HD168Has(HD168Inline) ? withSets : expected)] ||
            !HD168SameParameters(format, final) ||
            memcmp((const uint8_t *)checked.bytes + n - idr.length, idr.bytes, idr.length)) return NULL;
        CFDictionaryRef a = CMFormatDescriptionGetExtensions(format), b = CMFormatDescriptionGetExtensions(final);
        if (!a || !b) return NULL;
        facts[@"extension_counts"] = @[@(CFDictionaryGetCount(a)), @(CFDictionaryGetCount(b))];
        facts[@"format_same_object"] = @(format == final);
        facts[@"format_equal"] = @((BOOL)CMFormatDescriptionEqual(format, final));
        facts[@"input_time"] = HD168Timing(actual);
        facts[@"new_block"] = @(original != block);
        facts[@"wire_bytes"] = @(n);
        facts[@"wire_sha256"] = digest;
        facts[@"idr_sha256"] = expected;
        facts[@"prefix_bytes"] = @(n - idr.length);
        facts[@"same_vcl_and_parameters"] = @YES;
        CMSampleBufferRef answer = result;
        result = NULL;
        return answer;
    } @finally {
        if (result) CFRelease(result);
        if (data) CFRelease(data);
        if (created) CFRelease(created);
    }
}
