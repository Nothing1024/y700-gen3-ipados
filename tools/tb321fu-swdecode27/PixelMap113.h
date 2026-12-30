// SPDX-License-Identifier: BSD-2-Clause-Patent
// One observation after each completed RGBA image or 420v sample, on the decoding thread only.
#pragma once

#if TB_SWDECODE_PIXEL_MAP113 != 1 || TB_SWDECODE_PIXEL_QOS112 != 1
#error "Per-image core observations require the thread observation control"
#endif
__attribute__((used)) static const char pxmap_marker[] = "TB321FU_SW_PIXEL_MAP_113";

_Static_assert(Frames == 30, "The frame map has two fixed halves");
_Static_assert(1124 + 10 + 2 * Frames < SWFinalBytes, "v11 terminal record must fit with its NUL");
_Static_assert(1124 + 10 + 2 * Frames + SWFootMarks * (SWMarkBytes - 1)
               + (SWMarkers - SWFootMarks) * (SWPlainBytes - 1) <= SWStreamBytes,
               "v11 records must fit the original stream limit");

static bool sample113(struct Result *r) {
#if TB_SWDECODE_SAMPLE420_133
    const unsigned n = r->buf_frames;
#else
    const unsigned n = r->rgb_frames;
#endif
    if (!n || n > Frames || n != r->frames || r->frame_cores113[n-1]) return false;
    const int cpu = core112();
    r->frame_cores113[n-1] = cpu >= 0 && cpu < 8 ? (char)('0' + cpu) : '?';
    return true;
}

static int emit113(char *out, size_t room, const struct SWRun112 *run, const struct Result results[2]) {
    char map[2 * Frames + 1];
    for (unsigned i = 0; i < 2; ++i) {
        const struct Result *r = &results[i];
#if TB_SWDECODE_SAMPLE420_133
        if (r->buf_frames > r->frames || r->frames > Frames) return -1;
#else
        if (r->rgb_frames > r->frames || r->frames > Frames) return -1;
#endif
        for (unsigned j = 0; j < Frames; ++j) {
            const char value = r->frame_cores113[j];
#if TB_SWDECODE_SAMPLE420_133
            if (j < r->buf_frames) {
#else
            if (j < r->rgb_frames) {
#endif
                if (value != '?' && (value < '0' || value > '7')) return -1;
            } else if (value) return -1;
            map[i * Frames + j] = value ? value : '.';
        }
    }
    map[2 * Frames] = '\0';
    // Preserve v10's serializer and replace only its closing brace and newline.
    const int n = emit112(out, room, run);
    if (n < 2 || (size_t)n >= room || out[n-2] != '}' || out[n-1] != '\n') return -1;
    const size_t prefix = (size_t)n - 2;
    const int tail = snprintf(out + prefix, room - prefix, ",\"core\":\"%s\"}\n", map);
    if (tail <= 0 || (size_t)tail >= room - prefix) return -1;
    return (int)prefix + tail;
}
