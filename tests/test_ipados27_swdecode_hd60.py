# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Optional 1080p timed decoder, including a byte-for-byte replay of synthetic capture files."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
RAW = runpy.run_path(str(TESTS / "test_ipados27_results25.py"))
CLI = runpy.run_path(str(TESTS / "test_ipados27_video_negotiation_gates26.py"))
SW = runpy.run_path(str(TESTS / "test_ipados27_swdecode27.py"))
WIRE, TOOL, BUILD = (SW[key] for key in ("WIRE", "TOOL", "BUILD"))
HD = runpy.run_path(str(TOOL / "hd.py"))
parse = WIRE["parse_swdecode"]
OPTIONS = ("--swdecode-neon", "--swdecode-hd")


def line(obj):
    return json.dumps(obj, separators=(",", ":")).encode() + b"\n"


def packet(**changes):
    clips = []
    for i in range(2):
        clips.append(dict(codec=264+i, stage="ok", error=0, frames=30, checked=93312000,
                          elapsed_us=300123, crc32=WIRE["HD_PREFIX"][i][-1],
                          frame_end_us=list(range(10000, 300001, 10000))))
    return dict(platform="ipados", version=3, engine=WIRE["ENGINES"][3], status="ok",
                ok=True, clips=clips, t=45, cpu_mc=55000) | changes


def prefix(clip, n, stage):
    ends = clip["frame_end_us"][:n]
    clip.update(stage=stage, frames=n, checked=3110400*n, frame_end_us=ends,
                elapsed_us=0 if stage == "skipped" else (ends[-1] if n else 0)+123,
                crc32=WIRE["HD_PREFIX"][clip["codec"]-264][n])


