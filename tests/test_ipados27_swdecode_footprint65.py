# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Self-memory samples have no effect on decode, thermal or EOF gates."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

old = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_alloc63.py")))
CLI, BASE, SW, WIRE, parse, raw = (old[k] for k in ("CLI", "BASE", "SW", "WIRE", "parse", "raw"))
flags = [*old["flags"], "--swdecode-footprint"]


def marks():
    seq = old["marks"]()
    seq[0]["step"] = "memory"
    for i in (3, 4, 5, 6, 12, 20):
        seq[i]["kib"] = [5000+i, -1]
    return seq


class SelfMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_variant_and_probe(self):
        args = [*CLI["BASE"], "--swdecode-probe", *flags]
        for name in ("--swdecode-progress", "--swdecode-hd", "--swdecode-neon", "--swdecode-alloc",
                     "--swdecode-probe", "--muted", "--live-only"):
            self.gates.reject([s for s in args if s != name])
        build, report, opts = self.gates.simulate(*flags, kind="swdecode")
        self.assertEqual(build, dict(neon=True, hd=True, progress=True, alloc=True, footprint=True))
        self.assertIs(opts["swdecode_footprint"], True)
        prior, meta, legacy = self.gates.simulate(*old["flags"], kind="swdecode")
        self.assertNotIn("swdecode_footprint", meta)
        self.assertNotIn("footprint", prior)
        self.assertEqual(report["variants"], meta["variants"])
        for changes in [dict(swdecode_alloc=False), *(dict(swdecode_footprint=x) for x in (None, 0, 1, {}, "1"))]:
            with self.assertRaises(ValueError):
                self.gates.options(report | changes)
        for n in range(1, 22):
            obs = self.live.parse_probe("swdecode", raw(marks()[:n]), opts)
            self.assertEqual((obs["status"], obs["clips"], obs["ok"]), ("interrupted", [], False))
            self.live.check_probe_mode("swdecode", obs, opts)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("swdecode", obs, legacy)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode("swdecode", parse(raw(old["marks"]())), opts)

    def test_only_six_pairs_and_known_units(self):
        seq = marks()
        for pair in ([-1,-1], [-1,11], [2147483647, 2147483647]):
            for m in seq:
                if "kib" in m:
                    m["kib"] = pair
            self.assertTrue(parse(raw([*seq, BASE["packet"]()]))["ok"])
        for i in range(21):
            seq = marks()
            if "kib" in seq[i]:
                seq[i].pop("kib")
            else:
                seq[i]["kib"] = [-1,-1]
            with self.assertRaises(ValueError, msg=i):
                parse(raw(seq))
        for x in (True, [], 0, [1], [1, 2, 3], [1, 0], [1, -2], [1, 2**31], [False, 11], ["1", 2], [1., -1]):
            seq = marks()
            seq[3]["kib"] = x
            with self.assertRaises(ValueError):
                parse(raw(seq))
        for i, limit in ((0,108), (3,144)):
            seq = marks()
            extra = raw([seq[i]]).rstrip(b"\n").ljust(limit-1, b" ") + b"\n"
            with self.assertRaises(ValueError):
                parse(raw(seq[:i]) + extra)

    def test_unknown_limits_and_interrupted_stream(self):
        options = old["old"]["OPT"] | dict(swdecode_alloc=True, swdecode_footprint=True)
        for n in (4, 5, 6, 7, 21):
            data = raw(marks()[:n])
            monitor = self.live.FrameProgress(options, "swdecode")
            sock, receipt, output = Mock(), {}, StringIO()
            sock.recv.side_effect = [*(data[i:i+17] for i in range(0, len(data), 17)), b""]
            with redirect_stdout(output):
                received = self.live.read_probe(sock, "swdecode", receipt, monitor)
                monitor.flush()
            self.assertEqual(data, received)
            self.assertEqual(receipt["end"], "eof")
            self.assertIn("self_kib=5003 remaining_kib=unknown", output.getvalue())
            self.assertFalse(parse(received)["ok"])

    def test_native_host_and_device_link(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        build = SW["BUILD"]["build_executable"]
        opts = dict(neon=True, hd=True, progress=True, alloc=True, footprint=True)
        with tempfile.TemporaryDirectory() as tmp:
            for args in (dict(alloc=False), dict(footprint=1)):
                with self.assertRaises(ValueError):
                    build(Path(tmp)/"bad", **(opts | args))
            mac = build(Path(tmp)/"mac", host=True, **opts)
            data = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            self.assertLessEqual(len(data), 4096)
            s = WIRE["_validate_progress"](data, host=True)
            self.assertTrue(s["ok"])
            pairs = [m["kib"] for m in s["progress"] if "kib" in m]
            self.assertEqual(len(pairs), 6)
            self.assertEqual([c["checked"] for c in s["clips"]], [93312000]*2)
            ios = build(Path(tmp)/"ios", **opts)
            symbols = subprocess.check_output(["xcrun", "nm", "-u", ios], text=True).splitlines()
            self.assertIn("_task_info", symbols)
            self.assertNotIn("_task_for_pid", symbols)
            self.assertIn(b'"kib":[%d,%d]', ios.read_bytes())
