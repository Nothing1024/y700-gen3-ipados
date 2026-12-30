# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Test the serial stripe archive with synthetic frames and local reference decode only."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).with_suffix(".c")
TOOL = SOURCE.resolve().parents[1] / "tools/tb321fu-frame27"
ENV = {k:v for k,v in os.environ.items() if k not in ("SDKROOT","FFREPORT")}


@unittest.skipUnless(shutil.which("clang"), "requires clang and zlib")
class NV12Archive(unittest.TestCase):
    def exercise(self, real):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/"nv12"
            subprocess.run(["clang","-std=c11","-O2","-Wall","-Wextra","-Werror","-I",TOOL,
                            "-fsanitize=address,undefined","-fno-sanitize-recover=all",
                            SOURCE,"-lz","-o",exe],env=ENV,check=True,timeout=45)
            if not real:
                subprocess.run([exe],env=ENV,check=True,timeout=15)
                return
            decode = runpy.run_path(str(TOOL/"reference720.py"))["decode"]
            with subprocess.Popen([exe,"--reference"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=ENV) as p:
                try:
                    for index, (clip, frame, planes) in enumerate(decode()):
                        self.assertEqual(index,clip*30+frame)
                        self.assertEqual(len(planes),1382400)
                        p.stdin.write(planes)
                    p.stdin.close()
                    self.assertEqual(p.wait(timeout=15),0)
                    sizes = tuple(map(int,p.stdout.read().splitlines()))
                finally:
                    if p.poll() is None:
                        p.kill()
            self.assertEqual(sizes,(92,)+(120,)*29+(3341,3598,3326)+(3305,)*25+(1676,1676))

    def test_synthetic_order_corruption_and_capacity(self):
        self.exercise(False)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires a local FFmpeg CLI")
    def test_all_frames_and_stripes(self):
        self.exercise(True)


if __name__ == "__main__":
    unittest.main()
