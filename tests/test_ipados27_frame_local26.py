# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v18 local asset -> compressed track -> software decoder -> 720p readback."""
from pathlib import Path
import json
import runpy
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).parent
SOURCE = runpy.run_path(str(HERE / "test_ipados27_frame_single720_26.py"))
BASE = runpy.run_path(str(HERE / "test_ipados27_frame720_build26.py"))
parse, memory, line = (SOURCE[k] for k in ("PARSE", "MEMORY", "line"))
build, wire = BASE["BUILD"], BASE["WIRE"]
flags = dict(BASE["FLAGS"], stripes=True, single=True, local=True)
movies = (3559, 2735)
# Length-prefixed payloads before the HEVC VPS/SPS/PPS are inserted.
sizes = ((343, 109) + (78,) * 28, (660, 98, 45, 38) + (35,) * 26)
mac = BASE["APPLE"] and all(shutil.which(p) for p in ("ffmpeg", "ffprobe"))
lab = build["DECODER"]["LAB"]


def local(i, count=30):
    size = sum(sizes[i][:count])
    return [movies[i], count, size, size + (82 if i and count else 0), 900 + i]


def prefix(*args, **kw):
    return SOURCE["prefix"](*args, **kw).replace(b'"v":13', b'"v":18')


def report(*args, **kw):
    return dict(SOURCE["report"](*args, **kw), version=18, local=[local(0), local(1)])


class LocalWire(unittest.TestCase):
    def test_v13_and_v18(self):
        q = report()
        data = prefix() + line(q)
        self.assertEqual(parse(data), q)
        self.assertEqual(tuple(memory(data)), SOURCE["STEPS"])
        self.assertTrue(parse(SOURCE["prefix"]() + line(SOURCE["report"]()))["ok"])
        for step in SOURCE["STEPS"]:
            r = parse(prefix(step))
            self.assertEqual((r["version"], r["status"], r["stage"]), (18, "interrupted", step))
        upper = json.loads(SOURCE["upper_bound"]().splitlines()[-1])
        upper.update(version=18, local=[row[:4]+[37999999] for row in q["local"]])
        self.assertLessEqual(len(prefix(sample=(55,150000,-40000), us=37999999) + line(upper)), 4096)
        for data in (prefix() + line(dict(SOURCE["report"](), version=18)),
                     SOURCE["prefix"]() + line(dict(q, version=13)),
                     prefix() + line(dict(q, local=q["local"][::-1])),
                     prefix() + line(dict(q, local=q["local"][:1])),
                     prefix() + line(dict(q, local=True)),
                     prefix() + line(dict(q, yuv_gpu=True)),
                     prefix() + line(dict(q, local=[local(0)[:-1], local(1)]))):
            with self.assertRaises(ValueError):
                parse(data)

    def test_demux_fails_closed(self):
        movie = SOURCE["V11"]["movie"]
        for i, step in enumerate(("h264", "hevc")):
            for samples in range(31):
                for stage in ("demux", "thermal", "snapshot", "timeout"):
                    q = report()
                    q.update(ok=False, status="decode" if stage == "demux" else stage, stage="idle")
                    for j in range(2):
                        if j < i:
                            q["clips"][j] = movie(11, j, False)
                        else:
                            q["clips"][j] = movie(11, j, False, fault=stage if i == j else "skipped",
                                                   frames=0, packed=0)
                            q["local"][j] = local(i, samples) if i == j else [0]*5
                    q["clips"][i]["decode_us"] = 1000
                    self.assertEqual(parse(prefix(step) + line(q)), q)
                    for k in (2, 3):
                        q["local"][i][k] += 1
                        with self.assertRaises(ValueError):
                            parse(prefix(step) + line(q))
                        q["local"][i][k] -= 1
                    if i == 0:
                        q["local"][1][-1] = 1
                        with self.assertRaises(ValueError):
                            parse(prefix(step) + line(q))

    def test_no_partial_source_for_decoder_or_gpu(self):
        for i in range(2):
            for k in range(5):
                for replacement in (-1, 0, True, None, 10000000):
                    q = report()
                    q["local"][i][k] = replacement
                    with self.assertRaises(ValueError):
                        parse(prefix() + line(q))
            for samples in range(30):
                q = report()
                q["local"][i] = local(i, samples)
                with self.assertRaises(ValueError):
                    parse(prefix() + line(q))
        for marker in SOURCE["MARKS"]:
            self.assertEqual(parse(prefix(marker) + line(report(marker)))["status"], "readback")


class LocalBuild(unittest.TestCase):
    def test_configuration(self):
        for key in flags.keys() - {"local"}:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {key: False}))
        for value in (1, "yes", None):
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {"local": value}))
        for option in ("row_pair", "neon_pair", "color_pair", "yuv_gpu", "nv12_prefetch"):
            with self.assertRaises(ValueError):
                build["build_executable"](None, **(flags | {option: True}))

    @unittest.skipUnless(mac and (lab / "decoder-iphoneos-neon/receipt.json").exists(), "Requires local Apple SDK")
    def test_device_build_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = build["build_executable"](Path(tmp) / "device", **flags)
            self.assertIn(b'"local":[', path.read_bytes())

    @unittest.skipUnless(mac and (lab / "decoder-macosx-neon/receipt.json").exists(), "Requires local Apple SDK")
    def test_real_reader_and_no_builtin_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = build["build_executable"](folder / "host", host=True, **flags)
            files = [(folder / name, data) for name, data in sorted(build["fixtures"]().items())]
            self.assertEqual(tuple(len(data) for _, data in files), movies)

            def run(code):
                proc = subprocess.run([path, "--host-test"], env=BASE["ENV"], capture_output=True, timeout=12)
                self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout[-280:]))
                return wire["_parse_stream"](proc.stdout, host=True)

            for i, (movie, data) in enumerate(files):
                failure = run(1)
                self.assertEqual(failure["clips"][i]["stage"], "demux")
                self.assertEqual(failure["local"][i][:4], [0]*4)
                self.assertFalse(any(row["drawn"] for row in failure["clips"]))
                movie.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
                self.assertEqual(run(1)["clips"][i]["stage"], "demux")
                movie.write_bytes(data)
            q = run(0)
            self.assertTrue(q["ok"])
            self.assertEqual(q["version"], 18)
            self.assertEqual([r[:4] for r in q["local"]], [local(i)[:4] for i in range(2)])
            self.assertEqual(sum(r["checked"] for r in q["clips"]), 221184000)
            self.assertFalse(any(r["mismatches"] for r in q["clips"]))


if __name__ == "__main__":
    unittest.main()