class Wire(unittest.TestCase):
    def reject(self, obj):
        with self.assertRaises(ValueError):
            parse(line(obj))

    def test_fixed_reference_matches_all_decoded_prefixes(self):
        self.assertEqual([tuple(row["nvPrefix"]) for *_, row in HD["_movies"]()], list(WIRE["HD_PREFIX"]))
        self.assertEqual([c["all"] for c in HD["clips"]()], [0xc23d2372, 0x77217939])
        self.assertEqual(parse(line(packet())), packet())
        with self.assertRaises(ValueError):
            parse(line(packet()).replace(b'"t":45', b'"t":45,"t":45'))
        for version in (1, 2, 4, True):
            self.reject(packet(version=version))
        host = packet(t=0, cpu_mc=0, platform="macos")
        self.assertEqual(WIRE["_validate"](line(host), host=True), host)
        self.reject(host)

    def test_halts_keep_verified_prefix_and_invalidate_success(self):
        for i in (0, 1):
            for n in range(31):
                for cause in ("thermal", "snapshot", "timeout"):
                    p = packet(ok=False, status=cause)
                    prefix(p["clips"][i], n, cause)
                    if not i:
                        prefix(p["clips"][1], 0, "skipped")
                    self.assertEqual(parse(line(p)), p)
                    self.reject(p | {"ok": True})
                    p["clips"][i]["crc32"] ^= 1
                    self.reject(p)
        p = packet(ok=False, status="timeout")
        p["clips"][0]["elapsed_us"] = 1200000
        self.assertFalse(parse(line(p))["ok"])
        self.reject(p | dict(ok=True, status="ok"))

    def test_clock_range_order_and_coverage(self):
        for value in (0, None, True, 1.5, -1, 300124, 20000, 19999):
            p = packet()
            p["clips"][0]["frame_end_us"][2] = value
            self.reject(p)
        for delta in (dict(frame_end_us=None), dict(frame_end_us=list(range(1, 30))),
                      dict(crc32=WIRE["CRC"][0]), dict(checked=41472000), dict(checked=True),
                      dict(frames=29), dict(elapsed_us=299999), dict(error=1)):
            p = packet()
            p["clips"][0].update(delta)
            self.reject(p)
        for delta in (dict(cpu_mc=80000), dict(t=40), dict(engine=WIRE["ENGINES"][1])):
            self.reject(packet(**delta))

    def test_refuse_inconsistent_builds_before_using_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            for neon, hd in ((False, True), (True, 1), (True, None), (1, True)):
                with self.assertRaises(ValueError):
                    BUILD["build"](Path(tmp), neon=neon, hd=hd)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    @unittest.skipUnless(SW["APPLE"] and all((SW["LAB"] / f"decoder-{sdk}-neon/receipt.json").is_file()
                                           for sdk in ("macosx", "iphoneos")), "No local NEON caches")
    def test_neon_decodes_original_streams_and_links_for_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            mac = BUILD["build_executable"](Path(tmp) / "control", host=True, neon=True, hd=True)
            raw = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            p = WIRE["_validate"](raw, host=True)
            self.assertTrue(p["ok"])
            self.assertEqual(p["version"], 3)
            self.assertEqual([c["checked"] for c in p["clips"]], [93312000]*2)
            with self.assertRaises(ValueError):
                parse(raw)
            device = BUILD["build"](Path(tmp), neon=True, hd=True)
            for f in (mac, device):
                content = f.read_bytes()
                for c in HD["clips"]():
                    self.assertEqual(content.count(c["data"]), 1)


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_pack_selection(self):
        args = [*CLI["BASE"], "--swdecode-probe", *OPTIONS]
        for flag in ("--swdecode-probe", "--swdecode-neon", "--muted", "--live-only",
                     "--live-telemetry", "--autoreset=95"):
            candidate = [a for a in args if a != flag]
            self.gates.reject(candidate + (["--autoreset=90"] if flag == "--autoreset=95" else []))
        for other in ("video", "cv", "app", "frame", "draw", "av", "perf"):
            self.gates.reject([*args, f"--{other}-probe"])
        built, report, opts = self.gates.simulate(*OPTIONS, kind="swdecode")
        self.assertEqual(built, dict(hd=True, neon=True))
        self.assertIs(report["swdecode_hd"], True)
        self.assertIs(opts["swdecode_hd"], True)
        self.assertEqual(self.live.enabled_probes(opts), ["swdecode"])
        for flags in ([], ["--swdecode-neon"]):
            old, ref, cfg = self.gates.simulate(*flags, kind="swdecode")
            self.assertEqual(old, dict(neon=True) if flags else {})
            self.assertNotIn("swdecode_hd", cfg)
            self.assertNotIn("swdecode_hd", ref)
            self.assertEqual(ref["variants"], report["variants"])
        for change in (dict(swdecode_neon=False), dict(muted_adsp=False), dict(swdecode_probe=False),
                       *(dict(swdecode_hd=v) for v in (None, 1, 0, [], {}, "true"))):
            with self.assertRaises(ValueError):
                self.gates.options(report | change)

    def test_mode_binding(self):
        for mode in (1, 2, 3):
            opts = dict(seconds=95, swdecode=True, swdecode_neon=mode > 1, swdecode_hd=mode == 3)
            for version in (1, 2, 3):
                data = packet(version=version, engine=WIRE["ENGINES"][version])
                if mode == version:
                    self.live.check_probe_mode("swdecode", data, opts)
                else:
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode("swdecode", data, opts)

    def replay(self, p, *, points=(40, 45, 90), gate=None):
        c = RAW["Results"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        opt = self.gates.simulate(*OPTIONS, kind="swdecode")[2]
        c.save("image", opt)
        def snap(t):
            aux = dict(thermalStage=2, thermalSamples=t*8, speedLimitPct=100)
            if t == 45:
                aux.update(gate or {})
            return RAW["snapshot"](t, aux=aux)
        c.capture(*(snap(t) for t in points))
        data = json.loads((c.folder / "live.json").read_bytes())
        raw = line(p)
        (c.folder / "swdecode.jsonl").write_bytes(raw)
        data["probes"] = dict(swdecode=self.live.parse_probe("swdecode", raw, opt))
        c.save("live", data)
        return c, opt, RAW["summarize"](c.folder)

    def test_round_trip_and_image_validation(self):
        c, opt, row = self.replay(packet())
        self.assertTrue(row["capture_and_probes_ok"])
        self.assertTrue(row["swdecode"]["temperature_matches"])
        for change in (dict(swdecode_hd=False), dict(swdecode_neon=False), dict(muted_adsp=False),
                       dict(seconds=90), dict(swdecode_hd=1), dict(app=True), dict(swdecode=False)):
            c.save("image", opt | change)
            with self.assertRaises(ValueError):
                RAW["summarize"](c.folder)
        c.save("image", opt)
        (c.folder / "swdecode.jsonl").write_bytes(line(packet(cpu_mc=54900)))
        with self.assertRaises(ValueError):
            RAW["summarize"](c.folder)

    def test_missing_stale_or_hot_samples_do_not_pass(self):
        for p, other in ((packet(cpu_mc=54999), {}), (packet(), dict(points=(45, 90))),
                         (packet(), dict(gate=dict(speedLimitPct=99))),
                         (packet(), dict(gate=dict(thermalSamples=320)))):
            _, _, result = self.replay(p, **other)
            self.assertFalse(result["capture_and_probes_ok"])
            self.assertFalse(result["swdecode"]["temperature_matches"])
        p = packet(status="thermal", ok=False, cpu_mc=85000, t=55)
        for clip in p["clips"]:
            prefix(clip, 0, "skipped")
        self.assertFalse(parse(line(p))["ok"])
        samples = [RAW["DECODER"]["decode_live"](RAW["snapshot"](i, aux=dict(
            thermalStage=2, thermalSamples=i*8, speedLimitPct=68))) for i in (50,55)]
        samples[-1]["compact"]["cpuMaxMC"] = 85000
        self.assertTrue(self.live.swdecode_hd_matches(p, samples))
        missing = deepcopy(samples)
        missing[-1]["auxiliaryTerminal"]["thermalSamples"] = 0
        self.assertFalse(self.live.swdecode_hd_matches(p, missing))


if __name__ == "__main__":
    unittest.main()
