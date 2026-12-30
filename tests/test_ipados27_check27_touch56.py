# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use Foundation phase values and two independent timestamps. No UIKit runtime or input."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

BASE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_input.py")))
HERE = BASE["HERE"]

# Bind the iOS methods to the existing fake window and a synthetic uptime.
CLOCK = r"""
#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
@interface AwakeClock : NSObject
+ (AwakeClock *)processInfo;
- (NSTimeInterval)systemUptime;
@end
@implementation AwakeClock
+ (AwakeClock *)processInfo { static AwakeClock *p; if (!p) p=[self new]; return p; }
- (NSTimeInterval)systemUptime { return delivered; }
@end
#define NSProcessInfo AwakeClock
static const double *times;
"""
TEST = r"""
        const double two[]={11.092,11.084};
        times=two; observed(w,"bb",11.092,11.100); times=NULL;
        HAS("在按 2 指"); HAS("峰值 2 指");
        HAS("本次事件到窗口  1 次  均 8.0  峰 8.0 ms");
        HAS("累计触点到窗 2 次    ≥8/16/33 ms  2/1/0    略 0");
        unsigned writes=label.writes;
        const double mixed[]={11.084,11.267};
        times=mixed; observed(w,"sm",11.267,11.300); times=NULL;
        observed(w,"ss",15.,15.);
        observed(w,"p",15.,15.);
        assert(label.writes==writes);
        observed(w,"se",16.,16.001);
        observed(w,"c",16.1,16.1);
        HAS("在按 0 指"); HAS("取消 1");
        HAS("累计触点到窗 4 次    ≥8/16/33 ms  3/2/1    略 0");
        HAS("触点数不符 0 批"); HAS("中断时在按 0 指");

        // A move showing one finger after two began cannot by itself prove a lost up.
        observed(w,"bb",17.,17.001);
        observed(w,"m",17.1,17.101);
        HAS("在按 1 指"); HAS("触点数不符 1 批");
        observed(w,"e",17.2,17.201);
        HAS("在按 0 指"); HAS("累计触点到窗 8 次");
        observed(w,"b",17.1,17.3);
        HAS("在按 0 指"); HAS("累计触点到窗 8 次");
        observed(w,"bbb",18.,18.001);
        HAS("峰值 3 指");
        [d sceneWillResignActive:s];
        [w resignKeyWindow];
        HAS("在按 — 指"); HAS("中断时在按 3 指");
        observed(w,"bbb",25.,25.);
        HAS("累计触点到窗 11 次");
        delivered=30; [w becomeKeyWindow]; [d sceneDidBecomeActive:s];
        double stale=29.995;
        times=&stale; observed(w,"b",30.01,30.011); times=NULL;
        HAS("在按 — 指"); HAS("累计触点到窗 11 次");
        observed(w,"e",30.02,30.021);
        HAS("在按 — 指"); HAS("触点数不符 1 批");
        observed(w,"b",31.,31.001);
        double bad[]={NAN,INFINITY,-1.,0.,30.9,31.,34.};
        for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);++i) {
            times=bad+i;
            observed(w,"m",31.1+i*.01,31.101+i*.01);
        }
        times=NULL;
        observed(w,"m",32.,33.001);
        observed(w,"e",34.,34.001);
        HAS("累计触点到窗 13 次    ≥8/16/33 ms  3/2/1    略 11");
        HAS("在按 0 指");
        // Long presses add no stationary samples. The end can be fresh minutes later.
        observed(w,"b",35.,35.);
        observed(w,"s",35.,155.);
        observed(w,"e",156.,156.);
        HAS("累计触点到窗 15 次");
        observed(w,"bb",157.,157.);
        g.bounds=CGRectMake(0,0,800,600);
        [d windowScene:s didUpdateEffectiveGeometry:nil];
        HAS("中断时在按 5 指"); HAS("在按 — 指");
        observed(w,"b",160.,160.);
        writes=label.writes;
        for (int i=1;i<=1000;++i) observed(w,"m",160+i*.01,160+i*.01+.002);
        assert(label.writes==writes);
        observed(w,"e",171.,171.);
        HAS("累计触点到窗 1019 次"); HAS("在按 0 指");
        HAS("触点数不符 1 批");
        // A delayed older terminal must not clear the newer count.
        observed(w,"b",172.,172.001);
        observed(w,"e",171.99,172.002);
        HAS("在按 1 指");
        observed(w,"c",172.2,172.201);
        HAS("在按 0 指");
        // An invalid batch must not end the first contact or hide a later move.
        observed(w,"b",173.,173.001);
        observed(w,"c",NAN,173.002); HAS("在按 1 指");
        observed(w,"e",174.,173.003); HAS("在按 1 指");
        observed(w,"c",173.004,INFINITY); HAS("在按 1 指");
        observed(w,"m",173.010,173.012);
        observed(w,"e",173.020,173.023);
        HAS("在按 0 指"); HAS("本次事件到窗口  3 次  均 2.0  峰 3.0 ms");
        HAS("跳过 3"); HAS("累计触点到窗 1023 次"); HAS("触点数不符 1 批");
        observed(w,"bb",175.,175.001);
        observed(w,"sc",175.,175.002); HAS("在按 1 指");
        observed(w,"e",175.003,177.); HAS("在按 0 指");
        // Same-stamp and late snapshots can change the live count without
        // contributing a new latency. A future snapshot changes neither.
        observed(w,"bbb",178.,178.001);
        HAS("在按 3 指"); HAS("累计触点到窗 1028 次");
        observed(w,"sssb",178.,178.002);
        HAS("在按 4 指"); HAS("峰值 4 指"); HAS("累计触点到窗 1028 次");
        observed(w,"ssssb",179.,178.003);
        HAS("在按 4 指"); HAS("峰值 4 指"); HAS("累计触点到窗 1028 次");
        observed(w,"sssc",178.,178.004);
        HAS("在按 3 指"); HAS("峰值 4 指");
        observed(w,"sssbb",178.010,179.020);
        HAS("在按 5 指"); HAS("峰值 5 指"); HAS("累计触点到窗 1028 次");
        observed(w,"eeeee",179.030,179.032);
        HAS("在按 0 指"); HAS("峰值 5 指"); HAS("累计触点到窗 1033 次");
        [d sceneDidDisconnect:s];
        HAS("在按 — 指"); HAS("中断时在按 5 指");
    }
    return 0;
}
"""

