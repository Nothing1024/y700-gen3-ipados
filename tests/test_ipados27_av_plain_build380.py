# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build and run the paired Reader. Only synthetic, local files and host binaries."""
import contextlib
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
BUILD = runpy.run_path(str(AV / "build.py"))
OPTS = dict(local=True, hd=True, hd_hevc=True, reader329=True, plain377=True)
FLAGS = ["--local", "--hd", "--hd-hevc", "--reader329", "--plain377"]


class PlainBuild380(unittest.TestCase):
    def test_exact_reader_options(self):
        build = BUILD["build"]
        with patch.dict(build.__globals__, build_executable=lambda p, **kw: kw):
            self.assertNotIn("plain377", build(".", **dict(OPTS, plain377=False)))
            self.assertIs(build(".", **OPTS)["plain377"], True)
        with tempfile.TemporaryDirectory() as d, patch.object(subprocess, "run") as call:
            for key in ("local", "hd", "hd_hevc", "reader329"):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    build(d, **dict(OPTS, **{key: False}))
            for value in (1, 0, None, [], "", "yes"):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    build(d, **dict(OPTS, plain377=value))
            for key in ("player349 sequence delivery idr handoff shared eligibility main720 "
                        "surface185 wait215 async215 port227 record227 sync271 format305").split():
                with self.subTest(key=key), self.assertRaises(ValueError):
                    build(d, **dict(OPTS, **{key: True}))
            call.assert_not_called()

    def test_cli_rejects_partial_or_conflicting_controls(self):
        with tempfile.TemporaryDirectory() as d, patch.object(subprocess, "run") as call:
            cli = ["build.py", "--host", "--output", str(Path(d) / "test")]
            invalid = [FLAGS[:i]+FLAGS[i+1:] for i in range(4)]
            invalid += [FLAGS+[key] for key in FLAGS+["--player349", "--idr", "--delivery"]]
            invalid += [FLAGS[:-1]+["--plain3"], FLAGS[:-2]+["--read", "--plain377"]]
            for opts in invalid:
                with self.subTest(opts=opts), patch.object(sys, "argv", cli+opts), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                    runpy.run_path(str(AV / "build.py"), run_name="__main__")
                self.assertEqual(exc.exception.code, 2)
            call.assert_not_called()

    def test_cli_defines_only_reader_and_control(self):
        calls = []
        def compile_host(cmd, **kw):
            self.assertNotIn("SDKROOT", kw["env"])
            self.assertTrue(kw["check"])
            Path(cmd[cmd.index("-o")+1]).write_bytes(b"stub")
            calls.append(cmd)
        with tempfile.TemporaryDirectory() as d, patch.object(subprocess, "run", compile_host):
            cli = ["build.py", "--host", "--output", str(Path(d) / "test")]
            for flags in (FLAGS[:-1], FLAGS):
                with patch.object(sys, "argv", cli+flags):
                    runpy.run_path(str(AV / "build.py"), run_name="__main__")
        self.assertEqual(len(calls), 2)
        for i, cmd in enumerate(calls):
            defs = ["LOCAL", "HD89", "HEVC90", "READER329"] + ["PLAIN377"]*i
            self.assertEqual([x for x in cmd if str(x).startswith("-DTB_AV_")],
                             ["-DTB_AV_"+name+"=1" for name in defs])
            self.assertEqual([Path(x).name for x in cmd if str(x).endswith(".m")],
                             ["TbAvHD89.m", "HD97Reader.m", "HD97Pixel.m"])
            self.assertNotIn("VideoToolbox", cmd)

    @unittest.skipUnless(sys.platform == "darwin", "macOS SDK required")
    def test_host_pair_reports_both_missing_inputs_without_success(self):
        with tempfile.TemporaryDirectory() as d:
            exe = BUILD["build_executable"](Path(d) / "test", host=True, **OPTS)
            result = subprocess.run([exe, "--host-test"], cwd=d, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 1)
        self.assertLess(len(result.stdout), 4096)
        obj = json.loads(result.stdout)
        self.assertEqual((obj["platform"], obj["version"], obj["status"]), ("macos", 25, "reader"))
        self.assertIs(obj["ok"], False)
        row, = obj["results"]
        self.assertLess(row["reader_us"] + row["plain_us"], 6000000)
        for key in ("reader", "plain377"):
            self.assertEqual(row[key]["status"], "local_file")
            self.assertEqual(row[key]["images"], 0)
            self.assertIsNone(row[key]["image"])
        self.assertEqual(row["handoff"], [[None, None], [None, None]])
