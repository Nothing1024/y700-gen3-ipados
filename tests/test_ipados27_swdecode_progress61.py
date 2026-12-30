# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic 1080p streams, replay of device-style packets and two offline SDK builds."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

TESTS = Path(__file__).resolve().parent
BASE = runpy.run_path(str(TESTS / "test_ipados27_swdecode_hd60.py"))
SW, WIRE, RAW, CLI = (BASE[k] for k in ("SW", "WIRE", "RAW", "CLI"))
parse = WIRE["parse_swdecode_stream"]
line = BASE["line"]
FLAGS = [*BASE["OPTIONS"], "--swdecode-progress"]
OPT = dict(swdecode=True, swdecode_hd=True, swdecode_neon=True, swdecode_progress=True, seconds=95)
RECEIPT = dict(first_line_us=10, last_line_us=3000000, elapsed_us=3000050, end="eof")


def marks():
    rows = []
    def add(step, codec=0, n=0):
        rows.append(dict(p="ipados", step=step, t=45 if rows else 0, cpu_mc=55000 if rows else 0,
                         codec=codec, n=n, crc32=WIRE["HD_PREFIX"][codec-264][n] if codec else 0,
                         us=len(rows)*50000))
    add("start")
    add("gate")
    for codec in (264, 265):
        for step in ("open", "send", "receive"):
            add(step, codec)
        for n in (1, 10, 20, 30):
            add("frame", codec, n)
        add("done", codec, 30)
    return rows


def raw(rows):
    return b"".join(line(row) for row in rows)


def full():
    return raw([*marks(), BASE["packet"]()])


