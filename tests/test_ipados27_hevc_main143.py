# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare decoderList replies using the staged Iris serializer and synthetic boot options."""
import itertools
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
if "TB321FU_HEVC_TEST_IRIS_KERNEL" not in os.environ and not (ROOT / ".cache/QcomIris-work/kernel/VtHost.cpp").is_file():
    if (ROOT.parent / "refs/UniXNU-sheng/drivers/QcomIris").is_dir():
        subprocess.run([sys.executable, str(ROOT / "scripts/prepare-tb321fu-kernel-deps.py"), "--only-iris"], check=True)
KERNEL = Path(os.environ.get("TB321FU_HEVC_TEST_IRIS_KERNEL", ROOT / ".cache/QcomIris-work/kernel")).resolve()
PATCHES = ROOT / "package/iris33"

HOST = r"""
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include "VtWire.h"

using namespace vtwire;
struct Client {};
static bool device, lab;
static int hevc, vp9, av1;
static unsigned calls, sends;

static bool PE_parse_boot_argn(const char *name, void *out, int size) {
    assert(size == sizeof(int));
    int value;
    if (!strcmp(name, "vt-hevc")) value = hevc;
    else if (!strcmp(name, "vt-vp9")) value = vp9;
    else if (!strcmp(name, "vt-av1")) value = av1;
    else abort();
    if (value < 0) return false;  // omitted, keep the driver's normal default
    memcpy(out, &value, sizeof value);
    return true;
}
static unsigned decoderDevice() { return device ? 0u : ~0u; }
static bool tb321fu_hevc_main_lab() { ++calls; return lab; }
static void *IOMallocZero(size_t n) { assert(n == 4096 || n == 2048); return calloc(1, n); }
static void IOFree(void *p, size_t n) { assert(n == 4096 || n == 2048); free(p); }
static bool sendToGuest(Client *, const Writer &writer, const uint8_t *data) {
    assert(writer.ok() && writer.size() <= 4096);
    uint8_t length[4];
    put32(length, writer.size());
    assert(fwrite(length, 1, sizeof length, stdout) == sizeof length);
    assert(fwrite(data, 1, writer.size(), stdout) == writer.size());
    ++sends;
    return true;
}
"""

MAIN = r"""
int main(int argc, char **argv) {
    assert(argc == 4);
    hevc = atoi(argv[1]);
    vp9 = atoi(argv[2]);
    av1 = atoi(argv[3]);
    Client client;
    Header h = {};
    h.type = cc("decs");
    h.flags = FlagRequest;
    h.request = 123;
    for (int present = 0; present <= 1; ++present) {
        device = present;
        calls = sends = 0;
        baseline::decoderList(&client, h);
        assert(!calls && sends == 1);
        for (int pass = 0; pass < 3; ++pass) {
            lab = pass == 1;
            calls = sends = 0;
            experiment::decoderList(&client, h);
            assert(sends == 1);
            assert(calls == unsigned(device && hevc != 0));
        }
    }
    const uint32_t properties[] = {cc("dsup"), cc("esup")};
    for (auto type : properties) {
        h.type = type;
        calls = sends = 0;
        baseline::supportedProperties(&client, h);
        experiment::supportedProperties(&client, h);
        assert(!calls && sends == 2);
    }
}
"""


def split_source(source):
    # Only the property descriptions and decoder list may change.
    start = source.index("void supportedProperties(")
    props = source.index("\n}", start) + 2
    pos = source.index("void decoderList(", props)
    end = source.index("\n}", pos) + 2
    return source[start:end], (source[:start], source[props:pos], source[end:])


