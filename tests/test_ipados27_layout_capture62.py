# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the failure-only allocation comparison to the synchronous AVC job."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

POOL = runpy.run_path(str(Path(__file__).with_name("test_ipados27_pool_order_capture46.py")))
encode, evaluate, read, RAW, CLI = (POOL[k] for k in ("encode", "evaluate", "live", "RAW", "GATES"))
OPTIONS = dict(seconds=95, muted_adsp=True, video=True, video_layout=True)


def control():
    return dict(POOL["control"]()[0], probe="layout", layout=None)


def missing():
    observation = dict(stop=None, us=500, hw_status=0, shared=[0, 2], pool=[0, 1],
                       attrs=[2, 128, 4096, 16, 1, 0], a=[None, -6662, 0, 0, 0, 0],
                       b=[0, -6662, 0, 0, 0, 0], c=[0, 0, 2, 1280, 1280, 16])
    return dict(control(), steps=[[0, 0, 1, -12911, 0, 0, 7, 0, 0]], stage=9, status=-12911,
                layout=observation)


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        helper = CLI["NegotiationGates"]
        helper.setUpClass()
        cls.gates = helper()

    def test_only_muted_isolated_mode(self):
        flag = "--video-layout"
        args = [*CLI["BASE"], CLI["VIDEO"], flag]
        for required in args[:-1]:
            self.gates.reject([s for s in args if s != required])
        for conflict in ("--video-raster", "--video-pool-order", "--video-negotiation", "--video-colors",
                         "--video-software", "--async-video", "--no-iris", "--av-probe", "--frame-probe",
                         "--perf-probe", "--swdecode-probe", "--cv-probe", "--vt-fixture", "--vt-sequence",
                         "--extra-arg=vt-direct=2", "--extra-arg=tb-vf=1", "--autoreset=90"):
            self.gates.reject([*args, conflict])
        kwargs, report, opts = self.gates.simulate(flag)
        self.assertEqual(kwargs, dict(layout=True))
        self.assertIs(opts.get("video_layout"), True)
        self.assertIs(report.get("video_layout"), True)
        _, old, ordinary = self.gates.simulate("--video-pool-order")
        self.assertNotIn("video_layout", ordinary)
        self.assertNotIn("video_layout", old)
        self.assertEqual(report["variants"], old["variants"])
        for bad in (None, 1, 0, [], {}, "true"):
            with self.assertRaises(ValueError):
                self.gates.options(report | dict(video_layout=bad))
        for item in ("video_colors", "video_raster", "video_pool_order", "vt_fixture",
                     "video_negotiation", "video_software", "async_video"):
            with self.assertRaises(ValueError):
                self.gates.options(report | {item: True})
        for packet in (control(), missing()):
            data = encode([packet])
            self.assertEqual(read(data, opts)[0]["steps"], packet["steps"])
            with self.assertRaises(ValueError):
                read(data, ordinary)
        with self.assertRaises(ValueError):
            read(encode(POOL["control"]()), opts)

    def test_original_decode_result_retained(self):
        ok = evaluate(read(encode([control()]), OPTIONS), POOL["BASE"]["AUX"])
        self.assertTrue(ok["ok"])
        self.assertIsNone(ok["layout"][0]["layout"])
        for all_success in (False, True):
            result = missing()
            if all_success:
                result["layout"].update(a=[None, 0, 3, 1280, 1280, 16], b=[0, 0, 3, 1280, 1280, 16])
            rows = read(encode([result]), OPTIONS)
            failed = evaluate(rows, POOL["BASE"]["AUX"])
            self.assertFalse(failed["ok"])
            self.assertEqual(failed["failed_clips"], ["none1/264"])
            self.assertEqual(failed["layout"][0]["status"], -12911)
            self.assertEqual(failed["layout"][0]["layout"], result["layout"])
        for change in (dict(seconds=90), dict(muted_adsp=False), dict(video=False), dict(app=True),
                       dict(video_layout=1), dict(video_negotiation=True), dict(video_pool_order=True)):
            with self.assertRaises(ValueError):
                read(encode([missing()]), OPTIONS | change)

    def test_replay_requires_original_attachment(self):
        case = RAW["Results"]()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.save("image", OPTIONS)
        case.capture(*(RAW["snapshot"](t, aux=POOL["BASE"]["AUX"]) for t in range(5, 91, 5)))
        data = json.loads((case.folder/"live.json").read_bytes())
        report = missing()
        buf = encode([report])
        path = case.folder/"video.jsonl"
        path.write_bytes(buf)
        data["video"] = evaluate(read(buf, OPTIONS), data["snapshots"][-1]["auxiliaryTerminal"])
        case.save("live", data)
        verified = RAW["summarize"](case.folder)
        self.assertFalse(verified["capture_and_probes_ok"])
        self.assertEqual(verified["video"]["layout"][0]["layout"], report["layout"])
        wrong = deepcopy(data)
        wrong["video"]["layout"][0]["layout"]["attrs"][5] = 1
        case.save("live", wrong)
        with self.assertRaises(ValueError):
            RAW["summarize"](case.folder)
        case.save("live", data)
        for replacement in (encode([control()]), buf[:-1], buf + buf, encode(POOL["control"]())):
            path.write_bytes(replacement)
            with self.assertRaises(ValueError):
                RAW["summarize"](case.folder)


if __name__ == "__main__":
    unittest.main()
