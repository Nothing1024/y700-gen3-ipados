# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline project export for the bounded foreground loop. No device or UI."""
import contextlib
import io
from pathlib import Path
import plistlib
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
OLD = runpy.run_path(str(HERE / "test_ipados27_check27_local_export33.py"))
PROJECT, PREVIEW, VERIFY = (OLD[key] for key in ("PROJECT", "PREVIEW", "VERIFY"))
OPTS = dict(local=True, motion=True, reorder=True, loop=True)
FLAG = "CHECK27_PREVIEW_LOOP=1"


class LoopProject(unittest.TestCase):
    def test_explicit_reordered_only(self):
        parse = VERIFY["parse_options"]
        args = ["--preview-local", "--preview-motion", "--preview-reorder"]
        self.assertFalse(parse(args).preview_loop)
        self.assertTrue(parse(args + ["--preview-loop"]).preview_loop)
        for n in range(3):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse(args[:n] + ["--preview-loop"])
        for fields in ([dict(loop=x) for x in (0,1,"yes",None)] +
                       [{k:False} for k in ("reorder", "motion", "local")]):
            opts = OPTS | fields
            for fn in (lambda: PREVIEW["private_project"](None,None,**opts),
                       lambda: VERIFY["build"](None,False,None,**opts),
                       lambda: VERIFY["verify_project"](**opts)):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    fn()

    @unittest.skipUnless(sys.platform == "darwin" and
                         all(shutil.which(k) for k in ("plutil","ffprobe","ffmpeg")),
                         "requires local resource and project tools")
    def test_separate_export_and_flag_integrity(self):
        # Stand-in archives only. The two video-only assets are the actual fixtures.
        export = PREVIEW["private_project"]
        check = VERIFY["verify_project"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "archives"
            for name in PREVIEW["ARCHIVES"]:
                path = work/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.touch()
            lib = work/PREVIEW["RELEASE"]
            lib.mkdir()
            (lib/"COPYING.LGPLv2.1").touch()
            for metal in (False,True):
                opts = OPTS | dict(metal=metal)
                folder=root/("Check27 five " + str(metal))
                with patch.dict(export.__globals__,preview_shader=lambda p,_: (p/"TbFrameShader27.h").touch()):
                    export(folder,work,**opts)
                self.assertIn("TbFrameLocal27.m",check(folder,**opts))
                self.assertEqual(sorted(x.stat().st_size for x in folder.glob("*.mp4")),[62636,64164])
                with self.assertRaises(ValueError):
                    check(folder,**(opts|dict(loop=False)))
                project=folder/PROJECT
                original=project.read_bytes()
                tree=plistlib.loads(original)
                objs=tree["objects"]
                target=objs[objs[tree["rootObject"]]["targets"][0]]
                configs=objs[target["buildConfigurationList"]]["buildConfigurations"]
                self.assertGreaterEqual(len(configs),2)
                for key in configs:
                    flags=objs[key]["buildSettings"]["GCC_PREPROCESSOR_DEFINITIONS"]
                    self.assertEqual(flags.count(FLAG),1)
                    for replacement in ([],[FLAG,FLAG],["CHECK27_PREVIEW_LOOP=0"]):
                        saved=flags.copy()
                        flags.remove(FLAG)
                        flags.extend(replacement)
                        project.write_bytes(plistlib.dumps(tree))
                        with self.assertRaisesRegex(ValueError,"preview build flags"):
                            check(folder,**opts)
                        flags[:]=saved
                project.write_bytes(original)
                calls=[]
                class CompileObserved(Exception):
                    pass
                def dry(*args,**kw):
                    calls.append(args)
                    if "clang" in args:
                        raise CompileObserved
                    return "/fake/sdk" if kw.get("capture") else None
                build=VERIFY["build"]
                with patch.dict(build.__globals__,run=dry,verify_project=lambda *a,**k:["Main.m"]):
                    with self.assertRaises(CompileObserved):
                        build(root,False,folder,**opts)
                commands=[x for x in calls if "clang" in x]
                self.assertEqual(len(commands),1)
                self.assertEqual(commands[0].count("-D"+FLAG),1)


if __name__ == "__main__":
    unittest.main()

