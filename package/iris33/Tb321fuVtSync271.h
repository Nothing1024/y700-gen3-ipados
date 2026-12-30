// SPDX-License-Identifier: BSD-2-Clause-Patent
// Private to the fixed, muted experiment. Never reissue a flush or retain a descriptor.
#pragma once
#if !defined(TB321FU_VT_SYNC271) || TB321FU_VT_SYNC271 != 1 || defined(TB321FU_VT_FIXTURE) || defined(TB321FU_VT_SEQUENCE)
#error "The four-site observation requires its own build without a pixel fixture"
#endif
namespace tb_sync271 {
enum Site : unsigned { Input, Pool, Mapped, Sent };
enum Result : unsigned { Ok, Error, Absent };
void note(Site site, Result result);

#if defined(TB321FU_VT_FORMAT305)
#if TB321FU_VT_FORMAT305 != 1
#error "Format observation is opt-in only"
#endif
// Zero-initialized or detached slots must never imply a video-range image.
enum Pixel305 : uint8_t { Other305, Video305, Full305 };
void noteFormat305(Site site, Pixel305 format);
#endif

// VtHost checks the descriptor only. Preserve the original zero-length behavior.
inline Result flush(IOMemoryDescriptor *memory, uint64_t length) {
    if (!memory) return Absent;
    return memory->performOperation(kIOMemoryIncoherentIOFlush, 0, length) == 0 ? Ok : Error;
}

// IrisMedia checks both the length and descriptor. The return value is diagnostic
// only, including when the subsequent queue operation itself fails.
inline void media(IOMemoryDescriptor *memory, uint64_t length, bool encoder, Site site) {
    const Result result = length ? flush(memory, length) : Absent;
    if (!encoder) note(site, result);
}
} // namespace tb_sync271
