// SPDX-License-Identifier: BSD-2-Clause-Patent
// Native macOS 27.3 Ambient Light Sensor HID device fed by TB321FU SM8650P ADSP SEE
// Sensortek stk3a5x ("ambient_light") driver.
// Matches stock AppleHIDALSService.kext (AppleUSBALSService) -> AppleHIDALS.plugin -> corebrightnessd.
class Tb321fuAlsHid : public IOHIDDevice {
    OSDeclareDefaultStructors(Tb321fuAlsHid)
    IOWorkLoop *loop = nullptr;
    uint32_t latestMlux = 0;
    uint32_t reportIntervalUs = 250000u;
    uint8_t sensorState = 2u;     // Ready
    uint8_t powerState = 2u;      // D0 Full Power
    uint8_t reportingState = 2u;  // All Events
    bool hasSample = false;
public:
    uint32_t reports = 0, errors = 0, featureGets = 0, featureSets = 0;

    IOWorkLoop *getWorkLoop() const override { return loop; }
    OSString *newTransportString() const override { return OSString::withCString("I2C"); }
    OSString *newManufacturerString() const override { return OSString::withCString("Apple Inc."); }
    OSString *newProductString() const override { return OSString::withCString("TB321FU Ambient Light Sensor"); }
    OSNumber *newVendorIDNumber() const override { return OSNumber::withNumber(0x05acu, 32); }
    OSNumber *newProductIDNumber() const override { return OSNumber::withNumber(0x8650u, 32); }
    OSNumber *newVersionNumber() const override { return OSNumber::withNumber(0x0100u, 32); }
    OSNumber *newLocationIDNumber() const override { return OSNumber::withNumber(0x02000041u, 32); }

    IOReturn newReportDescriptor(IOMemoryDescriptor **out) const override {
        if (!out) return kIOReturnBadArgument;
        // Standard HID Sensor Ambient Light descriptor (Usage Page 0x20, Usage 0x41).
        // Illuminance (0x04D1): Logical 0..100000000 (mlux), Physical 0..100000 (lux), UnitExp 0
        // -> resolution = 1000.0 so AppleUSBALS::retrieveScaledValue yields exact mlux / 1000.0 lux.
        static const uint8_t bytes[] = {
            0x05, 0x20,                         // Usage Page (Sensor)
            0x09, 0x41,                         // Usage (Light: Ambient Light)
            0xa1, 0x01,                         // Collection (Application)
            0x85, 0x01,                         //   Report ID (1)
            0x0a, 0x01, 0x02,                   //   Usage (Sensor State = 0x0201)
            0x15, 0x00, 0x25, 0x06,             //   Logical Min (0), Max (6)
            0x75, 0x08, 0x95, 0x01,             //   Report Size (8), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x0a, 0x0e, 0x03,                   //   Usage (Report Interval = 0x030E)
            0x15, 0x00, 0x27, 0x80, 0x96, 0x98, 0x00, // Logical Min (0), Max (10000000)
            0x75, 0x20, 0x95, 0x01,             //   Report Size (32), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x0a, 0x19, 0x03,                   //   Usage (Power State = 0x0319)
            0x15, 0x00, 0x25, 0x06,             //   Logical Min (0), Max (6)
            0x75, 0x08, 0x95, 0x01,             //   Report Size (8), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x0a, 0x16, 0x03,                   //   Usage (Reporting State = 0x0316)
            0x15, 0x00, 0x25, 0x06,             //   Logical Min (0), Max (6)
            0x75, 0x08, 0x95, 0x01,             //   Report Size (8), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x0a, 0x30, 0x08,                   //   Usage (Connection Type: PC Integrated = 0x0830)
            0x15, 0x00, 0x25, 0x01,             //   Logical Min (0), Max (1)
            0x75, 0x08, 0x95, 0x01,             //   Report Size (8), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x06, 0x15, 0xff,                   //   Usage Page (Apple Sensor Vendor = 0xFF15)
            0x0a, 0x01, 0x01,                   //   Usage (Sensor Location: Front/Display = 0x0101)
            0x15, 0x00, 0x25, 0x01,             //   Logical Min (0), Max (1)
            0x75, 0x08, 0x95, 0x01,             //   Report Size (8), Count (1)
            0xb1, 0x02,                         //   Feature (Data, Var, Abs)
            0x05, 0x20,                         //   Usage Page (Sensor = 0x20)
            0x0a, 0xd1, 0x04,                   //   Usage (Light Illuminance = 0x04D1)
            0x15, 0x00,                         //   Logical Min (0)
            0x27, 0x00, 0xe1, 0xf5, 0x05,       //   Logical Max (100000000 mlux)
            0x35, 0x00,                         //   Physical Min (0)
            0x47, 0xa0, 0x86, 0x01, 0x00,       //   Physical Max (100000 lux)
            0x55, 0x00,                         //   Unit Exponent (0)
            0x75, 0x20, 0x95, 0x01,             //   Report Size (32), Count (1)
            0x81, 0x02,                         //   Input (Data, Var, Abs)
            0xc0                                // End Collection
        };
        *out = IOBufferMemoryDescriptor::withBytes(bytes, sizeof(bytes), kIODirectionNone);
        return *out ? kIOReturnSuccess : kIOReturnNoMemory;
    }

