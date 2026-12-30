// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU IOHIDDevice (iPadOS 17.7.11 21H461 arm64 ABI) for Novatek NT36523N 10-finger touch + SPMI buttons.
#include "OriginalHidDeviceABI.h"
#include <IOKit/IOBufferMemoryDescriptor.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <libkern/c++/OSString.h>
#include <libkern/c++/OSIterator.h>
#include <pexpert/pexpert.h>
#include "Tb321fuProfile.h"
#include <string.h>
#if defined(TB321FU_LPASS)
#include <IOKit/IOLib.h>
#include <IOKit/IOCatalogue.h>
#include <libkern/c++/OSUnserialize.h>
#include <libkern/c++/OSArray.h>
#include <kern/thread.h>
#include <libkern/c++/OSCollectionIterator.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSSymbol.h>
#include <libkern/c++/OSSerialize.h>
#include "Tb321fuMotion.h"
#include "Tb321fuMotionObservation.h"
#if defined(TB321FU_ORIENTATION_TIME_TEST)
#include "Tb321fuOrientationTime.h"
// Set before the motion devices are created. Only stream 3 uses this format.
static bool timedOrientation=false;
#if defined(TB321FU_DISPLAY_REFERENCE_USAGE) && (!defined(TB321FU_DISPLAY_CANDIDATE) || TB321FU_DISPLAY_REFERENCE_USAGE!=1 || defined(TB321FU_ORIENTATION_PRIMARY_TEST))
#error Reference orientation usage requires an isolated physical display
#endif
#if defined(TB321FU_ORIENTATION_PRIMARY_TEST) || (defined(TB321FU_DISPLAY_CANDIDATE) && !defined(TB321FU_DISPLAY_REFERENCE_USAGE))
static constexpr bool primaryOrientation=true;
#else
static constexpr bool primaryOrientation=false;
#endif
static unsigned timeProperties=0,timePosts=0;
static uint64_t priorSample=0;
#endif
extern "C" int nt01_sensor_snapshot(unsigned,unsigned *,uint32_t [3],uint64_t *);
struct TbMotionStats {
    int started;
    uint32_t matched,parsed,samples,posts,rejected,errors,lastError;
    uint64_t lastTime;
    int32_t xyz[3];
    uint32_t bits,changes,registered,serviceState,page,usage,flags,descriptor;
    char keys[320],driver[48];
};
static TbMotionStats motionStats[4];
static IORegistryEntry *motionRoots[4]{};
static tb_motion::DirectionTrace motionDirections{};
static tb_motion::Observation motionEvents{};
static uint64_t motionNow(){
    uint64_t t=0;
    __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(t)::"memory");
    return t;
}
#endif

#if defined(TB321FU_ORIENTATION_ATTACH)
#if TB321FU_ORIENTATION_ATTACH!=1 || !defined(TB321FU_ORIENTATION_TIME_TEST) || !defined(TB321FU_LPASS) || \
    !defined(TB321FU_ORIENTATION_PASSIVE_TEST) || defined(TB321FU_MOTION_ORDER) || defined(TB321FU_DISPLAY_CANDIDATE) || \
    defined(TB321FU_ORIENTATION_SEQUENCE_TEST) || defined(TB321FU_ORIENTATION_PRIMARY_TEST)
#error Timed physical orientation registration requires the reference desktop profile
#endif
#include "Tb321fuOrientationStartup.h"
static tb_motion::Startup orientationStartup{};
static void markOrientation(tb_motion::Startup::Step event) {
    orientationStartup.first(event,motionEvents.elapsed(motionNow()));
}
#endif

#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
#if !defined(TB321FU_ORIENTATION_ATTACH) || (defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY != 0)
#error Orientation readiness needs the passive physical attachment profile alone
#endif
static tb_motion::OrientationReady orientationReady{};
#endif
extern "C" void native_hid_input_observed(unsigned, int);
extern "C" void native_hid_live_checkpoint(IOService *);
extern "C" bool native_hid_input_requested(void);
extern "C" void native_touch_set_sink(void (*)(void *), void *) __attribute__((weak_import));
extern "C" void native_buttons_set_sink(void (*)(void *, uint32_t), void *) __attribute__((weak_import));
extern "C" {
extern volatile uint32_t native_touch_seq, native_touch_count, native_touch_hid_reports;
extern volatile int native_touch_xs[12], native_touch_ys[12], native_touch_ids[12];
}

