# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Version 21 uses only our two motion fixtures. No device or user media."""
import runpy
from pathlib import Path
import subprocess
import tempfile
import unittest

base = runpy.run_path(str(Path(__file__).with_name("test_ipados27_frame_deadlines26.py")))
wire, build, line, local = (base[k] for k in ("wire", "build", "line", "local"))
parse = wire["parse_frame_stream"]
flags = dict(base["flags"], motion=True)


def report():
    r = dict(base["report"](), version=21)
    # Independent full-stream reference results from our offline decoder.
    r["local"] = [[123661, 30, 122713, 122713, 900], [101798, 30, 100782, 100867, 901]]
    for c, yuv, rgba in zip(r["clips"], (3212802486, 3665006121), (69337728, 2912003173)):
        c.update(crc32=yuv, source_crc32=rgba, output_crc32=rgba)
    return r


def data(r):
    return base["data"](r, [dict(x, v=21) for x in base["progress"]()])


class Motion(unittest.TestCase):
    def test_distinct_protocol(self):
        q = report()
        self.assertEqual(parse(data(q)), q)
        self.assertEqual(len(wire["parse_frame_memory"](data(q))), 28)
        self.assertLess(len(data(q)), 4096)
        for raw in (base["data"](q), base["data"](dict(q, version=20)),
                    data(dict(base["report"](), version=21))):
            with self.assertRaises(ValueError):
                parse(raw)
        prefix = b""
        for marker in base["progress"]():
            prefix += line(dict(marker, v=21))
            self.assertEqual(parse(prefix)["stage"], marker["step"])
            if marker["step"] != "done":
                with self.assertRaises(ValueError):
                    parse(prefix+line(q))

    def test_cannot_relabel_or_truncate_source(self):
        for i in range(2):
            for key in ("crc32", "source_crc32", "output_crc32"):
                q = report()
                q["clips"][i][key] ^= 1
                with self.assertRaises(ValueError):
                    parse(data(q))
            for col in range(4):
                q = report()
                q["local"][i][col] -= 1
                with self.assertRaises(ValueError):
                    parse(data(q))
            for n in range(30):
                q = report()
                q["local"][i][1:4] = [n, wire["MOTION_PAYLOAD"][i][n], wire["MOTION_ANNEXB"][i][n]]
                with self.assertRaises(ValueError):
                    parse(data(q))
        q = report()
        q["local"][1][3] = q["local"][1][2] + 82
        with self.assertRaises(ValueError):
            parse(data(q))

    def test_dependencies(self):
        for key in flags.keys() - {"motion"}:
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {key: False}))
        for bad in (1, None, "yes"):
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {"motion": bad}))
        self.assertTrue(set(build["fixtures"](motion=True)).isdisjoint(build["fixtures"]()))

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-macosx-neon/receipt.json").exists(),
                         "Requires Apple tools and verified NEON libraries")
    def test_host_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exe = build["build_executable"](folder/"host", host=True, **flags)

            def run(rc):
                p = subprocess.run([exe, "--host-test"], env=local["BASE"]["ENV"],
                                   capture_output=True, timeout=12)
                self.assertEqual(p.returncode, rc, (p.stderr, p.stdout[-280:]))
                return wire["_parse_stream"](p.stdout, host=True)

            for i, (name, raw) in enumerate(sorted(build["fixtures"](motion=True).items())):
                for bad in (None, raw[:-1], raw[:-1] + bytes([raw[-1] ^ 1])):
                    if bad is not None:
                        (folder/name).write_bytes(bad)
                    r = run(1)
                    self.assertEqual(r["clips"][i]["stage"], "demux")
                    self.assertEqual([c["frames"] for c in r["clips"]], [0, 0])
                    self.assertEqual(r["base_us"], 0)
                (folder/name).write_bytes(raw)
            q = run(0)
            self.assertEqual((q["version"], q["ok"], len(q["pairs_us"])), (21, True, 4))
            for c, ref in zip(q["clips"], report()["clips"]):
                for key in ("crc32", "source_crc32", "output_crc32", "checked", "drawn", "commands"):
                    self.assertEqual(c[key], ref[key])
                self.assertEqual(len(c["slots"]), 30)

    @unittest.skipUnless(local["mac"] and (local["lab"] / "decoder-iphoneos-neon/receipt.json").exists(),
                         "Requires Apple SDK and verified libraries")
    def test_device_link_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = build["build_executable"](Path(tmp)/"device", **flags).read_bytes()
            for name in build["fixtures"](motion=True):
                self.assertIn(name.encode(), binary)
            for name in build["fixtures"]():
                self.assertNotIn(name.encode(), binary)


if __name__ == "__main__":
    unittest.main()
