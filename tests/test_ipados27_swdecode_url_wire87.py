# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure synthetic v3 streams for the local-URL-only control."""
from pathlib import Path
import runpy
import unittest


fixtures = runpy.run_path(str(Path(__file__).with_name("test_ipados27_swdecode_asset85.py")))
WIRE, parse, raw, sample = (fixtures[k] for k in ("WIRE", "parse", "raw", "sample"))


class LocalURL(unittest.TestCase):
    def test_order_prefixes_and_terminal(self):
        seq = sample(mode="url")
        self.assertEqual(seq[1:], sample(mode="asset")[1:])
        for n in range(1, 24):
            r = parse(raw(seq[:n]))
            self.assertEqual((r["status"], r["ok"], r["clips"], r["progress"]),
                             ("interrupted", False, [], seq[:n]))
        self.assertEqual(parse(raw(seq)), dict(seq[-1], progress=seq[:-1]))
        for i, change in ((0, dict(codec=264)), (1, dict(step="asset")), (2, dict(codec=265)),
                          (5, dict(step="url")), (6, dict(retry=True)), (7, dict(kib=[1, 0])),
                          (8, dict(step="mark")), (10, dict(crc32=0)), (15, dict(codec=264))):
            wrong = [*seq]
            wrong[i] = dict(seq[i], **change)
            with self.assertRaises(ValueError):
                parse(raw(wrong))

    def test_error_matches_exactly_one_mode_and_only_before_open(self):
        for mode, status in (("url", "url_error"), ("asset", "asset_error")):
            seq = sample(mode=mode, status=status)
            self.assertEqual(parse(raw(seq)), dict(seq[-1], progress=seq[:-1]))
            with self.assertRaises(ValueError):
                WIRE["parse_swdecode"](raw(seq[-1:]))
            for other in ("start", "init", "memory", "base8", "hevc1", "parts", "url", "asset"):
                if other != mode:
                    with self.assertRaises(ValueError):
                        parse(raw(sample(mode=other, status=status)))
            for n in (0, 1, 3, 15, 23):
                with self.assertRaises(ValueError):
                    parse(raw(sample(mode=mode)[:n] + seq[-1:]))
            for change in (dict(ok=True), dict(cpu_mc=1), dict(clips=sample()[-1]["clips"])):
                with self.assertRaises(ValueError):
                    parse(raw([*seq[:2], dict(seq[-1], **change)]))
            for c in seq[-1]["clips"]:
                for key, value in (("stage", "alloc"), ("frames", 1), ("elapsed_us", 1), ("error", -1),
                                   ("checked", 1), ("crc32", 1), ("frame_end_us", [1])):
                    old, c[key] = c[key], value
                    with self.assertRaises(ValueError):
                        parse(raw(seq))
                    c[key] = old

    def test_gate_stops_and_host(self):
        for status in ("library", "thermal", "snapshot", "timeout"):
            self.assertEqual(parse(raw(sample(mode="url", status=status)))["status"], status)
        for status, t, cpu in (("thermal", 55, 82000), ("snapshot", 0, 0)):
            start, _, final = sample(mode="url", status=status)
            final.update(t=t, cpu_mc=cpu)
            self.assertEqual(parse(raw([start, final]))["status"], status)
        for status in ("url_error", "ok"):
            seq = sample(mode="url", status=status)
            for m in seq[:-1]:
                m.update(p="macos", t=0, cpu_mc=0)
            seq[-1].update(platform="macos", t=0, cpu_mc=0)
            self.assertEqual(WIRE["_validate_progress"](raw(seq), host=True)["status"], status)
            with self.assertRaises(ValueError):
                parse(raw(seq))


if __name__ == "__main__":
    unittest.main()