// Report 1: boot keyboard (matches 21H461 IOHIDEventDriver's HID Keyboard Driver personality).
// Report 2: Consumer Control buttons (bit 0 Menu/Home, bit 1 Power, bit 2 Vol+, bit 3 Vol-, bit 4 Mute).
static const unsigned char descriptor[] __attribute__((section("__DATA_CONST,__const"))) = {
    0x05,0x01,0x09,0x06,0xa1,0x01,0x85,0x01,
    0x05,0x07,0x19,0xe0,0x29,0xe7,0x15,0x00,0x25,0x01,
    0x75,0x01,0x95,0x08,0x81,0x02,
    0x75,0x08,0x95,0x01,0x81,0x03,
    0x19,0x00,0x29,0x65,0x15,0x00,0x25,0x65,
    0x75,0x08,0x95,0x06,0x81,0x00,
    0x85,0x02,0x05,0x0c,0x09,0x40,0x09,0x30,0x09,0xe9,0x09,0xea,0x09,0xe2,0x15,0x00,0x25,0x01,
    0x75,0x01,0x95,0x05,0x81,0x02,
    0x75,0x03,0x95,0x01,0x81,0x03,0xc0
};

// Report 3: 10-finger Touch Screen (Tip Switch, Touch Valid, Contact ID, X 0..32767, Y 0..32767, Contact Count).
#define FINGER_DESC \
    0x09,0x22,0xa1,0x02, 0x09,0x42,0x15,0x00,0x25,0x01,0x75,0x01,0x95,0x01,0x81,0x02, 0x09,0x47,0x81,0x02, 0x75,0x06,0x95,0x01,0x81,0x03, \
    0x09,0x51,0x75,0x08,0x95,0x01,0x15,0x00,0x26,0xff,0x00,0x81,0x02, \
    0x05,0x01,0x09,0x30,0x15,0x00,0x26,0xff,0x7f,0x75,0x10,0x95,0x01,0x81,0x02, 0x09,0x31,0x81,0x02, 0x05,0x0d, 0xc0,
static const unsigned char touchDescriptor[] __attribute__((section("__DATA_CONST,__const"))) = {
    0x05,0x0d,0x09,0x04,0xa1,0x01,0x85,0x03,
    FINGER_DESC FINGER_DESC FINGER_DESC FINGER_DESC FINGER_DESC
    FINGER_DESC FINGER_DESC FINGER_DESC FINGER_DESC FINGER_DESC
    0x09,0x54,0x75,0x08,0x95,0x01,0x15,0x00,0x26,0xff,0x00,0x81,0x02,0xc0
};
#define TOUCH_FINGERS 10

// Edge gesture interposer for IOHIDFamily-2031.120.4 (21H461 arm64, zero PAC):
// Sets kIOHIDDigitizerEventFromEdgeTip (0x800) on contacts starting within 48 px of any panel edge
// (1600x2560 TB321FU panel) so SpringBoard swipe-up unlock, Home, and Switcher gestures trigger.
namespace edge {
enum { kSlots = 256, kDispatch = 198, kGetType = 18, kGetInteger = 23, kSetInteger = 24, kGetFixed = 25, kContacts = 256 };
enum : uint32_t { kDigitizer = 11, kX = 0xB0000, kY = 0xB0001, kIndex = 0xB0005, kMask = 0xB0007, kTouch = 0xB0009, kMaskTouch = 2, kFromEdgeTip = 0x800 };
static const int32_t kEdgeX = 48 * 65536 / 1600;
static const int32_t kEdgeY = 48 * 65536 / 2560;
static uintptr_t originalDispatch = 0;
static bool fromEdge[kContacts];
extern "C" {
volatile uint32_t native_touch_edge_stats[4];
volatile uint32_t native_touch_hid_multi[3];
}

template <typename R, typename... A> static R call(void *object, unsigned slot, A... args) {
    return reinterpret_cast<R (*)(void *, A...)>((*reinterpret_cast<uintptr_t **>(object))[slot])(object, args...);
}

static bool mark(void *child) {
    if (call<uint32_t, IOOptionBits>(child, kGetType, 0) != kDigitizer) return false;
    const uint32_t index = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(child, kGetInteger, kIndex, 0));
    if (index >= kContacts) { native_touch_edge_stats[3] = native_touch_edge_stats[3] + 1; return false; }
    const uint32_t mask = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(child, kGetInteger, kMask, 0));
    const bool touch = call<int32_t, uint32_t, IOOptionBits>(child, kGetInteger, kTouch, 0) != 0;
    if ((mask & kMaskTouch) && touch) {
        const int32_t x = call<int32_t, uint32_t, IOOptionBits>(child, kGetFixed, kX, 0);
        const int32_t y = call<int32_t, uint32_t, IOOptionBits>(child, kGetFixed, kY, 0);
        fromEdge[index] = (x < kEdgeX || x > 65536 - kEdgeX || y < kEdgeY || y > 65536 - kEdgeY);
        native_touch_edge_stats[1] = native_touch_edge_stats[1] + 1;
        if (fromEdge[index]) native_touch_edge_stats[2] = native_touch_edge_stats[2] + 1;
    }
    const bool edged = fromEdge[index];
    if (edged) call<void, uint32_t, int32_t, IOOptionBits>(child, kSetInteger, kMask, static_cast<int32_t>(mask | kFromEdgeTip), 0);
    if (!touch && (mask & kMaskTouch)) fromEdge[index] = false;
    return edged;
}

