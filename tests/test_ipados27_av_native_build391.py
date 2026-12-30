# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v26 build options and exact command delta. Never compile, sign or run a probe."""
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
MOD = runpy.run_path(str(SCRIPT))
KEYS = ("local", "hd", "hd_hevc", "reader329", "plain377", "native389")
OPTS = dict.fromkeys(KEYS, True)
FLAGS = ["--" + key.replace("_", "-") for key in KEYS]


class NativeBuild391(unittest.TestCase):
    def test_explicit_boolean_and_chain(self):
        build = MOD["build"]
        with patch.dict(build.__globals__, build_executable=lambda p, **kw: kw):
            old = build(".", **dict(OPTS, native389=False))
            self.assertNotIn("native389", old)
            self.assertEqual(build(".", **OPTS), dict(old, native389=True))
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as command:
            bad = [(k, v) for k in KEYS[:-1] for v in (False, 1)]
            bad += [("native389", v) for v in (0, 1, None, [], "", "true")]
            bad += [(k, True) for k in ("sequence delivery idr handoff shared eligibility main720 "
                    "surface185 wait215 async215 port227 record227 sync271 format305 player349").split()]
            for key, value in bad:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    build(tmp, **dict(OPTS, **{key: value}))
            command.assert_not_called()

    def test_strict_cli(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run") as command:
            cli = [str(SCRIPT), "--host", "--output", str(Path(tmp)/"out")]
            bad = [FLAGS[:i]+FLAGS[i+1:] for i in range(len(FLAGS)-1)]
            bad += [FLAGS+[flag] for flag in FLAGS+["--player349", "--idr", "--delivery", "--sequence"]]
            bad += [FLAGS[:-1]+[arg] for arg in ("--native", "--native38", "--native389=1")]
            bad += [FLAGS[:i]+[FLAGS[i][:-1]]+FLAGS[i+1:] for i in (3, 4)]
            for flags in bad:
                with self.subTest(flags=flags), patch.object(sys, "argv", cli+flags), \
                        contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                self.assertEqual(exc.exception.code, 2)
            command.assert_not_called()

    def test_native_command_only_adds_macro_and_framework(self):
        def argv(flags):
            with tempfile.TemporaryDirectory() as tmp, patch.object(subprocess, "run", side_effect=InterruptedError) as call:
                with patch.object(sys, "argv", [str(SCRIPT),"--host","--output",str(Path(tmp)/"out"),*flags]), \
                        self.assertRaises(InterruptedError):
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                self.assertEqual(call.call_count, 1)
                self.assertNotIn("SDKROOT", call.call_args.kwargs["env"])
                cmd = list(map(str, call.call_args.args[0]))
                cmd[cmd.index("-I")+1] = cmd[cmd.index("-o")+1] = "<temp>"
                return cmd
        old = argv(FLAGS[:-1])
        self.assertNotIn("VideoToolbox", old)
        self.assertNotIn("-DTB_AV_NATIVE389=1", old)
        expected = old.copy()
        expected.insert(old.index("-DTB_AV_PLAIN377=1")+1, "-DTB_AV_NATIVE389=1")
        i = expected.index("-lz")
        expected[i:i] = ["-framework", "VideoToolbox"]
        new = argv(FLAGS)
        self.assertEqual(new, expected)
        self.assertEqual([Path(n).name for n in new if n.endswith(".m")],
                         ["TbAvHD89.m", "HD97Reader.m", "HD97Pixel.m"])
        self.assertEqual([n for n in new if n.startswith("-DTB_AV_")],
                         ["-DTB_AV_"+k+"=1" for k in ("LOCAL","HD89","HEVC90","READER329","PLAIN377","NATIVE389")])
