// SPDX-License-Identifier: BSD-2-Clause-Patent
// Pure-kernel iPadOS 27.0.1 (24A446) IOHIDDevice publisher for TB321FU Qualcomm SEE
// Accel (0xff00/0x03), Gyro (0xff00/0x09), Compass (0xff00/0x0a), and Orientation (0x0020/0x8a).
// Included inside NativeHidInput.cpp so build-tb321fu-ipados27.py automatically verifies
// every virtual slot against hid-device-24A446.json (207 PAC-authenticated slots).
// The 'ashd' (0x61736864) IOUserClient lives in Tb321fuHidProbe27.cpp (tb321fu_spu_client_open).

#include <IOKit/IOCatalogue.h>
#include <libkern/c++/OSArray.h>
#include <libkern/c++/OSBoolean.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSOrderedSet.h>
#include <libkern/c++/OSUnserialize.h>

extern "C" IOReturn tb321fu_spu_client_open(IOService *provider, task_t task, void *security,
                                            UInt32 type, OSDictionary *properties, IOUserClient **handler);

namespace tb_qsh27 {

enum SensorHidKind : unsigned {
    kKindAccel  = 0u,
    kKindGyro   = 1u,
    kKindMag    = 2u,
    kKindOrient = 3u,
    kKindCount  = 4u,
};

constexpr UInt32 kSpuClientType = 0x61736864u; // 'ashd'
constexpr const char *kSpuPluginType = "7ACF5332-1A35-4893-87CB-BA64E1887FAE";
constexpr const char *kSpuPluginPath = "AppleSPU.kext/PlugIns/AppleSPULib.plugin";

struct KindSpec {
    uint16_t page;
    uint16_t usage;
    const char *product;
};

static const KindSpec kSpecs[kKindCount] = {
    { 0xff00u, 0x03u, "Qcom Accelerometer" },
    { 0xff00u, 0x09u, "Qcom Gyroscope" },
    { 0xff00u, 0x0au, "Qcom Compass" },
    { 0x0020u, 0x8au, "Qcom Orientation" },
};

#define TB_QSH27_INTERVAL \
    0x85, 0x02, 0x05, 0x20, 0x0a, 0x0e, 0x03, 0x0a, 0x1b, 0x03, 0x15, 0x00, 0x27, 0xff, 0xff, 0xff, 0x7f, \
    0x55, 0x00, 0x75, 0x20, 0x95, 0x02, 0xb1, 0x02

#define TB_QSH27_AXES(page_usage, x) \
    0x06, 0x00, 0xff, 0x09, (page_usage), 0xa1, 0x01, TB_QSH27_INTERVAL, 0x85, 0x01, 0x05, 0x20, \
    0x0a, ((x) & 0xff), ((x) >> 8), 0x0a, (((x) + 1) & 0xff), (((x) + 1) >> 8), \
    0x0a, (((x) + 2) & 0xff), (((x) + 2) >> 8), \
    0x17, 0x00, 0x00, 0x00, 0x80, 0x27, 0xff, 0xff, 0xff, 0x7f, 0x55, 0x0c, 0x75, 0x20, 0x95, 0x03, 0x81, 0x02, 0xc0

static const uint8_t kDescAccel[] = { TB_QSH27_AXES(0x03, 0x0453) };
static const uint8_t kDescGyro[]  = { TB_QSH27_AXES(0x09, 0x0457) };
static const uint8_t kDescMag[]   = { TB_QSH27_AXES(0x0a, 0x0485) };
// Device Orientation (0x0020/0x8a): bits 0..6 on 0xff0c/0x64..0x6a + 8-byte us timestamp (0xff15/0x02).
static const uint8_t kDescOrient[] = {
    0x05, 0x20, 0x09, 0x8a, 0xa1, 0x01, 0x85, 0x01, 0x06, 0x0c, 0xff, 0x19, 0x64, 0x29, 0x6a, 0x15, 0x00,
    0x25, 0x01, 0x75, 0x01, 0x95, 0x07, 0x81, 0x02, 0x75, 0x01, 0x95, 0x01, 0x81, 0x03,
    0x06, 0x00, 0xff, 0x09, 0x23, 0xa1, 0x00, 0x15, 0x00, 0x26, 0xff, 0x00, 0x06, 0x15, 0xff, 0x09, 0x02,
    0x95, 0x08, 0x75, 0x08, 0x81, 0x02, 0xc0, 0xc0
};

#undef TB_QSH27_AXES
#undef TB_QSH27_INTERVAL

static const uint8_t *descriptorForKind(unsigned kind, size_t *outLen) {
    switch (kind) {
    case kKindAccel:  if (outLen) *outLen = sizeof(kDescAccel);  return kDescAccel;
    case kKindGyro:   if (outLen) *outLen = sizeof(kDescGyro);   return kDescGyro;
    case kKindMag:    if (outLen) *outLen = sizeof(kDescMag);    return kDescMag;
    case kKindOrient: if (outLen) *outLen = sizeof(kDescOrient); return kDescOrient;
    default:          if (outLen) *outLen = 0;                   return nullptr;
    }
}

static bool installPersonalitiesOnce() {
    static volatile int installed = 0;
    if (__atomic_exchange_n(&installed, 1, __ATOMIC_ACQ_REL)) return true;
    static const char kXml[] =
        "<array>"
        "<dict><key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>IOProbeScore</key><integer>6000</integer>"
        "<key>IOPropertyMatch</key><dict><key>Product</key><string>Qcom Accelerometer</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict><key>DeviceUsagePage</key><integer>65280</integer>"
        "<key>DeviceUsage</key><integer>3</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>65280</integer><key>PrimaryUsage</key><integer>3</integer>"
        "<key>Built-In</key><true/></dict>"
        "<dict><key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>IOProbeScore</key><integer>6000</integer>"
        "<key>IOPropertyMatch</key><dict><key>Product</key><string>Qcom Gyroscope</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict><key>DeviceUsagePage</key><integer>65280</integer>"
        "<key>DeviceUsage</key><integer>9</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>65280</integer><key>PrimaryUsage</key><integer>9</integer>"
        "<key>Built-In</key><true/></dict>"
        "<dict><key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>IOProbeScore</key><integer>6000</integer>"
        "<key>IOPropertyMatch</key><dict><key>Product</key><string>Qcom Compass</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict><key>DeviceUsagePage</key><integer>65280</integer>"
        "<key>DeviceUsage</key><integer>10</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>65280</integer><key>PrimaryUsage</key><integer>10</integer>"
        "<key>Built-In</key><true/></dict>"
        "<dict><key>IOClass</key><string>IOHIDEventDriver</string>"
        "<key>IOProviderClass</key><string>IOHIDInterface</string>"
        "<key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>"
        "<key>IOProbeScore</key><integer>6000</integer>"
        "<key>IOPropertyMatch</key><dict><key>Product</key><string>Qcom Orientation</string></dict>"
        "<key>DeviceUsagePairs</key><array><dict><key>DeviceUsagePage</key><integer>32</integer>"
        "<key>DeviceUsage</key><integer>138</integer></dict></array>"
        "<key>PrimaryUsagePage</key><integer>32</integer><key>PrimaryUsage</key><integer>138</integer>"
        "<key>Built-In</key><true/></dict>"
        "</array>";
    if (!gIOCatalogue) return false;
    OSArray *arr = OSDynamicCast(OSArray, OSUnserializeXML(kXml));
    const bool ok = arr && gIOCatalogue->addDrivers(arr, true);
    OSSafeReleaseNULL(arr);
    IOLog("[TB321FU-QSH27] registered 24A446 sensor HID personalities ok=%u\n", ok ? 1u : 0u);
    return ok;
}

static void stampMicros(uint8_t out[8]) {
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    const uint64_t us = ns / 1000ULL;
    for (unsigned b = 0; b < 8u; ++b) out[b] = static_cast<uint8_t>(us >> (8u * b));
}

} // namespace tb_qsh27