static void dispatch(IOService *self, OSObject *event, IOOptionBits options) {
    if (event && call<uint32_t, IOOptionBits>(event, kGetType, 0) == kDigitizer) {
        OSArray *children = *reinterpret_cast<OSArray **>(reinterpret_cast<uint8_t *>(event) + 24);
        if (children && OSDynamicCast(OSArray, children) && children->getCount()) {
            bool any = false;
            for (unsigned i = 0; i < children->getCount(); ++i) {
                OSObject *child = children->getObject(i);
                if (child && child->metaCast("IOHIDEvent")) any |= mark(child);
                else native_touch_edge_stats[3] = native_touch_edge_stats[3] + 1;
            }
            if (any) {
                const uint32_t mask = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(event, kGetInteger, kMask, 0));
                call<void, uint32_t, int32_t, IOOptionBits>(event, kSetInteger, kMask, static_cast<int32_t>(mask | kFromEdgeTip), 0);
            }
        } else if (!children) {
            mark(event);
        }
    }
    reinterpret_cast<void (*)(IOService *, OSObject *, IOOptionBits)>(originalDispatch)(self, event, options);
}

static void install(IORegistryEntry *driver) {
    if (originalDispatch || !driver) return;
    uintptr_t *table = *reinterpret_cast<uintptr_t **>(driver);
    uintptr_t *copy = static_cast<uintptr_t *>(IOMallocData(kSlots * sizeof(uintptr_t)));
    if (!copy) return;
    memcpy(copy, table, kSlots * sizeof(uintptr_t));
    originalDispatch = copy[kDispatch];
    copy[kDispatch] = reinterpret_cast<uintptr_t>(&dispatch);
    __asm__ volatile("dmb ish" ::: "memory");
    *reinterpret_cast<uintptr_t **>(driver) = copy;
    native_touch_edge_stats[0] = 1;
}
}  // namespace edge

