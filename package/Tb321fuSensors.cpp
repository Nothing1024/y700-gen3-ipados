// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU (Lenovo Legion Y700 Gen 3 / kirby / SM8650P) ADSP QRTR & Qualcomm SEE Sensor Hub:
//   1. Owns ADSP GLINK channel "IPCRTR" (4096 B x 8 RX intents for SEE Large Indications)
//      and QMI Service Locator (0x40:0x101) advertising msm/adsp/{sensor_pd,audio_pd,root_pd,charger_pd}.
//   2. Connects to Qualcomm SEE (SNS_CLIENT_SVC = 0x190) over QRTR + Protobuf for:
//      - Sensortek stk3a5x Ambient Light Sensor ("ambient_light") -> feeds Tb321fuAlsHid ->
//        stock macOS 27.3 AppleHIDALSService (AppleUSBALSService) -> corebrightnessd auto-brightness
//      - ST lsm6dso / TDK icm4x6xx 6-axis IMU ("accel", "gyro")
//      - MEMSIC mmc56x3x / QST qmc630x 3-axis Magnetometer ("mag")
//      - ROHM bu52053nvx Hall sensor ("hall") via SEE (no hardcoded foreign-board TLMM GPIO)
//   3. Replaces ShengQrtr.c cleanly: exports sheng_qrtr_start(), native_qrtr_stats[16],
//      native_qrtr_text[96], and nt01_sensor_snapshot().
#include <IOKit/IOLib.h>
#include <kern/thread.h>
#include <kern/clock.h>
#include <pexpert/pexpert.h>
#include <string.h>
#include "Tb321fuSensorsProto.h"
#include "Tb321fuOrient27.h"
extern "C" {
#include "ShengAdsp.h"
}

extern "C" {
volatile int32_t native_qrtr_stats[16];
char native_qrtr_text[96];

void tb321fu_fastrpc_start(void) __attribute__((weak_import));
int tb321fu_fastrpc_stage(void) __attribute__((weak_import));
unsigned tb321fu_fastrpc_report(char *out, size_t room) __attribute__((weak_import));
void tb321fu_als_hid_update(int32_t mlux) __attribute__((weak_import));
void tb321fu_als_hid_stats(uint32_t *started, uint32_t *reports, uint32_t *errors,
                           uint32_t *gets, uint32_t *sets, uint32_t *lastMlux) __attribute__((weak_import));
void tb321fu_hid27_sensor_sample(unsigned kind, int32_t xE4, int32_t yE4, int32_t zE4) __attribute__((weak_import));
void tb321fu_hid27_set_orientation(int state) __attribute__((weak_import));
void tb321fu_hid27_qsh_stats(uint32_t out[6]) __attribute__((weak_import));
void tb321fu_hid27_inject_power_tap(void) __attribute__((weak_import));
extern volatile uint32_t native_legacy_panel_off __attribute__((weak_import));
extern volatile uint32_t tb321fu_bl_shown_live __attribute__((weak_import));
}

namespace {

using tb321fusens::PbReader;
using tb321fusens::PbWriter;
using tb321fusens::le16;
using tb321fusens::le32;
using tb321fusens::le64;
using tb321fusens::put16;
using tb321fusens::put32;

constexpr uint32_t kQrtrHeader = 32u;
constexpr uint32_t kQrtrMaxRxPkt = 4096u;
constexpr uint32_t kQrtrPortCtrl = 0xfffffffeu;
constexpr uint32_t kQrtrNodeBroadcast = 0xffffffffu;
constexpr uint32_t kLocalNode = 1u;
constexpr uint32_t kLocatorPort = 1u;
constexpr uint32_t kSscClientPort = 2u;

constexpr uint32_t kQrtrData = 1u;
constexpr uint32_t kQrtrHello = 2u;
constexpr uint32_t kQrtrBye = 3u;
constexpr uint32_t kQrtrNewServer = 4u;
constexpr uint32_t kQrtrDelServer = 5u;
constexpr uint32_t kQrtrResumeTx = 7u;
constexpr uint32_t kQrtrNewLookup = 10u;

constexpr uint32_t kServlocService = 0x40u;
constexpr uint32_t kServlocInstance = 0x101u;
constexpr uint16_t kServlocGetDomainList = 0x0021u;

constexpr uint32_t kSscService = 0x190u; // SNS_CLIENT_SVC (400)
constexpr uint16_t kSscMsgReq = 0x0020u;
constexpr uint16_t kSscIndSmall = 0x0021u;
constexpr uint16_t kSscIndLarge = 0x0022u;

constexpr uint64_t kSuidLookupLo = 0xababababababababULL;
constexpr uint64_t kSuidLookupHi = 0xababababababababULL;
constexpr uint32_t kSnsSuidReqMsgId = 512u;
constexpr uint32_t kSnsSuidEventMsgId = 768u;
constexpr uint32_t kSnsStdSensorCfgMsgId = 513u;
constexpr uint32_t kSnsStdOnChangeCfgMsgId = 514u;
constexpr uint32_t kSnsStdSensorEventMsgId = 1025u;

constexpr uint32_t kRxRingSlots = 32u;
constexpr uint32_t kMaxRemoteSvcs = 48u;

enum SensorIdx {
    kSensAls = 0,
    kSensAccel = 1,
    kSensGyro = 2,
    kSensMag = 3,
    kSensHall = 4,
    kSensCount = 5,
};

const char *const kSensorNames[kSensCount] = {
    "ambient_light",
    "accel",
    "gyro",
    "mag",
    "hall",
};

uint64_t nowMs() {
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    return ns / 1000000ULL;
}

struct RxSlot {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    uint32_t linkDown;
#endif
    uint32_t len;
    uint8_t data[kQrtrMaxRxPkt];
};

struct RemoteSvc {
    uint32_t service;
    uint32_t instance;
    uint32_t node;
    uint32_t port;
};

struct SensorSlot {
    bool hasSuid;
    bool subSent;
    bool subFallback;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    uint8_t subFailures;
    uint32_t subStartEvents;
    uint64_t subRetryMs;
#endif
    uint64_t suidLo;
    uint64_t suidHi;
    uint32_t events;
    uint32_t dataCount;
    uint32_t rawBits[4];
    int32_t valMilli[4];
    uint32_t status;
    uint64_t lastMs;
    volatile uint32_t seq; // even = stable seqlock for nt01_sensor_snapshot
};

struct SensorsState {
    ShengAdspChannel *channel = nullptr;
    IOLock *lock = nullptr;
    IOSimpleLock *rxLock = nullptr;

    RxSlot *rxRing = nullptr;
    uint32_t rxHead = 0, rxCount = 0, rxDrops = 0;
    volatile uint32_t linkUpEvent = 0;
    volatile uint32_t linkDownEvent = 0;

    // QRTR state
    uint32_t remoteNode = kQrtrNodeBroadcast;
    bool helloSent = false;
    bool helloReceived = false;
    uint32_t linkUps = 0, linkDowns = 0;
    uint32_t qrtrRx = 0, qrtrData = 0, qrtrBad = 0, qrtrTx = 0, qrtrTxFail = 0, qrtrResumes = 0;
    uint32_t locReqs = 0, locAns = 0;
    uint32_t lookupReqs = 0, lastLookupSvc = 0, lastLookupInst = 0;
    RemoteSvc remote[kMaxRemoteSvcs]{};
    uint32_t remoteCount = 0;

    // SEE (0x190) state
    bool sscFound = false;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    bool retryingSub = false;
    uint32_t subRetries = 0;
    uint64_t nextSubRetryMs = 0;
    uint64_t alsConfiguredMs = 0;
#endif
    uint32_t sscNode = 0, sscPort = 0;
    uint16_t qmiTxn = 1;
    bool suidQueried = false;
    bool requeriedAfterRpc = false;
    bool requeriedSecond = false;
    bool useVarintMsgId = false;
    bool triedAltMsgId = false;
    uint64_t suidQueryMs = 0;
    uint64_t rpcReadyMs = 0;
    uint32_t sscReqs = 0, sscResps = 0, sscRespErrs = 0, sscInds = 0;
    uint32_t sscLastResp = 0;
    uint64_t sscClientId = 0;
    uint16_t lastIndQmi = 0;
    uint32_t lastIndTlvLen = 0;
    uint32_t lastIndEvtMsgId = 0;
    uint64_t lastIndSuidLo = 0;
    uint32_t regSuidFound = 0;
    uint32_t allSuidCount = 0;
    uint8_t lastIndRaw[24]{};
    uint32_t lastIndRawLen = 0;
    int32_t lastPushedMlux = -1;
    uint64_t lastPushMs = 0;
    uint64_t nextAlsSyncMs = 0;
    tb321fu_orient27::SnoState orient{ -1, -1, 0ULL };
    int prevCoverClosed = -1;
    uint32_t coverPowerTaps = 0u;
    volatile uint32_t wantDisplayOff = 0u;
    bool activeDisplayOff = false;
    SensorSlot sens[kSensCount]{};

