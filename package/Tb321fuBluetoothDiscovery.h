// SPDX-License-Identifier: BSD-2-Clause-Patent
// Discovery metadata only. TX runs on the GENI worker, RX under bt_sk_lock after
// the provider advances its ring. Neither path copies addresses, AD data or ACLs.
#pragma once

#include <stdint.h>
#include <stddef.h>

struct Tb321fuBluetoothDiscovery {
    enum Field : unsigned {
        Inquiry, Cancel, WriteScan, LastScanMode, LeOn, LeOff, ExtOn, ExtOff,
        InquiryDone, Result02, Result22, Result2f, LeConn, LeOther, ExtConn, ExtOther,
        Errors, LastError, Malformed, DroppedBytes, Count
    };
    enum Receipt : unsigned {
        ExtScanEnableOK, LeScanEnableOK, RxSlotsReclaimed, RxSlotsAdvanced, ReceiptCount
    };
    struct Stream {
        uint8_t type, have, need, header[4];
        unsigned length, pos;
        unsigned opcode;
        uint8_t status, subevent, expected, seen, connectable;
        unsigned next;
    };
    Stream tx, rx;
    uint32_t counts[Count];
    uint32_t receipts[ReceiptCount];
    uint32_t adverts, rejected; // Existing report fields. RX owner only.

#if defined(TB321FU_IPADOS27) && defined(TB321FU_BT_FIRST_TICKS)
    // One writer per field: UART worker for TX, RX under bt_sk_lock.
    // An event before the sampler arms is remembered without a clock read.
    enum First : unsigned { FirstRx, FirstExtTx, FirstExtOK, FirstCount };
    uint64_t firstTicks[FirstCount];
    uint64_t firstExtAccept;
    uint64_t batchCommit;  // Transport lock, single current FIFO batch.
    uint64_t workerCommit; // Copied before notify, invalidated on slot drop.
    uint64_t firstExtCommit;
    uint32_t clockArmed; // 0 off, 1 BTT1, 2 BTT2, 3 with batch timing.
    static uint64_t firstClock();
    void markStamp(uint64_t *slot, unsigned minMode) {
        if (__atomic_load_n(slot, __ATOMIC_RELAXED)) return;
        const unsigned mode = __atomic_load_n(&clockArmed, __ATOMIC_ACQUIRE);
        const uint64_t tick = mode >= minMode ? firstClock() : UINT64_MAX;
        if (slot == &firstExtAccept && mode == 3) {
            // Final byte of the first accepted command only. Never retry
            // attribution on a later command if the original batch was mixed.
            const uint64_t batch = __atomic_load_n(&workerCommit, __ATOMIC_ACQUIRE);
            const uint64_t result = batch && batch <= tick ? batch : UINT64_MAX - 1;
            __atomic_store_n(&firstExtCommit, result, __ATOMIC_RELEASE);
        }
        __atomic_store_n(slot, tick, __ATOMIC_RELEASE);
    }
    void markFirst(First key) { markStamp(&firstTicks[key], 1); }
    void snapshotFirst(uint64_t out[FirstCount]) const {
        // Observe completion before RX. No request/response pairing implied.
        for (unsigned i = FirstCount; i; --i)
            out[i - 1] = __atomic_load_n(&firstTicks[i - 1], __ATOMIC_ACQUIRE);
    }
#endif

    void snapshot(uint32_t out[Count]) const {
        for (unsigned i = 0; i < Count; ++i)
            out[i] = __atomic_load_n(&counts[i], __ATOMIC_RELAXED);
    }
    void add(Field field, unsigned n = 1) {
#if defined(TB321FU_IPADOS27) && defined(TB321FU_BT_FIRST_TICKS)
        if (n && (field == ExtOn || field == ExtOff)) markFirst(FirstExtTx);
#endif
        if (n) __atomic_add_fetch(&counts[field], n, __ATOMIC_RELAXED);
    }
    void snapshotReceipts(uint32_t out[ReceiptCount]) const {
        for (unsigned i = 0; i < ReceiptCount; ++i)
            out[i] = __atomic_load_n(&receipts[i], __ATOMIC_RELAXED);
    }
    void addReceipt(Receipt field, unsigned n = 1) {
#if defined(TB321FU_IPADOS27) && defined(TB321FU_BT_FIRST_TICKS)
        if (n && field == ExtScanEnableOK) markFirst(FirstExtOK);
#endif
        if (n) __atomic_add_fetch(&receipts[field], n, __ATOMIC_RELAXED);
    }
    void discard(unsigned n) {
        add(DroppedBytes, n);
        rx = {};
    }
    void slots(const uint8_t *fifo, uint32_t capacity, uint32_t head, uint32_t n) {
        if (head >= capacity || n > capacity) { add(Malformed); return; }
#if defined(TB321FU_IPADOS27) && defined(TB321FU_BT_FIRST_TICKS)
        // Already advanced by the provider. A first slot may be a fragment.
        if (n) markFirst(FirstRx);
#endif
        const uint32_t first = n < capacity - head ? n : capacity - head;
        feed(rx, fifo + head, first);
        if (first < n) feed(rx, fifo, n - first);
    }

    void command(const Stream &s) {
        switch (s.opcode) {
        case 0x0401: add(s.length == 5 ? Inquiry : Malformed); break;
        case 0x0402: add(s.length == 0 ? Cancel : Malformed); break;
        case 0x0c1a:
            if (s.length != 1 || s.status > 3) { add(Malformed); break; }
            __atomic_store_n(&counts[LastScanMode], s.status, __ATOMIC_RELAXED);
            add(WriteScan);
            break;
        case 0x200c:
        case 0x2042: {
            const bool ext = s.opcode == 0x2042;
            if (s.length != (ext ? 6u : 2u) || s.status > 1) { add(Malformed); break; }
            add(ext ? (s.status ? ExtOn : ExtOff) : (s.status ? LeOn : LeOff));
            break;
        }
        }
    }