#if defined(TB321FU_LPASS) && defined(TB321FU_ORIENTATION_TIME_TEST) && !defined(TB321FU_ORIENTATION_PASSIVE_TEST)
// Read-only orientation child probe for the timed direction test. The wrapper
// always calls the original dispatch exactly once and never changes an event.
namespace orientationProbe {
enum : unsigned { kSampled = 24, kDispatch = 198, kGetType = 18, kGetInteger = 23, kGetData = 27 };
enum : uint32_t { kTypeOrientation = 10, kTypeVendor = 1,
                  kFieldUsagePage = 0x10000, kFieldUsage = 0x10001,
                  kFieldDataLength = 0x10003, kFieldData = 0x10004, kFieldOrientationCM = 0xa0004 };
struct Sample {
    uint32_t sequence, children, childType, page, usage, length;
    int32_t cm;
    uint64_t data;
};
static uintptr_t originalDispatch = 0;
static bool installed = false;
static Sample samples[kSampled]{};
static volatile unsigned eventCount = 0, withChildren = 0, expected = 0, other = 0, dropped = 0, stored = 0;
template <typename R, typename... A> static R call(void *object, unsigned slot, A... args) {
    return reinterpret_cast<R (*)(void *, A...)>((*reinterpret_cast<uintptr_t **>(object))[slot])(object, args...);
}
static void dispatch(IOService *self, OSObject *event, IOOptionBits options) {
    const bool orientation = event && call<uint32_t, IOOptionBits>(event, kGetType, 0) == kTypeOrientation;
    // Original dispatch appends IOHIDEventDriver's pending vendor child before
    // forwarding to the superclass, so read children only after it returns.
    reinterpret_cast<void (*)(IOService *, OSObject *, IOOptionBits)>(originalDispatch)(self, event, options);
    if (orientation) {
        const unsigned n = __atomic_add_fetch(&eventCount, 1u, __ATOMIC_ACQ_REL);
        uint32_t children = 0, childType = 0, page = 0, usage = 0, length = 0;
        uint64_t data = 0;
        OSArray *array = *reinterpret_cast<OSArray **>(reinterpret_cast<uint8_t *>(event) + 24);
        if (array && OSDynamicCast(OSArray, array) && array->getCount()) {
            children = array->getCount();
            OSObject *first = array->getObject(0);
            if (first && first->metaCast("IOHIDEvent")) {
                childType = call<uint32_t, IOOptionBits>(first, kGetType, 0);
                page = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(first, kGetInteger, kFieldUsagePage, 0));
                usage = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(first, kGetInteger, kFieldUsage, 0));
                length = static_cast<uint32_t>(call<int32_t, uint32_t, IOOptionBits>(first, kGetInteger, kFieldDataLength, 0));
                if (page == 0xff15 && usage == 2 && length == 8) {
                    const uint8_t *p = call<const uint8_t *, uint32_t, IOOptionBits>(first, kGetData, kFieldData, 0);
                    if (p) memcpy(&data, p, sizeof data);
                }
            }
        }
        const int32_t cm = call<int32_t, uint32_t, IOOptionBits>(event, kGetInteger, kFieldOrientationCM, 0);
        if (children) __atomic_add_fetch(&withChildren, 1u, __ATOMIC_RELAXED);
        if (children >= 1 && childType == kTypeVendor && page == 0xff15 && usage == 2 && length == 8)
            __atomic_add_fetch(&expected, 1u, __ATOMIC_RELAXED);
        else if (children)
            __atomic_add_fetch(&other, 1u, __ATOMIC_RELAXED);
        if (n <= kSampled) {
            Sample &s = samples[n - 1];
            s.sequence = n; s.children = children; s.childType = childType;
            s.page = page; s.usage = usage; s.length = length; s.cm = cm; s.data = data;
            __atomic_store_n(&stored, n, __ATOMIC_RELEASE);
        } else {
            __atomic_add_fetch(&dropped, 1u, __ATOMIC_RELAXED);
        }
    }
}
static void install(IORegistryEntry *driver) {
    if (installed || originalDispatch || !driver) return;
    uintptr_t *table = *reinterpret_cast<uintptr_t **>(driver);
    uintptr_t *copy = static_cast<uintptr_t *>(IOMallocData(256 * sizeof(uintptr_t)));
    if (!copy) return;
    memcpy(copy, table, 256 * sizeof(uintptr_t));
    originalDispatch = copy[kDispatch];
    if (!originalDispatch) { IOFreeData(copy, 256 * sizeof(uintptr_t)); return; }
    copy[kDispatch] = reinterpret_cast<uintptr_t>(&dispatch);
    __asm__ volatile("dmb ish" ::: "memory");
    *reinterpret_cast<uintptr_t **>(driver) = copy;
    __atomic_store_n(&installed, true, __ATOMIC_RELEASE);
}
static void report() {
    const unsigned events = __atomic_load_n(&eventCount, __ATOMIC_ACQUIRE);
    const unsigned saved = __atomic_load_n(&stored, __ATOMIC_ACQUIRE);
    printf("[TB321FU-ORIENT-CHILDREN] installed=%u events=%u stored=%u with_children=%u expected=%u other=%u dropped=%u\n",
           __atomic_load_n(&installed, __ATOMIC_ACQUIRE) ? 1u : 0u, events, saved,
           __atomic_load_n(&withChildren, __ATOMIC_ACQUIRE), __atomic_load_n(&expected, __ATOMIC_ACQUIRE),
           __atomic_load_n(&other, __ATOMIC_ACQUIRE), __atomic_load_n(&dropped, __ATOMIC_ACQUIRE));
    for (unsigned i = 0; i < saved && i < kSampled; ++i) {
        const Sample &s = samples[i];
        printf("[TB321FU-ORIENT-CHILD] n=%u children=%u child_type=%u page=%x usage=%x length=%u cm=%d data=%llx\n",
               s.sequence, s.children, s.childType, s.page, s.usage, s.length, s.cm,
               (unsigned long long)s.data);
    }
}
}  // namespace orientationProbe
#endif

