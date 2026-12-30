# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Try HEVC before AVC with the same dispatch flags. Keep the library, fixtures and gates."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

m = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_footprint65.py")))
CLI, BASE, SW, WIRE, parse, raw = (m[k] for k in ("CLI", "BASE", "SW", "WIRE", "parse", "raw"))
flags = [*m["flags"], "--swdecode-hevc-first"]


def marks():
    seq = m["marks"]()
    seq[0]["step"] = "hevc1"
    for mark in seq[2:]:
        mark["codec"] = 529 - mark["codec"]
        mark["crc32"] = WIRE["HD_PREFIX"][mark["codec"]-264][mark["n"]]
    return seq


class HevcFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_single_change(self):
        args = [*CLI["BASE"], "--swdecode-probe", *flags]
        for name in [*m["flags"], "--muted", "--live-only", "--swdecode-probe"]:
            self.gates.reject([arg for arg in args if arg != name])
        self.gates.reject([*args, "--swdecode-base-dispatch"])
        build, report, opts = self.gates.simulate(*flags, kind="swdecode")
        prior, legacy, _ = self.gates.simulate(*m["flags"], kind="swdecode")
        self.assertEqual(build, prior | dict(hevc_first=True))
        self.assertNotIn("hevc_first", prior)
        self.assertEqual(report["variants"], legacy["variants"])
        self.assertNotIn("swdecode_hevc_first", legacy)
        self.assertIs(opts["swdecode_hevc_first"], True)
        for bad in [dict(swdecode_footprint=False), dict(swdecode_base_dispatch=True),
                    *(dict(swdecode_hevc_first=x) for x in (1, 0, [], "y", None))]:
            with self.assertRaises(ValueError):
                self.gates.options(report | bad)

    def test_no_mixed_progress(self):
        _, _, opts = self.gates.simulate(*flags, kind="swdecode")
        _, _, old = self.gates.simulate(*m["flags"], kind="swdecode")
        for n in range(1, 22):
            seq = self.live.parse_probe("swdecode", raw(marks()[:n]), opts)
            self.assertEqual((seq["status"], seq["ok"], seq["clips"]), ("interrupted", False, []))
            self.live.check_probe_mode("swdecode", seq, opts)
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("swdecode", seq, old)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode("swdecode", parse(raw(m["marks"]())), opts)
        self.assertTrue(parse(raw([*marks(), BASE["packet"]()]))["ok"])
        for i in (3, 4, 5, 6, 12, 20):
            seq = marks()
            del seq[i]["kib"]
            with self.assertRaises(ValueError):
                parse(raw(seq))
        seq = marks()
        seq[6]["step"] = "reject"
        with self.assertRaises(ValueError):
            parse(raw([*seq, BASE["packet"]()]))

    def test_first_clip_interrupt(self):
        result = BASE["packet"](status="timeout", ok=False)
        BASE["prefix"](result["clips"][0], 0, "skipped")
        # HEVC completed, but there was no time to begin AVC.
        terminal = parse(raw([*marks()[:13], result]))
        self.assertFalse(terminal["ok"])
        self.assertEqual([c["frames"] for c in terminal["clips"]], [0, 30])
        with self.assertRaises(ValueError):
            parse(raw([*m["marks"]()[:13], result]))
        # If HEVC was stopped, the later AVC entry has to be untouched.
        BASE["prefix"](result["clips"][1], 0, "timeout")
        seq = marks()[:8]
        seq.append(dict(marks()[12], n=0, crc32=0))
        self.assertEqual(parse(raw([*seq, result]))["status"], "timeout")
        result["clips"][0] = BASE["packet"]()["clips"][0]
        with self.assertRaises(ValueError):
            parse(raw([*seq, result]))
        for i in (2, 3, 4, 6, 8, 12, 13, 16, 20):
            bad = marks()
            bad[i]["codec"] = 529 - bad[i]["codec"]
            with self.assertRaises(ValueError):
                parse(raw(bad))

    def test_baseline_links(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        build = SW["BUILD"]["build_executable"]
        opts = dict(neon=True, hd=True, progress=True, alloc=True, footprint=True, hevc_first=True)
        with tempfile.TemporaryDirectory() as tmp:
            for args in (dict(footprint=False), dict(hevc_first=1), dict(base_dispatch=True)):
                with self.assertRaises(ValueError):
                    build(Path(tmp)/"bad", **(opts | args))
            mac = build(Path(tmp)/"mac", host=True, **opts)
            data = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            r = WIRE["_validate_progress"](data, host=True)
            self.assertTrue(r["ok"])
            self.assertLessEqual(len(data), 4096)
            self.assertEqual(r["progress"][0]["step"], "hevc1")
            self.assertEqual([x["codec"] for x in r["progress"] if x["step"] == "open"], [265, 264])
            self.assertEqual([x["codec"] for x in r["clips"]], [264, 265])
            self.assertEqual([c["checked"] for c in r["clips"]], [93312000]*2)
            self.assertEqual([c["frames"] for c in r["clips"]], [30, 30])
            ios = build(Path(tmp)/"ios", **opts)
            self.assertIn(b"hevc1\x00", ios.read_bytes())
            symbols = subprocess.check_output(["xcrun", "nm", "-u", ios], text=True)
            self.assertIn("_task_info", symbols)
            self.assertNotIn("_task_for_pid", symbols)
            self.assertNotIn("_VTDecompressionSessionCreate", symbols)