class HEVCMain143(unittest.TestCase):
    def decode(self, data):
        self.assertLessEqual(len(data), 4096)
        self.assertEqual(struct.unpack_from(">I4s4sI16sQQ", data),
                         (48, b"vtpv", b"decs", 4, bytes(16), 123, 0))
        size, typ, key, encoding = struct.unpack_from(">I4s4s4s", data, 48)
        self.assertEqual((typ, key, encoding), (b"para", b",dec", b"=pls"))
        self.assertEqual(data[48+size:], struct.pack(">I4s4s4sI", 20, b"para", b",ver", b"=u32", 6))
        return plistlib.loads(data[64:48+size], fmt=plistlib.FMT_BINARY)

    def test_real_decoder_list(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        for filename in ("VtHost.cpp", "VtWire.h"):
            self.assertTrue((KERNEL / filename).is_file(),
                            f"{filename} required in {KERNEL} (set TB321FU_HEVC_TEST_IRIS_KERNEL)")
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            source = work / "VtHost.cpp"
            source.write_bytes((KERNEL / source.name).read_bytes())

            def apply(name):
                subprocess.run(["patch", "-s", "-F", "0", "-f", "-i", PATCHES / name, source],
                               cwd=work, env=env, check=True, timeout=10)

            apply("Tb321fuAv1Order.patch")
            apply("Tb321fuVtDelivery.patch")
            before, surrounding = split_source(source.read_text())
            apply("Tb321fuHevcMain143.patch")
            after, unchanged = split_source(source.read_text())
            self.assertEqual(unchanged, surrounding)
            cpp, exe = work / "list.cpp", work / "list"
            cpp.write_text(HOST + "\nnamespace baseline {\n" + before +
                           "\n}\nnamespace experiment {\n" + after + "\n}\n" + MAIN)
            subprocess.run(["clang++", "-std=gnu++20", "-O1", "-Wall", "-Werror", "-I", KERNEL,
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", cpp, "-o", exe],
                           cwd=work, env=env, check=True, timeout=45)
            # A fresh process for each combination of cached boot options.
            for hevc, vp9, av1 in itertools.product((-1, 0, 1), (0, 1), (0, 1)):
                with self.subTest(hevc=hevc, vp9=vp9, av1=av1):
                    data = subprocess.check_output([exe, str(hevc), str(vp9), str(av1)],
                                                   cwd=work, env=env, timeout=10)
                    replies = []
                    while data:
                        size, = struct.unpack_from(">I", data)
                        self.assertTrue(0 < size <= min(4096, len(data)-4))
                        replies.append(data[4:4+size])
                        data = data[4+size:]
                    self.assertEqual(len(replies), 12)
                    for ix, key in ((8, b"dsup"), (10, b"esup")):
                        original, rebuilt = replies[ix:ix+2]
                        self.assertEqual(original[8:12], key)
                        self.assertLessEqual(len(original), 2048)
                        self.assertEqual(original, rebuilt)
                    for device in (False, True):
                        original, off, on, off_again = replies[4*device:4*device+4]
                        self.assertEqual((off, off_again), (original, original))
                        expected = self.decode(original)
                        flags = (True, hevc != 0, vp9, av1)
                        types = ("avc1", "hvc1", "vp09", "av01")
                        self.assertEqual([entry["VTCodecType"] for entry in expected],
                                         [[name] for name, flag in zip(types, flags) if device and flag])
                        self.assertFalse(any("VTDecoderCapabilities" in e for e in expected))
                        if not device or not hevc:
                            self.assertEqual(on, original)
                            continue
                        current = self.decode(on)
                        caps = current[1].pop("VTDecoderCapabilities")
                        self.assertEqual(current, expected)
                        self.assertEqual(caps, {"VTSupportedProfiles": [1], "VTPerProfileSupport": {
                            "1": {"VTIsHardwareAccelerated": True, "VTMaxDecodeLevel": 93}}})
                        self.assertIs(type(caps["VTSupportedProfiles"][0]), int)
                        self.assertIs(caps["VTPerProfileSupport"]["1"]["VTIsHardwareAccelerated"], True)
                        self.assertIs(type(caps["VTPerProfileSupport"]["1"]["VTMaxDecodeLevel"]), int)


if __name__ == "__main__":
    unittest.main()