#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
namespace touchRetry {
struct Counters {
    unsigned ready, createFailed, queued, armFailed, fired, fallback, sent, errors;
};
static Counters counts{};
static inline void count(unsigned &n) { (void)__atomic_add_fetch(&n, 1u, __ATOMIC_RELEASE); }
#if defined(TB321FU_LPASS)
static void report() {
    static unsigned reported;
    if (__atomic_exchange_n(&reported, 1u, __ATOMIC_ACQ_REL)) return;
    // Read outcomes before their causes. Counters are cumulative and may
    // advance during this snapshot. Never block an input work loop here.
    const unsigned sent = __atomic_load_n(&counts.sent, __ATOMIC_ACQUIRE);
    const unsigned errors = __atomic_load_n(&counts.errors, __ATOMIC_ACQUIRE);
    const unsigned fired = __atomic_load_n(&counts.fired, __ATOMIC_ACQUIRE);
    const unsigned fallback = __atomic_load_n(&counts.fallback, __ATOMIC_ACQUIRE);
    const unsigned queued = __atomic_load_n(&counts.queued, __ATOMIC_ACQUIRE);
    const unsigned armFailed = __atomic_load_n(&counts.armFailed, __ATOMIC_ACQUIRE);
    const unsigned ready = __atomic_load_n(&counts.ready, __ATOMIC_ACQUIRE);
    const unsigned createFailed = __atomic_load_n(&counts.createFailed, __ATOMIC_ACQUIRE);
    printf("[TB321FU-TOUCH-RETRY] ready=%u create_failed=%u queued=%u arm_failed=%u fired=%u fallback=%u sent=%u errors=%u\n",
           ready, createFailed, queued, armFailed, fired, fallback, sent, errors);
}
#endif
} // namespace touchRetry
#endif
class NativeHidInput : public IOHIDDevice {
    OSDeclareDefaultStructors(NativeHidInput)
    IOWorkLoop *inputLoop = nullptr;
    IOTimerEventSource *timer = nullptr;
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
    IOTimerEventSource *releaseTimer = nullptr;
    bool releaseStopped = false;
#endif
    bool down = false;
    uint8_t buttons = 0;
#if defined(TB321FU_LPASS)
#include "Tb321fuMotionInput.inc"
#else
    static constexpr unsigned motion=0;
#endif
    bool touchEnabled = false;
    bool touchOnly = false;
    bool eventDriverFound = false;
    bool releasePending = false;
    uint32_t releaseSeq = 0;
    uint32_t lastSeq = 0;
    int prevIds[TOUCH_FINGERS] = {-1,-1,-1,-1,-1,-1,-1,-1,-1,-1};
    int prevX[TOUCH_FINGERS] = {}, prevY[TOUCH_FINGERS] = {};

    static unsigned transformCoordinate(int value, int maximum) {
        if (value < 0) value = 0;
        if (value > maximum) value = maximum;
        return static_cast<unsigned>((static_cast<long long>(value) * 32767LL) / maximum);
    }

    static void touchNotify(void *context) {
        NativeHidInput *self = static_cast<NativeHidInput *>(context);
        if (self && self->inputLoop) self->inputLoop->runAction(&NativeHidInput::touchAction, self);
    }

    static IOReturn touchAction(OSObject *owner, void *, void *, void *, void *) {
        NativeHidInput *self = OSDynamicCast(NativeHidInput, owner);
        if (self) self->touchSend();
        return kIOReturnSuccess;
    }