    static void formatAlsContainerUuid(char text[37]) {
        uint64_t seed = 0;
        if (IORegistryEntry *chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane)) {
            OSData *id = OSDynamicCast(OSData, chosen->getProperty("unique-chip-id"));
            if (id && id->getLength() >= sizeof(seed)) memcpy(&seed, id->getBytesNoCopy(), sizeof(seed));
            chosen->release();
        }
        static const char label[] = "builtin-display-container";
        uint8_t u[16];
        uint64_t h = 0xcbf29ce484222325ull;
        for (unsigned i = 0; i < 8; ++i) h = (h ^ ((seed >> (8 * i)) & 0xff)) * 0x100000001b3ull;
        for (unsigned half = 0; half < 2; ++half) {
            for (const char *c = label; *c; ++c) h = (h ^ static_cast<uint8_t>(*c)) * 0x100000001b3ull;
            h = (h ^ half) * 0x100000001b3ull;
            for (unsigned i = 0; i < 8; ++i) u[half * 8 + i] = static_cast<uint8_t>(h >> (8 * i));
        }
        u[6] = static_cast<uint8_t>((u[6] & 0x0f) | 0x50);
        u[8] = static_cast<uint8_t>((u[8] & 0x3f) | 0x80);
        snprintf(text, 37,
                 "%02X%02X%02X%02X-%02X%02X-%02X%02X-%02X%02X-%02X%02X%02X%02X%02X%02X",
                 u[0], u[1], u[2], u[3], u[4], u[5], u[6], u[7],
                 u[8], u[9], u[10], u[11], u[12], u[13], u[14], u[15]);
    }

    static void stampAlsChildren(IORegistryEntry *parent, const char *uuid, unsigned depth) {
        if (!parent || !depth) return;
        OSIterator *it = parent->getChildIterator(gIOServicePlane);
        if (!it) return;
        while (OSObject *obj = it->getNextObject()) {
            IORegistryEntry *child = OSDynamicCast(IORegistryEntry, obj);
            if (!child) continue;
            if (child->metaCast("AppleUSBALSService") || child->metaCast("IOHIDInterface")) {
                child->setProperty("Built-In", kOSBooleanTrue);
                child->setProperty("Placement", 1ULL, 32u);
                child->setProperty("Orientation", 1ULL, 32u);
                if (uuid && uuid[0]) child->setProperty("kUSBContainerID", uuid);
            }
            stampAlsChildren(child, uuid, depth - 1u);
        }
        it->release();
    }

    char containerUuid[37] = {};
    bool childrenStamped = false;

    bool start(IOService *provider) override {
        loop = IOWorkLoop::workLoop();
        if (!loop) return false;
        formatAlsContainerUuid(containerUuid);
        setProperty("Built-In", true);
        setProperty("Placement", 1ULL, 32u);
        setProperty("Orientation", 1ULL, 32u);
        setProperty("SensorLocation", 0ULL, 32u);
        setProperty("kUSBContainerID", containerUuid);
        return IOHIDDevice::start(provider);
    }

    void free() override {
        OSSafeReleaseNULL(loop);
        IOHIDDevice::free();
    }

    IOReturn getReport(IOMemoryDescriptor *report, IOHIDReportType type, IOOptionBits options) override {
        (void)options;
        if (!report) return kIOReturnBadArgument;
        if (type == kIOHIDReportTypeFeature) {
            const uint32_t iv = __atomic_load_n(&reportIntervalUs, __ATOMIC_RELAXED);
            const uint8_t buf[10] = {
                1u,
                __atomic_load_n(&sensorState, __ATOMIC_RELAXED),
                uint8_t(iv), uint8_t(iv >> 8), uint8_t(iv >> 16), uint8_t(iv >> 24),
                __atomic_load_n(&powerState, __ATOMIC_RELAXED),
                __atomic_load_n(&reportingState, __ATOMIC_RELAXED),
                1u, // Connection Type: PC Integrated (0x0830) -> Built-In = 1
                1u, // Location: Front/Display (0xFF15/0x0101)
            };
            const size_t n = report->getLength() < sizeof(buf) ? report->getLength() : sizeof(buf);
            if (report->writeBytes(0, buf, n) != n) return kIOReturnNoSpace;
            __atomic_fetch_add(&featureGets, 1u, __ATOMIC_RELAXED);
            return kIOReturnSuccess;
        }
        if (type == kIOHIDReportTypeInput) {
            const uint32_t v = __atomic_load_n(&latestMlux, __ATOMIC_RELAXED);
            const uint8_t buf[5] = {
                1u, uint8_t(v), uint8_t(v >> 8), uint8_t(v >> 16), uint8_t(v >> 24),
            };
            const size_t n = report->getLength() < sizeof(buf) ? report->getLength() : sizeof(buf);
            if (report->writeBytes(0, buf, n) != n) return kIOReturnNoSpace;
            return kIOReturnSuccess;
        }
        return kIOReturnUnsupported;
    }

    IOReturn setReport(IOMemoryDescriptor *report, IOHIDReportType type, IOOptionBits options) override {
        (void)options;
        if (type != kIOHIDReportTypeFeature || !report) return kIOReturnUnsupported;
        uint8_t buf[8]{};
        const size_t n = report->getLength() < sizeof(buf) ? report->getLength() : sizeof(buf);
        if (n >= 8u && report->readBytes(0, buf, 8u) == 8u && buf[0] == 1u) {
            __atomic_store_n(&sensorState, buf[1], __ATOMIC_RELAXED);
            const uint32_t iv = uint32_t(buf[2]) | (uint32_t(buf[3]) << 8) |
                                (uint32_t(buf[4]) << 16) | (uint32_t(buf[5]) << 24);
            if (iv > 0u && iv <= 10000000u)
                __atomic_store_n(&reportIntervalUs, iv, __ATOMIC_RELAXED);
            __atomic_store_n(&powerState, buf[6], __ATOMIC_RELAXED);
            __atomic_store_n(&reportingState, buf[7], __ATOMIC_RELAXED);
        }
        __atomic_fetch_add(&featureSets, 1u, __ATOMIC_RELAXED);
        return kIOReturnSuccess;
    }

    IOReturn publishMlux(uint32_t mlux) {
        if (!loop) return kIOReturnNotReady;
        __atomic_store_n(&latestMlux, mlux, __ATOMIC_RELEASE);
        return loop->runAction([](OSObject *owner, void *arg0, void *, void *, void *) -> IOReturn {
            auto *self = static_cast<Tb321fuAlsHid *>(owner);
            const uint32_t v = static_cast<uint32_t>(reinterpret_cast<uintptr_t>(arg0));
            const uint8_t payload[5] = {
                1u, uint8_t(v), uint8_t(v >> 8), uint8_t(v >> 16), uint8_t(v >> 24),
            };
            auto *rep = IOBufferMemoryDescriptor::withBytes(payload, sizeof(payload), kIODirectionNone);
            if (!rep) {
                __atomic_fetch_add(&self->errors, 1u, __ATOMIC_RELAXED);
                return kIOReturnNoMemory;
            }
            const IOReturn rc = self->handleReport(rep, kIOHIDReportTypeInput, 0);
            rep->release();
            if (rc == kIOReturnSuccess) {
                if (!self->childrenStamped) {
                    stampAlsChildren(self, self->containerUuid, 3u);
                    if (self->getChildEntry(gIOServicePlane)) {
                        self->childrenStamped = true;
                    }
                }
                self->hasSample = true;
                __atomic_fetch_add(&self->reports, 1u, __ATOMIC_RELAXED);
            } else {
                __atomic_fetch_add(&self->errors, 1u, __ATOMIC_RELAXED);
            }
            return rc;
        }, this, reinterpret_cast<void *>(static_cast<uintptr_t>(mlux)), nullptr, nullptr);
    }

    uint32_t currentMlux() const { return __atomic_load_n(&latestMlux, __ATOMIC_ACQUIRE); }
};
OSDefineMetaClassAndStructors(Tb321fuAlsHid, IOHIDDevice)