class Tb321fuQshSensor27 : public IOHIDDevice {
    OSDeclareDefaultStructors(Tb321fuQshSensor27)

    unsigned kind = 0u;
    IOWorkLoop *loop = nullptr;
    IOBufferMemoryDescriptor *repBuf = nullptr;

public:
    uint32_t sentReports = 0u;
    uint32_t featureWrites = 0u;
    uint32_t lastIntervalUs = 0u;
    uint64_t lastEmitUs = 0ULL;

    void setKind(unsigned k) { kind = k; }

    bool shouldEmitRawSample() {
        const uint32_t fw = __atomic_load_n(&featureWrites, __ATOMIC_RELAXED);
        const uint32_t iv = __atomic_load_n(&lastIntervalUs, __ATOMIC_RELAXED);
        if (fw == 0u || iv == 0u || iv > 5000000u) return false;
        uint64_t ns = 0;
        absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
        const uint64_t nowUs = ns / 1000ULL;
        const uint64_t prevUs = __atomic_load_n(&lastEmitUs, __ATOMIC_RELAXED);
        if (prevUs != 0ULL && nowUs > prevUs && (nowUs - prevUs) < ((static_cast<uint64_t>(iv) * 3ULL) / 4ULL)) {
            return false;
        }
        __atomic_store_n(&lastEmitUs, nowUs, __ATOMIC_RELAXED);
        return true;
    }