    void touchSend(bool releaseOnly = false) {
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (releaseStopped) return;
#endif
        if (!hasEventDriverCached()) return;
        const uint32_t before = __atomic_load_n(&native_touch_seq, __ATOMIC_ACQUIRE);
        if ((before & 1u) || before == lastSeq) return;
        if (releaseOnly && before != releaseSeq) return;
        unsigned count = native_touch_count;
        if (count > TOUCH_FINGERS) count = TOUCH_FINGERS;
        int ids[TOUCH_FINGERS], xs[TOUCH_FINGERS], ys[TOUCH_FINGERS];
        for (unsigned i = 0; i < count; ++i) {
            ids[i] = native_touch_ids[i];
            xs[i] = native_touch_xs[i];
            ys[i] = native_touch_ys[i];
        }
        __asm__ volatile("dmb ish" ::: "memory");
        if (__atomic_load_n(&native_touch_seq, __ATOMIC_RELAXED) != before) return;

        unsigned char report[1 + TOUCH_FINGERS * 6 + 1] = {3};
        unsigned slot = 0;
        int nextIds[TOUCH_FINGERS], nextX[TOUCH_FINGERS], nextY[TOUCH_FINGERS];
        for (unsigned i = 0; i < count && slot < TOUCH_FINGERS; ++i, ++slot) {
            const unsigned x = transformCoordinate(xs[i], 16000);
            const unsigned y = transformCoordinate(ys[i], 25600);
            unsigned char *f = report + 1 + slot * 6;
            f[0] = 3;  // Tip Switch | Touch Valid
            f[1] = static_cast<unsigned char>(ids[i] & 0xff);
            f[2] = static_cast<unsigned char>(x);
            f[3] = static_cast<unsigned char>(x >> 8);
            f[4] = static_cast<unsigned char>(y);
            f[5] = static_cast<unsigned char>(y >> 8);
            nextIds[slot] = ids[i]; nextX[slot] = static_cast<int>(x); nextY[slot] = static_cast<int>(y);
        }
        const unsigned downCount = slot;

        for (unsigned j = 0; j < TOUCH_FINGERS; ++j) {
            const int id = prevIds[j];
            if (id < 0) continue;
            bool kept = false;
            for (unsigned i = 0; i < downCount && !kept; ++i) kept = ((ids[i] & 0xff) == (id & 0xff));
            if (kept || slot >= TOUCH_FINGERS) continue;
            unsigned char *f = report + 1 + slot * 6;
            f[0] = 2;  // Tip up | Touch Valid
            f[1] = static_cast<unsigned char>(id & 0xff);
            f[2] = static_cast<unsigned char>(prevX[j]);
            f[3] = static_cast<unsigned char>(prevX[j] >> 8);
            f[4] = static_cast<unsigned char>(prevY[j]);
            f[5] = static_cast<unsigned char>(prevY[j] >> 8);
            ++slot;
        }
        if (!slot) { lastSeq = before; releasePending = false; return; }
        report[1 + TOUCH_FINGERS * 6] = static_cast<unsigned char>(slot);
        IOBufferMemoryDescriptor *buf = IOBufferMemoryDescriptor::withBytes(report, sizeof(report), kIODirectionNone);
        IOReturn res = buf ? handleReport(buf, 0, 0) : kIOReturnNoMemory;
        OSSafeReleaseNULL(buf);
        native_hid_input_observed(6, res);
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (releaseOnly)
            touchRetry::count(res == kIOReturnSuccess ? touchRetry::counts.sent : touchRetry::counts.errors);
        if (releaseStopped) return;
#endif
        if (res != kIOReturnSuccess) {
            // A lift can be the last frame even while other fingers stay
            // still. Retry this exact sequence once. Never replay a press
            // or movement on the timer.
            releasePending = !releaseOnly && slot > downCount;
            for (unsigned i = 0; releasePending && i < downCount; ++i) {
                bool held = false;
                for (unsigned j = 0; j < TOUCH_FINGERS; ++j) {
                    if (nextIds[i] == prevIds[j] && nextX[i] == prevX[j] && nextY[i] == prevY[j]) {
                        held = true;
                        break;
                    }
                }
                if (!held) releasePending = false;
            }
            if (releasePending) releaseSeq = before;
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
            // Leave the existing periodic timer and button deadline alone.
            if (releasePending && releaseTimer) {
                const IOReturn rc = releaseTimer->setTimeoutMS(4);
                touchRetry::count(rc == kIOReturnSuccess ? touchRetry::counts.queued : touchRetry::counts.armFailed);
            }
#endif
            return;
        }
        lastSeq = before;
        releasePending = false;
        for (unsigned j = 0; j < TOUCH_FINGERS; ++j) {
            prevIds[j] = (j < downCount) ? nextIds[j] : -1;
            if (j < downCount) { prevX[j] = nextX[j]; prevY[j] = nextY[j]; }
        }
        if (downCount >= 2u) edge::native_touch_hid_multi[0] = edge::native_touch_hid_multi[0] + 1;
        if (downCount > edge::native_touch_hid_multi[1]) edge::native_touch_hid_multi[1] = downCount;
        edge::native_touch_hid_multi[2] = edge::native_touch_hid_multi[2] + (slot - downCount);
        native_touch_hid_reports = native_touch_hid_reports + 1;
    }

#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
    static void releaseTick(OSObject *owner, IOTimerEventSource *source) {
        auto *self = OSDynamicCast(NativeHidInput, owner);
        if (!self || self->releaseStopped || source != self->releaseTimer) return;
        touchRetry::count(touchRetry::counts.fired);
        self->retryTouchRelease();
    }

    // The normal touch action and both timer callbacks run behind this
    // same work-loop gate. Detach the pointer before dropping the gate.
    static IOReturn quiesceRelease(OSObject *owner, void *out, void *, void *, void *) {
        auto *self = static_cast<NativeHidInput *>(owner);
        self->releaseStopped = true;
        self->releasePending = false;
        auto *source = self->releaseTimer;
        self->releaseTimer = nullptr;
        if (source) source->cancelTimeout();
        *static_cast<IOTimerEventSource **>(out) = source;
        return kIOReturnSuccess;
    }
#endif
    void retryTouchRelease() {
        if (!releasePending) return;
        releasePending = false;
        touchSend(true);
    }

    static void buttonsNotify(void *context, uint32_t mask) {
        NativeHidInput *self = static_cast<NativeHidInput *>(context);
        if (self && self->inputLoop) self->inputLoop->runAction(&NativeHidInput::buttonsAction, self, reinterpret_cast<void *>(static_cast<uintptr_t>(mask)));
    }

