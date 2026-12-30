// SPDX-License-Identifier: BSD-2-Clause-Patent
// Exercise the real GET worker and registry readback against a synthetic
// GLINK peer. Codes for the seven wire properties are asserted separately.
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include "Tb321fuBatteryGet.h"

struct Sample { int32_t status, present, capacity, voltage, online, temp, current, percent; };
static const Sample archived[] = {
#include "battery-archive.inc"
};
static constexpr Sample charging{1,1,9900,4410000,1,3150,0,99};
static constexpr Sample full{4,1,10000,4410000,1,3470,0,100};
static constexpr Sample discharging{2,1,9900,4350000,0,3160,0,99};
static std::vector<Sample> inputs;
static unsigned rounds, sends, faultAt, registrations, updates, observed;
static const char *faultKey;
enum class Fault { None, TempTimeout, TempRejected, Reconnect };
static Fault fault;
static bool badTemperature() {
    return rounds == 2 && (fault == Fault::TempTimeout || fault == Fault::TempRejected);
}

struct OSObject {
    virtual ~OSObject() = default;
    virtual bool isEqualTo(const OSObject *other) const { return this == other; }
};
template<class T> using OSPtr = T *;
static OSObject yes, no;
static auto *kOSBooleanTrue = &yes;
static auto *kOSBooleanFalse = &no;
struct OSNumber final : OSObject {
    uint32_t value = 0;
    static OSNumber *withNumber(uint32_t v, unsigned bits) {
        assert(bits == 32);
        auto *n = new OSNumber;
        n->value = v;
        return n;
    }
    void release() { delete this; }
    uint32_t unsigned32BitValue() { return value; }
    bool isEqualTo(const OSObject *other) const override {
        auto *number = dynamic_cast<const OSNumber *>(other);
        return number && number->value == value;
    }
};
struct OSSymbol final : OSObject {
    const char *text;
    explicit OSSymbol(const char *value) : text(value) {}
    static const OSSymbol *withCString(const char *s) { return new OSSymbol{s}; }
    void release() const { delete this; }
};
#define OSDeclareDefaultStructors(type)
#define OSDefineMetaClassAndStructors(type, parent)
#define OSDynamicCast(type, value) dynamic_cast<type *>(value)
#define OSTypeAlloc(type) new type
#define OSSafeReleaseNULL(p) do { delete (p); (p) = nullptr; } while (0)
#if defined(TB_ROUND9_REAL_XNU)
#include "battery-xnu-keys.inc"
#else
#define kIOPMPSCurrentCapacityKey "CurrentCapacity"
#define kIOPMPSMaxCapacityKey "MaxCapacity"
#define kIOPMPSExternalConnectedKey "ExternalConnected"
#define kIOPMPSIsChargingKey "IsCharging"
#define kIOPMPSBatteryInstalledKey "BatteryInstalled"
#define kIOPMPSVoltageKey "Voltage"
#define kIOPMFullyChargedKey "FullyCharged"
#define kIOPMPSBatteryTemperatureKey "Temperature"
#endif
constexpr unsigned kIOServiceSynchronous = 1, kIOServiceRegisteredState = 2;
struct IOService {
    static IOService *getPlatform() { static IOService p; return &p; }
};
struct Dictionary {
    std::map<std::string,OSNumber> nums;
    std::map<std::string,OSObject *> flags;
    OSObject *getObject(const char *k) {
        auto n = nums.find(k);
        if (n != nums.end()) return &n->second;
        auto b = flags.find(k);
        return b == flags.end() ? nullptr : b->second;
    }
    void removeObject(const char *k) { nums.erase(k); flags.erase(k); }
    OSObject *getObject(const OSSymbol *key) { return getObject(key->text); }
    void setObject(const OSSymbol *key, OSObject *value) {
        if (auto *n = dynamic_cast<OSNumber *>(value)) nums[key->text] = *n;
        else flags[key->text] = value;
    }
};
struct OSSerialize {
    bool result = true;
    Dictionary received;
};
static bool locked;
static unsigned requestedTables, requestedKeys, lookups;
static const char *requester = "";
static void (*duringRead)();
static void (*duringRegistration)();
extern "C" void proc_selfname(char *dst, int n) {
    assert(!locked);
    ++lookups;
    snprintf(dst, size_t(n), "%s", requester);
}
struct IOPMPowerSource;
static IOPMPowerSource *active;
#if defined(TB_ROUND9_REAL_XNU)
#include "test-round9-power-xnu.inc"
#else
struct IOPMPowerSource : OSObject {
    Dictionary held, visible, *properties = &held;
    bool settingsChangedSinceUpdate = false;
    IOPMPowerSource() { assert(!active); active = this; }
    ~IOPMPowerSource() override { active = nullptr; }
    bool init() { return true; }
    bool attach(IOService *) { return true; }
    void detach(IOService *) {}
    bool start(IOService *) { return true; }
    void setName(const char *) {}
    void setFlag(const char *key, bool value) {
        auto flag = value ? &yes : &no;
        settingsChangedSinceUpdate |= held.getObject(key) != flag;
        held.flags[key] = flag;
    }
    void setNumber(const char *key, uint32_t value) {
        settingsChangedSinceUpdate |= !held.getObject(key) || held.nums[key].value != value;
        held.nums[key].value = value;
    }
    void setBatteryInstalled(bool v) { setFlag("BatteryInstalled",v); }
    void setExternalConnected(bool v) { setFlag("ExternalConnected",v); }
    void setIsCharging(bool v) { setFlag("IsCharging",v); }
    void setCurrentCapacity(unsigned v) { setNumber("CurrentCapacity",v); }
    void setMaxCapacity(unsigned v) { setNumber("MaxCapacity",v); }
    void setVoltage(unsigned v) { setNumber("Voltage",v); }
    void setTimeRemaining(int v) { setNumber("TimeRemaining",v); }
    void setPSProperty(const OSSymbol *key, OSObject *obj) {
        if (auto n = dynamic_cast<OSNumber *>(obj)) setNumber(key->text,n->value);
        else setFlag(key->text, obj == &yes);
    }
    void updateStatus() {
        ++updates;
        if (!settingsChangedSinceUpdate) return;
        visible = held;
        if (faultKey && updates == faultAt) visible.removeObject(faultKey);
        settingsChangedSinceUpdate = false;
    }
    OSObject *getProperty(const char *key) { return visible.getObject(key); }
    void removeProperty(const char *key) { visible.removeObject(key); }
    void registerService(unsigned flags) {
        assert(flags == 1 && registrations++ == 0);
        if (duringRegistration) duringRegistration();
    }
    virtual bool serializeProperties(OSSerialize *s) const {
        assert(!locked);
        ++requestedTables;
        if (s) s->received = visible;
        if (duringRead) duringRead();
        return s && s->result;
    }
    virtual OSObject *copyProperty(const char *key) const {
        assert(!locked);
        ++requestedKeys;
        auto *value = const_cast<Dictionary &>(visible).getObject(key);
        if (duringRead) duringRead();
        return value;
    }
    unsigned getState() { return registrations ? kIOServiceRegisteredState : 0; }
};
#endif
using wait_result_t = int;
using IOSimpleLock = int;
struct ShengAdspChannel {};
static void IOSimpleLockLock(int *) { assert(!locked); locked = true; }
static void IOSimpleLockUnlock(int *) { assert(locked); locked = false; }
static int current_thread() { return 0; }
static void thread_set_thread_name(int, const char *) {}
static void thread_terminate(int) {}
static int sheng_adsp_send(ShengAdspChannel *, const void *, uint32_t);
static void IOSleep(unsigned);
#define TB321FU_DESKTOP_USB 1
#include "battery-driver.inc"
#if defined(TB_ROUND9_BATT_SERVICE)
#include "test-round9-power-client.inc"
#endif

