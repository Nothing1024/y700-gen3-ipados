// SPDX-License-Identifier: BSD-2-Clause-Patent
// Compile the diagnostic and the original lab gate against in-memory stubs.
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <thread>
#include <utility>

static int timer = 95;
static bool mixed, snapshot, wantWrite;
static unsigned checks, copies;
static bool PE_parse_boot_argn(const char *name, void *out, int n) {
    const std::pair<const char *, int> values[] = {
        {"tb-hc143", 1}, {"tb-live", 1}, {"tb-g2", 2}, {"tb-fb", 3}, {"autoreset", timer},
        {"audio", 0}, {"adsp", 2}, {"battery", 1}, {"tb321fu-iris33", 1}, {"vt-paravirt", 1},
    };
    assert(n == sizeof(int));
    for (auto p : values) if (!strcmp(p.first, name)) { memcpy(out, &p.second, n); return true; }
    return mixed && !strcmp(name, "vt-direct");
}
static bool tb321fu_ipados27_snapshot(uint32_t out[192]) {
    ++checks;
    out[0] = 1;
    return snapshot;
}
struct IOMemoryDescriptor {
    unsigned calls = 0;
    uint64_t last = 0;
    int rc = 0;
    int performOperation(unsigned op, uint64_t offset, uint64_t length) {
        assert(op == 4 && !offset);
        ++calls;
        last = length;
        return rc;
    }
};
constexpr unsigned kIOMemoryIncoherentIOFlush = 4;
struct sysctl_oid {};
struct Request { const void *newptr; };
static uint32_t words[12];
static int capture(Request *req, const uint32_t *src, size_t bytes) {
    assert(req && !req->newptr && !wantWrite && bytes == sizeof(words));
    ++copies;
    memcpy(words, src, bytes);
    return 0;
}
#define SYSCTL_HANDLER_ARGS (void *oidp, void *arg1, int arg2, Request *req)
#define SYSCTL_OUT(req, src, bytes) capture(req, src, bytes)
#include "Tb321fuVtSync271.inc"

int main() {
    using namespace tb_sync271;
    Request req{};
    auto read = [&]{return sysctl_tb321fu_vtsync(&tb321fu_vtsync_oid, nullptr, 0, &req);};
    timer = 94;
    assert(!arm());
    note(Sent, Ok);
    assert(read() == ENOENT && !copies);
    timer = 95;
    mixed = true;
    assert(!arm());
    assert(read() == ENOENT && !copies);
    mixed = false;
    assert(arm());
    assert(read() == ENOENT && !copies);
    snapshot = true;
    unsigned prior = checks;
    wantWrite = true;
    req.newptr = &timer;
    assert(read() == EPERM && checks == prior && !copies);
    req.newptr = nullptr;
    wantWrite = false;
    assert(read() == 0 && copies == 1);
    for (auto v : words) assert(!v);

    IOMemoryDescriptor memory;
    // VtHost tests the descriptor alone, including a zero-length call.
    assert(flush(nullptr, 10) == Absent && flush(&memory, 0) == Ok && memory.calls == 1);
    memory.rc = -1;
    assert(flush(&memory, 257) == Error && memory.calls == 2 && memory.last == 257);
    // Media checks length too. Encoders retain the flush and do not increment counters.
    media(&memory, 101, true, Input);
    assert(memory.calls == 3 && memory.last == 101);
    media(&memory, 0, false, Input);
    media(nullptr, 104, false, Mapped);
    assert(memory.calls == 3);
    media(&memory, 205, false, Mapped);
    assert(memory.calls == 4 && memory.last == 205);
    memory.rc = 0;
    media(&memory, 660, false, Input);
    assert(memory.calls == 5 && memory.last == 660);
    note(Pool, Ok);
    note(Sent, Error);
    note(Sent, Absent);
    const uint32_t expected[] = {1,0,1, 1,0,0, 0,1,1, 0,1,1};
    assert(read() == 0 && !memcmp(words, expected, sizeof(words)));
    std::thread workers[4];
    for (auto &t : workers) t = std::thread([]{
        for (unsigned i=0; i<1000; ++i) { note(Input, Ok); note(Sent, Error); }
    });
    for (auto &t : workers) t.join();
    assert(read() == 0 && words[0] == 4001 && words[10] == 4001);
    for (unsigned i=0; i<12; ++i) if (i!=0 && i!=10) assert(words[i] == expected[i]);
    snapshot = false;
    assert(read() == ENOENT && copies == 3);
}
