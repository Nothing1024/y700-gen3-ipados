# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v27 uses the exact v26 build plus a single, explicit error-observation macro."""
import contextlib
import io
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "tools/tb321fu-av27/build.py"
BUILD = runpy.run_path(str(SCRIPT))["build"]
V26 = dict.fromkeys(("local", "hd", "hd_hevc", "reader329", "plain377", "native389"), True)
V27 = dict(V26, error399=True)
FLAGS = ["--" + key.replace("_", "-") for key in V27]


class ErrorBuild401(unittest.TestCase):
    def test_build_rejects_partial_or_implicit_modes(self):
        with patch.dict(BUILD.__globals__, build_executable=lambda p, **kw: kw):
            previous = BUILD(".", **V26)
            self.assertNotIn("error399", previous)
            self.assertEqual(BUILD(".", **V26, error399=False), previous)
            self.assertEqual(BUILD(".", **V27), dict(previous, error399=True))
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as command:
            bad = [(k, v) for k in V26 for v in (False, 1)]
            bad += [("error399", v) for v in (0, 1, None, [], "", "true")]
            bad += [(k, True) for k in ("sequence delivery idr handoff shared eligibility main720 "
                    "surface185 wait215 async215 port227 record227 sync271 format305 player349").split()]
            for key, value in bad:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    BUILD(tmp, **dict(V27, **{key: value}))
            command.assert_not_called()

    def test_only_exact_cli(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as command:
            base = [str(SCRIPT), "--host", "--output", str(Path(tmp)/"test")]
            bad = [FLAGS[:i]+FLAGS[i+1:] for i in range(len(V26))]
            bad += [FLAGS+[flag] for flag in FLAGS+["--player349", "--idr", "--delivery", "--sequence"]]
            bad += [FLAGS[:-1]+[s] for s in ("--err", "--error39", "--error399=1", "--av-error399")]
            bad += [FLAGS[:i]+[FLAGS[i][:-1]]+FLAGS[i+1:] for i in (3, 4, 5)]
            for flags in bad:
                with self.subTest(flags=flags), patch.object(sys, "argv", base+flags), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                self.assertEqual(error.exception.code, 2)
            command.assert_not_called()

    def command(self, opts):
        # Interrupt at command construction, before clang or any following tool.
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run", side_effect=InterruptedError) as run:
            cli = [str(SCRIPT), "--output", str(Path(tmp)/"test"), *opts]
            with patch.object(sys, "argv", cli), self.assertRaises(InterruptedError):
                runpy.run_path(str(SCRIPT), run_name="__main__")
            self.assertEqual(run.call_count, 1)
            self.assertNotIn("SDKROOT", run.call_args.kwargs["env"])
            cmd = list(map(str, run.call_args.args[0]))
            cmd[cmd.index("-I")+1] = cmd[cmd.index("-o")+1] = "<temp>"
            return cmd

    def test_host_and_target_add_one_macro(self):
        for platform in ([], ["--host"]):
            old = self.command(platform+FLAGS[:-1])
            self.assertNotIn("-DTB_AV_ERROR399=1", old)
            self.assertEqual(old.count("VideoToolbox"), 1)
            self.assertEqual(old.count("-lz"), 1)
            self.assertEqual([Path(x).name for x in old if x.endswith(".m")],
                             ["TbAvHD89.m", "HD97Reader.m", "HD97Pixel.m"])
            expected = old.copy()
            expected.insert(old.index("-DTB_AV_NATIVE389=1")+1, "-DTB_AV_ERROR399=1")
            self.assertEqual(self.command(platform+FLAGS), expected)
