# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline fixtures for the 24A446 metadata reader. Never run ADB."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest import mock
import zlib

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check-tb321fu-ipados27-data.py"
spec = importlib.util.spec_from_file_location("check_ipados27_data", SCRIPT)
data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(data)

BLOCK = 4096
SIZE = 48 * 1024**3
SERIAL = "TEST321"
PAGE = b"x" * BLOCK
# One explicitly stored zero page and a hole must both be omitted from SHNGSEED2.
SEED = (struct.pack("<8sIIQQQQQQ", b"DBRDISK1", 1, BLOCK, SIZE, 2,
                    0, BLOCK * 2, SIZE - BLOCK, BLOCK) + bytes(BLOCK) + PAGE * 2)
IDENTITY = hashlib.sha256(b"SHNGSEED2" + struct.pack("<QQ", SIZE, 1) + PAGE +
                          struct.pack("<Q", SIZE // BLOCK - 1) + PAGE).digest()


def root_header(size=5 * BLOCK):
    buf = bytearray(BLOCK)
    struct.pack_into("<8sIIQ", buf, 0, b"SHNGROOT", 2, 4, size)
    for i, name in enumerate([b"OS", b"SystemOS", b"OS.vroot", b"SystemOS.vroot"]):
        unit, flags = (512, 1) if i < 2 else (4096, 3)
        struct.pack_into("<32sQQII", buf, 24 + 128 * i, name, BLOCK * (i + 1), BLOCK, unit, flags)
    buf[-32:] = hashlib.sha256(buf[:-32]).digest()
    return bytes(buf)


def overlay():
    header = struct.pack("<8sIIQ32sI", b"SHNGDATA", 1, 64, SIZE // BLOCK, IDENTITY, 7)
    header += struct.pack("<I", zlib.crc32(header))
    bitmap = bytearray(384 * BLOCK)
    bitmap[0], bitmap[-1] = 0b1011, 0x80
    return header.ljust(BLOCK, b"\0") + bitmap


class DataCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.root = base / "root.img"
        self.macos = base / "macos.header"
        self.seed = base / "seed.dbr"
        self.root.write_bytes(root_header() + bytes(4 * BLOCK))
        self.macos.write_bytes(root_header(6 * BLOCK))
        self.seed.write_bytes(SEED)
        self.argv = ["--serial", SERIAL, "--root", str(self.root), "--seed", str(self.seed),
                     "--macos-header", str(self.macos)]
        self.replies = [
            f"{SERIAL}\nTB321FU\n1\n4096\n".encode(),
            b"538130432\n134217728\nPARTN=18\nPARTNAME=ipados\nDEVNAME=sda18\n",
            b"672348160\n314572800\nPARTN=17\nPARTNAME=unixnu\nDEVNAME=sda17\n",
            self.macos.read_bytes(), root_header(), overlay(),
        ]
        patcher = mock.patch.object(data.subprocess, "run")
        self.adb = patcher.start()
        self.addCleanup(patcher.stop)

    def invoke(self, ok):
        self.adb.side_effect = [subprocess.CompletedProcess([], 0, stdout=x, stderr=b"")
                                if isinstance(x, bytes) else x for x in self.replies]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(data.main(self.argv), 0 if ok else 1)
        self.assertNotIn(SERIAL, output.getvalue())
        self.assertNotIn(str(self.seed), output.getvalue())
        report = json.loads(output.getvalue())
        self.assertIs(report["ok"], ok)
        return report

    def test_metadata_only(self):
        report = self.invoke(True)
        self.assertEqual(report["data"]["generation"], 7)
        self.assertEqual(report["data"]["present_pages"], 4)
        self.assertEqual(report["data"]["seed_identity_sha256"], IDENTITY.hex())
        self.assertEqual(report["sda18_header_sha256"], hashlib.sha256(root_header()).hexdigest())
        self.assertEqual(self.adb.call_count, 6)
        for call in self.adb.call_args_list:
            self.assertEqual(call.args[0][:4], ["adb", "-s", SERIAL, "exec-out"])
            self.assertTrue(call.kwargs["check"])
        self.assertEqual([c.args[0][-1] for c in self.adb.call_args_list[-3:]], [
            "/debug_ramdisk/su -c 'dd if=/dev/block/sda17 bs=4096 count=1 2>/dev/null'",
            "/debug_ramdisk/su -c 'dd if=/dev/block/sda18 bs=4096 count=1 2>/dev/null'",
            "/debug_ramdisk/su -c 'dd if=/dev/block/sda18 bs=4096 skip=3931775 count=385 2>/dev/null'",
        ])

    def test_serial_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            data.main([])
        self.argv[1] = "../wrong-target"
        self.invoke(False)
        self.adb.assert_not_called()

    def test_device_or_metadata_mismatch_stops_immediately(self):
        for idx, bad in [(0, b"OTHER\nTB321FU\n1\n4096\n"),
                         (1, self.replies[1].replace(b"ipados", b"userdata")),
                         (2, self.replies[2].replace(b"672348160", b"672348161")),
                         (3, bytes(BLOCK)), (4, bytes(BLOCK)), (5, self.replies[5][:-1]),
                         (5, bytes(len(self.replies[5]))),
                         (0, subprocess.CalledProcessError(1, ["adb", "-s", SERIAL]))]:
            with self.subTest(index=idx):
                self.adb.reset_mock()
                with mock.patch.object(self, "replies", self.replies[:idx] + [bad]):
                    self.invoke(False)
                self.assertEqual(self.adb.call_count, idx + 1)

    def test_header_crc_and_seed(self):
        damaged = bytearray(self.replies[-1])
        damaged[56] ^= 1
        with self.assertRaisesRegex(data.CheckError, "CRC"):
            data.check_overlay(damaged, IDENTITY)
        with self.assertRaisesRegex(data.CheckError, "identity"):
            data.check_overlay(self.replies[-1], hashlib.sha256(SEED).digest())

    def test_seed_layout_before_adb(self):
        overlap = bytearray(SEED)
        struct.pack_into("<Q", overlap, 48, BLOCK)
        for bad in (SEED[:16], SEED[:-1], SEED + b"x", overlap, bytes(64)):
            with self.subTest(size=len(bad)):
                self.seed.write_bytes(bad)
                self.invoke(False)
                self.adb.assert_not_called()

    def test_root_guards(self):
        size = (data.DATA_START - 1023) * BLOCK
        with self.assertRaisesRegex(data.CheckError, "guard"):
            data.check_root(root_header(size), size)
        buf = bytearray(root_header())
        struct.pack_into("<Q", buf, 24 + 128 + 32, BLOCK)
        with self.assertRaisesRegex(data.CheckError, "digest"):
            data.check_root(buf, 5 * BLOCK)
        buf[-32:] = hashlib.sha256(buf[:-32]).digest()
        with self.assertRaisesRegex(data.CheckError, "bounds"):
            data.check_root(buf, 5 * BLOCK)


if __name__ == "__main__":
    unittest.main()
