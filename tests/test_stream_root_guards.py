#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host unit tests for lossless --preserve-data and dual/tri-boot partition isolation guards in stream-tb321fu-ipados-root.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO / "scripts" / "stream-tb321fu-ipados-root.py"


def load_module():
    spec = importlib.util.spec_from_file_location("stream_ipados_root_test", SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class StreamIpadosRootGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = load_module()
        self.dual_start_512 = 106_587_904 * 8
        self.size_64g_512 = 16_777_216 * 8
        self.valid_dual_snap = self.mod.PartitionSnapshot(
            model="TB321FU",
            serial="TESTSERIAL01",
            slot="_b",
            uevent="MAJOR=8\nMINOR=17\nDEVNAME=sda17\nPARTN=17\nPARTNAME=ipados\n",
            start512=self.dual_start_512,
            size512=self.size_64g_512,
            bdev_bytes=64 * (1 << 30),
            mounts="/dev/block/sda16 /data f2fs rw 0 0\n",
        )

    def test_allows_sda17_or_sda18_and_refuses_sda16(self) -> None:
        self.assertEqual(self.mod.validate_target_device("/dev/block/sda17"), 17)
        self.assertEqual(self.mod.validate_target_device("/dev/block/sda18"), 18)
        for forbidden in ("/dev/block/sda16", "/dev/block/sda", "/dev/block/sda1", "/dev/block/sda19"):
            with self.assertRaises(ValueError):
                self.mod.validate_target_device(forbidden)

    def test_preserve_data_blocks_data_window_overlap(self) -> None:
        part_bytes_64g = 64 * (1 << 30)
        exact_root = self.mod.EXPECTED_ROOT_BYTES  # 15,753,805,824 B (3,756 x 4 MiB)
        self.assertEqual(
            self.mod.validate_stream_geometry(
                exact_root, exact_root, b"SHNGROOT00000000", part_bytes_64g, True, data_gib=48
            ),
            exact_root // self.mod.CHUNK,
        )
        data_win = self.mod.compute_data_window_start_bytes(part_bytes_64g, data_gib=48)
        oversized = ((data_win // self.mod.CHUNK) * self.mod.CHUNK)
        with self.assertRaises(ValueError):
            self.mod.validate_stream_geometry(
                oversized, oversized, b"SHNGROOT00000000", part_bytes_64g, True, data_gib=48
            )
        with self.assertRaises(ValueError):
            self.mod.validate_stream_geometry(
                exact_root, exact_root, b"BADMAGIC00000000", part_bytes_64g, True, data_gib=48
            )
        with self.assertRaises(ValueError):
            self.mod.validate_stream_geometry(
                exact_root - 4096, exact_root - 4096, b"SHNGROOT00000000", part_bytes_64g, True, data_gib=48
            )

    def test_live_guards_pass_dual_and_tri_and_block_macos_unixnu(self) -> None:
        self.mod.validate_live_guards(
            self.valid_dual_snap, "TESTSERIAL01", 17, self.dual_start_512, self.size_64g_512
        )

        # Tri-boot sda18 "ipados"
        tri_start_512 = 67_266_304 * 8
        tri_snap = self.mod.PartitionSnapshot(
            model="TB321FU",
            serial="TESTSERIAL01",
            slot="_b",
            uevent="MAJOR=8\nMINOR=18\nDEVNAME=sda18\nPARTN=18\nPARTNAME=ipados\n",
            start512=tri_start_512,
            size512=self.size_64g_512,
            bdev_bytes=64 * (1 << 30),
            mounts="",
        )
        self.mod.validate_live_guards(tri_snap, "TESTSERIAL01", 18, tri_start_512, self.size_64g_512)

        # Hard-block macOS PARTNAME=unixnu on sda17
        macos_snap = self.mod.PartitionSnapshot(
            **{**self.valid_dual_snap.__dict__, "uevent": "MAJOR=8\nMINOR=17\nDEVNAME=sda17\nPARTN=17\nPARTNAME=unixnu\n"}
        )
        with self.assertRaisesRegex(ValueError, "PARTNAME=unixnu"):
            self.mod.validate_live_guards(
                macos_snap, "TESTSERIAL01", 17, self.dual_start_512, self.size_64g_512
            )

        # Mounted sda17 blocked
        bad_mount = self.mod.PartitionSnapshot(
            **{**self.valid_dual_snap.__dict__, "mounts": "/dev/block/sda17 /mnt/ipados apfs rw 0 0\n"}
        )
        with self.assertRaises(ValueError):
            self.mod.validate_live_guards(
                bad_mount, "TESTSERIAL01", 17, self.dual_start_512, self.size_64g_512
            )

        for field, bad_val in (("slot", "_a"), ("model", "OTHER"), ("serial", "WRONG"), ("uevent", "DEVNAME=sda16\n")):
            bad = self.mod.PartitionSnapshot(**{**self.valid_dual_snap.__dict__, field: bad_val})
            with self.assertRaises(ValueError):
                self.mod.validate_live_guards(
                    bad, "TESTSERIAL01", 17, self.dual_start_512, self.size_64g_512
                )


if __name__ == "__main__":
    unittest.main()