    static IOReturn buttonsAction(OSObject *owner, void *mask, void *, void *, void *) {
        NativeHidInput *self = OSDynamicCast(NativeHidInput, owner);
        if (!self) return kIOReturnSuccess;
        self->buttons = static_cast<uint8_t>(reinterpret_cast<uintptr_t>(mask) & 0x1eu);
        if (!self->hasEventDriverCached()) return kIOReturnSuccess;
        unsigned char report[] = {2, static_cast<unsigned char>((self->down ? 1u : 0u) | self->buttons)};
        IOBufferMemoryDescriptor *buf = IOBufferMemoryDescriptor::withBytes(report, sizeof(report), kIODirectionNone);
        IOReturn res = buf ? self->handleReport(buf, 0, 0) : kIOReturnNoMemory;
        OSSafeReleaseNULL(buf);
        native_hid_input_observed(4, res);
        return kIOReturnSuccess;
    }

    bool hasEventDriverCached() {
        if (!eventDriverFound) {
            IORegistryEntry *driver = eventDriver(this, 4);
            eventDriverFound = (driver != nullptr);
            if (driver && (touchEnabled || touchOnly)) edge::install(driver);
        }
        return eventDriverFound;
    }

    static IORegistryEntry *eventDriver(IORegistryEntry *parent, unsigned depth) {
        if (!depth) return nullptr;
        OSIterator *it = parent->getChildIterator(gIOServicePlane);
        if (!it) return nullptr;
        IORegistryEntry *found = nullptr;
        while (OSObject *child = it->getNextObject()) {
            IORegistryEntry *entry = OSDynamicCast(IORegistryEntry, child);
            if (!entry) continue;
            found = entry->metaCast("IOHIDEventDriver") ? entry : eventDriver(entry, depth - 1);
            if (found) break;
        }
        it->release();
        return found;
    }

    static void tick(OSObject *owner, IOTimerEventSource *source) {
        NativeHidInput *self = OSDynamicCast(NativeHidInput, owner);
        if (!self) return;
#if defined(TB321FU_LPASS)
        if(self->motion) {self->motionTick(source);return;}
#endif
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (self->releaseStopped) return;
#endif
        native_hid_live_checkpoint(self);
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (self->releasePending) touchRetry::count(touchRetry::counts.fallback);
#endif
        self->retryTouchRelease();
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (self->releaseStopped) return;
#endif
        if (self->touchOnly) { source->setTimeoutMS(1000); return; }
        if (!self->down && !self->hasEventDriverCached()) {
            native_hid_input_observed(3, 0);
            source->setTimeoutMS(1000);
            return;
        }
        native_hid_input_observed(3, 1);
        if (!self->down && !native_hid_input_requested()) { source->setTimeoutMS(1000); return; }
        unsigned char report[] = {2, static_cast<unsigned char>((self->down ? 0u : 1u) | self->buttons)};
        IOBufferMemoryDescriptor *buf = IOBufferMemoryDescriptor::withBytes(report, sizeof(report), kIODirectionNone);
        IOReturn res = buf ? self->handleReport(buf, 0, 0) : kIOReturnNoMemory;
        OSSafeReleaseNULL(buf);
        native_hid_input_observed(self->down ? 5 : 4, res);
        if (!self->down) { self->down = true; source->setTimeoutMS(100); }
        else             { self->down = false; source->setTimeoutMS(1000); }
    }

public:
#if defined(TB321FU_LPASS)
    void useMotion(unsigned stream) {motion=stream;}
#endif
    void setTouchOnly() { touchOnly = true; }
    IOWorkLoop *getWorkLoop() const override { return inputLoop; }
    OSString *newTransportString() const override { return OSString::withCString((motion || touchOnly) ? "SPI" : "Virtual"); }
    OSString *newProductString() const override {
#if defined(TB321FU_LPASS)
        if(motion)return OSString::withCString(motion==1?"TB321FU LSM6DSO Accelerometer":
                                                motion==2?"TB321FU LSM6DSO Gyroscope":"TB321FU Device Orientation");
#endif
        return OSString::withCString(touchOnly ? "TB321FU Touch Digitizer" : "TB321FU HID Input"); }

    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override {
        if (!out) return kIOReturnBadArgument;
#if defined(TB321FU_LPASS)
        if(motion) {
#if defined(TB321FU_ORIENTATION_TIME_TEST)
            uint8_t desc[tb_motion::timedDescriptorBytes]={};
            unsigned n=motion==tb_motion::orientation && timedOrientation ?
                tb_motion::timedDescriptor(desc,sizeof desc,primaryOrientation) : tb_motion::makeDescriptor(motion,desc,sizeof desc);
#else
            uint8_t desc[tb_motion::descriptorBytes]={};
            unsigned n=tb_motion::makeDescriptor(motion,desc,sizeof desc);
#endif
            motionStats[motion].descriptor=n;
            *out=n?IOBufferMemoryDescriptor::withBytes(desc,n,kIODirectionNone):nullptr;
            return *out?kIOReturnSuccess:kIOReturnNoMemory;
        }
#endif
        unsigned char combined[sizeof(descriptor) + sizeof(touchDescriptor)];
        size_t size = 0;
        if (touchOnly) {
            size = sizeof(touchDescriptor);
            memcpy(combined, touchDescriptor, size);
        } else {
            size = sizeof(descriptor);
            memcpy(combined, descriptor, size);
            if (touchEnabled) {
                memcpy(combined + size, touchDescriptor, sizeof(touchDescriptor));
                size += sizeof(touchDescriptor);
            }
        }
        *out = IOBufferMemoryDescriptor::withBytes(combined, size, kIODirectionNone);
        return *out ? kIOReturnSuccess : kIOReturnNoMemory;
    }