class Progress(unittest.TestCase):
    def reject(self, rows):
        with self.assertRaises(ValueError):
            parse(raw(rows))

    def test_all_prefixes_and_one_complete_result(self):
        seq = marks()
        self.assertEqual(len(seq), 18)
        for n in range(1, len(seq)+1):
            p = parse(raw(seq[:n]))
            self.assertEqual(p["status"], "interrupted")
            self.assertEqual(p["progress"], seq[:n])
            self.assertEqual(p["clips"], [])
            self.assertFalse(p["ok"])
        self.assertEqual(parse(full()), dict(BASE["packet"](), progress=seq))
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](full())
        self.reject([BASE["packet"]()])
        self.reject([*seq, BASE["packet"](), BASE["packet"]()])
        for i in range(len(seq)):
            self.reject([*seq[:i], *seq[i+1:], BASE["packet"]()])
            self.reject([*seq[:i+1], *seq[i:], BASE["packet"]()])

    def test_bad_steps_time_crc_and_wire(self):
        seq = marks()
        for change in (dict(step="send"), dict(step=["frame"]), dict(p="macos"), dict(n=True),
                       dict(codec=265), dict(codec=264.), dict(crc32=0), dict(cpu_mc=55001),
                       dict(t=50), dict(extra=True), dict(us=40000000), dict(us=0), dict(us=True)):
            self.reject([*seq[:5], seq[5] | change])
        for value in (b"", full()[:-1], full()+b"\n", full()+b"x", b"x"*4096+b"\n",
                      full().replace(b'"n":0', b'"n":0,"n":0', 1), b"null\n", b"{}\n",
                      b" "*125+full(), b"\x00"+full(), b"\t"+full()):
            with self.assertRaises(ValueError):
                parse(value)
        for i in (0, 1):
            p = BASE["packet"]()
            p["clips"][i]["elapsed_us"] += 500000
            self.reject([*seq, p])
            m = marks()
            # Last frame is declared to finish later than its own acknowledgement.
            at = 8 + i*8
            for j in range(at-2, at+1):
                m[j]["us"] = m[at-7]["us"] + 299999
            self.reject([*m, BASE["packet"]()])
        self.reject([*seq, BASE["packet"](t=50)])
        self.reject([*seq, BASE["packet"](cpu_mc=54999)])

    def test_every_interrupted_count_and_thermal_gate(self):
        seq = marks()
        for i in (0, 1):
            for n in range(31):
                last = 5 + 8*i + sum(n >= k for k in WIRE["CHECKPOINTS"])
                p = BASE["packet"](status="thermal", ok=False)
                BASE["prefix"](p["clips"][i], n, "thermal")
                if i == 0:
                    BASE["prefix"](p["clips"][1], 0, "skipped")
                # Give the decoder enough physical time for all n outputs.
                m = dict(seq[9+8*i], n=n, crc32=p["clips"][i]["crc32"])
                self.assertFalse(parse(raw([*seq[:last], m, p]))["ok"])
                m["crc32"] ^= 1
                self.reject([*seq[:last], m, p])
        for t, cpu, status in ((55, 85000, "thermal"), (0, 0, "snapshot")):
            p = BASE["packet"](t=t, cpu_mc=cpu, status=status, ok=False)
            for clip in p["clips"]:
                BASE["prefix"](clip, 0, "skipped")
            self.assertFalse(parse(raw([seq[0], p]))["ok"])
            self.reject([seq[0], p | dict(t=45, cpu_mc=55000)])
            self.reject([*seq[:2], p])

    def test_actual_build_and_device_exclusion(self):
        if not SW["APPLE"] or not all((SW["LAB"]/f"decoder-{sdk}-neon/receipt.json").exists()
                                      for sdk in ("macosx", "iphoneos")):
            self.skipTest("No local NEON cache")
        with tempfile.TemporaryDirectory() as tmp:
            opts = dict(neon=True, hd=True, progress=True)
            build = SW["BUILD"]["build_executable"]
            mac = build(Path(tmp)/"control", host=True, **opts)
            buf = subprocess.check_output([mac, "--host-test"], env=SW["ENV"], timeout=7)
            self.assertLessEqual(len(buf), 4096)
            rows = buf.splitlines(keepends=True)
            self.assertEqual(len(rows), 19)
            for i in range(1, 20):
                prefix = b"".join(rows[:i])
                p = WIRE["_validate_progress"](prefix, host=True)
                self.assertEqual(p["ok"], i == 19)
                with self.assertRaises(ValueError):
                    parse(prefix)
            ios = build(Path(tmp)/"device", **opts)
            self.assertIn(b'"step":"%s"', ios.read_bytes())
            with self.assertRaises(ValueError):
                build(Path(tmp)/"forbidden", neon=True, progress=True)


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI["NegotiationGates"]()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def test_only_explicit_hd_streams(self):
        args = [*CLI["BASE"], "--swdecode-probe", *FLAGS]
        for required in ("--swdecode-hd", "--swdecode-neon", "--swdecode-probe", "--muted", "--live-only"):
            self.gates.reject([s for s in args if s != required])
        old, before, ordinary = self.gates.simulate(*FLAGS[:-1], kind="swdecode")
        self.assertNotIn("swdecode_progress", ordinary)
        self.assertNotIn("swdecode_progress", before)
        self.assertEqual(old, dict(neon=True, hd=True))
        build, report, opts = self.gates.simulate(*FLAGS, kind="swdecode")
        self.assertEqual(build, dict(neon=True, hd=True, progress=True))
        self.assertIs(report["swdecode_progress"], True)
        self.assertIs(opts["swdecode_progress"], True)
        self.assertEqual(report["variants"], before["variants"])
        self.assertEqual(self.live.parse_probe("swdecode", full(), opts), parse(full()))
        for change in (dict(swdecode_hd=False), dict(swdecode_neon=False), dict(muted_adsp=False),
                       *(dict(swdecode_progress=x) for x in (0, 1, None, [], {}, "1"))):
            with self.assertRaises(ValueError):
                self.gates.options(report | change)
        for cfg, body in ((ordinary, full()), (opts, line(BASE["packet"]()))):
            with self.assertRaises(ValueError):
                self.live.parse_probe("swdecode", body, cfg)
        for cfg, p in ((ordinary, parse(full())), (opts, BASE["packet"]())):
            with self.assertRaises(ValueError):
                self.live.check_probe_mode("swdecode", p, cfg)

    def read(self, chunks, expected):
        monitor = self.live.FrameProgress(OPT, "swdecode")
        receipt, output = {}, StringIO()
        stream = Mock()
        stream.recv.side_effect = chunks
        with redirect_stdout(output):
            data = self.live.read_probe(stream, "swdecode", receipt, monitor)
            monitor.flush()
            monitor.flush()
        self.assertEqual(receipt["end"], expected)
        self.assertEqual(self.live.complete_swdecode_stream(dict(transport=dict(swdecode=receipt))),
                         expected == "eof")
        self.assertTrue(40 <= stream.settimeout.call_args.args[0] <= 42)
        return data, output.getvalue()

    def test_progress_live_and_interruptions(self):
        data = full()
        r, output = self.read([data[i:i+7] for i in range(0, len(data), 7)]+[b""], "eof")
        self.assertEqual(r, data)
        self.assertEqual([s.split()[2] for s in output.splitlines()], [m["step"] for m in marks()])
        self.assertNotIn("crc32", output)
        self.assertNotIn("ok", output)
        for tail, status in ((b"", "truncated"), (ConnectionResetError(), "reset"), (TimeoutError(), "timeout")):
            p = raw(marks()[:7])
            r, output = self.read([p[:100], p[100:]+b'{"step":', tail], status)
            self.assertEqual(r, p)
            self.assertEqual(len(output.splitlines()), 7)
            self.assertEqual(parse(r)["status"], "interrupted")
        for end in (TimeoutError(), ConnectionResetError()):
            sock = Mock()
            sock.recv.side_effect = [b"partial", end]
            with self.assertRaises(type(end)):
                self.live.read_probe(sock, "swdecode", {})
        sock = Mock()
        sock.recv.side_effect = [b"0"*4096+b"\n"]
        with self.assertRaises(ValueError):
            self.live.read_probe(sock, "swdecode", {})
        sock.recv.side_effect = [line(BASE["packet"]()), b""]
        self.live.read_probe(sock, "swdecode")
        self.assertLessEqual(sock.settimeout.call_args.args[0], 2)

    def replay(self, buf=full(), receipt=RECEIPT, points=(40,45,90)):
        c = RAW["Results"]()
        c.setUp()
        self.addCleanup(c.doCleanups)
        opt = self.gates.simulate(*FLAGS, kind="swdecode")[2]
        c.save("image", opt)
        c.capture(*(RAW["snapshot"](t, aux=dict(thermalStage=2, thermalSamples=t*8, speedLimitPct=100))
                    for t in points))
        data = json.loads((c.folder/"live.json").read_bytes())
        if receipt is not None:
            data["transport"] = dict(swdecode=receipt)
        if buf is not None:
            (c.folder/"swdecode.jsonl").write_bytes(buf)
            data["probes"] = dict(swdecode=parse(buf))
        c.save("live", data)
        return c, opt, RAW["summarize"](c.folder)

    def test_transport_and_clock_both_required(self):
        c, opt, good = self.replay()
        self.assertTrue(good["capture_and_probes_ok"])
        self.assertTrue(good["swdecode"]["temperature_matches"])
        for fields in (dict(swdecode_progress=False), dict(swdecode_hd=False), dict(swdecode_progress=1)):
            c.save("image", opt | fields)
            with self.assertRaises(ValueError):
                RAW["summarize"](c.folder)
        c.save("image", opt)
        (c.folder/"swdecode.jsonl").write_bytes(raw(marks()))
        with self.assertRaises(ValueError):
            RAW["summarize"](c.folder)
        for change in (dict(end="reset"), dict(end="timeout"), dict(end="truncated"), dict(last_line_us=1),
                       dict(first_line_us=False), dict(elapsed_us=42000001), dict(extra=0), dict(elapsed_us=1)):
            self.assertFalse(self.replay(receipt=RECEIPT | change)[2]["capture_and_probes_ok"])
        for opts in (dict(buf=None, receipt=None), dict(receipt=None), dict(points=(45,90))):
            self.assertFalse(self.replay(**opts)[2]["capture_and_probes_ok"])

    def test_incomplete_stream_never_promoted(self):
        for last in (1, 2, 5, 6, 10, 13, 17, 18):
            _, _, result = self.replay(raw(marks()[:last]))
            self.assertFalse(result["capture_and_probes_ok"])
            obs = result["swdecode"]
            self.assertFalse(obs["ok"])
            self.assertEqual(obs["status"], "interrupted")
            self.assertEqual(len(obs["progress"]), last)
            self.assertEqual(obs["temperature_matches"], last > 1)


if __name__ == "__main__":
    unittest.main()
