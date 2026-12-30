# SPDX-License-Identifier: BSD-2-Clause-Patent
"""C-level synthetic checks for the optional first-image timing partition."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


V6 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_color_worker104.py")))
SW = V6["SW"]


def instrumented():
    # Reuse the real provider, guarded allocation and every injected v6 failure.
    # The thread clock is controllable. The delta validator is production code.
    delta = (SW / "Cost94.h").read_text().split("static uint64_t thread_delta94", 1)[1]
    delta = "static uint64_t thread_delta94" + delta.split("\n}", 1)[0] + "\n}\n\n"
    fields = V6["STRUCT"].replace("int kib;", "int kib; unsigned spans[7]; unsigned thread_us;")
    edits = [
        (V6["STRUCT"], fields + delta + THREAD),
        ("static uint64_t wall94(void) { return tick; }", WALL),
        ("static void run(", REPLAY + "static void run("),
        ("    assert(!strcmp(r.stage,stage)", OLD_CLOCK + "    assert(!strcmp(r.stage,stage)"),
        ('    puts("guards', '    replay(&f);\n    puts("guards'),
    ]
    result = V6["FAKE"]
    for marker, replacement in edits:
        if result.count(marker) != 1:
            raise ValueError("v6 fixture changed")
        result = result.replace(marker, replacement)
    return result


@unittest.skipUnless(sys.platform == "darwin" and os.uname().machine == "arm64", "Apple arm64 SDK")
class FirstImageSpans106(unittest.TestCase):
    def test_legacy_and_instrumented(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = dict(os.environ, TMPDIR=folder, HOME=folder, CFFIXED_USER_HOME=folder,
                       CLANG_MODULE_CACHE_PATH=folder + "/modules", xcrun_nocache="1")
            env.pop("SDKROOT", None)
            cc = ["xcrun", "--sdk", "macosx", "clang", *V6["FLAGS"], "-mcpu=generic",
                  "-march=armv8-a+nolse", "-mno-outline-atomics", "-fno-jump-tables", "-I", SW]

            def run(args):
                return subprocess.check_output(args, cwd=root, env=env, timeout=30)

            # Both off builds use the unchanged v6 result shape without any thread clock.
            (root / "legacy.c").write_text(V6["FAKE"])
            run([*cc, "-c", "legacy.c", "-o", "default.o"])
            run([*cc, "-DTB_SWDECODE_SPANS106=0", "-c", "legacy.c", "-o", "off.o"])
            self.assertEqual((root / "default.o").read_bytes(), (root / "off.o").read_bytes())
            (root / "spans.c").write_text(instrumented())
            run([*cc, "-DTB_SWDECODE_SPANS106=1", "spans.c", "-o", "spans", *V6["FRAMEWORKS"]])
            self.assertEqual(run([root / "spans"]), b"guards gates cleanup\n")


WALL = r"""static uint64_t stamps[34],cpu[2];
static unsigned pos,n_cpu;
static bool scripted;
static uint64_t wall94(void) { if(!scripted)return tick;assert(pos<34);return stamps[pos++]; }"""
THREAD = r"""static uint64_t thread94(void) { if(!scripted)return tick;assert(n_cpu<2);return cpu[n_cpu++]; }
"""
# The original fake only advances inside check(). All other spans must be zero.
OLD_CLOCK = r"""    if(!strcmp(stage,"ok")) {
        assert(calls==16 && r.spans[0]==r.us && r.thread_us==r.us);
        for(unsigned i=1;i<7;i++)assert(!r.spans[i]);
    }
"""
# 34 timestamps are start, 16 (before, after) checks, and finish. Odd intervals
# are checks and the 17 interleaved work intervals use the category map below.
# Mutate each timestamp including entry, cleanup and finish, then exercise the
# priority of a real thermal stop over an invalid measurement at the same gate.
REPLAY = r"""static void replay(const AVFrame *f) {
    static const unsigned category[17]={1,1,1,2,2,2,2,2,2,3,4,4,4,4,5,6,6};
    const unsigned good=0x96f3bfd6u;
    scripted=true;
    for(unsigned trial=0;trial<49;trial++) {
        reset(Normal);
        pos=n_cpu=0;
        stamps[0]=100000;
        unsigned costs[7]={0};
        for(unsigned j=0;j<33;j++){
            unsigned c=(j&1)?0:category[j/2];
            unsigned duration=j*1000+2500+(j+trial)%7;
            costs[c]+=duration;
            stamps[j+1]=stamps[j]+duration;
        }
        uint64_t wall=stamps[33]-stamps[0];
        cpu[0]=100000;
        cpu[1]=cpu[0]+wall;
        if(trial==1)cpu[0]=UINT64_MAX;
        if(trial==2)cpu[1]=UINT64_MAX;
        if(trial==3)cpu[1]=cpu[0]-1;
        if(trial==4)cpu[1]++;
        if(trial==5)cpu[1]=cpu[0];
        if(trial>=6 && trial<40)stamps[trial-6]=0;
        if(trial==40)stamps[33]=end_ms*1000000;
        if(trial==41)stamps[33]=stamps[32]-1;
        if(trial==42)stamps[31]=UINT64_MAX;
        if(trial==43)stamps[33]=UINT64_MAX;
        if(trial>=44) {
            at=trial-43;
            reason="thermal";
            stamps[2*at-1]=0;
        }
        struct SWColor104 r=color104(f,0,&gate,end_ms);
        assert(!allocation && !live && n_cpu==2);
        if(trial>=6) {
            assert(!strcmp(r.stage,trial>=44?"thermal":"timeout") && !r.crc && !r.us && r.kib==-1);
            continue;
        }
        assert(pos==34 && calls==16 && r.crc==good && !strcmp(r.stage,"ok") && r.us==wall/1000);
        unsigned sum=0;
        for(unsigned j=0;j<7;j++){
            assert(r.spans[j]==costs[j]/1000);
            sum+=r.spans[j];
        }
        assert(sum<=r.us && r.us-sum<=6);
        assert(r.thread_us==(trial==5?0:trial?UINT32_MAX:r.us));
    }
    scripted=false;
}
"""


if __name__ == "__main__":
    unittest.main()
