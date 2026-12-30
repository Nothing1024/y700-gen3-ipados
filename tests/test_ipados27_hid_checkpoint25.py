# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Run the digitizer checkpoint against a host-only registry with borrowed children."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / 'package/Tb321fuHidProbe27.cpp'

MOCK = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
using wait_result_t = int;
static constexpr unsigned kIOServiceRegisteredState = 4;
static constexpr int gIOServicePlane = 0;
static unsigned slept;
static void IOSleep(unsigned ms) { slept += ms; }
#define OSDynamicCast(type, obj) dynamic_cast<type *>(obj)
#define OSSafeReleaseNULL(obj) do { if (obj) (obj)->release(); (obj) = nullptr; } while (0)
#define IOLog(...) ((void)0)

struct OSObject {
    unsigned refs = 1;
    virtual ~OSObject() = default;
    void retain() { assert(refs); ++refs; }
    void release() { assert(refs); if (!--refs) delete this; }
};
struct OSNumber : OSObject {
    explicit OSNumber(unsigned v) : value(v) {}
    unsigned value;
    unsigned unsigned32BitValue() { return value; }
};
static OSObject yes, no;
static OSObject *kOSBooleanTrue = &yes;
static OSNumber page(13), usage(4), other(6), one(1);
struct OSIterator : OSObject {
    OSObject *entry;
    bool read = false;
    explicit OSIterator(OSObject *obj) : entry(obj) { if (entry) entry->retain(); }
    ~OSIterator() override { if (entry) entry->release(); }
    OSObject *getNextObject() {
        if (read) return nullptr;
        read = true;
        return entry;
    }
};
struct IORegistryEntry : OSObject {
    IORegistryEntry *child = nullptr;
    OSObject *builtin = &yes, *integrated = &yes, *pp = &page, *pu = &usage;
    unsigned writes = 0;
    bool driver = false, accept = true;
    void assertOwner() {
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        if (driver) assert(refs == 2); // one registry owner + one lookup after iterator release
#endif
    }
    OSIterator *getChildIterator(int) { return new OSIterator(child); }
    IORegistryEntry *getParentEntry(int) { return nullptr; }
    bool metaCast(const char *name) { return driver && !strcmp(name, "IOHIDEventDriver"); }
    OSObject *&prop(const char *key) {
        if (!strcmp(key, "Built-In")) return builtin;
        if (!strcmp(key, "DisplayIntegrated")) return integrated;
        if (!strcmp(key, "PrimaryUsagePage")) return pp;
        assert(!strcmp(key, "PrimaryUsage"));
        return pu;
    }
    OSObject *getProperty(const char *key) { return prop(key); }
    OSObject *copyProperty(const char *key) {
        assertOwner();
        auto *value = prop(key);
        if (value) value->retain();
        return value;
    }
    void setProperty(const char *key, OSObject *value) {
        assertOwner();
        ++writes;
        if (accept) prop(key) = value;
    }
    void setProperty(const char *key, unsigned long long value, unsigned width) {
        assert(width == 32 && (value == 13 || value == 4));
        setProperty(key, value == 13 ? &page : &usage);
    }
};
struct IOService : IORegistryEntry {
    unsigned state = kIOServiceRegisteredState;
    unsigned getState() { assertOwner(); return state; }
};
static char native_hid_input_registry[1], native_hid_input_props[1];
static void describeInput(IORegistryEntry *, unsigned, size_t &) {}
static void appendProperty(IORegistryEntry *entry, const char *, const char *, size_t &) {
    entry->assertOwner();
}
"""

MAIN = r"""
int main() {
    IOService device, driver;
    IORegistryEntry interface;
    device.child = &interface;
    driver.driver = true;
    auto check = [&](unsigned expected) {
        native_hid_live_checkpoint(&device);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
        assert(tb321fu_ipados27_hid_checkpoint() == expected);
#else
        (void)expected;
#endif
        assert(device.refs == 1 && interface.refs == 1 && driver.refs == 1);
        assert(yes.refs == 1 && no.refs == 1 && one.refs == 1);
        assert(usage.refs == 1 && page.refs == 1 && other.refs == 1);
    };
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    assert(tb321fu_ipados27_hid_checkpoint() == 0);
#endif
    check(0x41); // timer ran, no attached event driver
    interface.child = &driver;
    driver.pu = &other;
    check(0x7f); // read the result of the pre-existing publication
    assert(driver.writes == 4);
    driver.state = 1; // unrelated state bit
    check(0x7b);
    driver.state = kIOServiceRegisteredState;
    driver.builtin = &no;
    check(0x6f);
    driver.integrated = nullptr;
    for (int i = 0; i < 90; ++i) check(0x4f);
    assert(driver.writes == 4); // observation must not re-publish
    device.builtin = &one; // numeric 1 is not kOSBooleanTrue
    check(0x0f);
    driver.accept = false;
    driver.pu = &other;
    check(0x07); // unsuccessful publication is visible
    driver.pp = &yes;
    driver.pu = nullptr;
    check(0x07);
    assert(driver.writes == 12);
    interface.child = nullptr;
    check(0x01); // clear stale driver state
    interface.child = &driver;
    device.builtin = &yes;
    driver.accept = true;
    check(0x7f);
    assert(driver.writes == 16);
    // The other lookup caller must balance its reference on every iteration.
    digitizerPairGuard(&device, 0);
    assert(slept == 10000 && driver.refs == 1 && driver.writes == 16);
    check(0x7f);
}
"""


class HidCheckpointTests(unittest.TestCase):
    def test_checkpoint_and_reference_ownership(self):
        source = PROBE.read_text()
        lookup = source[source.index('static IORegistryEntry *findEventDriver('):
                        source.index('static void appendProperty(')]
        checkpoint = source[source.index('static bool hasDigitizerPair('):
                            source.index('// The time (mach units) of every touch report')]
        unit = MOCK + '\nextern "C" {\n' + lookup + checkpoint + '\n}\n' + MAIN
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        for ipad in (True, False):
            with self.subTest(ipados=ipad), tempfile.TemporaryDirectory() as work:
                binary = Path(work) / 'checkpoint'
                flags = ['-DTB321FU_IPADOS27=1'] if ipad else []
                subprocess.run([env.get('CXX', 'clang++'), '-std=c++17', '-Oz', '-Wall',
                                '-Wextra', '-Werror', *flags, '-x', 'c++', '-', '-o', binary],
                               cwd=work, input=unit, text=True, env=env, check=True)
                subprocess.run([binary], cwd=work, env=env, timeout=10, check=True)
                symbols = subprocess.check_output(['nm', '-g', binary], cwd=work, env=env, text=True)
                self.assertEqual('tb321fu_ipados27_hid_checkpoint' in symbols, ipad)


if __name__ == '__main__':
    unittest.main()
