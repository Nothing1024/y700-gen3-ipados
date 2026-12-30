# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare the exported HID property text and XML calls on synthetic registry reads."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROBE = Path(__file__).resolve().parents[1] / 'package/Tb321fuHidProbe27.cpp'

MOCK = r"""
#include <cassert>
#include <cstdint>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <initializer_list>
static char native_hid_input_props[1024];
static unsigned allocations, serializations, copies, releases;
static bool refuse;
struct OSSerialize {
    const char *xml = nullptr;
    static OSSerialize *withCapacity(unsigned capacity) {
        assert(capacity == 4096);
        ++allocations;
        return refuse ? nullptr : new OSSerialize;
    }
    void release() { ++releases; delete this; }
    const char *text() { return xml; }
};
struct OSObject {
    explicit OSObject(const char *xml) : xml(xml) {}
    const char *xml;
    unsigned refs = 1;
    virtual int getMetaClass() const { return 0; }
    virtual bool serialize(OSSerialize *text) const {
        assert(refs == 2);
        ++serializations;
        text->xml = xml;
        return xml != nullptr;
    }
    void release() { assert(refs == 2); --refs; }
};
struct OSNumber : OSObject {
    unsigned width;
    uint64_t value;
    mutable char buf[96];
    OSNumber(unsigned bits, uint64_t n) : OSObject(nullptr), width(bits), value(n) {}
    static constexpr int metaClass = 1;
    int getMetaClass() const override { return metaClass; }
    unsigned numberOfBits() const { assert(refs == 2); return width; }
    unsigned unsigned32BitValue() const { assert(refs == 2 && width == 32); return value; }
    bool serialize(OSSerialize *text) const override {
        assert(refs == 2);
        ++serializations;
        snprintf(buf, sizeof(buf), "<integer size=\"%u\" ID=\"0\">0x%llx</integer>",
                 width, (unsigned long long)value);
        text->xml = buf;
        return true;
    }
};
struct Custom : OSNumber {
    Custom() : OSNumber(32, 4) {}
    int getMetaClass() const override { return 2; }
    bool serialize(OSSerialize *text) const override {
        assert(memchr(native_hid_input_props, 0, sizeof(native_hid_input_props)));
        ++serializations;
        text->xml = "<dict>\n\t<key>A</key><false/><key>B</key><true/></dict>";
        return true;
    }
};
struct IORegistryEntry {
    OSObject *v;
    OSObject *copyProperty(const char *) {
        ++copies;
        if (v) ++v->refs;
        return v;
    }
};
static OSObject yes("<true/>"), no("<false/>"), bad(nullptr);
static OSObject *const kOSBooleanTrue = &yes;
static int formatting;
static int format(char *out, size_t room, const char *pattern, ...) {
    if (formatting && !strcmp(pattern, "0x%x ")) return formatting;
    va_list args;
    va_start(args, pattern);
    int n = vsnprintf(out, room, pattern, args);
    va_end(args);
    return n;
}
#define snprintf format
#define OSTypeID(type) (type::metaClass)
#define OSSafeReleaseNULL(obj) do { if (obj) (obj)->release(); (obj) = nullptr; } while (0)
"""

MAIN = r"""
static void compare(OSObject *v, unsigned xml, size_t start=0, const char *label="PU") {
    char old[1024];
    IORegistryEntry entry{v};
    size_t a = start, b = start;
    memset(native_hid_input_props, '~', sizeof(old));
    reference(&entry, "PrimaryUsage", label, a);
    memcpy(old, native_hid_input_props, sizeof(old));
    memset(native_hid_input_props, '~', sizeof(old));
    allocations = serializations = releases = copies = 0;
    appendProperty(&entry, "PrimaryUsage", label, b);
    assert(a == b && !memcmp(old, native_hid_input_props, sizeof(old)));
    assert(copies == 1 && (!v || v->refs == 1));
    assert(allocations == xml && serializations == (refuse ? 0u : xml));
    assert(releases == serializations);
}
int main() {
    OSNumber page(32, 13), usage(32, 4);
    Custom other;
    compare(&yes, 0);
    compare(&no, 1);
    compare(&other, 1);
    compare(&other, 1, 0, "longer");
    compare(&other, 1, 0, "");
    compare(&bad, 1);
    compare(nullptr, 0);
    unsigned widths[] = {8, 16, 31, 63, 64};
    for (auto width : widths) {
        OSNumber n(width, width == 64 ? UINT64_MAX : 4);
        compare(&n, 1);
    }
    unsigned values[] = {0, 1, 4, 6, 13, 255, 65535, 0x80000000, UINT32_MAX};
    for (auto n : values) {
        usage.value = n; // the same object can change
        compare(&usage, 0);
        for (size_t start = 1007; start <= 1020; ++start) {
            compare(&usage, 0, start);
            compare(&yes, 0, start);
            compare(&other, 1, start);
            compare(nullptr, 0, start);
        }
    }
    formatting = -1;
    compare(&page, 1); // formatter error reuses XML
    formatting = 16;
    compare(&usage, 1); // insufficient room also falls back
    formatting = 0;
    refuse = true;
    compare(&other, 1);
    compare(&no, 1);
    IORegistryEntry builtIn{&yes};
    size_t used = 0;
    appendProperty(&builtIn, "Built-In", "BI", used);
    assert(!strcmp(native_hid_input_props, "BI:T ") && yes.refs == 1);
    refuse = false;
    usage.value = 4;
    for (auto fn : {reference, appendProperty}) {
        allocations = copies = releases = serializations = 0;
        for (unsigned tick = 0; tick < 3600; ++tick) {
            IORegistryEntry driver{&yes};
            size_t used = 0;
            fn(&driver, "Built-In", "BI", used);
            driver.v = &page;
            fn(&driver, "PrimaryUsagePage", "PP", used);
            driver.v = &usage;
            fn(&driver, "PrimaryUsage", "PU", used);
            assert(!strcmp(native_hid_input_props, "BI:T PP:0xd PU:0x4 "));
            assert(used == strlen(native_hid_input_props));
            assert(yes.refs == 1 && page.refs == 1 && usage.refs == 1);
            assert(copies == 3 * (tick + 1));
            assert(allocations == (fn == reference ? copies : 0));
            assert(releases == allocations && serializations == allocations);
        }
    }
}
"""


def extract(path):
    src = path.read_text()
    return src[src.index('static void appendProperty('):src.index('static bool hasDigitizerPair(')]


def playback(reference=PROBE, candidate=PROBE, flags=()):
    unit = MOCK + extract(reference).replace('appendProperty(', 'reference(')
    unit += '\n#define TB321FU_IPADOS27 1\n' + extract(candidate) + MAIN
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    with tempfile.TemporaryDirectory() as work:
        binary = Path(work) / 'props'
        subprocess.run([env.get('CXX', 'clang++'), '-std=c++17', '-Oz', '-Wall', '-Wextra',
                        '-Werror', *flags, '-x', 'c++', '-', '-o', binary],
                       cwd=work, input=unit, text=True, env=env, check=True)
        subprocess.run([binary], cwd=work, env=env, check=True, timeout=10)


class HidPropsTests(unittest.TestCase):
    def test_export_and_xml_calls(self):
        playback()


if __name__ == '__main__':
    unittest.main()