MATH = r"""
#include "Check27Touch.h"
#include <assert.h>
int main(void) {
    Check27Touch state={0};
    for(unsigned us=0;us<=1000000;us++){
        const double now=123456.75;
        Check27TouchBatch b={0};
        Check27TouchAdd(&b,now-us/1000000.,now,1.,0.,true);
        assert(b.validBegin && b.ages.count==1 && !b.ages.skipped);
        assert(b.ages.at8==(us>=8000));
        assert(b.ages.at16==(us>=16000));
        assert(b.ages.at33==(us>=33000));
    }
    assert(!Check27TouchFresh(NAN,10,1,0) && !Check27TouchFresh(1,INFINITY,1,0));
    assert(!Check27TouchFresh(9,10,0,0) && !Check27TouchFresh(9,10,1,9));
    assert(!Check27TouchFresh(9,8,1,0) && !Check27TouchFresh(9,10.001,1,0));
    assert(!Check27TouchFresh(9,10,9.1,0) && !Check27TouchFresh(9,10,1,NAN));
    assert(Check27TouchSum(UINT32_MAX-1,4)==UINT32_MAX);
    state.interrupted=UINT32_MAX-1;
    Check27TouchInterrupt(&state,3);
    assert(state.interrupted==UINT32_MAX && !state.lastEvent);
    return 0;
}
"""


def replay_source():
    src = (HERE / "Main.m").read_text()
    methods = src[src.index("@interface TouchWindow"):src.index("static UILabel *label")]
    methods += src[src.index("@interface SceneDelegate"):src.index("@interface AppDelegate")]
    model = BASE["MODEL"].split('        batch(w, "b");')[0]
    model = model.replace("@property int type, phase;",
                          "@property int type, phase;\n@property NSTimeInterval timestamp;")
    model = model.replace("[items addObject:v];",
                          "v.timestamp = times ? times[p-phases] : stamp;\n        [items addObject:v];")
    return model.replace("// ACTUAL METHODS", CLOCK + methods) + TEST


class TimingTests(unittest.TestCase):
    def compile_run(self, obj, code):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "ages"
            env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
            cmd = (["xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-fmodules",
                    "-fmodules-cache-path="+str(Path(d)/"Modules")] if obj else ["clang", "-std=c11"])
            subprocess.run([*cmd, "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(HERE),
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "objective-c" if obj else "c", "-", "-o", str(exe)],
                           input=code, env=env, text=True, timeout=90, check=True)
            subprocess.run([str(exe)], env=env, timeout=10, check=True)

    @unittest.skipUnless(shutil.which("clang"), "requires clang")
    def test_bounds(self):
        self.compile_run(False, MATH)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("xcrun"), "requires Mac SDK")
    def test_window(self):
        self.compile_run(True, replay_source())


if __name__ == "__main__":
    unittest.main()