struct Stop {};
static int sheng_adsp_send(ShengAdspChannel *, const void *bytes, uint32_t n) {
    assert(rounds < inputs.size());
    const auto &s = inputs[rounds];
    const int32_t values[] = {s.status,s.present,s.capacity,s.voltage,s.online,s.temp,s.current};
    const unsigned fields[] = {0,2,4,7,0,12,9};
    const unsigned i = sends++ % 7;
    const auto *buf = static_cast<const uint8_t *>(bytes);
    assert(n == 24 && tb321fu_battery_word(buf) == 32778 && tb321fu_battery_word(buf + 4) == 1);
    assert(tb321fu_battery_word(buf + 8) == (i == 4 ? 0x32u : 0x30u));
    assert(!tb321fu_battery_word(buf + 12) && tb321fu_battery_word(buf + 16) == fields[i]);
    assert(!tb321fu_battery_word(buf + 20));
    uint8_t reply[24];
    memcpy(reply, buf, 12);
    const bool faultyTemp = i == 5 && badTemperature();
    if (faultyTemp && fault == Fault::TempTimeout) return 0;
    const uint32_t words[] = {fields[i], uint32_t(values[i]), uint32_t(faultyTemp)};
    for (unsigned j = 0; j < 12; ++j) reply[12+j] = uint8_t(words[j/4] >> (8*(j%4)));
    if (fault == Fault::Reconnect && sends == 21) {
        // The last response belongs to the old GLINK connection.
        onState(nullptr,0);
        assert(!tb321fu_usb_power_round());
        onMessage(nullptr,reply,sizeof(reply));
        onState(nullptr,1);
        assert(!tb321fu_usb_power_round());
    } else onMessage(nullptr,reply,sizeof(reply));
    return 0;
}
static bool number(const char *key, int32_t expected) {
    auto *n = dynamic_cast<OSNumber *>(active->getProperty(key));
    return n && n->value == uint32_t(expected);
}
static void IOSleep(unsigned ms) {
    if (ms == 5) return;
    assert(ms == 10000 && rounds < inputs.size());
    const auto &s = inputs[rounds];
    assert(counts.percent == s.percent);
    if (mode == 1 || !rounds) {
        assert(!active && !tb321fu_usb_power_round());
    } else if (s.percent < 0) {
        assert(counts.stage == -3 && !tb321fu_usb_power_round() && updates == 1);
    } else if (inputs[rounds - 1].percent < 0 || (fault == Fault::Reconnect && rounds == 2)) {
        assert(counts.stage == 3 && !tb321fu_usb_power_round() && updates == 1);
    } else if (active && counts.stage == 4) {
        const bool temp = s.temp >= -4000 && s.temp <= 9000 && !badTemperature();
        bool ok = number("CurrentCapacity", s.percent) && number("MaxCapacity", 100) &&
                  number("Voltage", s.voltage / 1000) &&
                  (temp ? number("Temperature", s.temp) : !active->getProperty("Temperature")) &&
                  active->getProperty("BatteryInstalled") == &yes &&
                  active->getProperty("ExternalConnected") == (s.online ? &yes : &no) &&
                  active->getProperty("IsCharging") == (s.status == 1 ? &yes : &no) &&
                  active->getProperty("FullyCharged") == (s.status == 4 ? &yes : &no) &&
                  tb321fu_usb_power_round() == ((s.online && !counts.down) ? rounds + 1 : 0);
        if (ok) ++observed;
#if defined(TB_ROUND9_BATT_SERVICE)
        if (!strcmp(requester,"powerd")) {
            OSSerialize output;
            assert(active->serializeProperties(&output));
            for (auto *key : {"Temperature", "ExternalConnected", "IsCharging", "FullyCharged",
                             "CurrentCapacity", "MaxCapacity", "Voltage", "BatteryInstalled"})
                assert(active->copyProperty(key) == active->getProperty(key));
            assert(output.received.nums.at("Temperature").value == uint32_t(s.temp));
        }
#endif
    } else assert(!tb321fu_usb_power_round());
    if (++rounds == inputs.size()) throw Stop{};
}

