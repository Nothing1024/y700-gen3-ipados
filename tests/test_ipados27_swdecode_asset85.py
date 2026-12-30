# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the pre-decode local asset control using only synthetic software reports."""
import json
from pathlib import Path
import runpy
import unittest


WIRE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27/protocol.py"))
parse = WIRE["parse_swdecode_stream"]


def raw(rows):
    return b"".join((json.dumps(r, separators=(",", ":")) + "\n").encode("ascii") for r in rows)


def sample(*, status="ok", mode="asset"):
    seq, clips = [], []

    def emit(step, codec=0, n=0):
        crc = WIRE["HD_PREFIX"][codec-264][n] if codec else 0
        m = dict(p="ipados", step=step, t=45 if seq else 0, cpu_mc=65000 if seq else 0,
                 codec=codec, n=n, crc32=crc, us=len(seq)*50000)
        if step == "done" or codec == 264 and step not in ("open", "receive", "frame"):
            m.update(kib=[5500, -1], retry=0)
        seq.append(m)

    emit(mode)
    emit("gate")
    for codec in (264, 265):
        c = dict(codec=codec, stage="skipped", error=0, frames=0, checked=0, crc32=0, elapsed_us=0,
                 frame_end_us=[])
        clips.append(c)
        if status != "ok":
            continue
        for step in ("open", "send"):
            emit(step, codec)
        if codec == 264:
            for step in ("buffer", "ready", "slice", "mark", "sent"):
                emit(step, codec)
        emit("receive", codec)
        for n in (1, 10, 20, 30):
            emit("frame", codec, n)
        emit("done", codec, 30)
        c.update(stage="ok", frames=30, checked=3110400*30, crc32=seq[-1]["crc32"],
                 elapsed_us=300000, frame_end_us=list(range(10000, 300001, 10000)))
    return seq + [dict(platform="ipados", version=3, engine=WIRE["ENGINES"][3], t=45,
                       cpu_mc=65000, status=status, ok=status == "ok", clips=clips)]


class Asset(unittest.TestCase):
    def test_exact_prefixes_and_ordinary_parts(self):
        for mode in ("parts", "asset"):
            seq = sample(mode=mode)
            for n in range(1, 24):
                q = parse(raw(seq[:n]))
                self.assertEqual((q["status"], q["ok"], q["clips"], q["progress"]),
                                 ("interrupted", False, [], seq[:n]))
            self.assertEqual(parse(raw(seq)), dict(seq[-1], progress=seq[:-1]))

    def test_precheck_failure_only_in_new_mode_after_gate(self):
        seq = sample(status="asset_error")
        self.assertEqual(parse(raw(seq)), dict(seq[-1], progress=seq[:-1]))
        with self.assertRaises(ValueError):
            WIRE["parse_swdecode"](raw(seq[-1:]))
        for first in ("parts", "memory", "base8", "hevc1", "start", "init"):
            with self.assertRaises(ValueError):
                parse(raw(sample(status="asset_error", mode=first)))
        for n in (0, 1, 3, 4, 15, 23):
            with self.assertRaises(ValueError):
                parse(raw(sample()[:n] + seq[-1:]))
        for clip in seq[-1]["clips"]:
            for key, value in (("elapsed_us", 1), ("checked", 1), ("crc32", 1), ("error", -1),
                               ("stage", "alloc"), ("frame_end_us", [1]), ("frames", False)):
                old = clip[key]
                clip[key] = value
                with self.assertRaises(ValueError):
                    parse(raw(seq))
                clip[key] = old
        for change in (dict(ok=True), dict(t=55), dict(cpu_mc=1), dict(version=2),
                       dict(clips=sample()[-1]["clips"])):
            with self.assertRaises(ValueError):
                parse(raw([*seq[:2], dict(seq[-1], **change)]))

    def test_unchanged_gate_and_stop_status(self):
        for status in ("library", "thermal", "snapshot", "timeout"):
            self.assertEqual(parse(raw(sample(status=status)))["status"], status)
        for status, t, cpu in (("thermal", 55, 82000), ("snapshot", 0, 0)):
            first, _, final = sample(status=status)
            final.update(t=t, cpu_mc=cpu)
            self.assertEqual(parse(raw([first, final]))["status"], status)
        for status in ("asset_error", "ok"):
            seq = sample(status=status)
            for m in seq[:-1]:
                m.update(p="macos", t=0, cpu_mc=0)
            seq[-1].update(platform="macos", t=0, cpu_mc=0)
            self.assertEqual(WIRE["_validate_progress"](raw(seq), host=True)["status"], status)
            with self.assertRaises(ValueError):
                parse(raw(seq))

    def test_same_order_retry_crc_and_line_bounds(self):
        for i, change in ((0, dict(t=45)), (1, dict(cpu_mc=80000)), (2, dict(codec=265)),
                          (6, dict(step="asset")), (7, dict(step="slice")), (8, dict(retry=True)),
                          (10, dict(crc32=1)), (22, dict(kib=[1, 0]))):
            seq = sample()
            seq[i].update(change)
            with self.assertRaises(ValueError):
                parse(raw(seq))
        seq = sample()
        seq[6]["retry"] = 1
        with self.assertRaises(ValueError):
            parse(raw(seq))
        for i, limit in ((0, 108), (6, 156), (23, 1200)):
            seq = sample()
            line = raw([seq[i]])
            data = raw(seq[:i]) + line[:-1].ljust(limit-2) + b"\n" + raw(seq[i+1:])
            self.assertTrue(parse(data)["ok"])
            with self.assertRaises(ValueError):
                parse(raw(seq[:i]) + b" " + data[len(raw(seq[:i])):])


if __name__ == "__main__":
    unittest.main()