    bool start(IOService *provider) override {
        inputLoop = IOWorkLoop::workLoop();
        if (!inputLoop) return false;
        if (!setProperty("HIDDefaultBehavior", true)) return false;
        unsigned touchHid = 0, touchStage = 0;
        PE_parse_boot_argn("touch-hid", &touchHid, sizeof(touchHid));
        PE_parse_boot_argn("touch", &touchStage, sizeof(touchStage));
        touchEnabled = !motion && ((touchHid == 1u) || (touchStage >= 4u));
        if(motion && !setProperty("Built-In",true))return false;
        if (touchOnly || touchEnabled) {
            setProperty("Built-In", true);
            setProperty("DisplayIntegrated", true);
            setProperty("DigitizerCollectionDispatch", true);
        }
        if (!IOHIDDevice::start(provider)) return false;
        timer = IOTimerEventSource::timerEventSource(this, tick);
        if (!timer || inputLoop->addEventSource(timer) != kIOReturnSuccess) {
            OSSafeReleaseNULL(timer);
            IOHIDDevice::stop(provider);
            return false;
        }
        if(motion) {
            timer->setTimeoutMS(200);
            return true;
        }
        if ((touchOnly || touchEnabled) && &native_touch_set_sink) {
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
            releaseTimer = IOTimerEventSource::timerEventSource(this, releaseTick);
            if (releaseTimer && inputLoop->addEventSource(releaseTimer) != kIOReturnSuccess) {
                OSSafeReleaseNULL(releaseTimer);
            }
            touchRetry::count(releaseTimer ? touchRetry::counts.ready : touchRetry::counts.createFailed);
#endif
            native_touch_set_sink(&NativeHidInput::touchNotify, this);
        }
        if (!motion && !touchOnly && &native_buttons_set_sink) {
            native_buttons_set_sink(&NativeHidInput::buttonsNotify, this);
        }
        setProperty("OfflineInputProbe", true);
        native_hid_input_observed(2, 0);
        timer->setTimeoutMS(500);
        return true;
    }

    void stop(IOService *provider) override {
        if ((touchOnly || touchEnabled) && &native_touch_set_sink) native_touch_set_sink(nullptr, nullptr);
        if (!motion && !touchOnly && &native_buttons_set_sink) native_buttons_set_sink(nullptr, nullptr);
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
        if (inputLoop && (touchOnly || touchEnabled)) {
            IOTimerEventSource *detached = nullptr;
            inputLoop->runAction(&NativeHidInput::quiesceRelease, this, &detached);
            if (detached) {
                inputLoop->removeEventSource(detached);
                OSSafeReleaseNULL(detached);
            }
        }
#endif
        if (timer) { timer->cancelTimeout(); inputLoop->removeEventSource(timer); OSSafeReleaseNULL(timer); }
        IOHIDDevice::stop(provider);
    }

    void free() override {
        OSSafeReleaseNULL(inputLoop);
        IOHIDDevice::free();
    }
};

OSDefineMetaClassAndStructors(NativeHidInput, IOHIDDevice)
extern "C" IOService *native_hid_input_allocate(void) { return new NativeHidInput; }
extern "C" IOService *native_hid_touch_allocate(void) { NativeHidInput *d = new NativeHidInput; if (d) d->setTouchOnly(); return d; }

#if defined(TB321FU_LPASS)
#include "Tb321fuMotionService.inc"
#endif