static Tb321fuAlsHid *gTbAlsHid = nullptr;

extern "C" void tb321fu_als_start(IOService *provider)
{
    if (!provider || __atomic_load_n(&gTbAlsHid, __ATOMIC_ACQUIRE)) return;
    auto *als = new Tb321fuAlsHid;
    if (!als) return;
    const bool attached = als->init() && als->attach(provider);
    if (attached && als->start(provider)) {
        __atomic_store_n(&gTbAlsHid, als, __ATOMIC_RELEASE);
        IOLog("[TB321FU-ALS] Tb321fuAlsHid started (VID=0x05ac PID=0x8650 Usage=0x20/0x41)\n");
    } else {
        if (attached) als->detach(provider);
        als->release();
    }
}

extern "C" void tb321fu_als_hid_update(int32_t mlux)
{
    auto *als = __atomic_load_n(&gTbAlsHid, __ATOMIC_ACQUIRE);
    if (!als) return;
    uint32_t clamped = mlux <= 0 ? 0u : static_cast<uint32_t>(mlux);
    if (clamped > 100000000u) clamped = 100000000u;
    (void)als->publishMlux(clamped);
}

extern "C" void tb321fu_als_hid_stats(uint32_t *started, uint32_t *reports, uint32_t *errors,
                                      uint32_t *gets, uint32_t *sets, uint32_t *lastMlux)
{
    auto *als = __atomic_load_n(&gTbAlsHid, __ATOMIC_ACQUIRE);
    if (started) *started = als ? 1u : 0u;
    if (reports) *reports = als ? __atomic_load_n(&als->reports, __ATOMIC_RELAXED) : 0u;
    if (errors) *errors = als ? __atomic_load_n(&als->errors, __ATOMIC_RELAXED) : 0u;
    if (gets) *gets = als ? __atomic_load_n(&als->featureGets, __ATOMIC_RELAXED) : 0u;
    if (sets) *sets = als ? __atomic_load_n(&als->featureSets, __ATOMIC_RELAXED) : 0u;
    if (lastMlux) *lastMlux = als ? als->currentMlux() : 0u;
}