    IOWorkLoop *getWorkLoop() const override { return loop; }
    OSString *newTransportString() const override { return OSString::withCString("ADSP"); }
    OSString *newManufacturerString() const override { return OSString::withCString("Qualcomm"); }
    OSString *newProductString() const override {
        const char *p = (kind < tb_qsh27::kKindCount) ? tb_qsh27::kSpecs[kind].product : "Qcom ADSP Sensor";
        return OSString::withCString(p);
    }

    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override {
        if (!out) return kIOReturnBadArgument;
        size_t len = 0;
        const uint8_t *desc = tb_qsh27::descriptorForKind(kind, &len);
        if (!desc || !len) return kIOReturnUnsupported;
        *out = IOBufferMemoryDescriptor::withBytes(desc, len, kIODirectionNone);
        return *out ? kIOReturnSuccess : kIOReturnNoMemory;
    }

    IOReturn setReport(IOMemoryDescriptor *report, IOHIDReportType reportType, IOOptionBits options) override {
        if (reportType == kIOHIDReportTypeFeature && report) {
            uint8_t buf[12] = {};
            const IOByteCount len = report->getLength() < sizeof(buf) ? report->getLength() : sizeof(buf);
            if (len >= 5u && report->readBytes(0, buf, len) == len) {
                const uint8_t *p = (buf[0] == 2u) ? (buf + 1u) : buf;
                const uint32_t us = static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
                                    (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
                __atomic_store_n(&lastIntervalUs, us, __ATOMIC_RELAXED);
            }
            __atomic_add_fetch(&featureWrites, 1u, __ATOMIC_RELAXED);
            return kIOReturnSuccess;
        }
        return IOHIDDevice::setReport(report, reportType, options);
    }

    IOReturn newUserClient(task_t owningTask, void *securityID, UInt32 type,
                           OSDictionary *properties, IOUserClient **handler) override {
        if (kind == tb_qsh27::kKindOrient && type == tb_qsh27::kSpuClientType) {
            return tb321fu_spu_client_open(this, owningTask, securityID, type, properties, handler);
        }
        return IOHIDDevice::newUserClient(owningTask, securityID, type, properties, handler);
    }

    bool start(IOService *provider) override {
        if (kind >= tb_qsh27::kKindCount) return false;
        loop = IOWorkLoop::workLoop();
        repBuf = IOBufferMemoryDescriptor::withCapacity(32u, kIODirectionNone);
        if (!loop || !repBuf) return false;

        const auto &spec = tb_qsh27::kSpecs[kind];
        setProperty("Built-In", kOSBooleanTrue);
        setProperty("HIDDefaultBehavior", kOSBooleanTrue);
        setProperty("LocationID", static_cast<unsigned long long>(0x51534820u + kind), 32u);
        setProperty("PrimaryUsagePage", static_cast<unsigned long long>(spec.page), 32u);
        setProperty("PrimaryUsage", static_cast<unsigned long long>(spec.usage), 32u);
        if (kind == tb_qsh27::kKindOrient) {
            setProperty("NativeSandboxGrantProcess", "*");
            OSDictionary *plugins = OSDictionary::withCapacity(1);
            OSString *path = OSString::withCString(tb_qsh27::kSpuPluginPath);
            if (plugins && path) {
                plugins->setObject(tb_qsh27::kSpuPluginType, path);
                setProperty("IOCFPlugInTypes", plugins);
            }
            OSSafeReleaseNULL(path);
            OSSafeReleaseNULL(plugins);
        }
        return IOHIDDevice::start(provider);
    }

    void free() override {
        OSSafeReleaseNULL(repBuf);
        OSSafeReleaseNULL(loop);
        IOHIDDevice::free();
    }

    void emitBytes(const uint8_t *bytes, uint32_t len) {
        if (!bytes || !len || !repBuf || len > repBuf->getCapacity()) return;
        if (repBuf->writeBytes(0, bytes, len) != len) return;
        repBuf->setLength(len);
        if (handleReportWithTime(mach_absolute_time(), repBuf, kIOHIDReportTypeInput, 0) == kIOReturnSuccess) {
            __atomic_add_fetch(&sentReports, 1u, __ATOMIC_RELAXED);
        }
    }
};
OSDefineMetaClassAndStructors(Tb321fuQshSensor27, IOHIDDevice)

namespace tb_qsh27 {
static Tb321fuQshSensor27 *volatile gDevs[kKindCount] = {};
static volatile int gLastOrient = 1; // default Portrait (1) once live so SPU query always answers cleanly
static volatile uint32_t gOrientChanges = 0u;
static volatile uint32_t gSpuReplays = 0u;
} // namespace tb_qsh27

extern "C" void tb321fu_sensors_hid27_start(IOService *provider) {
    if (!provider) return;
    tb_qsh27::installPersonalitiesOnce();
    for (unsigned k = 0; k < tb_qsh27::kKindCount; ++k) {
        if (__atomic_load_n(&tb_qsh27::gDevs[k], __ATOMIC_ACQUIRE)) continue;
        auto *dev = new Tb321fuQshSensor27;
        if (!dev) continue;
        dev->setKind(k);
        const bool attached = dev->init() && dev->attach(provider);
        if (attached && dev->start(provider)) {
            __atomic_store_n(&tb_qsh27::gDevs[k], dev, __ATOMIC_RELEASE);
        } else {
            if (attached) dev->detach(provider);
            dev->release();
        }
    }
}

extern "C" void tb321fu_hid27_sensor_sample(unsigned kind, int32_t xE4, int32_t yE4, int32_t zE4) {
    if (kind > tb_qsh27::kKindMag) return;
    auto *dev = __atomic_load_n(&tb_qsh27::gDevs[kind], __ATOMIC_ACQUIRE);
    if (!dev || !dev->shouldEmitRawSample()) return;
    uint8_t r[13];
    r[0] = 1u;
    const int32_t axes[3] = { xE4, yE4, zE4 };
    for (unsigned i = 0; i < 3u; ++i) {
        const uint32_t u = static_cast<uint32_t>(axes[i]);
        r[1u + 4u * i + 0u] = static_cast<uint8_t>(u);
        r[1u + 4u * i + 1u] = static_cast<uint8_t>(u >> 8);
        r[1u + 4u * i + 2u] = static_cast<uint8_t>(u >> 16);
        r[1u + 4u * i + 3u] = static_cast<uint8_t>(u >> 24);
    }
    dev->emitBytes(r, sizeof(r));
}

extern "C" void tb321fu_hid27_set_orientation(int state) {
    if (state < 1 || state > 6) return;
    __atomic_store_n(&tb_qsh27::gLastOrient, state, __ATOMIC_RELEASE);
    __atomic_add_fetch(&tb_qsh27::gOrientChanges, 1u, __ATOMIC_RELAXED);
    auto *dev = __atomic_load_n(&tb_qsh27::gDevs[tb_qsh27::kKindOrient], __ATOMIC_ACQUIRE);
    if (!dev) return;
    uint8_t r[10] = { 1u, static_cast<uint8_t>(1u << state) };
    tb_qsh27::stampMicros(r + 2u);
    dev->emitBytes(r, sizeof(r));
}

extern "C" int tb321fu_hid27_orientation_last(uint8_t reply[9]) {
    const int state = __atomic_load_n(&tb_qsh27::gLastOrient, __ATOMIC_ACQUIRE);
    if (state < 1 || state > 6 || !reply) return 0;
    reply[0] = static_cast<uint8_t>(state);
    tb_qsh27::stampMicros(reply + 1u);
    return 1;
}

extern "C" void tb321fu_hid27_orientation_replay(void) {
    const int state = __atomic_load_n(&tb_qsh27::gLastOrient, __ATOMIC_ACQUIRE);
    auto *dev = __atomic_load_n(&tb_qsh27::gDevs[tb_qsh27::kKindOrient], __ATOMIC_ACQUIRE);
    if (!dev || state < 1 || state > 6) return;
    __atomic_add_fetch(&tb_qsh27::gSpuReplays, 1u, __ATOMIC_RELAXED);
    uint8_t clearRep[10] = { 1u, 0u };
    tb_qsh27::stampMicros(clearRep + 2u);
    dev->emitBytes(clearRep, sizeof(clearRep));
    uint8_t setRep[10] = { 1u, static_cast<uint8_t>(1u << state) };
    tb_qsh27::stampMicros(setRep + 2u);
    dev->emitBytes(setRep, sizeof(setRep));
}

extern "C" void tb321fu_hid27_qsh_stats(uint32_t out[6]) {
    if (!out) return;
    for (unsigned k = 0; k < tb_qsh27::kKindCount; ++k) {
        auto *dev = __atomic_load_n(&tb_qsh27::gDevs[k], __ATOMIC_ACQUIRE);
        out[k] = dev ? __atomic_load_n(&dev->sentReports, __ATOMIC_RELAXED) : 0u;
    }
    out[4] = static_cast<uint32_t>(__atomic_load_n(&tb_qsh27::gLastOrient, __ATOMIC_RELAXED));
    out[5] = __atomic_load_n(&tb_qsh27::gSpuReplays, __ATOMIC_RELAXED);
}