    void error(unsigned opcode, unsigned status) {
        if (!status) return;
        switch (opcode) {
        case 0x0401: case 0x0402: case 0x0c1a:
        case 0x200b: case 0x200c: case 0x2041: case 0x2042:
            __atomic_store_n(&counts[LastError], (opcode << 8) | status, __ATOMIC_RELAXED);
            add(Errors);
            break;
        }
    }

    void event(const Stream &s) {
        const unsigned code = s.header[0];
        switch (code) {
        case 0x01:
            if (s.length != 1) { add(Malformed); break; }
            add(InquiryDone);
            error(0x0401, s.status);
            break;
        case 0x02: case 0x22: case 0x2f:
            if (!s.expected || (code == 0x2f ? s.length != 255 || s.expected != 1
                                             : s.length != 1u + 14u * s.expected)) {
                add(Malformed);
                break;
            }
            add(code == 0x02 ? Result02 : code == 0x22 ? Result22 : Result2f, s.expected);
            break;
        case 0x0e: case 0x0f:
            if (s.length >= 4 && s.status) {
                ++rejected;
                error(s.opcode, s.status);
            } else if (code == 0x0e && s.length == 4) {
                // Enable and disable share one opcode. Command Status (0x0f)
                // is not the completion, even if its status is zero.
                if (s.opcode == 0x2042) addReceipt(ExtScanEnableOK);
                if (s.opcode == 0x200c) addReceipt(LeScanEnableOK);
            }
            break;
        case 0x3e:
            if (s.subevent != 2 && s.subevent != 13) break;
            // A short or inconsistent final record invalidates the whole event.
            if (!s.expected || s.seen != s.expected || s.next != s.length) {
                add(Malformed);
                break;
            }
            ++adverts;
            add(s.subevent == 2 ? LeConn : ExtConn, s.connectable);
            add(s.subevent == 2 ? LeOther : ExtOther, s.seen - s.connectable);
            break;
        }
    }

    static void consumeEvent(Stream &s, uint8_t b) {
        const unsigned pos = s.pos;
        switch (s.header[0]) {
        case 0x01: if (!pos) s.status = b; break;
        case 0x02: case 0x22: case 0x2f: if (!pos) s.expected = b; break;
        case 0x0e: case 0x0f: {
            const bool complete = s.header[0] == 0x0e;
            const unsigned lo = complete ? 1u : 2u;
            if (pos == lo) s.opcode = b;
            if (pos == lo + 1) s.opcode |= unsigned(b) << 8;
            if (pos == (complete ? 3u : 0u)) s.status = b;
            break;
        }
        case 0x3e:
            if (pos == 0) s.subevent = b;
            else if (pos == 1) { s.expected = b; s.next = 2; }
            else if (s.subevent == 2 || s.subevent == 13) {
                // Legacy record: 9-byte prefix, data, RSSI. Extended: 24-byte
                // prefix, data. The advertised count can exceed one per event.
                const bool ext = s.subevent == 13;
                if (pos == s.next) {
                    ++s.seen;
                    if (ext ? (b & 1u) != 0 : b <= 1u) ++s.connectable;
                }
                if (pos == s.next + (ext ? 23u : 8u)) s.next += (ext ? 24u : 10u) + b;
            }
            break;
        }
    }

    // Frames can span UART writes, RX slots and FIFO wrap. ACL/SCO/ISO payloads
    // are skipped in bulk even when they contain byte patterns resembling H4.
    void feed(Stream &s, const uint8_t *p, size_t n) {
        while (n) {
            if (!s.type) {
                uint8_t t = *p++; --n;
                if (&s == &tx && (t == 0xfc || t == 0xfd || t == 0xfe)) continue; // IBS
                if (!t || t > 5 || (&s == &tx ? t == 4 : t == 1)) {
                    add(Malformed);
                    return;
                }
                s.type = t;
                s.need = t == 4 ? 2 : (t == 1 || t == 3) ? 3 : 4;
            }
            if (s.have < s.need) {
                while (n && s.have < s.need) { s.header[s.have++] = *p++; --n; }
                if (s.have < s.need) return;
                s.length = s.header[s.need - 1];
                if (s.need == 4)
                    s.length = (s.header[2] | unsigned(s.header[3]) << 8) &
                               (s.type == 5 ? 0x3fff : 0xffff);
                if (s.type == 1) s.opcode = s.header[0] | unsigned(s.header[1]) << 8;
            }
            const size_t take = n < s.length - s.pos ? n : s.length - s.pos;
            if (s.type == 4) {
                for (size_t i = 0; i < take; ++i, ++s.pos) consumeEvent(s, p[i]);
            } else {
                if (s.type == 1 && !s.pos && take &&
                    (s.opcode == 0x0c1a || s.opcode == 0x200c || s.opcode == 0x2042))
                    s.status = p[0];
                s.pos += take;
            }
            n -= take; p += take;
            if (s.pos != s.length) return;
            if (s.type == 1) command(s);
            if (s.type == 4) event(s);
            s = {};
        }
    }
};
static_assert(Tb321fuBluetoothDiscovery::Count == 20, "Bluetooth discovery snapshot ABI");
static_assert(Tb321fuBluetoothDiscovery::ReceiptCount == 4, "Bluetooth receipt snapshot ABI");
