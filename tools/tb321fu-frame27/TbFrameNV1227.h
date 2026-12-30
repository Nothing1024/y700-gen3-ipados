// SPDX-License-Identifier: BSD-2-Clause-Patent
// Include after AVFrame in the NV12 probe only. Single writer, serial reads,
// one sequence per process. No pointers into decoded frames are retained.
#ifndef TB_FRAME_NV12_27_H
#define TB_FRAME_NV12_27_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <zlib.h>

enum {
    TbNV12Width = 1280, TbNV12Height = 720, TbNV12Bands = 4,
    TbNV12Lines = TbNV12Height / TbNV12Bands,
    TbNV12StripeBytes = TbNV12Width * TbNV12Lines * 3 / 2,
    TbNV12Frames = 30, TbNV12Clips = 2, TbNV12Limit = 128 * 1024
};
_Static_assert(TbNV12Lines <= 255 && TbNV12Lines % 2 == 0 && TbNV12Width % 2 == 0,
               "One-byte row counts and whole chroma pairs required");

static struct {
    uint8_t bytes[TbNV12Limit];
    uint32_t offset[TbNV12Clips * TbNV12Frames * TbNV12Bands + 1];
    uint32_t crc[TbNV12Clips * TbNV12Frames * TbNV12Bands];
    unsigned frames;
} tb_nv12_archive;

// Each plane is independent. A group begins with its row repeat count.
// A run is a little-endian 16-bit sample count and one Y byte or U,V pair.
static bool tb_nv12_encode(const AVFrame *image, unsigned band, bool chroma,
                           uint32_t *pos, uLong *crc) {
    const unsigned unit = chroma ? 2 : 1, lines = TbNV12Lines / unit;
    uint8_t uv[TbNV12Width];
    uint32_t group = 0;
    for (unsigned y = 0; y < lines; ++y) {
        unsigned row = band*lines + y;
        const uint8_t *p;
        bool repeat;
        if (chroma) {
            const uint8_t *u = image->data[1] + row*image->linesize[1];
            const uint8_t *v = image->data[2] + row*image->linesize[2];
            for (unsigned x = 0; x < TbNV12Width/2; ++x) {
                uv[2*x] = u[x];
                uv[2*x+1] = v[x];
            }
            p = uv;
            repeat = y && !memcmp(u, u-image->linesize[1], TbNV12Width/2) &&
                          !memcmp(v, v-image->linesize[2], TbNV12Width/2);
        } else {
            p = image->data[0] + row*image->linesize[0];
            repeat = y && !memcmp(p, p-image->linesize[0], TbNV12Width);
        }
        *crc = crc32(*crc, p, TbNV12Width);
        if (repeat) {
            ++tb_nv12_archive.bytes[group];
            continue;
        }
        if (*pos >= TbNV12Limit) return false;
        group = (*pos)++;
        tb_nv12_archive.bytes[group] = 1;
        for (unsigned x = 0; x < TbNV12Width;) {
            if (TbNV12Limit - *pos < 2 + unit) return false;
            unsigned start = x;
            x += unit;
            // A match at distance unit extends the repeated sample over
            // the entire block. Both reads stay inside the active row.
            while (x + 16 <= TbNV12Width && !memcmp(p+x-unit, p+x, 16)) x += 16;
            while (x < TbNV12Width && p[x] == p[start] &&
                   (!chroma || p[x+1] == p[start+1])) x += unit;
            unsigned samples = (x-start)/unit;
            uint8_t *dst = tb_nv12_archive.bytes + *pos;
            dst[0] = (uint8_t)samples;
            dst[1] = (uint8_t)(samples >> 8);
            dst[2] = p[start];
            if (chroma) dst[3] = p[start+1];
            *pos += 2 + unit;
        }
    }
    return true;
}

