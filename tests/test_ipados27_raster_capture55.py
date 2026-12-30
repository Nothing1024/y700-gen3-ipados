# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The independent read-only VideoToolbox counters must match the timed image."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

OLD = runpy.run_path(str(Path(__file__).with_name("test_ipados27_pool_order_capture46.py")))
OPTIONS = dict(OLD["OPTIONS"], video_raster=True)
encode, evaluate, live = (OLD[k] for k in ("encode", "evaluate", "live"))
RAW = OLD["RAW"]


def control():
    rows = OLD["control"]()
    for n, row in enumerate(rows, 1):
        row.update(version=2, raster=[0, n, n, 0, 0, 0, n, 0])
    rows[0]["baseline"] = [0] * 8
    return rows


class RasterCapture(unittest.TestCase):
    def test_flags(self):
        module = OLD["GATES"]
        helper = module["NegotiationGates"]
        helper.setUpClass()
        gates = helper()
        order, copies = "--video-pool-order", "--video-raster"
        args = module["BASE"] + [module["VIDEO"], order, copies]
        for missing in args[:-1]:
            gates.reject([a for a in args if a != missing])
        for conflict in ("--video-negotiation", "--video-colors", "--frame-probe",
                         "--video-software", "--vt-fixture", "--extra-arg=vt-direct=2"):
            gates.reject([*args, conflict])
        kwargs, report, opts = gates.simulate(order, copies)
        self.assertEqual(kwargs, dict(pool_order=True, raster=True))
        self.assertIs(opts.get("video_raster"), True)
        self.assertIs(opts.get("video_pool_order"), True)
        self.assertEqual(report["variants"], gates.simulate(order)[1]["variants"])
        self.assertEqual(len(live(encode(control()), opts)), 8)
        for bad in (None, 0, 1, "true", [], {}):
            with self.assertRaises(ValueError):
                gates.options(dict(report, video_raster=bad))
        with self.assertRaises(ValueError):
            gates.options(dict(report, video_pool_order=False))

    def test_binding(self):
        v1 = encode(OLD["control"]())
        v2 = encode(control())
        for data, opts in [(v1, OPTIONS), (v2, OLD["OPTIONS"]),
                           (v2, dict(OPTIONS, video_pool_order=False)), (v2, dict(OPTIONS, seconds=90))]:
            with self.assertRaises(ValueError):
                live(data, opts)
        for bad in (None, 1, 0, "true"):
            with self.assertRaises(ValueError):
                live(v2, dict(OPTIONS, video_raster=bad))

    def test_degraded_coverage_and_separate_image_checks(self):
        a = control()
        valid = live(encode(a), OPTIONS)
        a[2]["raster"] = None
        a[4]["raster"] = [0] * 8
        a[6]["raster"] = [0xffffffff] * 8
        parsed = live(encode(a), OPTIONS)
        self.assertEqual([r["ok"] for r in parsed], [r["ok"] for r in valid])
        self.assertTrue(all(r["ok"] for r in parsed))
        for i in range(8):
            a = control()
            a[i]["raster"][i] = True
            with self.assertRaises(ValueError):
                live(encode(a), OPTIONS)

    def test_raw_replay(self):
        case = RAW["Results"]()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.save("image", OPTIONS)
        case.capture(*(RAW["snapshot"](t, aux=OLD["BASE"]["AUX"]) for t in range(5, 91, 5)))
        data = json.loads((case.folder/"live.json").read_bytes())
        payload = encode(control())
        (case.folder/"video.jsonl").write_bytes(payload)
        data["video"] = evaluate(live(payload, OPTIONS), data["snapshots"][-1]["auxiliaryTerminal"])
        case.save("live", data)
        verified = RAW["summarize"](case.folder)
        self.assertTrue(verified["capture_and_probes_ok"])
        self.assertEqual(verified["video"]["pool_order"], data["video"]["pool_order"])
        for index,change in [(0, {"baseline": None}), (1, {"raster": [1]*8}), (2, {"version": 1})]:
            modified = deepcopy(data)
            modified["video"]["pool_order"][index].update(change)
            case.save("live", modified)
            with self.assertRaises(ValueError):
                RAW["summarize"](case.folder)


if __name__ == "__main__":
    unittest.main()