static bool exercise(const char *name, unsigned publishMode, const char *key = nullptr, unsigned at = 0,
                     Fault inject = Fault::None) {
    static int lock;
    counts = {};
    mode = publishMode;
    guard = &lock;
    linked = false;
    generation = rounds = sends = registrations = updates = observed = 0;
    faultKey = key;
    faultAt = at;
    fault = inject;
#if defined(TB_ROUND9_BATT_SERVICE)
    sampleService = serviceWindow(mode,180);
    requester = strcmp(name,"power changes") ? "" : "powerd";
#endif
    onState(nullptr,1);
    try { batteryWorker(nullptr,0); } catch (const Stop &) {}
    const unsigned reconnect = unsigned(fault == Fault::Reconnect);
    unsigned expected = 0;
    if (mode == 2) {
        for (size_t i = 1; i < inputs.size(); ++i)
            expected += inputs[i-1].percent >= 0 && inputs[i].percent >= 0;
        expected -= unsigned(key != nullptr) + reconnect;
    }
    const unsigned timeouts = unsigned(fault == Fault::TempTimeout);
    bool ok = rounds == inputs.size() && sends == (inputs.size()+reconnect)*7 &&
              counts.accepted == sends - timeouts - reconnect &&
              counts.timeout == timeouts && counts.errors == unsigned(fault == Fault::TempRejected) &&
              counts.up == 1 + reconnect && counts.down == reconnect &&
              counts.late == reconnect && counts.ignored == reconnect &&
              counts.published == int(expected) && observed == expected && registrations == unsigned(mode == 2);
    printf("%s battery %s rounds=%u/%zu GET=%u published=%d checked=%u/%u registrations=%u\n",
           ok ? "PASS" : "FAIL", name, rounds, inputs.size(), sends, counts.published, observed, expected, registrations);
    tb321fu_battery_report();
    delete active;
    return ok;
}
int main() {
#if defined(TB_ROUND9_BATT_SERVICE)
    testPowerService();
#if defined(TB_ROUND9_REAL_XNU)
    testXnuPublication<Tb321fuBattery>();
    testSynchronousPowerClient();
#endif
#endif
    inputs.assign(std::begin(archived), std::end(archived));
    inputs.insert(inputs.begin(), inputs.front());
    bool ok = exercise("archive read only", 1);
    ok &= exercise("archive readback", 2);
    inputs = {charging,charging,full,discharging,charging};
    ok &= exercise("power changes", 2);
    ok &= exercise("temperature timeout", 2, nullptr, 0, Fault::TempTimeout);
    ok &= exercise("temperature rejected", 2, nullptr, 0, Fault::TempRejected);
    ok &= exercise("link restart", 2, nullptr, 0, Fault::Reconnect);
    inputs = {charging,charging,full,discharging,discharging,charging,full};
    struct Invalid { const char *reason; Sample sample; };
    const Invalid invalid[] = {
        {"offline charging", {1,1,9900,4410000,0,3150,0,-1}},
        {"unknown status", {5,1,9900,4410000,1,3150,0,-1}},
        {"absent battery", {1,0,9900,4410000,1,3150,0,-1}},
        {"excess capacity", {1,1,10001,4410000,1,3150,0,-1}},
        {"invalid voltage", {1,1,9900,1999999,1,3150,0,-1}},
        {"invalid supply", {1,1,9900,4410000,2,3150,0,-1}},
    };
    for (auto sample : invalid) {
        inputs[2] = sample.sample;
        ok &= exercise(sample.reason, 2);
    }
    inputs = {charging,charging,full,full,full};
    for (const auto *key : {"Voltage","FullyCharged","BatteryInstalled","CurrentCapacity","Temperature"})
        ok &= exercise(key, 2, key, 2);
    ok &= exercise("first publication", 2, "MaxCapacity", 1);
    inputs = {charging,charging,charging,charging,charging,charging,charging};
    inputs[2].temp = INT32_MIN;
    inputs[3].temp = -4000;
    inputs[4].temp = -4001;
    inputs[5].temp = 9000;
    inputs[6].temp = 9001;
    ok &= exercise("temperature bounds", 2);
    return ok ? 0 : 1;
}
