// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile the actual staged AV1 scanner, queueFrame assembly and replayInputs
// against memory-only stand-ins. No kernel, device or network is accessed.
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <vector>

using Bytes = std::vector<uint8_t>;
static constexpr uint32_t MaxInputs = 4, MaxReplay = 4, MaxReplayBytes = 4096;
struct Session {
    struct Saved { int64_t frame; uint8_t *bytes; uint32_t size; int64_t ptsUs; uint8_t tid; };
    struct Input { int64_t frame; uint8_t *bytes; uint32_t size, allocated; int64_t ptsUs; uint8_t tid; };
    Saved replay[MaxInputs] = {};
    Input inputs[MaxInputs] = {};
    unsigned inputHead = 0, replayCount = 0, nalLength = 0;
    bool parametersSent = false, replayable = false;
    uint32_t replaySize = 0;
    const uint8_t *parameterSets = nullptr;
    uint32_t parameterSetsSize = 0;
};
bool av1Session(const Session *) { return true; }
bool hevcSession(const Session *) { return false; }
bool vp9Session(const Session *) { return false; }
void failed(int, int) { assert(false); }
void *IOMalloc(uint32_t size) { return std::malloc(size); }
void IOFree(void *p, uint32_t) { std::free(p); }
struct Atom { const uint8_t *body; uint32_t size; };
#include "staged.inc"

static void check(Bytes sample, Bytes expected, bool sent = false) {
    const Bytes config{0x0a, 1, 0x31};
    Session s;
    s.parameterSets = config.data();
    s.parameterSetsSize = uint32_t(config.size());
    s.parametersSent = sent;
    Bytes first;
    assert(submit(&s, {sample.data(), uint32_t(sample.size())}, first) == 0);
    assert(first == expected);
    assert(s.parametersSent);
    s.parametersSent = sent;
    assert(s.replayCount == 1 && s.replaySize == sample.size());
    assert(Bytes(s.replay[0].bytes, s.replay[0].bytes + s.replay[0].size) == sample);
    replayInputs(&s);
    assert(s.inputHead == 1 && s.parametersSent);
    const auto &out = s.inputs[0];
    assert(out.allocated == out.size && out.frame == 111 && out.ptsUs == 3);
    assert(Bytes(out.bytes, out.bytes + out.size) == expected);
    IOFree(out.bytes, out.allocated);
    clearReplay(&s);
}

int main() {
    // Existing temporal delimiter must precede configuration OBUs on first input and seek.
    check({0x12, 0, 0x32, 1, 0}, {0x12, 0, 0x0a, 1, 0x31, 0x32, 1, 0});
    check({0x32, 1, 0}, {0x12, 0, 0x0a, 1, 0x31, 0x32, 1, 0});
    // Preserve the original complete delimiter including a multi-byte LEB128 size.
    check({0x12, 0x80, 0, 0x32, 1, 0}, {0x12, 0x80, 0, 0x0a, 1, 0x31, 0x32, 1, 0});
    // In-band sequence header supersedes av1C. No duplicate header or delimiter.
    check({0x12, 0, 0x0a, 1, 4, 0x32, 1, 0}, {0x12, 0, 0x0a, 1, 4, 0x32, 1, 0});
    check({0x0a, 1, 4, 0x32, 1, 0}, {0x12, 0, 0x0a, 1, 4, 0x32, 1, 0});
    // A later frame's header cannot suppress the configuration needed by the first.
    check({0x1a, 1, 0, 0x0a, 1, 4}, {0x12, 0, 0x0a, 1, 0x31, 0x1a, 1, 0, 0x0a, 1, 4});
    check({0x12, 0, 0x32, 1, 0x20}, {0x12, 0, 0x32, 1, 0x20}, true);
    check({0x32, 1, 0x20}, {0x12, 0, 0x32, 1, 0x20}, true);
}
