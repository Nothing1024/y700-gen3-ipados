# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the v13 C frame controller with synthetic data only. TB_SW_MAP113_SANITIZE=1 for ASan/UBSan."""
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

V12 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_sw_pixel_reverse_safety118.py")))
ROOT = V12["ROOT"]
parse = V12["PROTOCOL"]["parse_swdecode_stream"]


ASSET = r'''
// Simulate only the synchronous ObjC call. Retain asset_allowed, early_asset,
// the true frame loop, progress serializer, budget, and QoS cleanup.
bool tb_sw_early_asset121(bool (*allowed)(void *), void *opaque, uint64_t until,
                         struct SWAsset121 *a) {
    REQUIRE(allowed(opaque) && a == &prep121.asset && !asset && !reads && !writes);
    REQUIRE(ns == prep121.start && ns == prep121.gate && until == (ns/1000000+1500)*1000000);
    *a = (struct SWAsset121){.submitted=ns+5000, .entered=ns+8000, .verified=ns+19000,
         .begin=ns+30000, .end=ns+80000, .drained=ns+99000, .cpu_begin=4000, .cpu_end=45000};
    if (IS(wide) || IS(alarm)) {
        a->submitted=ns;
        a->entered=ns+110001000;
        a->verified=a->begin=ns+236003000;
        a->end=ns+1394996000;
        a->cpu_end=a->cpu_begin+(a->end-a->begin);
        ns=a->drained=ns+1494999000;
    } else if (IS(zero)) {
        *a = (struct SWAsset121){ns,ns,ns,ns,ns,ns,0,0};
    } else {
        if (IS(unknown)) a->cpu_begin=UINT64_MAX;
        if (IS(disordered)) a->verified=a->entered-1;
        if (IS(undrained)) a->drained=0;
        ns += IS(exact) ? 1495000000 : IS(hevc_send) ? 1496499000 : IS(just_hevc) ? 1497500000 :
              IS(no_room) ? 1499999000 : IS(asset_limit) ? 1500000000 : 100000;
    }
    asset = true;
    return !IS(asset_fail);
}
'''


def harness():
    src = (ROOT / "TbSwDecode27.c").read_text()
    clock = src[src.index("static const char *check("):].split("\n}", 1)[0] + "\n}\n"
    gate = src[src.index("struct AssetGate {"):src.index("static bool verify(")].rsplit("#endif", 1)[0]
    code = V12["harness"]()
    # Keep v12's synthetic pthread getters, AV packet hooks, in-memory wire
    # capture, per-frame prefix CRCs and 23 independently interruptible writes.
    before = '#define TB_SWDECODE_PIXEL_HEVC118 1'
    code = code.replace(before, before + '\n#define TB_SWDECODE_PIXEL_PREP121 1\n#include "EarlyAsset85.h"')
    code = code.replace("#define check(g,e) between()", clock + r'''
static const char *probe(const struct Gate *g, uint64_t end) {
    const char *stop = check(g,end);
    if (stop) return stop;
    return IS(asset_heat) && asset ? "thermal" : between();
}
#define check(g,e) probe(g,e)
#undef early_asset
''' + ASSET + gate)
    code = code.replace("if (clips == 1 && IS(rewind))", """
    if (IS(before_open) && reads == 2 && clips == 0) --ns;
    if (clips == 1 && IS(rewind))""")
    # Simulate late qualification and maximal decimal timestamps without sleeping.
    code = code.replace("step(SW_INITIAL_STEP,NULL,0,NULL))",
                        "step(SW_INITIAL_STEP,NULL,0,NULL) && "
                        "((ns+=IS(wide)?38500000000ULL:IS(alarm)?38500001000ULL:0),true))")
    code = code.replace("terminal=NULL;", r'''
        terminal=NULL;
        prep121=(struct SWPrep121){0};
        stream_size=SWStreamBytes-1;
        stream_markers=used=0;
        REQUIRE(stream_send("\n",1) && !stream_send("\n",1) && used==1);
''')
    return code


def expected(fault):
    if fault == "zero":
        return [0]*6
    if fault in ("wide", "alarm"):
        return [1494999, 110001, 126002, 1158993, 100003, 1158993]
    total = dict(exact=1495000, just_hevc=1497500, no_room=1499999, hevc_send=1496499).get(fault, 100)
    return [total, 3, 11, 50, 19, None if fault == "unknown" else 41]


