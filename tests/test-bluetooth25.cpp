// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <algorithm>
#include <cassert>
#include <cerrno>
#include <cstring>
#include <vector>
#include "Tb321fuBluetoothDiscovery.h"

using Discovery = Tb321fuBluetoothDiscovery;
using Bytes = std::vector<uint8_t>;

static Bytes reports(bool ext) {
    Bytes b{4, 0x3e, 0, uint8_t(ext ? 13 : 2), 3};
    for (uint8_t type : {0, 1, 3}) {
        b.push_back(ext ? (type == 3 ? 0 : 0x11) : type);
        b.insert(b.end(), ext ? 22 : 7, 0xfe);
        b.push_back(type);
        b.insert(b.end(), type, 0x04);
        if (!ext) b.push_back(0x88);
    }
    b[2] = b.size() - 3;
    return b;
}

static void replay() {
    const Bytes tx{0xfd, 0xfc, 1, 1, 4, 5, 0x33, 0x8b, 0x9e, 5, 0, 0xfe,
                   1, 2, 4, 0, 1, 0x1a, 0x0c, 1, 3,
                   1, 0x0c, 0x20, 2, 1, 0, 1, 0x0c, 0x20, 2, 0, 0,
                   1, 0x42, 0x20, 6, 0, 1, 0, 0, 0, 0,
                   1, 0x42, 0x20, 6, 1, 1, 0, 0, 0, 0,
                   2, 1, 0, 4, 0, 1, 2, 4, 0};
    Bytes rx{4, 1, 1, 0, 4, 2, 29, 2};
    rx.insert(rx.end(), 28, 0xaa);
    rx.insert(rx.end(), {4, 0x22, 15, 1});
    rx.insert(rx.end(), 14, 0xbb);
    rx.insert(rx.end(), {4, 0x2f, 255, 1});
    rx.insert(rx.end(), 254, 0xcc);
    // Fake inquiry reports inside SCO and ISO audio must be skipped.
    rx.insert(rx.end(), {3, 0, 0, 4, 4, 1, 1, 0, 5, 0, 0, 4, 0xc0, 4, 1, 1, 0});
    rx.insert(rx.end(), {4, 0x0f, 4, 1, 1, 1, 4, 4, 0x0e, 4, 1, 0x42, 0x20, 0x0c,
                         4, 0x0e, 4, 1, 0x03, 0x0c, 0x12});
    // Only full, successful Command Complete events for 0x2042 and 0x200c.
    // Command Status, wrong sizes, parameter commands and fake ACL payloads
    // must not inflate these totals, even when split across callbacks.
    rx.insert(rx.end(), {4, 0x0e, 4, 1, 0x42, 0x20, 0, 4, 0x0e, 4, 1, 0x0c, 0x20, 0,
                         4, 0x0f, 4, 0, 1, 0x42, 0x20, 4, 0x0e, 3, 1, 0x42, 0x20,
                         4, 0x0e, 5, 1, 0x0c, 0x20, 0, 0, 4, 0x0e, 4, 1, 0x41, 0x20, 0,
                         2, 1, 0, 7, 0, 4, 0x0e, 4, 1, 0x42, 0x20, 0});
    for (const auto &b : {reports(false), reports(true)}) rx.insert(rx.end(), b.begin(), b.end());
    for (size_t size = 1; size <= rx.size(); ++size) {
        Discovery d{};
        for (size_t i = 0; i < tx.size(); i += size)
            d.feed(d.tx, tx.data() + i, std::min(size, tx.size() - i));
        for (size_t i = 0; i < rx.size(); i += size)
            d.feed(d.rx, rx.data() + i, std::min(size, rx.size() - i));
        uint32_t out[20]{};
        d.snapshot(out);
        const uint32_t expected[20] = {1,1,1,3,1,1,1,1, 1,2,1,1,2,1,2,1, 2,0x20420c,0,0};
        assert(!memcmp(expected, out, sizeof(out)));
        assert(d.adverts == 2 && d.rejected == 3);
        uint32_t receipts[4]{};
        d.snapshotReceipts(receipts);
        assert(receipts[0] == 1 && receipts[1] == 1 && !receipts[2] && !receipts[3]);
    }
    Discovery d{};
    Bytes bad = reports(true);
    bad[4] = 4;
    d.slots(bad.data(), bad.size(), 0, bad.size());
    bad = reports(false);
    bad[bad.size() - 5] = 0xff; // length runs past the H4 frame
    d.slots(bad.data(), bad.size(), 0, bad.size());
    assert(d.counts[Discovery::Malformed] == 2 && d.adverts == 0);
    Bytes good = reports(false);
    d.slots(good.data(), good.size(), 0, 7);
    d.discard(19);
    d.slots(good.data(), good.size(), 0, good.size());
    assert(d.counts[Discovery::DroppedBytes] == 19 && d.adverts == 1);
}

