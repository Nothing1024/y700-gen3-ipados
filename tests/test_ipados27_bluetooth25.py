#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""H4 replay and staged UART.SK callbacks against a bounded mock channel."""
import ast
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TRANSPORT = ROOT / ".cache/QcaBluetooth-work/src/qbt_transport.c"


def transport_stage():
    script = ROOT / "scripts/build-tb321fu-ipados27.py"
    stage, = [f for f in ast.parse(script.read_text()).body
              if isinstance(f, ast.FunctionDef) and f.name == "stage_bt_transport"]
    ns = {}
    exec(compile(ast.Module(body=[stage], type_ignores=[]), str(script), "exec"), ns)
    return ns["stage_bt_transport"]


class Bluetooth25(unittest.TestCase):
    def replay(self, provider=None):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory(prefix="tb321fu-bluetooth25-") as td:
            work = Path(td)
            flags = []
            if provider is not None:
                driver = (ROOT / "package/Tb321fuBluetooth.cpp").read_text()
                # Compile the real drop callback, RX adapter and TxGuard decision.
                # Only the device shutdown, interrupts and channel API are mocked.
                start = driver.index("static Tb321fuBluetoothDiscovery discoveryStats;")
                drop = driver.index('extern "C" void tb321fu_bt_slot_drop(')
                (work / "drop.inc").write_text(
                    driver[start:driver.index("#endif", start)] +
                    driver[drop:driver.index('extern "C" void tb321fu_ipados27_bt_discovery', drop)])
                start = driver.index("if (!txGuard.wedged) (void)tb321fu_bt_txguard_trip_immediate")
                (work / "recovery.inc").write_text(driver[start:driver.index("if (txGuard.recover_pending)", start)])
                pieces = []
                for first, end in [
                    ("static void bt_sk_fifo_put", "/* Ring notification"),
                    ("static errno_t bt_sk_io_status", "uint32_t qbt_transport_tx_pending"),
                    ("bool qbt_transport_active(void)", "/* Kernel pipe provider"),
                    ("static errno_t bt_sk_sync_tx", "static void bt_sk_destroy"),
                ]:
                    pieces.append(provider[provider.index(first):provider.index(end)])
                pieces.append(driver[driver.index("size_t deliverRawRx("):driver.index("size_t deliverControllerRx(")])
                (work / "provider.inc").write_text("\n".join(pieces).replace(" __unused", ""))
                flags = ["-DTEST_TRANSPORT=1", "-DTB321FU_IPADOS27=1", "-Wno-unused-parameter"]
            exe = work / "replay"
            subprocess.run([
                "clang++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-O1",
                "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
                "-I", str(ROOT / "package"), "-I", str(work), *flags,
                str(ROOT / "tests/test-bluetooth25.cpp"), "-o", str(exe)
            ], env=env, check=True)
            subprocess.run([str(exe)], env=env, check=True)

    def test_h4(self):
        self.replay()

    @unittest.skipUnless(TRANSPORT.is_file(), "QcaBluetooth provider not staged")
    def test_staged_channel(self):
        stage = transport_stage()
        source = TRANSPORT.read_text()
        self.replay(stage(source))
        with self.assertRaises(ValueError):
            stage(source.replace("++bt_sk_kicks_rx;", ""))
        with self.assertRaises(ValueError):
            stage(source + "\n    error=bt_sk_io_status();")


if __name__ == "__main__":
    unittest.main()
