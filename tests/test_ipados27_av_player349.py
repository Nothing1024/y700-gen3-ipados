# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v24 application handoff, strict evidence and isolated build selection."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


AV = Path(__file__).resolve().parents[1] / "tools/tb321fu-av27"
PARSE = runpy.run_path(str(AV / "protocol.py"))["parse_av"]
BUILD = runpy.run_path(str(AV / "build.py"))
OPTIONS = dict(local=True, hd=True, hd_hevc=True, player349=True)


def packet(stage="ok"):
    before = stage in {"local_file", "sha256", "asset", "tracks", "format"}
    ready = not before and stage not in {"setup", "ready"}
    received = stage in {"ok", "color", "pixels", "timing"}
    image = dict(pixel_status="ok", matched=True, checked=1382400, crc=0x877301ad, format=0x34323076,
                 matrix="709", primaries="709", transfer="709", display="match") if received else None
    if stage == "timing":
        image["display"] = "other"
    if stage == "pixels":
        image.update(pixel_status="pixels", matched=False, crc=0xb4cf422a)
    if stage == "color":
        image["primaries"] = "missing"
    player = dict(status=stage, error=0, file_bytes=0 if stage in ("local_file", "sha256") else 2735,
                  tracks=not before, ready=ready, seek=stage != "seek" if ready else None,
                  has_new=True if received or stage == "copy_null" else False if stage == "no_new" else None,
                  image=image)
    row = dict(player=player, player_us=100, handoff=[[None, None] if before else [[0]*22, [0]*8] for _ in range(2)],
               sync271=[None if before else [0]*12 for _ in range(2)],
               format305=[None if before else [0]*6 for _ in range(2)])
    return dict(version=24, platform="ipados", t=45, cpu_mc=65000, ok=stage == "ok",
                status="ok" if stage == "ok" else "player", results=[row])


def line(obj):
    return (json.dumps(obj, separators=(",", ":"))+"\n").encode()


