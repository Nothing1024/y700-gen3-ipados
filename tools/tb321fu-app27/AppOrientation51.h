// SPDX-License-Identifier: BSD-2-Clause-Patent
// v14 only. Fixed synthetic JPEG, one orientation tag, no image or metadata from disk.
#pragma once

struct AppOrientation {
    const char *status;
    unsigned mask, checked, errors, max_error;
};

enum { ThumbLong = 16, ThumbShort = 8, ThumbTile = 4 };
_Static_assert(JpegW == ThumbLong * 2 && JpegH == ThumbShort * 2 &&
               sizeof synthetic_jpeg == 205, "Orientation test requires the 32 by 16 JFIF");

// Each entry gives the source tile at each destination tile in row-major order.
// The first four images have 4 x 2 tiles. The last four have 2 x 4 tiles.
// No framework transform or decoded control image supplies expected colors.
static const uint8_t orientation_tiles[8][8] = {
    {0,1,2,3,4,5,6,7}, {3,2,1,0,7,6,5,4}, {7,6,5,4,3,2,1,0}, {4,5,6,7,0,1,2,3},
    {0,4,1,5,2,6,3,7}, {4,0,5,1,6,2,7,3}, {7,3,6,2,5,1,4,0}, {3,7,2,6,1,5,0,4}
};

static const char *orientation_one(struct AppOrientation *r, unsigned tag, uint64_t deadline)
{
    // APP1 after SOI + JFIF APP0. Little-endian TIFF with one inline SHORT.
    const uint8_t exif[] = {0xff,0xe1,0,34,'E','x','i','f',0,0, 'I','I',42,0,8,0,0,0,
                            1,0,0x12,1,3,0,1,0,0,0,(uint8_t)tag,0,0,0,0,0,0,0};
    enum { JfifEnd = 20 };
    uint8_t fixture[sizeof synthetic_jpeg + sizeof exif];
    memcpy(fixture, synthetic_jpeg, JfifEnd);
    memcpy(fixture + JfifEnd, exif, sizeof exif);
    memcpy(fixture + JfifEnd + sizeof exif, synthetic_jpeg + JfifEnd, sizeof synthetic_jpeg - JfifEnd);

    const char *issue = "source";
    const unsigned width = tag <= 4 ? ThumbLong : ThumbShort;
    const unsigned height = tag <= 4 ? ThumbShort : ThumbLong;
    uint8_t rgba[ThumbLong * ThumbShort * 4] = {0};
    CFDataRef data = CFDataCreate(NULL, fixture, sizeof fixture);
    CGImageSourceRef source = data ? CGImageSourceCreateWithData(data, NULL) : NULL;
    CFDictionaryRef props = NULL;
    CGImageRef image = NULL;
    CGColorSpaceRef color = NULL;
    CGContextRef target = NULL;
    if (!source || CGImageSourceGetCount(source) != 1 || !CGImageSourceGetType(source) ||
        !CFEqual(CGImageSourceGetType(source), CFSTR("public.jpeg"))) goto done;
    issue = "budget";
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) goto done;
    issue = "metadata";
    props = CGImageSourceCopyPropertiesAtIndex(source, 0, NULL);
    CFNumberRef value = props ? CFDictionaryGetValue(props, kCGImagePropertyOrientation) : NULL;
    int observed = 0;
    if (!value || CFGetTypeID(value) != CFNumberGetTypeID() ||
        !CFNumberGetValue(value, kCFNumberIntType, &observed) || observed != (int)tag) goto done;
    issue = "budget";
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) goto done;
    issue = "thumbnail";
    image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)@{
        (__bridge NSString *)kCGImageSourceCreateThumbnailFromImageAlways: @YES,
        (__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform: @YES,
        (__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize: @(ThumbLong)});
    if (!image || CGImageSourceGetStatusAtIndex(source, 0) != kCGImageStatusComplete) goto done;
    issue = "geometry";
    if (CGImageGetWidth(image) != width || CGImageGetHeight(image) != height) goto done;
    issue = "budget";
    if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline) goto done;
    issue = "bitmap";
    color = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!color) goto done;
    target = CGBitmapContextCreate(rgba, width, height, 8, width * 4, color,
                                  kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    if (!target) goto done;
    CGContextSetBlendMode(target, kCGBlendModeCopy);
    CGContextDrawImage(target, CGRectMake(0, 0, width, height), image);
    CGContextFlush(target);
    for (unsigned y = 0; y < height; ++y) {
        for (unsigned x = 0; x < width; ++x) {
            unsigned cell = (y / ThumbTile) * (width / ThumbTile) + x / ThumbTile;
            const uint8_t *expected = jpeg_rgb[orientation_tiles[tag - 1][cell]];
            const uint8_t *pixel = rgba + (y * width + x) * 4;
            unsigned peak = 0;
            for (unsigned c = 0; c < 4; ++c) {
                unsigned delta = (unsigned)abs(pixel[c] - (c == 3 ? 255 : expected[c]));
                if (delta > peak) peak = delta;
            }
            if (peak > r->max_error) r->max_error = peak;
            r->errors += peak > JpegTolerance;
            ++r->checked;
        }
    }
    issue = r->errors ? "pixels" : NULL;
done:
    if (target) CGContextRelease(target);
    if (color) CGColorSpaceRelease(color);
    if (image) CGImageRelease(image);
    if (props) CFRelease(props);
    if (source) CFRelease(source);
    if (data) CFRelease(data);
    return issue;
}

static struct AppOrientation orientation_check(uint64_t deadline)
{
    struct AppOrientation r = {0};
    for (unsigned tag = 1; tag <= 8; ++tag) @autoreleasepool {
        if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline)
            return (struct AppOrientation){.status = "budget"};
        r.status = orientation_one(&r, tag, deadline);
        if (clock_gettime_nsec_np(CLOCK_MONOTONIC) >= deadline || (r.status && !strcmp(r.status, "budget")))
            return (struct AppOrientation){.status = "budget"};
        if (r.status) return r;
        r.mask |= 1u << (tag - 1);
    }
    r.status = "ok";
    return r;
}

static bool append_orientation(char *buffer, size_t size, const struct AppOrientation *r)
{
    size_t used = strlen(buffer);
    if (used >= size) return false;
    int n = snprintf(buffer + used, size - used,
        ",\"orientation\":{\"status\":\"%s\",\"mask\":%u,\"checked\":%u,\"errors\":%u,\"max_error\":%u}",
        r->status ?: "skipped", r->mask, r->checked, r->errors, r->max_error);
    return n > 0 && (size_t)n < size - used;
}