// The caller already verified the complete source frame. Commit all four
// stripe boundaries and checksums together only after both planes fit.
static bool tb_nv12_save(unsigned clip, unsigned frame, const AVFrame *image) {
    if (clip >= TbNV12Clips || frame >= TbNV12Frames || !image ||
        clip*TbNV12Frames + frame != tb_nv12_archive.frames || image->pts != frame ||
        image->width != TbNV12Width || image->height != TbNV12Height ||
        image->format != AV_PIX_FMT_YUV420P || image->decode_error_flags ||
        (image->flags & AV_FRAME_FLAG_CORRUPT)) return false;
    for (unsigned p = 0; p < 3; ++p)
        if (!image->data[p] || image->linesize[p] < (p ? TbNV12Width/2 : TbNV12Width) ||
            image->linesize[p] > 16384) return false;

    unsigned first = tb_nv12_archive.frames*TbNV12Bands;
    uint32_t start = tb_nv12_archive.offset[first], pos = start;
    if (start > TbNV12Limit) return false;
    uint32_t ends[TbNV12Bands], sums[TbNV12Bands];
    for (unsigned band = 0; band < TbNV12Bands; ++band) {
        uLong crc = 0;
        if (!tb_nv12_encode(image, band, false, &pos, &crc) ||
            !tb_nv12_encode(image, band, true, &pos, &crc)) {
            memset(tb_nv12_archive.bytes+start, 0, pos-start);
            return false;
        }
        ends[band] = pos;
        sums[band] = (uint32_t)crc;
    }
    memcpy(tb_nv12_archive.offset+first+1, ends, sizeof ends);
    memcpy(tb_nv12_archive.crc+first, sums, sizeof sums);
    ++tb_nv12_archive.frames;
    return true;
}

static unsigned tb_nv12_bytes(unsigned clip) {
    if (clip >= TbNV12Clips || tb_nv12_archive.frames <= clip*TbNV12Frames) return 0;
    unsigned first = clip*TbNV12Frames;
    unsigned count = tb_nv12_archive.frames - first;
    if (count > TbNV12Frames) count = TbNV12Frames;
    uint32_t a = tb_nv12_archive.offset[first*TbNV12Bands];
    uint32_t b = tb_nv12_archive.offset[(first+count)*TbNV12Bands];
    return a < b && b <= TbNV12Limit ? b-a : 0;
}

static bool tb_nv12_decode(uint32_t *pos, uint32_t end, uint8_t *out, bool chroma) {
    const unsigned unit = chroma ? 2 : 1, lines = TbNV12Lines / unit;
    for (unsigned y = 0; y < lines;) {
        if (*pos >= end) return false;
        unsigned repeat = tb_nv12_archive.bytes[(*pos)++];
        if (!repeat || repeat > lines-y) return false;
        uint8_t *row = out + y*TbNV12Width;
        for (unsigned x = 0; x < TbNV12Width;) {
            if (end - *pos < 2 + unit) return false;
            const uint8_t *src = tb_nv12_archive.bytes + *pos;
            unsigned samples = src[0] | ((unsigned)src[1] << 8);
            if (!samples || samples > (TbNV12Width-x)/unit) return false;
            if (chroma) {
                for (unsigned i = 0; i < samples; ++i) {
                    row[x+2*i] = src[2];
                    row[x+2*i+1] = src[3];
                }
            } else memset(row+x, src[2], samples);
            *pos += 2 + unit;
            x += samples*unit;
        }
        for (unsigned n = 1; n < repeat; ++n) memcpy(row+n*TbNV12Width, row, TbNV12Width);
        y += repeat;
    }
    return true;
}

// On success the output contains 180 Y rows followed by 90 interleaved UV
// rows, each exactly 1280 bytes. Never use a failed or incomplete restore.
static bool tb_nv12_stripe(unsigned clip, unsigned frame, unsigned stripe, uint8_t *out, size_t capacity) {
    if (!out || capacity < TbNV12StripeBytes || clip >= TbNV12Clips || frame >= TbNV12Frames ||
        stripe >= TbNV12Bands || clip*TbNV12Frames + frame >= tb_nv12_archive.frames) return false;
    unsigned index = (clip*TbNV12Frames + frame)*TbNV12Bands + stripe;
    uint32_t pos = tb_nv12_archive.offset[index], end = tb_nv12_archive.offset[index+1];
    if (pos >= end || end > TbNV12Limit) return false;
    if (!tb_nv12_decode(&pos, end, out, false) ||
        !tb_nv12_decode(&pos, end, out+TbNV12Width*TbNV12Lines, true) ||
        pos != end || crc32(0, out, TbNV12StripeBytes) != tb_nv12_archive.crc[index]) {
        memset(out, 0, TbNV12StripeBytes);
        return false;
    }
    return true;
}
#endif