@unittest.skipUnless(sys.platform == "darwin", "requires Darwin pthread declarations")
class PrepSafety121(unittest.TestCase):
    def test_real_progress_and_cutoffs(self):
        # Each synthetic decode takes 1 ms to open plus 30 * 50 us to verify.
        # Exercise both sides of the work limit without waiting on a clock.
        cases = [(name, 0) for name in (
            "normal", "zero", "wide", "unknown", "exact", "just_hevc", "no_room", "asset_fail",
            "asset_limit", "asset_heat", "before_open", "disordered", "undrained", "alarm",
            "verify", "hevc_send", "reject", "rewind", "pause", "restore_once", "restore_read")]
        cases += [(name, n) for n in (0, 29, 30, 59) for name in ("halt", "interrupt", "timeout", "rgba")]
        cases += [("drop", n) for n in range(1, 24)]
        replay = V12["V11"]["PixelMapSafety"].replay
        with patch.dict(replay.__globals__, harness=harness):
            rows = replay(self, True, cases)
        for (fault, pos), row in rows:
            with self.subTest(fault=fault, pos=pos):
                data = bytes.fromhex(row["wire"])
                self.assertLessEqual(len(data), 4096)
                result = parse(data)
                marks = result["progress"]
                self.assertEqual((result["version"], marks[0]["step"]), (13, "pxprep"))
                before = fault in ("asset_fail", "asset_heat", "asset_limit") or (fault == "drop" and pos == 1)
                self.assertEqual(row["writes"], 0 if before else 3 if fault == "restore_once" else 2)
                success = fault in ("normal", "zero", "wide", "unknown")
                self.assertEqual((row["rc"], result["ok"]), (int(not success), success))
                self.assertEqual([i for i, m in enumerate(marks) if "prep" in m], [2] if len(marks) > 2 else [])
                if len(marks) > 2:
                    self.assertEqual((marks[2]["codec"], marks[2]["step"]), (265, "open"))
                    self.assertLess(len(data.splitlines(keepends=True)[2]), 156)
                    prep = marks[2]["prep"]
                    self.assertEqual(prep, expected(fault))
                    self.assertLessEqual(sum(prep[1:5]), prep[0])
                    self.assertLessEqual(prep[0], marks[2]["us"] - marks[1]["us"])
                invalid = fault in ("disordered", "undrained", "before_open")
                if invalid or fault in ("drop", "interrupt", "rewind", "restore_once", "restore_read", "alarm"):
                    self.assertEqual((result["status"], result["clips"]), ("interrupted", []))
                    if invalid:
                        self.assertEqual((row["clips"], len(marks)), (0, 2))
                    if fault == "drop":
                        self.assertEqual(len(marks), pos)
                    elif fault == "rewind":
                        self.assertEqual((row["clips"], marks[-1]["codec"], marks[-1]["step"]), (1, 265, "done"))
                    elif fault == "alarm":
                        self.assertEqual((row["samples"], marks[-1]["step"]), (60, "frame"))
                    continue
                self.assertLess(len(data.splitlines(keepends=True)[-1]), 1200)
                stopped = fault in ("halt", "timeout")
                no_start = before or fault == "verify"
                one = fault in ("pause", "just_hevc", "no_room") or (stopped and pos >= 30)
                order = [] if no_start else [265] if one else [265, 264]
                for event in ("open", "done"):
                    self.assertEqual([m["codec"] for m in marks if m["step"] == event], order)
                self.assertEqual(row["clips"], len(order))
                clips = result["clips"]
                self.assertEqual([c["codec"] for c in clips], [264, 265])
                status = dict(asset_fail="asset_error", asset_heat="thermal", asset_limit="timeout",
                              verify="qos_error", pause="thermal", halt="thermal",
                              timeout="timeout", just_hevc="timeout", no_room="timeout", exact="timeout")
                self.assertEqual(result["status"], "ok" if success else status.get(fault, "decode"))
                if result["status"] in ("ok", "decode"):
                    total = marks[2]["prep"][0] + sum(c["elapsed_us"] for c in clips)
                    self.assertLess(total, 1500000)
                    if fault in ("wide", "hevc_send"):
                        self.assertEqual(total, 1499999)
                if fault == "wide":
                    self.assertEqual(marks[-1]["us"], 39999999)
                if success:
                    self.assertEqual((row["samples"], len(marks)), (60, 23))
                    self.assertEqual(sum("kib" in m for m in marks), 8)
                    self.assertEqual([m["codec"] for m in marks if m["step"] == "slice"], [264])
                    self.assertEqual([c["elapsed_us"] for c in clips], [2500, 2500])
                elif no_start:
                    self.assertEqual((len(marks), row["samples"]), (2, 0))
                elif fault in ("just_hevc", "exact", "no_room"):
                    self.assertEqual(row["samples"], {"just_hevc": 30, "exact": 60, "no_room": 0}[fault])
                elif fault in ("hevc_send", "reject"):
                    self.assertEqual([c["stage"] for c in clips],
                                     ["ok", "send"] if fault == "hevc_send" else ["send", "ok"])
                elif stopped or fault == "rgba":
                    counts = [0 if one else 30, 30]
                    counts[pos//30] = pos%30
                    self.assertEqual([len(c["rgb_end_us"]) for c in clips], counts)
                    self.assertEqual(row["samples"], sum(counts))
                    counts[pos//30] += 1
                    self.assertEqual([c["frames"] for c in clips], counts)


if __name__ == "__main__":
    unittest.main()