#ifdef TEST_TRANSPORT
#include "Tb321fuBtProto.h"
#include "drop.inc"
// Exercise the actual staged provider callbacks with bounded slots per sync. A
// failed attach leaves the FIFO intact and a later successful retry counts once.
using kern_nexus_provider_t = int;
using kern_nexus_t = int;
using kern_channel_ring_t = int;
using kern_pbufpool_t = int *;
using kern_channel_slot_t = int *;
using kern_packet_t = uintptr_t;
using kern_buflet_t = uint8_t *;
using errno_t = int;
constexpr unsigned BT_SK_FIFO = 8192;
#define MIN(a,b) ((a) < (b) ? (a) : (b))
static int bt_sk_lock, slotId, advances, slotIds[4], slotsPerSync = 1;
static uint32_t released;
static unsigned bt_sk_kicks_tx, bt_sk_kicks_rx;
static uint8_t packet[4096];
static bool attachFail;
static Discovery &observed = discoveryStats;
static struct {
    int rxring, txring, boot, closing, connected;
    uint32_t rx_head, rx_len, rx_dropped, tx_head, tx_len, spec[3];
    uint8_t rx[BT_SK_FIFO], tx[BT_SK_FIFO];
} bt_sk;
void lck_mtx_lock(int *lock) { assert(!*lock); *lock = 1; }
void lck_mtx_unlock(int *lock) { assert(*lock); *lock = 0; }
void bt_sk_notify(int) { lck_mtx_unlock(&bt_sk_lock); }
void bt_kick() {}
void tb321fu_bt_slot_rx(const uint8_t *f, uint32_t cap, uint32_t start, uint32_t n) {
    assert(bt_sk_lock && advances);
    observed.slots(f, cap, start, n);
}
int *kern_channel_get_next_slot(int, int *prev, void *) {
    int *next = prev ? prev + 1 : slotIds;
    return next < slotIds + slotsPerSync ? next : nullptr;
}
kern_packet_t kern_channel_slot_get_packet(int, int *) { return 1; }
void kern_channel_advance_slot(int, int *) { ++advances; }
uint32_t kern_channel_reclaim(int ring) {
    if (ring != bt_sk.rxring) return 0;
    const uint32_t n = released;
    released = 0;
    return n;
}
int kern_nexus_get_pbufpool(int, void *, int **p) { *p = &slotId; return 0; }
int kern_pbufpool_alloc_nosleep(int *, int, kern_packet_t *ph) { *ph = 1; return 0; }
void kern_pbufpool_free(int *, kern_packet_t) {}
uint8_t *kern_packet_get_next_buflet(kern_packet_t, void *) { return packet; }
uint32_t kern_packet_get_data_length(kern_packet_t) { return 2; }
uint32_t kern_buflet_get_data_offset(uint8_t *) { return 0; }
uint32_t kern_buflet_get_data_limit(uint8_t *) { return sizeof(packet); }
uint8_t *kern_buflet_get_data_address(uint8_t *b) { return b; }
void kern_packet_clear_flow_uuid(kern_packet_t) {}
int kern_buflet_set_data_offset(uint8_t *, int) { return 0; }
int kern_buflet_set_data_length(uint8_t *, uint32_t) { return 0; }
int kern_packet_finalize(kern_packet_t) { return 0; }
int kern_channel_slot_attach_packet(int, int *, kern_packet_t) { return attachFail; }
#include "provider.inc"