    // Single-threaded scratch buffers (keeps every function stack frame < 256 B for driver_obj_audit).
    uint8_t rxPkt[kQrtrMaxRxPkt]{};
    uint8_t txPkt[SHENG_ADSP_MAX_MESSAGE]{};
    uint8_t locOut[480]{};
    uint8_t qmiBuf[320]{};
    uint8_t pbBuf[256]{};
    uint8_t reqBuf[128]{};

    volatile int32_t stage = 0;
};

SensorsState gSens;
volatile unsigned gSensStarted = 0;

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// Only sensorsThread publishes. No sample values, SUIDs or client IDs.
static_assert(kSensAls == 0 && kSensAccel == 1 && kSensGyro == 2 &&
              kSensMag == 3 && kSensHall == 4 && kSensCount == 5, "checkpoint order");
struct SensorCheckpoint {
    uint32_t seq;
    uint32_t words[12];
    uint64_t publishedMs;
};
SensorCheckpoint gSensorCheckpoint{};

void publishSensorCheckpoint(uint32_t linkDowns) {
    auto &c = gSensorCheckpoint;
    const uint64_t stamp = nowMs();
    // Odd before changing any payload word. The reader pairs its acquire
    // fence with this release fence to reject a mixed generation.
    const uint32_t seq = __atomic_load_n(&c.seq, __ATOMIC_RELAXED);
    __atomic_store_n(&c.seq, seq + 1u, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    uint32_t known = 0, sent = 0;
    for (unsigned i = 0; i < kSensCount; ++i) {
        const auto &s = gSens.sens[i];
        __atomic_store_n(&c.words[i], s.events, __ATOMIC_RELAXED);
        if (s.hasSuid) known |= 1u << i;
        if (s.subSent) sent |= 1u << i;
    }
    __atomic_store_n(&c.words[5], known, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[6], sent, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[7], linkDowns, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[8], gSens.qrtrTxFail, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[9], gSens.sscRespErrs, __ATOMIC_RELAXED);
    const uint32_t drops = __atomic_load_n(&gSens.rxDrops, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[10], drops, __ATOMIC_RELAXED);
    __atomic_store_n(&c.words[11], gSens.subRetries, __ATOMIC_RELAXED);
    __atomic_store_n(&c.publishedMs, stamp, __ATOMIC_RELAXED);
    const uint32_t next = seq + 2u;
    __atomic_store_n(&c.seq, next ? next : 2u, __ATOMIC_RELEASE);
}
#endif

void appendHex(char *out, unsigned &at, unsigned cap, uint32_t value) {
    char digits[8];
    unsigned n = 0;
    do { digits[n++] = "0123456789abcdef"[value & 15u]; value >>= 4; } while (value && n < 8u);
    while (n && at + 1u < cap) out[at++] = digits[--n];
}

void syncQrtrStats() {
    native_qrtr_stats[1] = static_cast<int32_t>(gSens.qrtrRx);
    native_qrtr_stats[2] = static_cast<int32_t>(gSens.qrtrData);
    native_qrtr_stats[3] = static_cast<int32_t>(gSens.qrtrBad);
    native_qrtr_stats[4] = static_cast<int32_t>(gSens.qrtrTx);
    native_qrtr_stats[5] = static_cast<int32_t>(gSens.qrtrTxFail);
    native_qrtr_stats[6] = static_cast<int32_t>(gSens.locReqs);
    native_qrtr_stats[7] = static_cast<int32_t>(gSens.locAns);
    native_qrtr_stats[8] = gSens.helloReceived ? static_cast<int32_t>(gSens.remoteNode) : -1;
    native_qrtr_stats[9] = static_cast<int32_t>(gSens.remoteCount);
    native_qrtr_stats[10] = static_cast<int32_t>(gSens.linkUps);
    native_qrtr_stats[11] = static_cast<int32_t>(gSens.linkDowns);
    if (gSens.helloReceived) native_qrtr_stats[0] = 3;
    else if (gSens.linkUps > gSens.linkDowns) native_qrtr_stats[0] = 2;
}

void syncQrtrCompatCounters() {
    syncQrtrStats();
    unsigned at = 0;
    const unsigned cap = sizeof(native_qrtr_text);
    for (uint32_t i = 0; i < gSens.remoteCount && at + 4u < cap; ++i) {
        if (at) native_qrtr_text[at++] = ' ';
        appendHex(native_qrtr_text, at, cap, gSens.remote[i].service);
        if (at + 1u < cap) native_qrtr_text[at++] = ':';
        appendHex(native_qrtr_text, at, cap, gSens.remote[i].instance);
    }
    native_qrtr_text[at] = 0;
}

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// RX, link state and display changes all invalidate an idle check.
// Publish after updating the data. Never take a sleep lock on the GLINK pump.
uint32_t gSensorsWakeGen = 0;
void wakeSensorsWaiters() {
    __atomic_fetch_add(&gSensorsWakeGen, 1u, __ATOMIC_RELEASE);
    thread_wakeup((event_t)&gSensorsWakeGen);
}
#endif

void onQrtrState(void *, int up) {
    if (up) __atomic_add_fetch(&gSens.linkUpEvent, 1u, __ATOMIC_RELEASE);
    else __atomic_add_fetch(&gSens.linkDownEvent, 1u, __ATOMIC_RELEASE);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    wakeSensorsWaiters();
#else
    if (gSens.lock) IOLockWakeup(gSens.lock, &gSens.rxCount, false);
#endif
}

void onQrtrRx(void *, const uint8_t *data, uint32_t len) {
    if (!gSens.rxRing || !gSens.rxLock || !data || !len) return;
    IOSimpleLockLock(gSens.rxLock);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    // The GLINK pump serializes state and RX. A full ring of old packets
    // must not drop the first NEW_SERVER after the channel comes back.
    const uint32_t down = __atomic_load_n(&gSens.linkDownEvent, __ATOMIC_ACQUIRE);
    if (gSens.rxCount && gSens.rxRing[gSens.rxHead].linkDown != down) gSens.rxCount = 0;
#endif
    if (gSens.rxCount < kRxRingSlots) {
        auto &slot = gSens.rxRing[(gSens.rxHead + gSens.rxCount) % kRxRingSlots];
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        slot.linkDown = down;
#endif
        slot.len = len <= kQrtrMaxRxPkt ? len : kQrtrMaxRxPkt;
        memcpy(slot.data, data, slot.len);
        gSens.rxCount++;
    } else {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        __atomic_fetch_add(&gSens.rxDrops, 1u, __ATOMIC_RELAXED);
#else
        gSens.rxDrops++;
#endif
    }
    IOSimpleLockUnlock(gSens.rxLock);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    wakeSensorsWaiters();
#else
    if (gSens.lock) IOLockWakeup(gSens.lock, &gSens.rxCount, false);
#endif
}

int qrtrEmit(uint32_t type, uint32_t fromPort, uint32_t dstNode, uint32_t dstPort, const uint8_t *data, uint32_t len) {
    const uint32_t padded = (len + 3u) & ~3u;
    if (kQrtrHeader + padded > sizeof(gSens.txPkt) || !gSens.channel) {
        gSens.qrtrTxFail++;
        return -1;
    }
    uint8_t *pkt = gSens.txPkt;
    put32(pkt + 0, 1u);
    put32(pkt + 4, type);
    put32(pkt + 8, kLocalNode);
    put32(pkt + 12, fromPort);
    put32(pkt + 16, 0u);
    put32(pkt + 20, len);
    put32(pkt + 24, dstNode);
    put32(pkt + 28, dstPort);
    if (len) memcpy(pkt + kQrtrHeader, data, len);
    if (padded > len) memset(pkt + kQrtrHeader + len, 0, padded - len);
    int sendRc = -1;
    for (unsigned attempt = 0; attempt < 80; ++attempt) {
        sendRc = sheng_adsp_send(gSens.channel, pkt, kQrtrHeader + padded);
        if (sendRc == 0) break;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        if (gSens.retryingSub) break; // Never stall RX for a background retry.
#endif
        IOSleep(5);
    }
    if (sendRc != 0) {
        gSens.qrtrTxFail++;
        return -1;
    }
    gSens.qrtrTx++;
    return 0;
}

int qrtrCtrl(uint32_t cmd, const uint32_t w[4]) {
    uint8_t buf[20]{};
    put32(buf, cmd);
    for (unsigned i = 0; w && i < 4u; ++i) put32(buf + 4u + 4u * i, w[i]);
    return qrtrEmit(cmd, kQrtrPortCtrl, gSens.remoteNode, kQrtrPortCtrl, buf, sizeof(buf));
}

void qrtrAnnounceLocal() {
    const uint32_t wLoc[4] = { kServlocService, kServlocInstance, kLocalNode, kLocatorPort };
    (void)qrtrCtrl(kQrtrNewServer, wLoc);
}

struct QmiMsg {
    uint8_t type;
    uint16_t txn;
    uint16_t msgId;
    uint16_t len;
    const uint8_t *tlvs;
};

bool qmiParse(const uint8_t *data, uint32_t len, QmiMsg &m) {
    if (len < 7u) return false;
    m.type = data[0];
    m.txn = le16(data + 1);
    m.msgId = le16(data + 3);
    m.len = le16(data + 5);
    if (m.len > len - 7u) return false;
    m.tlvs = data + 7u;
    return true;
}

const uint8_t *qmiTlv(const QmiMsg &m, uint8_t tag, uint32_t &sz) {
    for (uint32_t at = 0; at + 3u <= m.len;) {
        const uint32_t n = le16(m.tlvs + at + 1u);
        if (n > m.len - at - 3u) return nullptr;
        if (m.tlvs[at] == tag) { sz = n; return m.tlvs + at + 3u; }
        at += 3u + n;
    }
    return nullptr;
}

struct PdDomain {
    const char *domain;
    uint32_t instance;
    const char *service;
};

const PdDomain kDomains[] = {
    { "msm/adsp/audio_pd",   74u, "avs/audio" },
    { "msm/adsp/root_pd",    74u, nullptr },
    { "msm/adsp/charger_pd", 74u, nullptr },
    { "msm/adsp/sensor_pd",  74u, nullptr },
    { "msm/cdsp/root_pd",    76u, nullptr },
    { "msm/modem/root_pd",  180u, "gps/gps_service" },
};

bool strEqBytes(const char *s, const uint8_t *b, uint32_t n) {
    uint32_t i = 0;
    for (; i < n && s[i]; ++i) if (static_cast<uint8_t>(s[i]) != b[i]) return false;
    return i == n && !s[i];
}

void handleLocator(uint32_t srcNode, uint32_t srcPort, const uint8_t *data, uint32_t len) {
    gSens.locReqs++;
    QmiMsg m{};
    if (!qmiParse(data, len, m) || m.type != 0u || m.msgId != kServlocGetDomainList) return;
    uint32_t nameLen = 0, offLen = 0;
    const uint8_t *name = qmiTlv(m, 0x01u, nameLen);
    const uint8_t *skip = qmiTlv(m, 0x10u, offLen);
    if (!name || nameLen > 64u || (skip && offLen != 4u)) return;
    while (nameLen && !name[nameLen - 1]) --nameLen;
    const uint32_t first = skip ? le32(skip) : 0u;

    uint8_t *out = gSens.locOut;
    memset(out, 0, sizeof(gSens.locOut));
    uint8_t *p = out + 7u;
    p[0] = 0x02u; put16(p + 1, 4u); put32(p + 3, 0u); p += 7u;
    uint32_t total = 0, listed = 0;
    uint8_t *list = p + 10u;
    uint8_t *entry = list + 4u;
    for (const auto &d : kDomains) {
        const bool match = strEqBytes("tms/servreg", name, nameLen) ||
                           (d.service && strEqBytes(d.service, name, nameLen));
        if (!match) continue;
        const uint32_t idx = total++;
        if (idx < first || listed >= 16u) continue;
        const uint32_t dn = static_cast<uint32_t>(strlen(d.domain));
        if (static_cast<size_t>(entry - out) + 1u + dn + 9u > sizeof(gSens.locOut)) break;
        entry[0] = static_cast<uint8_t>(dn);
        memcpy(entry + 1u, d.domain, dn);
        entry += 1u + dn;
        put32(entry, d.instance);
        entry[4] = 0u;
        put32(entry + 5, 0u);
        entry += 9u;
        listed++;
    }
    p[0] = 0x10u; put16(p + 1, 2u); put16(p + 3, total); p += 5u;
    p[0] = 0x11u; put16(p + 1, 2u); put16(p + 3, 1u); p += 5u;
    if (listed) {
        p[0] = 0x12u; put16(p + 1, static_cast<uint32_t>(entry - p - 3u)); p[3] = static_cast<uint8_t>(listed);
        p = entry;
    }
    out[0] = 2u; // QMI_RESPONSE
    put16(out + 1, m.txn);
    put16(out + 3, m.msgId);
    put16(out + 5, static_cast<uint32_t>(p - out - 7u));
    if (qrtrEmit(kQrtrData, kLocatorPort, srcNode, srcPort, out, static_cast<uint32_t>(p - out)) == 0)
        gSens.locAns++;
}

bool sendSscRequest(uint64_t suidLo, uint64_t suidHi, uint32_t msgId,
                    const uint8_t *inner, uint32_t innerLen, uint32_t batchPeriodUs) {
    if (!gSens.sscFound) return false;
    uint8_t suidBuf[24];
    PbWriter ws{suidBuf, 0, sizeof(suidBuf), false};
    ws.putVarint((1u << 3) | 1u); ws.putFixed64(suidLo);
    ws.putVarint((2u << 3) | 1u); ws.putFixed64(suidHi);

    uint8_t suspBuf[16];
    PbWriter wsu{suspBuf, 0, sizeof(suspBuf), false};
    wsu.putVarint((1u << 3) | 0u); wsu.putVarint(1u); // SNS_STD_CLIENT_PROCESSOR_APSS
    wsu.putVarint((2u << 3) | 0u); wsu.putVarint(0u); // SNS_CLIENT_DELIVERY_WAKEUP

    PbWriter wr{gSens.reqBuf, 0, sizeof(gSens.reqBuf), false};
    if (batchPeriodUs) {
        uint8_t batchBuf[16];
        PbWriter wb{batchBuf, 0, sizeof(batchBuf), false};
        wb.putVarint((1u << 3) | 0u); wb.putVarint(batchPeriodUs);
        wr.putBytes(1u, batchBuf, wb.pos);
    }
    if (inner && innerLen) wr.putBytes(2u, inner, innerLen);

    PbWriter w{gSens.pbBuf, 0, sizeof(gSens.pbBuf), false};
    w.putBytes(1u, suidBuf, ws.pos);
    if (gSens.useVarintMsgId) {
        w.putVarint((2u << 3) | 0u); w.putVarint(msgId);
    } else {
        w.putVarint((2u << 3) | 5u); w.putFixed32(msgId);
    }
    w.putBytes(3u, suspBuf, wsu.pos);
    w.putBytes(4u, gSens.reqBuf, wr.pos);
    if (ws.err || wsu.err || wr.err || w.err) return false;

    uint8_t *qmi = gSens.qmiBuf;
    const uint16_t tlvLen = static_cast<uint16_t>(2u + w.pos);
    if (12u + w.pos > sizeof(gSens.qmiBuf)) return false;
    qmi[0] = 0u;
    put16(qmi + 1, gSens.qmiTxn++);
    put16(qmi + 3, kSscMsgReq);
    put16(qmi + 5, static_cast<uint16_t>(3u + tlvLen));
    qmi[7] = 0x01u;
    put16(qmi + 8, tlvLen);
    put16(qmi + 10, static_cast<uint16_t>(w.pos));
    memcpy(qmi + 12, gSens.pbBuf, w.pos);
    if (qrtrEmit(kQrtrData, kSscClientPort, gSens.sscNode, gSens.sscPort, qmi, 12u + w.pos) == 0) {
        gSens.sscReqs++;
        return true;
    }
    return false;
}

void sendSuidQuery(const char *name, bool regUpdates, bool defOnly) {
    uint8_t inner[64];
    PbWriter wi{inner, 0, sizeof(inner), false};
    wi.putBytes(1u, name, static_cast<uint32_t>(strlen(name)));
    wi.putVarint((2u << 3) | 0u); wi.putVarint(regUpdates ? 1u : 0u);
    wi.putVarint((3u << 3) | 0u); wi.putVarint(defOnly ? 1u : 0u);
    (void)sendSscRequest(kSuidLookupLo, kSuidLookupHi, kSnsSuidReqMsgId, inner, wi.pos, 0u);
}

void queryAllSuids() {
    for (unsigned i = 0; i < kSensCount; ++i) {
        sendSuidQuery(kSensorNames[i], true, false);
    }
    sendSuidQuery("registry", true, false);
    sendSuidQuery("", false, false);
    gSens.suidQueried = true;
    gSens.suidQueryMs = nowMs();
}

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// All session and retry state is owned by sensorsThread. Keep cumulative
// sample counters, snapshot sequence and cached readings intact.
void resetSubscription(unsigned idx) {
    auto &s = gSens.sens[idx];
    s.hasSuid = s.subSent = s.subFallback = false;
    s.subFailures = 0;
    s.subRetryMs = 0;
    s.subStartEvents = s.events;
    // A new accelerometer source cannot finish the old source's pending hold.
    if (idx == kSensAccel) gSens.orient.candidate = gSens.orient.state;
    if (idx == kSensAls) gSens.lastPushedMlux = -1; // New source starts its own jitter filter.
    if (idx == kSensHall) gSens.prevCoverClosed = -1; // seed without a power edge
}

void resetSscSession() {
    gSens.suidQueried = gSens.requeriedAfterRpc = gSens.requeriedSecond = false;
    gSens.triedAltMsgId = false;
    gSens.rpcReadyMs = 0;
    gSens.nextSubRetryMs = 0;
    for (unsigned i = 0; i < kSensCount; ++i) resetSubscription(i);
}

bool alsNeedsFallback(uint64_t now) {
    const auto &s = gSens.sens[kSensAls];
    return s.hasSuid && s.subSent && !s.subFallback && s.events == s.subStartEvents &&
           now > gSens.alsConfiguredMs + 3000ULL;
}
#endif

void subscribeSensor(unsigned idx, bool forceStream) {
    auto &s = gSens.sens[idx];
    if (!s.hasSuid) return;
    // Hall (`bu52053nvx`, GPIO 65) is strictly ON_CHANGE (msgid 514, 0-byte payload); never send 513.
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    bool sent;
    if (idx == kSensHall || (idx == kSensAls && !forceStream)) {
        sent = sendSscRequest(s.suidLo, s.suidHi, kSnsStdOnChangeCfgMsgId, nullptr, 0u, 0u);
#else
    if (idx == kSensHall) {
        (void)sendSscRequest(s.suidLo, s.suidHi, kSnsStdOnChangeCfgMsgId, nullptr, 0u, 0u);
        s.subSent = true;
        return;
    }
    if (idx == kSensAls && !forceStream) {
        (void)sendSscRequest(s.suidLo, s.suidHi, kSnsStdOnChangeCfgMsgId, nullptr, 0u, 0u);
#endif
    } else {
        // 5.0 Hz (0x40a00000) for ALS fallback, 25.0 Hz (0x41c80000) for Mag,
        // 50.0 Hz (0x42480000, 20 ms batch) for Accel/Gyro responsive auto-rotation & CoreMotion.
        const uint32_t rateBits = (idx == kSensAls) ? 0x40a00000u
                                : (idx == kSensMag) ? 0x41c80000u
                                                    : 0x42480000u;
        const uint32_t batchUs  = (idx == kSensAls) ? 200000u
                                : (idx == kSensMag) ? 40000u
                                                    : 20000u;
        uint8_t inner[16];
        PbWriter wi{inner, 0, sizeof(inner), false};
        wi.putVarint((1u << 3) | 5u);
        wi.putFixed32(rateBits);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        sent = sendSscRequest(s.suidLo, s.suidHi, kSnsStdSensorCfgMsgId, inner, wi.pos, batchUs);
    }
    // Only a local enqueue failure is safe to retry. A quiet on-change
    // sensor (especially Hall) does not imply a failed subscription.
    s.subSent = sent;
    s.subRetryMs = 0;
    if (sent) {
        s.subFailures = 0;
        if (idx == kSensAls && !forceStream) gSens.alsConfiguredMs = nowMs();
    } else if (++s.subFailures <= 3u) {
        s.subRetryMs = nowMs() + (1000ULL << (s.subFailures - 1u));
    }
#else
        (void)sendSscRequest(s.suidLo, s.suidHi, kSnsStdSensorCfgMsgId, inner, wi.pos, batchUs);
    }
    s.subSent = true;
#endif
}

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
void retrySubscription(uint64_t now) {
    if (now < gSens.nextSubRetryMs) return;
    for (unsigned i = 0; i < kSensCount; ++i) {
        const auto &s = gSens.sens[i];
        if (!s.subRetryMs || now < s.subRetryMs) continue;
        if (i == kSensAls && s.subFallback && s.events != s.subStartEvents) {
            // The original on-change config delivered while a fallback was pending.
            gSens.sens[i].subRetryMs = 0;
            gSens.sens[i].subSent = true;
            continue;
        }
        gSens.retryingSub = true;
        ++gSens.subRetries;
        subscribeSensor(i, s.subFallback);
        gSens.retryingSub = false;
        gSens.nextSubRetryMs = now + 200u;
        break;
    }
}
#endif

void decodeSuidEvent(const uint8_t *buf, uint32_t len) {
    PbReader r{buf, 0, len};
    const uint8_t *dt = nullptr;
    uint32_t dtLen = 0;
    uint64_t lo = 0, hi = 0;
    bool hasSuid = false;
    uint32_t suidCount = 0;
    while (r.pos < r.len) {
        uint64_t tag = 0;
        if (!r.readVarint(tag)) return;
        const uint32_t field = static_cast<uint32_t>(tag >> 3);
        const uint32_t wire = static_cast<uint32_t>(tag & 7u);
        if (field == 1u && wire == 2u) {
            uint64_t slen = 0;
            if (!r.readVarint(slen) || slen > r.len - r.pos) return;
            dt = r.buf + r.pos;
            dtLen = static_cast<uint32_t>(slen);
            r.pos += dtLen;
        } else if (field == 2u && wire == 2u) {
            uint64_t mlen = 0;
            if (!r.readVarint(mlen) || mlen > r.len - r.pos) return;
            uint64_t tlo = 0, thi = 0;
            if (tb321fusens::decodeSuidMsg(r.buf + r.pos, static_cast<uint32_t>(mlen), tlo, thi)) {
                suidCount++;
                if (!hasSuid) { lo = tlo; hi = thi; hasSuid = true; }
            }
            r.pos += static_cast<uint32_t>(mlen);
        } else if (!r.skip(wire)) {
            return;
        }
    }
    if (!dt || !dtLen) {
        if (suidCount) gSens.allSuidCount = suidCount;
        return;
    }
    if (!hasSuid) return;
    while (dtLen && dt[dtLen - 1] == 0) --dtLen;
    if (strEqBytes("registry", dt, dtLen)) {
        gSens.regSuidFound = suidCount;
        return;
    }
    for (unsigned i = 0; i < kSensCount; ++i) {
        if (strEqBytes(kSensorNames[i], dt, dtLen)) {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            auto &sensor = gSens.sens[i];
            if (sensor.hasSuid && sensor.suidLo == lo && sensor.suidHi == hi) break;
            resetSubscription(i);
#endif
            gSens.sens[i].suidLo = lo;
            gSens.sens[i].suidHi = hi;
            gSens.sens[i].hasSuid = true;
            if (!gSens.sens[i].subSent) subscribeSensor(i, false);
            break;
        }
    }
}

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// The worker drains RX before applying display changes. Latch an off
// seen during the drain so a wake in the same batch still refreshes ALS.
bool pauseNonWakeReports() {
    if (!gSens.activeDisplayOff && __atomic_load_n(&gSens.wantDisplayOff, __ATOMIC_ACQUIRE)) {
        gSens.activeDisplayOff = true;
        gSens.orient.candidate = gSens.orient.state;
    }
    return gSens.activeDisplayOff;
}
#endif

void commitSensorSample(unsigned idx, const tb321fusens::StdSensorSample &sample) {
    auto &s = gSens.sens[idx];
    const uint64_t ts = nowMs();
    __atomic_store_n(&s.seq, s.seq + 1u, __ATOMIC_RELEASE); // odd = writing
    s.dataCount = sample.count;
    for (unsigned i = 0; i < 4u; ++i) {
        s.rawBits[i] = sample.rawBits[i];
        s.valMilli[i] = sample.valMilli[i];
    }
    s.status = sample.status;
    s.events++;
    s.lastMs = ts;
    __atomic_store_n(&s.seq, s.seq + 1u, __ATOMIC_RELEASE); // even = stable

    // Screen-off low-power standby: suppress non-wake IOHIDFamily / backboardd report wakeups
    // while keeping Hall magnetic cover (`bu52053nvx`) armed for instant cover wake/lock.
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    if (idx != kSensHall && pauseNonWakeReports()) return;
#else
    if (gSens.activeDisplayOff && idx != kSensHall) {
        return;
    }
#endif

    if (idx == kSensAls && tb321fu_als_hid_update) {
        const int32_t cur = s.valMilli[0];
        if (tb321fusens::alsShouldPublish(cur, gSens.lastPushedMlux, ts, gSens.lastPushMs)) {
            tb321fu_als_hid_update(cur);
            gSens.lastPushedMlux = cur;
            gSens.lastPushMs = ts;
        }
    } else if (idx == kSensAccel) {
        using namespace tb321fu_orient27;
        const int32_t gx = seeAccelMilliToIosGravityQ16(s.valMilli[0]);
        const int32_t gy = seeAccelMilliToIosGravityQ16(s.valMilli[1]);
        const int32_t gz = seeAccelMilliToIosGravityQ16(s.valMilli[2]);
        if (tb321fu_hid27_sensor_sample) {
            tb321fu_hid27_sensor_sample(0u, q16ToHidE4(gx), q16ToHidE4(gy), q16ToHidE4(gz));
        }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        if (pauseNonWakeReports()) return; // the sample callback may have raced standby
#endif
        const int nextOrient = snoUpdate(gSens.orient, gx, gy, gz, ts);
        if (nextOrient >= 1 && nextOrient <= 6 && tb321fu_hid27_set_orientation) {
            tb321fu_hid27_set_orientation(nextOrient);
        }
    } else if (idx == kSensGyro && tb321fu_hid27_sensor_sample) {
        using namespace tb321fu_orient27;
        tb321fu_hid27_sensor_sample(
            1u,
            seeGyroMilliRadToHidDegE4(s.valMilli[0]),
            seeGyroMilliRadToHidDegE4(s.valMilli[1]),
            seeGyroMilliRadToHidDegE4(s.valMilli[2]));
    } else if (idx == kSensMag && tb321fu_hid27_sensor_sample) {
        using namespace tb321fu_orient27;
        tb321fu_hid27_sensor_sample(
            2u,
            seeMagMilliUtToHidUtE4(s.valMilli[0]),
            seeMagMilliUtToHidUtE4(s.valMilli[1]),
            seeMagMilliUtToHidUtE4(s.valMilli[2]));
    } else if (idx == kSensHall) {
        const int closed = (s.valMilli[0] >= 500) ? 1 : 0;
        const bool panelOff =
            ((&native_legacy_panel_off != nullptr) &&
             (__atomic_load_n(&native_legacy_panel_off, __ATOMIC_ACQUIRE) != 0u)) ||
            ((&tb321fu_bl_shown_live != nullptr) &&
             (__atomic_load_n(&tb321fu_bl_shown_live, __ATOMIC_ACQUIRE) == 0u));
        if (tb321fu_orient27::hallCoverShouldTogglePower(gSens.prevCoverClosed, closed, panelOff)) {
            gSens.coverPowerTaps++;
            if (tb321fu_hid27_inject_power_tap) tb321fu_hid27_inject_power_tap();
        }
    }
}

void decodeStdSensorEvent(unsigned idx, const uint8_t *buf, uint32_t len) {
    tb321fusens::StdSensorSample sample{};
    if (!tb321fusens::decodeStdSensorSample(buf, len, sample)) return;
    commitSensorSample(idx, sample);
}

void decodeHallSensorEvent(const uint8_t *buf, uint32_t len) {
    tb321fusens::StdSensorSample sample{};
    if (!tb321fusens::decodeHallEventSample(buf, len, sample)) return;
    commitSensorSample(kSensHall, sample);
}

void decodeClientEvent(const uint8_t *pb, uint32_t len) {
    uint64_t suidLo = 0, suidHi = 0;
    bool hasSuid = false;
    {
        PbReader r1{pb, 0, len};
        while (r1.pos < r1.len) {
            uint64_t tag = 0;
            if (!r1.readVarint(tag)) break;
            const uint32_t field = static_cast<uint32_t>(tag >> 3);
            const uint32_t wire = static_cast<uint32_t>(tag & 7u);
            if (field == 1u && wire == 2u) {
                uint64_t slen = 0;
                if (!r1.readVarint(slen) || slen > r1.len - r1.pos) break;
                hasSuid = tb321fusens::decodeSuidMsg(r1.buf + r1.pos, static_cast<uint32_t>(slen), suidLo, suidHi);
                r1.pos += static_cast<uint32_t>(slen);
            } else if (!r1.skip(wire)) {
                break;
            }
        }
    }
    if (hasSuid) gSens.lastIndSuidLo = suidLo;

    PbReader r{pb, 0, len};
    while (r.pos < r.len) {
        uint64_t tag = 0;
        if (!r.readVarint(tag)) return;
        const uint32_t field = static_cast<uint32_t>(tag >> 3);
        const uint32_t wire = static_cast<uint32_t>(tag & 7u);
        if (field == 2u && wire == 2u) {
            uint64_t elen = 0;
            if (!r.readVarint(elen) || elen > r.len - r.pos) return;
            PbReader er{r.buf + r.pos, 0, static_cast<uint32_t>(elen)};
            uint32_t msgId = 0;
            const uint8_t *payload = nullptr;
            uint32_t payLen = 0;
            while (er.pos < er.len) {
                uint64_t etag = 0;
                if (!er.readVarint(etag)) break;
                const uint32_t ef = static_cast<uint32_t>(etag >> 3);
                const uint32_t ew = static_cast<uint32_t>(etag & 7u);
                if (ef == 1u && ew == 5u) { if (!er.readFixed32(msgId)) break; }
                else if (ef == 1u && ew == 0u) { uint64_t v = 0; if (!er.readVarint(v)) break; msgId = static_cast<uint32_t>(v); }
                else if (ef == 3u && ew == 2u) {
                    uint64_t pl = 0;
                    if (!er.readVarint(pl) || pl > er.len - er.pos) break;
                    payload = er.buf + er.pos;
                    payLen = static_cast<uint32_t>(pl);
                    er.pos += payLen;
                } else if (!er.skip(ew)) {
                    break;
                }
            }
            if (msgId) gSens.lastIndEvtMsgId = msgId;
            if (hasSuid && payload && payLen) {
                if (suidLo == kSuidLookupLo && suidHi == kSuidLookupHi &&
                    (msgId == kSnsSuidEventMsgId || msgId == 1024u)) {
                    decodeSuidEvent(payload, payLen);
                } else if (msgId == tb321fusens::kSnsHallEventMsgId &&
                           gSens.sens[kSensHall].hasSuid &&
                           gSens.sens[kSensHall].suidLo == suidLo &&
                           gSens.sens[kSensHall].suidHi == suidHi) {
                    decodeHallSensorEvent(payload, payLen);
                } else if (msgId == kSnsStdSensorEventMsgId) {
                    for (unsigned i = 0; i < kSensCount; ++i) {
                        if (gSens.sens[i].hasSuid && gSens.sens[i].suidLo == suidLo && gSens.sens[i].suidHi == suidHi) {
                            decodeStdSensorEvent(i, payload, payLen);
                            break;
                        }
                    }
                }
            }
            r.pos += static_cast<uint32_t>(elen);
        } else if (!r.skip(wire)) {
            return;
        }
    }
}

void handleSscMessage(const uint8_t *data, uint32_t len) {
    QmiMsg m{};
    if (!qmiParse(data, len, m)) return;
    if (m.type == 2u && m.msgId == kSscMsgReq) {
        gSens.sscResps++;
        uint32_t sz = 0;
        if (const uint8_t *cid = qmiTlv(m, 0x10u, sz); cid && sz == 8u) gSens.sscClientId = le64(cid);
        if (const uint8_t *res = qmiTlv(m, 0x11u, sz); res && sz == 4u) {
            gSens.sscLastResp = le32(res);
            if (gSens.sscLastResp != 0u) gSens.sscRespErrs++;
        } else if (const uint8_t *op = qmiTlv(m, 0x02u, sz); op && sz == 4u && le32(op) != 0u) {
            gSens.sscLastResp = le32(op);
            gSens.sscRespErrs++;
        }
    } else if (m.type == 4u && (m.msgId == kSscIndSmall || m.msgId == kSscIndLarge)) {
        gSens.sscInds++;
        gSens.lastIndQmi = m.msgId;
        uint32_t sz = 0;
        if (const uint8_t *cid = qmiTlv(m, 0x01u, sz); cid && sz == 8u) gSens.sscClientId = le64(cid);
        if (const uint8_t *arr = qmiTlv(m, 0x02u, sz); arr && sz >= 2u) {
            gSens.lastIndTlvLen = sz;
            const uint32_t copyN = sz < sizeof(gSens.lastIndRaw) ? sz : static_cast<uint32_t>(sizeof(gSens.lastIndRaw));
            memcpy(gSens.lastIndRaw, arr, copyN);
            gSens.lastIndRawLen = copyN;
            if (sz >= 2u && le16(arr) == sz - 2u) decodeClientEvent(arr + 2u, sz - 2u);
            else if (sz >= 4u && le32(arr) == sz - 4u) decodeClientEvent(arr + 4u, sz - 4u);
            else decodeClientEvent(arr, sz);
        }
    }
}

void handleRemoteServer(const uint8_t *w, bool add) {
    const uint32_t svc = le32(w), inst = le32(w + 4), node = le32(w + 8), port = le32(w + 12);
    if (!svc && !inst && !node && !port) return;
    for (uint32_t i = 0; i < gSens.remoteCount; ++i) {
        if (gSens.remote[i].node != node || gSens.remote[i].port != port) continue;
        if (add) gSens.remote[i].instance = inst;
        else gSens.remote[i] = gSens.remote[--gSens.remoteCount];
        goto checkSsc;
    }
    if (add && gSens.remoteCount < kMaxRemoteSvcs) {
        gSens.remote[gSens.remoteCount++] = { svc, inst, node, port };
    }
checkSsc:
    if (svc == kSscService) {
        if (add) {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            if (gSens.sscFound && (gSens.sscNode != node || gSens.sscPort != port)) resetSscSession();
#endif
            gSens.sscFound = true;
            gSens.sscNode = node;
            gSens.sscPort = port;
            __atomic_store_n(&gSens.stage, 4, __ATOMIC_RELEASE);
        } else if (gSens.sscNode == node && gSens.sscPort == port) {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            resetSscSession();
#endif
            gSens.sscFound = false;
        }
    }
}

void processQrtrPacket(const uint8_t *pkt, uint32_t len) {
    if (len < kQrtrHeader || le32(pkt) != 1u) { gSens.qrtrBad++; return; }
    const uint32_t type = le32(pkt + 4u);
    const uint32_t srcNode = le32(pkt + 8u);
    const uint32_t srcPort = le32(pkt + 12u);
    const uint32_t confirm = le32(pkt + 16u);
    const uint32_t size = le32(pkt + 20u);
    const uint32_t dstNode = le32(pkt + 24u);
    const uint32_t dstPort = le32(pkt + 28u);
    if (size > len - kQrtrHeader) { gSens.qrtrBad++; return; }
    const uint8_t *data = pkt + kQrtrHeader;
    gSens.qrtrRx++;
    if (type == kQrtrData) {
        gSens.qrtrData++;
        if (dstPort == kLocatorPort) handleLocator(srcNode, srcPort, data, size);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        else if (dstPort == kSscClientPort && gSens.sscFound &&
                 srcNode == gSens.sscNode && srcPort == gSens.sscPort) handleSscMessage(data, size);
#else
        else if (dstPort == kSscClientPort) handleSscMessage(data, size);
#endif
        if (confirm) {
            const uint32_t w[4] = { dstNode, dstPort, 0u, 0u };
            if (qrtrCtrl(kQrtrResumeTx, w) == 0) gSens.qrtrResumes++;
        }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        // Data packets cannot mutate the worker's remote service list.
        syncQrtrStats();
#else
        syncQrtrCompatCounters();
#endif
        return;
    }
    if (size < 4u) { gSens.qrtrBad++; return; }
    switch (type) {
    case kQrtrHello:
        gSens.remoteNode = srcNode;
        if (!gSens.helloSent && qrtrCtrl(kQrtrHello, nullptr) == 0) gSens.helloSent = true;
        gSens.helloReceived = true;
        __atomic_store_n(&gSens.stage, 3, __ATOMIC_RELEASE);
        qrtrAnnounceLocal();
        break;
    case kQrtrNewServer:
    case kQrtrDelServer:
        if (size >= 20u) handleRemoteServer(data + 4u, type == kQrtrNewServer);
        break;
    case kQrtrNewLookup:
        if (size >= 12u) {
            gSens.lookupReqs++;
            gSens.lastLookupSvc = le32(data + 4u);
            gSens.lastLookupInst = le32(data + 8u);
            if (gSens.lastLookupSvc == kServlocService) qrtrAnnounceLocal();
        }
        break;
    case kQrtrBye:
        gSens.remoteCount = 0;
        gSens.helloReceived = false;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        resetSscSession();
#endif
        gSens.sscFound = false;
        break;
    default:
        break;
    }
    syncQrtrCompatCounters();
}

void sensorsThread(void *, wait_result_t) {
    thread_set_thread_name(current_thread(), "tb321fu-sensors");
    __atomic_store_n(&gSens.stage, 1, __ATOMIC_RELEASE);

    uint32_t prevUp = 0, prevDown = 0;

    for (;;) {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        const uint32_t wakeGen = __atomic_load_n(&gSensorsWakeGen, __ATOMIC_ACQUIRE);
#endif
        const uint32_t up = __atomic_load_n(&gSens.linkUpEvent, __ATOMIC_ACQUIRE);
        const uint32_t down = __atomic_load_n(&gSens.linkDownEvent, __ATOMIC_ACQUIRE);
        if (down != prevDown) {
            prevDown = down;
            gSens.linkDowns++;
            gSens.helloSent = false;
            gSens.helloReceived = false;
            gSens.remoteCount = 0;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            resetSscSession();
#endif
            gSens.sscFound = false;
            gSens.suidQueried = false;
            __atomic_store_n(&gSens.stage, 1, __ATOMIC_RELEASE);
            syncQrtrCompatCounters();
        }
        if (up != prevUp) {
            prevUp = up;
            gSens.linkUps++;
            gSens.helloSent = false;
            gSens.helloReceived = false;
            gSens.remoteNode = kQrtrNodeBroadcast;
            gSens.remoteCount = 0;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            resetSscSession();
#endif
            gSens.sscFound = false;
            gSens.suidQueried = false;
            __atomic_store_n(&gSens.stage, 2, __ATOMIC_RELEASE);
            if (qrtrCtrl(kQrtrHello, nullptr) == 0) gSens.helloSent = true;
            syncQrtrCompatCounters();
        }

        for (;;) {
            uint32_t len = 0;
            IOSimpleLockLock(gSens.rxLock);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            // A new link may already have sent its NEW_SERVER. Process the
            // state change before draining that packet on the next pass.
            if (__atomic_load_n(&gSens.linkUpEvent, __ATOMIC_ACQUIRE) != up ||
                __atomic_load_n(&gSens.linkDownEvent, __ATOMIC_ACQUIRE) != down) {
                IOSimpleLockUnlock(gSens.rxLock);
                break;
            }
            if (gSens.rxCount && gSens.rxRing[gSens.rxHead].linkDown != down) gSens.rxCount = 0;
#endif
            if (gSens.rxCount) {
                auto &slot = gSens.rxRing[gSens.rxHead];
                len = slot.len;
                memcpy(gSens.rxPkt, slot.data, len);
                gSens.rxHead = (gSens.rxHead + 1u) % kRxRingSlots;
                gSens.rxCount--;
            }
            IOSimpleLockUnlock(gSens.rxLock);
            if (!len) break;
            processQrtrPacket(gSens.rxPkt, len);
        }

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        if (__atomic_load_n(&gSens.linkUpEvent, __ATOMIC_ACQUIRE) != up ||
            __atomic_load_n(&gSens.linkDownEvent, __ATOMIC_ACQUIRE) != down) continue;
#endif
        const uint64_t now = nowMs();
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        // Counts survive reconnect. Only replay a sample from the current subscription.
        const auto &als = gSens.sens[kSensAls];
        const bool haveAlsSample = als.events != als.subStartEvents;
#endif
        const bool wantOff = __atomic_load_n(&gSens.wantDisplayOff, __ATOMIC_ACQUIRE) != 0u;
        if (wantOff != gSens.activeDisplayOff) {
            gSens.activeDisplayOff = wantOff;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            // Orientation samples are skipped while off. Keep only the committed pose.
            gSens.orient.candidate = gSens.orient.state;
            if (!wantOff && haveAlsSample && tb321fu_als_hid_update) {
#else
            if (!wantOff && gSens.sens[kSensAls].events && tb321fu_als_hid_update) {
#endif
                // Immediately refresh CoreBrightness ambient lux on screen wake.
                const int32_t cur = gSens.sens[kSensAls].valMilli[0];
                tb321fu_als_hid_update(cur);
                gSens.lastPushedMlux = cur;
                gSens.lastPushMs = now;
            }
        }
        const int rpcStage = tb321fu_fastrpc_stage ? tb321fu_fastrpc_stage() : 0;
        if (rpcStage >= 5 && !gSens.rpcReadyMs) gSens.rpcReadyMs = now;

        if (gSens.sscFound) {
            bool anySuid = false;
            for (unsigned i = 0; i < kSensCount; ++i) if (gSens.sens[i].hasSuid) anySuid = true;
            if (!gSens.suidQueried) {
                queryAllSuids();
            } else if (!gSens.requeriedAfterRpc && gSens.rpcReadyMs && now > gSens.rpcReadyMs + 5000ULL) {
                gSens.requeriedAfterRpc = true;
                if (!anySuid) queryAllSuids();
            } else if (gSens.requeriedAfterRpc && !gSens.requeriedSecond && gSens.rpcReadyMs && now > gSens.rpcReadyMs + 12000ULL) {
                gSens.requeriedSecond = true;
                if (!anySuid) queryAllSuids();
            } else if (!gSens.triedAltMsgId && now > gSens.suidQueryMs + 6000ULL) {
                gSens.triedAltMsgId = true;
                if (!anySuid && gSens.sscInds == 0u) {
                    gSens.useVarintMsgId = !gSens.useVarintMsgId;
                    queryAllSuids();
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
                } else if (alsNeedsFallback(now)) {
#else
                } else if (gSens.sens[kSensAls].hasSuid && !gSens.sens[kSensAls].events && !gSens.sens[kSensAls].subFallback) {
#endif
                    // Retry as a stream at the ALS fallback rate selected by subscribeSensor.
                    gSens.sens[kSensAls].subFallback = true;
                    subscribeSensor(kSensAls, true);
                }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            } else if (alsNeedsFallback(now) && now > gSens.suidQueryMs + 3000ULL) {
#else
            } else if (gSens.sens[kSensAls].hasSuid && !gSens.sens[kSensAls].events &&
                       !gSens.sens[kSensAls].subFallback && now > gSens.suidQueryMs + 3000ULL) {
#endif
                gSens.sens[kSensAls].subFallback = true;
                subscribeSensor(kSensAls, true);
            }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            retrySubscription(now);
#endif
        }

        // Prime Tb321fuAlsHid if it started after the first ALS sample arrived.
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        if (haveAlsSample && tb321fu_als_hid_update && tb321fu_als_hid_stats && now >= gSens.nextAlsSyncMs) {
#else
        if (gSens.sens[kSensAls].events && tb321fu_als_hid_update && tb321fu_als_hid_stats && now >= gSens.nextAlsSyncMs) {
#endif
            uint32_t started = 0, reps = 0;
            tb321fu_als_hid_stats(&started, &reps, nullptr, nullptr, nullptr, nullptr);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            if (started && reps == 0u && !pauseNonWakeReports()) {
#else
            if (started && reps == 0u) {
#endif
                tb321fu_als_hid_update(gSens.sens[kSensAls].valMilli[0]);
            }
            gSens.nextAlsSyncMs = now + 2000ULL;
        }

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        publishSensorCheckpoint(down);
#endif
        uint64_t deadline = 0;
        clock_interval_to_deadline(gSens.activeDisplayOff ? 500 : 100, kMillisecondScale, &deadline);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        // Register before the final check. A producer racing the check
        // either changes the generation or wakes the registered thread.
        if (wakeGen == __atomic_load_n(&gSensorsWakeGen, __ATOMIC_ACQUIRE) &&
            assert_wait_deadline((event_t)&gSensorsWakeGen, THREAD_UNINT, deadline) == THREAD_WAITING) {
            if (wakeGen != __atomic_load_n(&gSensorsWakeGen, __ATOMIC_ACQUIRE))
                clear_wait(current_thread(), THREAD_AWAKENED);
            else
                (void)thread_block(THREAD_CONTINUE_NULL);
        }
#else
        IOLockLock(gSens.lock);
        if (!gSens.rxCount &&
            (__atomic_load_n(&gSens.wantDisplayOff, __ATOMIC_ACQUIRE) != 0u) == gSens.activeDisplayOff &&
            __atomic_load_n(&gSens.linkUpEvent, __ATOMIC_ACQUIRE) == prevUp &&
            __atomic_load_n(&gSens.linkDownEvent, __ATOMIC_ACQUIRE) == prevDown) {
            IOLockSleepDeadline(gSens.lock, &gSens.rxCount, deadline, THREAD_UNINT);
        }
        IOLockUnlock(gSens.lock);
#endif
    }
}

} // namespace

// Called by Tb321fuAdsp.cpp BEFORE adspThread starts ADSP so both IPCRTR and fastrpcglink-apps-dsp
// are registered before ADSP sends GLINK OPEN.
extern "C" void sheng_qrtr_start(void) {
    unsigned initial = 0;
    if (!__atomic_compare_exchange_n(&gSensStarted, &initial, 1u, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
        return;
    gSens.lock = IOLockAlloc();
    gSens.rxLock = IOSimpleLockAlloc();
    gSens.rxRing = IONewZero(RxSlot, kRxRingSlots);
    if (!gSens.lock || !gSens.rxLock || !gSens.rxRing) {
        native_qrtr_stats[0] = -1;
        __atomic_store_n(&gSens.stage, -1, __ATOMIC_RELEASE);
        return;
    }
    static const ShengAdspClient kClient = { onQrtrState, onQrtrRx };
    // 4096 B x 8 RX intents so SEE Large Indications (0x0022) never truncate.
    gSens.channel = sheng_adsp_channel("IPCRTR", kQrtrMaxRxPkt, 8u, 0, &kClient, nullptr);
    native_qrtr_stats[0] = gSens.channel ? 1 : -1;
    if (!gSens.channel) {
        __atomic_store_n(&gSens.stage, -2, __ATOMIC_RELEASE);
        return;
    }
    if (tb321fu_fastrpc_start) tb321fu_fastrpc_start();

    thread_t th = THREAD_NULL;
    if (kernel_thread_start(sensorsThread, nullptr, &th) == KERN_SUCCESS)
        thread_deallocate(th);
    else
        __atomic_store_n(&gSens.stage, -3, __ATOMIC_RELEASE);
}

#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// Nonblocking, kernel-buffer only. A missing worker or four missed 500 ms
// idle periods yields no sample. Never substitute a previous successful read.
extern "C" int tb321fu_sensors_checkpoint27(uint32_t out[12]) {
    if (!out) return 0;
    const auto &c = gSensorCheckpoint;
    for (unsigned attempt = 0; attempt < 2u; ++attempt) {
        const uint32_t before = __atomic_load_n(&c.seq, __ATOMIC_ACQUIRE);
        if (!before || (before & 1u)) continue;
        const uint64_t stamp = __atomic_load_n(&c.publishedMs, __ATOMIC_RELAXED);
        for (unsigned i = 0; i < 12u; ++i)
            out[i] = __atomic_load_n(&c.words[i], __ATOMIC_RELAXED);
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (__atomic_load_n(&c.seq, __ATOMIC_RELAXED) != before) continue;
        const uint64_t now = nowMs();
        if (now >= stamp && now - stamp <= 2000u) return 1;
        break;
    }
    memset(out, 0, sizeof(c.words));
    return 0;
}
#endif

extern "C" int32_t tb321fu_sensors_get_lux_mlux(void) {
    return gSens.sens[kSensAls].events ? gSens.sens[kSensAls].valMilli[0] : -1;
}

extern "C" int nt01_als_ready(void) {
    return gSens.sens[kSensAls].events ? 1 : 0;
}

extern "C" int tb321fu_sensors_cover_closed(void) {
    if (!gSens.sens[kSensHall].events) return -1;
    return gSens.sens[kSensHall].valMilli[0] >= 500 ? 1 : 0;
}

extern "C" void tb321fu_sensors_set_display_off(bool off) {
    __atomic_store_n(&gSens.wantDisplayOff, off ? 1u : 0u, __ATOMIC_RELEASE);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    wakeSensorsWaiters();
#else
    if (gSens.lock) IOLockWakeup(gSens.lock, &gSens.rxCount, false);
#endif
}

extern "C" int nt01_sensor_snapshot(unsigned index, unsigned *generation, uint32_t values[3], uint64_t *ticks) {
    if (index >= kSensCount) return 0;
    const auto &s = gSens.sens[index];
    for (unsigned attempt = 0; attempt < 4u; ++attempt) {
        const uint32_t before = __atomic_load_n(&s.seq, __ATOMIC_ACQUIRE);
        if ((before & 1u) || before == 0u) return 0;
        if (generation && *generation == before) return 0;
        uint32_t v0 = s.rawBits[0], v1 = s.rawBits[1], v2 = s.rawBits[2];
        const uint64_t t = s.lastMs;
        if (__atomic_load_n(&s.seq, __ATOMIC_ACQUIRE) == before) {
            if (values) { values[0] = v0; values[1] = v1; values[2] = v2; }
            if (ticks) *ticks = t;
            if (generation) *generation = before;
            return 1;
        }
    }
    return 0;
}

static size_t appendLine(char *out, size_t pos, size_t room, int written) {
    if (written <= 0 || pos >= room) return pos;
    const size_t w = static_cast<size_t>(written);
    return (w < room - pos) ? (pos + w) : (room - 1u);
}

extern "C" unsigned tb321fu_sensors_report(char *out, size_t room) {
    const int32_t st = __atomic_load_n(&gSens.stage, __ATOMIC_ACQUIRE);
    if (!st || !out || room < 64u) return 0;
    size_t pos = 0;
    pos = appendLine(out, pos, room, snprintf(
        out + pos, room - pos,
        "TB321FU sensors: stage=%d\n"
        "  qrtr: up=%u/%u hello=%u/%u node=%d rx=%u(data=%u,bad=%u,drop=%u) tx=%u(fail=%u) loc=%u/%u lkp=%u(%x:%x) svcs=%u\n",
        st, gSens.linkUps, gSens.linkDowns, gSens.helloSent ? 1u : 0u, gSens.helloReceived ? 1u : 0u,
        gSens.helloReceived ? static_cast<int>(gSens.remoteNode) : -1,
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        gSens.qrtrRx, gSens.qrtrData, gSens.qrtrBad, __atomic_load_n(&gSens.rxDrops, __ATOMIC_RELAXED),
        gSens.qrtrTx, gSens.qrtrTxFail,
#else
        gSens.qrtrRx, gSens.qrtrData, gSens.qrtrBad, gSens.rxDrops, gSens.qrtrTx, gSens.qrtrTxFail,
#endif
        gSens.locReqs, gSens.locAns, gSens.lookupReqs, gSens.lastLookupSvc, gSens.lastLookupInst, gSens.remoteCount));
    pos = appendLine(out, pos, room, snprintf(
        out + pos, room - pos,
        "  ssc(0x190): found=%u(%u:%u) vid=%u req=%u resp=%u(err=%u,last=0x%x) ind=%u(qmi=0x%x,tlv=%u,evt=%u,suid=0x%llx) reg=%u all=%u cid=0x%llx\n",
        gSens.sscFound ? 1u : 0u, gSens.sscNode, gSens.sscPort, gSens.useVarintMsgId ? 1u : 0u,
        gSens.sscReqs, gSens.sscResps, gSens.sscRespErrs, gSens.sscLastResp, gSens.sscInds,
        static_cast<unsigned>(gSens.lastIndQmi), gSens.lastIndTlvLen, gSens.lastIndEvtMsgId,
        static_cast<unsigned long long>(gSens.lastIndSuidLo), gSens.regSuidFound, gSens.allSuidCount,
        static_cast<unsigned long long>(gSens.sscClientId)));
    pos = appendLine(out, pos, room, snprintf(
        out + pos, room - pos,
        "  als(stk3a5x): suid=%u ev=%u mlux=%d raw=%d st=%u\n"
        "  accel(imu): suid=%u ev=%u m_s2_milli=(%d,%d,%d) st=%u\n",
        gSens.sens[kSensAls].hasSuid ? 1u : 0u, gSens.sens[kSensAls].events,
        gSens.sens[kSensAls].valMilli[0], gSens.sens[kSensAls].valMilli[1], gSens.sens[kSensAls].status,
        gSens.sens[kSensAccel].hasSuid ? 1u : 0u, gSens.sens[kSensAccel].events,
        gSens.sens[kSensAccel].valMilli[0], gSens.sens[kSensAccel].valMilli[1], gSens.sens[kSensAccel].valMilli[2], gSens.sens[kSensAccel].status));
    pos = appendLine(out, pos, room, snprintf(
        out + pos, room - pos,
        "  gyro(imu): suid=%u ev=%u rad_s_milli=(%d,%d,%d) st=%u\n"
        "  mag(mmc/qmc): suid=%u ev=%u uT_milli=(%d,%d,%d) st=%u\n"
        "  hall_see(bu52053): suid=%u ev=%u val=%d closed=%d taps=%u st=%u\n"
        "  orient27: state=%d disp_off=%u\n",
        gSens.sens[kSensGyro].hasSuid ? 1u : 0u, gSens.sens[kSensGyro].events,
        gSens.sens[kSensGyro].valMilli[0], gSens.sens[kSensGyro].valMilli[1], gSens.sens[kSensGyro].valMilli[2], gSens.sens[kSensGyro].status,
        gSens.sens[kSensMag].hasSuid ? 1u : 0u, gSens.sens[kSensMag].events,
        gSens.sens[kSensMag].valMilli[0], gSens.sens[kSensMag].valMilli[1], gSens.sens[kSensMag].valMilli[2], gSens.sens[kSensMag].status,
        gSens.sens[kSensHall].hasSuid ? 1u : 0u, gSens.sens[kSensHall].events,
        gSens.sens[kSensHall].valMilli[0], gSens.prevCoverClosed, gSens.coverPowerTaps, gSens.sens[kSensHall].status,
        gSens.orient.state, gSens.activeDisplayOff ? 1u : 0u));
    if (tb321fu_hid27_qsh_stats && pos + 64u < room) {
        uint32_t qsh[6] = {};
        tb321fu_hid27_qsh_stats(qsh);
        pos = appendLine(out, pos, room, snprintf(
            out + pos, room - pos,
            "  qsh_hid27: accel=%u gyro=%u mag=%u orient=%u(last=%u,spu=%u)\n",
            qsh[0], qsh[1], qsh[2], qsh[3], qsh[4], qsh[5]));
    }
    if (tb321fu_als_hid_stats && pos + 64u < room) {
        uint32_t stHid = 0, reps = 0, errs = 0, gets = 0, sets = 0, mlux = 0;
        tb321fu_als_hid_stats(&stHid, &reps, &errs, &gets, &sets, &mlux);
        pos = appendLine(out, pos, room, snprintf(
            out + pos, room - pos,
            "  als_hid: started=%u reports=%u errors=%u feat_get=%u feat_set=%u last_mlux=%u\n",
            stHid, reps, errs, gets, sets, mlux));
    }
    if (tb321fu_fastrpc_report && pos + 32u < room) {
        pos += tb321fu_fastrpc_report(out + pos, room - pos);
    }
    return static_cast<unsigned>(pos);
}
