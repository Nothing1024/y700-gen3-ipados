# SPDX-License-Identifier: BSD-2-Clause-Patent
"""First-send log callbacks on the fixed AVC stream are milestones, never pictures."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest


m = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_footprint65.py")))
CLI, BASE, SW, WIRE, parse, raw = (m[k] for k in ("CLI", "BASE", "SW", "WIRE", "parse", "raw"))
flags = [*m["flags"], "--swdecode-parts"]


def marks():
    seq = m["marks"]()
    seq[0]["step"] = "parts"
    seq[6:6] = [dict(seq[5], step=step) for step in ("slice", "mark")]
    for entry in seq:
        if "kib" in entry:
            entry["retry"] = 0
    return seq


class Parts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_mode(self):
        args = [*CLI["BASE"], "--swdecode-probe", *flags]
        for name in [*m["flags"], "--muted", "--live-only", "--swdecode-probe"]:
            self.gates.reject([arg for arg in args if arg != name])
        for name in ("--swdecode-base-dispatch", "--swdecode-hevc-first"):
            self.gates.reject([*args, name])
        build, report, opts = self.gates.simulate(*flags, kind="swdecode")
        prior, legacy, old = self.gates.simulate(*m["flags"], kind="swdecode")
        self.assertEqual(build, prior | dict(parts=True))
        self.assertNotIn("parts", prior)
        self.assertEqual(report["variants"], legacy["variants"])
        self.assertNotIn("swdecode_parts", legacy)
        self.assertIs(opts["swdecode_parts"], True)
        for bad in [dict(swdecode_footprint=False), dict(swdecode_base_dispatch=True),
                    dict(swdecode_hevc_first=True),
                    *(dict(swdecode_parts=x) for x in (1, 0, [], "yes", None))]:
            with self.assertRaises(ValueError):
                self.gates.options(report | bad)
        for row, option in ((marks(), old), (m["marks"](), opts)):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("swdecode", parse(raw(row)), option)

    def test_order(self):
        _, _, opts = self.gates.simulate(*flags, kind="swdecode")
        for n in range(1, 24):
            seq = self.live.parse_probe("swdecode", raw(marks()[:n]), opts)
            self.assertEqual((seq["status"], seq["ok"], seq["clips"]), ("interrupted", False, []))
            self.live.check_probe_mode("swdecode", seq, opts)
        self.assertTrue(parse(raw([*marks(), BASE["packet"]()]))["ok"])
        for i in range(3, 10):
            for mutation in ("delete", "double", "reverse", "codec", "wrong_crc"):
                s = marks()
                if mutation == "delete":
                    del s[i]
                elif mutation == "double":
                    s.insert(i, s[i])
                elif mutation == "reverse":
                    s[i], s[i+1] = s[i+1], s[i]
                elif mutation == "codec":
                    s[i]["codec"] = 265
                else:
                    s[i]["crc32"] ^= 1
                with self.subTest(i=i, mutation=mutation), self.assertRaises(ValueError):
                    parse(raw([*s, BASE["packet"]()]))
        for i in (6, 7, 8):
            seq = marks()[:i] + [dict(marks()[8], step="reject")]
            self.assertFalse(parse(raw(seq))["ok"])
            with self.assertRaises(ValueError):
                parse(raw(seq + marks()[9:]))

    def test_counts(self):
        observed = (3, 4, 5, 6, 7, 8, 14, 22)
        for i, cut in enumerate(observed):
            seq = marks()
            for j in observed[i:]:
                seq[j]["retry"] = 1
            self.assertTrue(parse(raw([*seq, BASE["packet"]()]))["ok"])
            if i:
                seq[observed[i-1]]["retry"] = 1
                seq[cut]["retry"] = 0
                with self.assertRaises(ValueError):
                    parse(raw(seq))
            for key, value in (("retry", 2), ("retry", True), ("retry", -1), ("retry", None),
                               ("kib", [1,0]), ("kib", [1,True]), ("kib", [1]), ("kib", "123")):
                seq = marks()
                seq[cut][key] = value
                with self.assertRaises(ValueError):
                    parse(raw(seq))
            for key in ("retry", "kib"):
                seq = marks()
                del seq[cut][key]
                with self.assertRaises(ValueError):
                    parse(raw(seq))
        for i in set(range(23)) - set(observed):
            seq = marks()
            seq[i]["retry"] = 0
            with self.assertRaises(ValueError):
                parse(raw(seq))

    def test_stream_size(self):
        seq = marks()
        for m1 in seq:
            if "kib" in m1:
                m1["kib"] = [2147483647,2147483647]
                m1["retry"] = 1
        packet = raw([BASE["packet"]()])
        self.assertLess(len(packet), 1200)
        self.assertTrue(parse(raw(seq) + b" "*(1199-len(packet)) + packet)["ok"])
        with self.assertRaises(ValueError):
            parse(raw(seq) + b" "*(1200-len(packet)) + packet)
        for i, cap in ((3, 156), (6, 156), (7, 156), (22, 156), (2,108)):
            data = raw([seq[i]])
            over = raw(seq[:i])+b" "*(cap-len(data))+data
            with self.assertRaises(ValueError):
                parse(over)

    def test_native(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        build = SW["BUILD"]["build_executable"]
        opts = dict(neon=True, hd=True, progress=True, alloc=True, footprint=True, parts=True)
        with tempfile.TemporaryDirectory() as tmp:
            for args in (dict(footprint=False), dict(parts=1), dict(base_dispatch=True), dict(hevc_first=True)):
                with self.assertRaises(ValueError):
                    build(Path(tmp)/"bad", **(opts | args))
            mac = build(Path(tmp)/"mac", host=True, **opts)
            data = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            result = WIRE["_validate_progress"](data, host=True)
            self.assertTrue(result["ok"])
            self.assertLessEqual(len(data),4096)
            obs = result["progress"]
            self.assertEqual([x["step"] for x in obs], [x["step"] for x in marks()])
            self.assertEqual([x["retry"] for x in obs if "kib" in x], [0]*8)
            self.assertEqual([x["checked"] for x in result["clips"]], [93312000]*2)
            self.assertEqual([x["frames"] for x in result["clips"]], [30,30])
            ios = build(Path(tmp)/"ios", **opts)
            self.assertIn(b"parts\x00", ios.read_bytes())
            symbols = subprocess.check_output(["xcrun", "nm", "-u", ios], text=True)
            self.assertIn("_task_info", symbols)
            self.assertIn("_poll", symbols)
            self.assertNotIn("_task_for_pid", symbols)
            self.assertNotIn("_VTDecompressionSessionCreate", symbols)