// A stale 'active' snapshot can outlive a channel. Exercise the worker's exact
// keep-vs-clear decision with teardown before submission and during shutdown.
static unsigned clears;
static bool reopen;
static void qbt_transport_power_result(bool enabled, int error, const char *, unsigned) {
    assert(!enabled && error == EIO);
    ++clears;
}
static void qbt_shutdown(int) {}
static void stopUart() {
    if (reopen) {
        // Disconnect drops the queue under the lock. Simulate an immediate
        // reconnect with both ring pointers valid again before the worker runs.
        lck_mtx_lock(&bt_sk_lock);
        tb321fu_bt_slot_drop(bt_sk.rx_len);
        bt_sk.rx_len = 0;
        bt_sk.rxring += 10; bt_sk.txring += 10;
        lck_mtx_unlock(&bt_sk_lock);
    }
}
static void fault(bool expectClear, bool retry = true) {
    ipadWorkerGeneration = ipadRxGeneration;
    Tb321fuBtTxGuard txGuard{};
    if (!retry) txGuard.consec_recoveries = TB321FU_BT_TXGUARD_MAX_AUTO;
    bool active = true, ready = true;
    int controller = 1, e = 0;
    uint32_t curMs = 10000;
    struct { int error = -EIO, state = 3; } info;
    struct { void resetController() {} } vscShim;
    clears = 0;
#define SET(k,v) ((void)(v))
#include "recovery.inc"
#undef SET
    assert(!active && !ready && txGuard.recover_pending == retry);
    assert(txGuard.trips == 1 && !tb321fu_bt_txguard_take_hw_err(&txGuard));
    if (!bt_sk.rxring) assert(bt_sk.rx_dropped == 4 && !bt_sk.rx_len);
    assert(clears == unsigned(expectClear));
}
static void recovery() {
    bt_sk = {};
    bt_sk.connected = 1;
    bt_sk.txring = 1;
    fault(true); // no RX ring: the provider returns all four bytes while discarding
    bt_sk.rxring = 2;
    bt_sk.closing = 1;
    fault(true);
    bt_sk.closing = 0; bt_sk.boot = EAGAIN;
    fault(true);
    bt_sk.boot = 0; bt_sk.txring = 0;
    fault(true); // RX accepted all bytes, but the channel is no longer bidirectional
    bt_sk.txring = 1; bt_sk.rx_len = BT_SK_FIFO - 2;
    fault(true); // partial write must not preserve an incomplete H4 frame
    bt_sk.rx_len = 0;
    reopen = true;
    fault(true);
    reopen = false;
    const uint8_t prefix[] = {4, 1, 1, 0};
    assert(!qbt_transport_receive(prefix, sizeof(prefix)) && !bt_sk.rx_len);
    ipadWorkerGeneration = ipadRxGeneration; // next stable worker sample
    assert(qbt_transport_receive(prefix, sizeof(prefix)) == sizeof(prefix));
    fault(false); // keep the FIFO until the asynchronous consumer takes the event
    const uint8_t expected[] = {4, 1, 1, 0, 4, 0x10, 1, 1};
    assert(bt_sk.rx_len == sizeof(expected) && !memcmp(bt_sk.rx, expected, sizeof(expected)));
    fault(true, false); // exhausted recovery budget still tears down
}

static void channel() {
    auto b = reports(true);
    bt_sk.connected = 1;
    assert(qbt_transport_receive(b.data(), b.size()) == b.size()); // no RX ring
    assert(!advances && observed.adverts == 0 && observed.counts[Discovery::DroppedBytes] == b.size());
    bt_sk.rxring = 2; bt_sk.txring = 3;
    ipadWorkerGeneration = ipadRxGeneration;
    bt_sk.spec[0] = 16;
    bt_sk.rx_head = BT_SK_FIFO - 7;
    assert(qbt_transport_receive(b.data(), b.size()) == b.size());
    assert(bt_sk_sync_rx(0, 0, 4, 0) == ENOTCONN); // stale session
    assert(bt_sk_sync_tx(0, 0, 5, 0) == ENOTCONN);
    assert(!bt_sk.tx_len && !advances);
    attachFail = true;
    assert(bt_sk_sync_rx(0, 0, 2, 0) == 0);
    assert(!advances && !observed.adverts && bt_sk.rx_len == b.size());
    uint32_t totals[4]{};
    tb321fu_ipados27_bt_receipts(totals);
    assert(!totals[2] && !totals[3]);
    attachFail = false;
    while (bt_sk.rx_len) {
        assert(!observed.adverts);
        assert(bt_sk_sync_rx(0, 0, 2, 0) == 0);
    }
    assert(observed.adverts == 1 && observed.counts[Discovery::ExtConn] == 2);
    assert(observed.counts[Discovery::ExtOther] == 1 && observed.counts[Discovery::Malformed] == 0);
    assert(!bt_sk_sync_tx(0, 0, 3, 0) && bt_sk.tx_len == 2);
    const uint32_t previous = (b.size() + 15) / 16;
    tb321fu_ipados27_bt_receipts(totals);
    assert(!totals[0] && !totals[1] && !totals[2] && totals[3] == previous);

    // A single RX sync can advance several slots. Reclaim can happen even
    // when no data is posted, or when the next packet fails to attach.
    const uint8_t done[] = {4, 0x0e, 4, 1, 0x42, 0x20, 0, 4, 0x0e, 4, 1, 0x0c, 0x20, 0};
    assert(qbt_transport_receive(done, sizeof(done)) == sizeof(done));
    bt_sk.spec[0] = 4;
    slotsPerSync = 4;
    released = previous;
    attachFail = true;
    assert(!bt_sk_sync_rx(0, 0, 2, 0));
    tb321fu_ipados27_bt_receipts(totals);
    assert(!totals[0] && !totals[1] && totals[2] == previous && totals[3] == previous);
    attachFail = false;
    assert(!bt_sk_sync_rx(0, 0, 2, 0));
    tb321fu_ipados27_bt_receipts(totals);
    assert(totals[0] == 1 && totals[1] == 1 && totals[2] == previous && totals[3] == previous + 4);
    released = 4;
    assert(!bt_sk_sync_rx(0, 0, 2, 0));
    tb321fu_ipados27_bt_receipts(totals);
    assert(totals[0] == 1 && totals[1] == 1 && totals[2] == totals[3] && totals[3] == previous + 4);
}
#endif

int main() {
    replay();
#ifdef TEST_TRANSPORT
    channel();
    recovery();
#endif
}
