// SPDX-License-Identifier: BSD-2-Clause-Patent
// Included in the private VtHost namespace for the timed copy-mode experiment.
namespace vtfixture {
struct Run { uint16_t pairs; uint8_t a, b; };
#include "Tb321fuVtFixtureData.h"

constexpr unsigned Width = 1280, Height = 720, Scanlines = 736;
constexpr unsigned VisibleRows = Height + Height / 2;
enum Result : unsigned { Matched, Passed, Mismatch, Invalid };
uint32_t counts[8];
uint32_t claims;  // Bit 0 enables sampling, bits 1 and 2 permanently consume each codec.

void note(unsigned slot, Result result) {
    __atomic_store_n(&counts[(slot - 1) * 4 + result], 1u, __ATOMIC_RELEASE);
}

unsigned codecSlot(uint32_t codec) {
    if (codec == cc("avc1")) return 1;
    return (codec == cc("hvc1") || codec == cc("hev1")) ? 2 : 0;
}

// The previous worker has stopped. Never carry eligibility across a resume,
// a new dsta, or a second decoder instance with the same codec and size.
void start(Session *s, const ImageDescription &d, bool fresh) {
    s->fixture = {};
    if (!fresh || s->encoder || d.width != Width || d.height != Height ||
        !(__atomic_load_n(&claims, __ATOMIC_ACQUIRE) & 1u) || directMode() != 2) return;
    const unsigned slot = codecSlot(d.codec);
    if (!slot || (__atomic_fetch_or(&claims, 1u << slot, __ATOMIC_RELAXED) & (1u << slot))) return;
    if (codecSlot(s->codec) == slot && !s->tenBit) s->fixture.slot = slot;
#if TB321FU_VT_SEQUENCE
    if (s->fixture.slot && (__atomic_load_n(&claims, __ATOMIC_ACQUIRE) & 8u)) {
        s->fixture.seq.enabled = true;
        s->fixture.seq.stopped = s->eventHead != s->eventTail || s->inputHead != s->inputTail ||
                                 s->statIn || s->outstandingCount;
        s->fixture.tried = true; // Disjoint from the one-picture experiment.
    }
#endif
}

// Under the existing session lock. A malformed or second dfrm before the
// output arrives disqualifies the test, even if it reuses the frame ID.
void request(Session *s, bool valid, int64_t frame) {
    if (!s->fixture.slot) return;
    if (!s->fixture.requests && valid) {
        s->fixture.frame = frame;
        s->fixture.requests = 1;
    } else {
        s->fixture.requests = 2;
    }
}

unsigned take(Session *s, const Session::Input &input) {
    if (!s->fixture.slot || s->fixture.tried) return 0;
    s->fixture.tried = true;
    return s->fixture.requests == 1 && s->fixture.frame == input.frame &&
           s->statIn == 1 && !s->direct ? s->fixture.slot : 0;
}

// Match exactly what goes into QBUF, including all parameter sets and start
// codes. The bitstream and capture buffers must both be kernel allocations.
bool owned(const Mapped &m, uint32_t used) {
    return m.buffer && !m.memory && m.bytes && used && used <= m.length &&
           m.length <= m.buffer->getLength() && m.bytes == m.buffer->getBytesNoCopy() &&
           m.length <= ~uintptr_t(0) - uintptr_t(m.bytes);
}

bool matches(unsigned slot, const Mapped &out, const Session::Input &input, uint32_t used) {
    if (!slot || input.size != used || used > input.capacity || !owned(out, used)) return false;
    if (slot == 1) return used == sizeof annex264 && !memcmp(out.bytes, annex264, sizeof annex264);
    return slot == 2 && used == sizeof annex265 && !memcmp(out.bytes, annex265, sizeof annex265);
}

// Called with the session lock after a successful bitstream QBUF.
void sent(Session *s) {
    note(s->fixture.slot, Matched);
    s->fixture.pending = true;
}

// Consume the first returned picture once. A second request or unrelated
// response can never make the test follow a later picture.
bool consume(Session *s, const Event &e) {
    if (!s->fixture.pending || e.kind != MediaEvtDqbuf || e.type != TypeCaptureMplane) return false;
    s->fixture.pending = false;
    if (s->fixture.requests != 1 || s->fixture.frame != e.sec || (e.flags & BufFlagError)) {
        note(s->fixture.slot, Invalid);
        return false;
    }
    return true;
}

template <size_t N>
Result compare(const uint8_t *bytes, const uint16_t (&rows)[VisibleRows], const Run (&runs)[N]) {
    unsigned diff = 0;
    for (unsigned y = 0; y < VisibleRows; ++y) {
        const unsigned line = y < Height ? y : Scanlines + y - Height;
        const uint8_t *p = bytes + line * Width;
        unsigned r = rows[y], x = 0;
        while (x < Width) {
            if (r >= N) return Invalid;
            const Run run = runs[r++];
            if (!run.pairs || run.pairs > (Width - x) / 2) return Invalid;
            for (unsigned i = 0; i < run.pairs; ++i) {
                diff |= p[x++] ^ run.a;
                diff |= p[x++] ^ run.b;
            }
        }
    }
    return diff ? Mismatch : Passed;
}

// Worker only, before Dbuf and before the slot is requeued. This fixture
// accepts only the exact linear Iris NV12 layout for the two pinned inputs.
const uint8_t *capture(Session *s, const Event &e) {
    constexpr uint32_t required = Width * (Scanlines + Height / 2);
    if (!s->fixture.slot || s->direct || directMode() != 2 || s->encoder || s->tenBit ||
        s->fixture.slot != codecSlot(s->codec) || !s->fixture.nv12 || s->captureP010 ||
        s->width != Width || s->height != Height || s->captureWidth != Width ||
        s->captureStride != Width || s->captureHeight != Scanlines ||
        e.index >= s->captureCount || e.index >= MaxCaptureBuffers || e.bytesused < required)
        return nullptr;
    const Mapped &m = s->capture[e.index];
    if (!m.queued || e.fixtureLength != m.length || e.fixtureBuffer != uintptr_t(m.bytes) ||
        !owned(m, e.bytesused)) return nullptr;
    if (m.buffer->performOperation(kIOMemoryIncoherentIOFlush, 0, e.bytesused) != kIOReturnSuccess)
        return nullptr;
    return m.bytes;
}

Result check(Session *s, const Event &e) {
    const uint8_t *bytes = capture(s, e);
    if (!bytes) return Invalid;
    return s->fixture.slot == 1 ? compare(bytes, rows264, runs264)
                                : compare(bytes, rows265, runs265);
}

#if TB321FU_VT_SEQUENCE
namespace sequence {
constexpr unsigned Limit = 30;
uint32_t totals[8];

void add(Session *s, Result result, unsigned n = 1) {
    __atomic_fetch_add(&totals[(s->fixture.slot - 1) * 4 + result], n, __ATOMIC_RELEASE);
}

// Under the session lock. Never resynchronize on a later IDR, frame or reply.
// A picture already taken by this worker is counted separately in complete().
void stop(Session *s) {
    auto &q = s->fixture.seq;
    if (q.stopped || !q.enabled) return;
    q.stopped = true;
    if (q.sent > q.taken) add(s, Invalid, q.sent - q.taken);
}

struct Unit { const uint8_t *data; unsigned size, prefix; };

Unit unit(unsigned slot, unsigned i) {
    if (!slot || slot > 2 || i >= Limit) return {};
    const uint16_t *offsets = slot == 1 ? inputs264 : inputs265;
    const unsigned start = offsets[i], end = offsets[i + 1];
    const unsigned prefix = i ? 0 : slot == 1 ? prefix264 : prefix265;
    if (end > (slot == 1 ? sizeof stream264 : sizeof stream265) || start >= end ||
        end - start <= prefix + 4) return {};
    return {(slot == 1 ? stream264 : stream265) + start, end - start, prefix};
}

// Reject a second frame ID or sample, even if VtWire's first-match parser
// could decode one of them. Other atoms (e.g. timestamps) must be well formed.
bool uniqueAtom(const uint8_t *p, unsigned length, uint32_t type, Atom &one) {
    const uint8_t *end = p + length;
    Atom a;
    bool seen = false;
    while (next(p, end, a)) {
        if (a.type != type) continue;
        if (seen) return false;
        one = a;
        seen = true;
    }
    return seen && p == end;
}

bool sample(const Session *s, const uint8_t *m, uint32_t n, uint64_t request, Atom &data) {
    Header h;
    if (!header(m, n, h) || h.type != cc("dfrm") || h.request != request ||
        memcmp(h.uuid, s->uuid, sizeof h.uuid)) return false;
    const uint8_t *p = m + HeaderBytes, *end = m + n;
    Atom a, sbuf;
    bool frame = false, buffer = false;
    while (next(p, end, a)) {
        if (a.type != cc("para") || a.size < 8) return false;
        const uint32_t key = be32(a.body);
        if (key == cc(",frm")) {
            if (frame || a.size != 16 || be32(a.body + 4) != cc("=s64")) return false;
            frame = true;
        } else if (key == cc(",sbf")) {
            if (buffer || be32(a.body + 4) != cc("=sbf") ||
                !uniqueAtom(a.body + 8, a.size - 8, cc("sbuf"), sbuf) ||
                !uniqueAtom(sbuf.body, sbuf.size, cc("sdat"), data)) return false;
            buffer = true;
        }
    }
    return frame && buffer && p == end;
}

// Only the pinned AVC MP4 also carries SPS/PPS in its first sample.
// The system can remove them during demux. The VtHost avcC/hvcC prefix
// must independently match, and the full queued Annex B is checked again.
bool exactSample(Session *s, unsigned i, const Atom &data) {
    const Unit au = unit(s->fixture.slot, i);
    if (!au.data || s->nalLength != 4 || s->parametersSent != (i != 0)) return false;
    if (!i && (!s->parameterSets || s->parameterSetsSize != au.prefix ||
               s->parameterSetsCapacity < au.prefix || memcmp(s->parameterSets, au.data, au.prefix))) return false;
    const bool inband = !i && s->fixture.slot == 1 && data.size == au.size;
    const unsigned omit = inband ? 0 : au.prefix;
    if (data.size != au.size - omit) return false;
    unsigned offset = 0, count = 0;
    while (offset < data.size) {
        if (data.size - offset < 5 || be32(au.data + omit + offset) != 1) return false;
        const unsigned length = be32(data.body + offset);
        offset += 4;
        if (!length || length > data.size - offset ||
            memcmp(data.body + offset, au.data + omit + offset, length)) return false;
        offset += length;
        ++count;
    }
    if (count != (inband ? 3u : 1u)) return false;
    if (!i) s->fixture.seq.inband = inband;
    return true;
}

// Dfrms can be queued ahead of CAPTURE. Retain only unique IDs of fully
// recognized samples, for this one session, including IDs already consumed.
void request(Session *s, const uint8_t *m, uint32_t n, uint64_t request, bool valid, int64_t frame) {
    auto &q = s->fixture.seq;
    if (!q.enabled || q.stopped) return;
    Atom data;
    const unsigned i = q.requested;
    if (!valid || i >= Limit || s->statIn != i || s->resync || s->idleClosed || s->evict ||
        s->direct || !sample(s, m, n, request, data) || !exactSample(s, i, data)) return stop(s);
    for (unsigned k = 0; k < i; ++k)
        if (q.frame[k] == frame || q.request[k] == request) return stop(s);
    q.frame[i] = frame;
    q.request[i] = request;
    ++q.requested;
}

// Only the decoder worker advances sent and taken. One-based tickets reserve
// zero for ineligible work. All shared state transitions use the session lock.
unsigned take(Session *s, const Session::Input &input) {
    auto &q = s->fixture.seq;
    if (!q.enabled || q.stopped) return 0;
    if (q.sent >= q.requested || q.sent >= Limit || q.frame[q.sent] != input.frame ||
        s->direct || s->resync || s->idleClosed || s->evict || s->statIn <= q.sent) {
        stop(s);
        return 0;
    }
    return q.sent + 1;
}

bool matches(Session *s, unsigned ticket, const Mapped &out, const Session::Input &input, uint32_t used) {
    if (!ticket || ticket > Limit || input.size != used || used > input.capacity || !owned(out, used)) return false;
    const Unit au = unit(s->fixture.slot, ticket - 1);
    if (!au.data) return false;
    const unsigned extra = ticket == 1 && s->fixture.seq.inband ? au.prefix : 0;
    return used == au.size + extra && (!extra || !memcmp(out.bytes, au.data, extra)) &&
           !memcmp(out.bytes + extra, au.data, au.size);
}

void queued(Session *s, unsigned ticket, bool ok) {
    auto &q = s->fixture.seq;
    if (!ticket || q.stopped) return;
    if (!ok || ticket != q.sent + 1 || ticket > q.requested || ticket > Limit) return stop(s);
    ++q.sent;
    add(s, Matched);
}

unsigned consume(Session *s, const Event &e) {
    auto &q = s->fixture.seq;
    if (!q.enabled || q.stopped) return 0;
    if (e.kind == MediaEvtError || (e.kind == MediaEvtEvent && e.type == EventSourceChange && s->captureStreaming) ||
        (e.kind == MediaEvtDqbuf && (e.flags & BufFlagError))) {
        stop(s);
        return 0;
    }
    if (e.kind != MediaEvtDqbuf || e.type != TypeCaptureMplane) return 0;
    // The two pinned streams contain no B frames. Require exact order as
    // well as the full 64-bit VPU timestamp and a unique outstanding dfrm.
    if (q.taken >= q.sent || q.taken >= Limit || q.frame[q.taken] != e.sec ||
        s->outstandingCount > Limit || s->resync || s->idleClosed || s->evict) {
        stop(s);
        return 0;
    }
    unsigned found = 0;
    for (unsigned i = 0; i < s->outstandingCount; ++i) found += s->outstanding[i] == e.sec;
    if (found != 1) {
        stop(s);
        return 0;
    }
    return ++q.taken;
}

template <size_t B, size_t N>
Result compare(const uint8_t *bytes, unsigned i, const uint16_t (&pictures)[Limit + 1],
               const Block (&blocks)[B], const Run (&pairs)[N]) {
    if (i >= Limit || pictures[i] >= pictures[i + 1] || pictures[i + 1] > B) return Invalid;
    unsigned y = 0, diff = 0;
    for (unsigned j = pictures[i]; j < pictures[i + 1]; ++j) {
        const Block block = blocks[j];
        if (!block.rows || block.rows > VisibleRows - y) return Invalid;
        for (unsigned l = 0; l < block.rows; ++l, ++y) {
            const unsigned line = y < Height ? y : Scanlines + y - Height;
            const uint8_t *p = bytes + line * Width;
            unsigned r = block.run, x = 0;
            while (x < Width) {
                if (r >= N) return Invalid;
                const Run run = pairs[r++];
                if (!run.pairs || run.pairs > (Width - x) / 2) return Invalid;
                for (unsigned k = 0; k < run.pairs; ++k) {
                    diff |= p[x++] ^ run.a;
                    diff |= p[x++] ^ run.b;
                }
            }
        }
    }
    return y != VisibleRows ? Invalid : diff ? Mismatch : Passed;
}

// The worker owns this exact CAPTURE slot until emitFrame and requeue.
// Do not hold the session lock across cache maintenance or byte comparison.
void complete(Session *s, const Event &e, unsigned ticket) {
    if (!ticket || ticket > Limit) return;
    const uint8_t *bytes = capture(s, e);
    const Result result = !bytes ? Invalid : s->fixture.slot == 1
        ? compare(bytes, ticket - 1, pictures264, blocks264, pairs264)
        : compare(bytes, ticket - 1, pictures265, blocks265, pairs265);
    add(s, result);
    if (result == Invalid) {
        IOLockLock(s->lock);
        stop(s);
        IOLockUnlock(s->lock);
    }
}
} // namespace sequence
#endif
} // namespace vtfixture