class Player349(unittest.TestCase):
    def accept(self, obj):
        self.assertEqual(PARSE(line(obj)), obj)

    def reject(self, obj):
        with self.assertRaises(ValueError):
            PARSE(line(obj))

    def test_progress_and_empty_output(self):
        for stage in ("local_file", "sha256", "asset", "tracks", "format", "setup", "ready", "seek",
                      "position", "no_new", "copy_null", "pixels", "color", "timing", "ok"):
            obj = packet(stage)
            self.accept(obj)
            self.reject(dict(obj, version=23))
            self.reject(dict(obj, ok=not obj["ok"]))
            for key, val in (("file_bytes", 660), ("error", True), ("tracks", 1), ("ready", 0), ("seek", 1),
                             ("has_new", 0), ("hardware", True), ("images", 1), ("status", "callback")):
                bad = deepcopy(obj)
                bad["results"][0]["player"][key] = val
                self.reject(bad)
            for key in ("ready", "tracks", "seek", "has_new"):
                bad = deepcopy(obj)
                p = bad["results"][0]["player"]
                p[key] = not p[key]
                self.reject(bad)
        obj = packet("seek")
        obj["results"][0]["player"].update(seek=None, error=-11819)
        self.accept(obj)
        obj = packet("format")
        obj["results"][0]["handoff"][0][0] = [0]*22
        self.reject(obj)
        obj = packet("copy_null")
        obj["results"][0]["player"]["image"] = packet()["results"][0]["player"]["image"]
        self.reject(obj)

    def test_color_and_display_are_mandatory(self):
        for key, value in (("display", "absent"), ("display", "other"), ("primaries", "missing"),
                           ("matrix", "other"), ("transfer", "missing")):
            obj = packet()
            p = obj["results"][0]["player"]
            p["image"][key] = value
            self.reject(obj)
            obj.update(status="player", ok=False)
            p["status"] = "timing" if key == "display" else "color"
            self.accept(obj)
        for key, value in (("checked", True), ("checked", 1385344), ("crc", 0xb4cf422a),
                           ("format", 0x34323066), ("pixel_status", "pixels"), ("has_surface", True),
                           ("display", "0"), ("matrix", 709), ("pts", "match"), ("matched", 1)):
            obj = packet()
            obj["results"][0]["player"]["image"][key] = value
            self.reject(obj)
        obj = packet("pixels")
        obj["results"][0]["player"]["image"] = dict(pixel_status="type", matched=False, display="absent")
        self.accept(obj)

    def test_counters_cannot_supply_an_image(self):
        for stage in ("ok", "no_new", "copy_null", "pixels", "color", "timing"):
            obj = packet(stage)
            row = obj["results"][0]
            row["handoff"][1][0][7] = row["handoff"][1][1][0] = 1
            row["sync271"][1] = [1,0,0,7,0,0,7,0,0,1,0,0]
            row["format305"][1] = [7,0,0,1,0,0]
            self.accept(obj)
            if stage != "ok":
                self.reject(dict(obj, status="ok", ok=True))
                self.reject(dict(obj, status="counters"))
            for mask in range(1, 64):
                missing = deepcopy(obj)
                r = missing["results"][0]
                for i in range(6):
                    if mask & 1 << i:
                        if i < 2:
                            r["sync271"][i] = r["format305"][i] = None
                        else:
                            r["handoff"][(i-2)//2][(i-2)%2] = None
                if stage == "ok":
                    self.reject(missing)
                    missing.update(status="counters", ok=False)
                self.accept(missing)
            row["format305"][1][3] = 2
            if stage == "ok":
                self.reject(obj)
                obj.update(status="counters", ok=False)
            self.accept(obj)
            row["sync271"][1] = None
            self.reject(obj)

    def test_bounds_and_early_stop(self):
        for key, value in (("reader_us", 0), ("player_us", 6000000), ("player_us", -1),
                           ("player_us", True), ("reader", None), ("vt", None), ("handoff", [])):
            obj = packet()
            obj["results"][0][key] = value
            self.reject(obj)
        for status in ("timeout", "snapshot", "thermal", "reader_exception"):
            obj = dict(packet(), status=status, ok=False)
            self.reject(obj)
            self.accept(dict(obj, results=[]))
        for key, value in (("platform", "macos"), ("version", 22), ("cpu_mc", 80000), ("t", 60)):
            self.reject(dict(packet(), **{key:value}))
        good = line(packet())
        for raw in (good.rjust(4096), good[:-1], good+good, good.replace(b'"seek":', b'"seek":null,"seek":')):
            with self.assertRaises(ValueError):
                PARSE(raw)

    def test_standalone_build_and_cli(self):
        seen = []
        def compiler(args, **kwargs):
            self.assertEqual(args[:3], ["xcrun", "--sdk", "macosx"])
            seen.append(args)
            tmp = Path(args[args.index("-I")+1])
            self.assertNotIn("copyNextSampleBuffer]", (tmp / "AvInput349.h").read_text())
            self.assertIn("TB_AV_PLAYER349", (tmp / "HD97Pixel.m").read_text())
            Path(args[args.index("-o")+1]).write_bytes(b"mock")
        with tempfile.TemporaryDirectory() as d, patch.object(subprocess, "run", compiler):
            out = Path(d) / "host"
            for key in ("local", "hd", "hd_hevc"):
                with self.assertRaises(ValueError):
                    BUILD["build"](d, **(OPTIONS | {key:False}))
            for key in ("sequence delivery idr handoff shared eligibility main720 surface185 wait215 "
                        "async215 port227 record227 sync271 format305 reader329").split():
                with self.assertRaises(ValueError):
                    BUILD["build"](d, **(OPTIONS | {key:True}))
            for n in (1, 0, None, [], {}, "yes"):
                with self.assertRaises(ValueError):
                    BUILD["build"](d, **dict(OPTIONS, player349=n))
            flags = ["--local", "--hd", "--hd-hevc", "--player349"]
            for bad in (flags[1:], flags + ["--reader329"], flags + ["--idr"], flags + ["--player349"],
                        flags + ["--local"], flags + ["--format305"], flags[:-1] + ["--play"]):
                with patch.object(sys, "argv", ["build.py", "--host", "--output", str(out), *bad]), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    runpy.run_path(str(AV / "build.py"), run_name="__main__")
            self.assertFalse(seen)
            with patch.object(sys, "argv", ["build.py", "--host", "--output", str(out), *flags]):
                runpy.run_path(str(AV / "build.py"), run_name="__main__")
            args, = seen
            self.assertEqual([a for a in args if str(a).startswith("-DTB_AV_")],
                             ["-DTB_AV_LOCAL=1", "-DTB_AV_HD89=1", "-DTB_AV_HEVC90=1", "-DTB_AV_PLAYER349=1"])
            self.assertEqual([Path(a).name for a in args if str(a).endswith(".m")], ["TbAvHD89.m", "HD97Pixel.m"])
            self.assertNotIn("VideoToolbox", args)
