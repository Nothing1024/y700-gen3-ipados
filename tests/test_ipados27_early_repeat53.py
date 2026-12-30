# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v15 follows up once at 55 seconds. Synthetic observations only."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
RAW_SAMPLE = runpy.run_path(str(HERE / "test_ipados27_app_repeat53.py"))["sample"]
V14 = runpy.run_path(str(HERE / "test_ipados27_app_orientation51.py"))
PREV = runpy.run_path(str(HERE / "test_ipados27_orientation_capture51.py"))
APP, MUTED, FRAME = (PREV[k] for k in ("APP", "MUTED", "FRAME"))
FLAGS = dict(PREV["FLAGS"], app_early_repeat=True)
TOOL = dict(V14["FLAGS"], early_repeat=True)


def observation(**kw):
    return APP["OLD"]["later"](cpu_mc=55000) | {"t": 55} | kw


def record(**kw):
    return V14["record"](version=15, t=45, cpu_mc=55000, late=observation()) | kw


class AppFollowUp(unittest.TestCase):
    def test_protocol(self):
        parse, line = V14["parse"], V14["line"]
        for invalid in (None, observation(path="invalid"), observation(
                en0="unavailable", en0_up=False, en0_running=False, en0_ipv4=False, en0_ipv6=False)):
            failed = record(ok=False, status="repeat", late=invalid)
            self.assertEqual(parse(line(failed)), failed)
            with self.assertRaises(ValueError):
                parse(line(record(late=invalid)))
        for t in (45, 50):
            # A route need not be available to exercise the callback.
            for late in (observation(), observation(path="unsatisfied", uses_wifi=False,
                                                    ipv4=False, ipv6=False, dns=False)):
                ok = record(t=t, late=late)
                self.assertEqual(parse(line(ok)), ok)
        for t in (0, 35, 40, 55, 65, 75, 80, 85):
            with self.subTest(first=t), self.assertRaises(ValueError):
                parse(line(record(t=t)))
        for late in (observation(t=50), observation(t=75), observation(t=80), observation(t=True),
                     observation(cpu_mc=80000), observation(cpu_mc=0), observation(extra=True)):
            with self.subTest(late=late), self.assertRaises(ValueError):
                parse(line(record(late=late)))
        for bad in (record(version=14), record(ok=False, status="repeat"), record(version=16)):
            with self.assertRaises(ValueError):
                parse(line(bad))
        for first in (55, 75, 80, 85):
            missing = record(t=first, late=None, status="repeat", ok=False)
            self.assertEqual(parse(line(missing)), missing)
        err = V14["record"](V14["BUDGET"], version=15, late=None)
        self.assertEqual(parse(line(err)), err)

    def test_build_and_cli(self):
        build, mock = V14["BUILD"]["build"], Mock()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(build.__globals__, build_executable=mock):
                out = build(tmp, **TOOL)
                mock.assert_called_once_with(out, **TOOL)
            for changes in ([{k: False} for k in V14["FLAGS"]] +
                            [dict(early_repeat=v) for v in (None, 0, 1, "yes")] +
                            [{k: True} for k in ("pcm", "rate", "text_timing", "planar", "resume")]):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    build(tmp, **(TOOL | changes))
        cli = MUTED["MutedVariants"]()
        harness = FRAME["pack"]["LOCAL"]["HARNESS"]["PrefetchPack"]
        harness.setUpClass()
        cli.module = harness.pack
        args = MUTED["APP"][:-1] + ["--app-orientation", "--app-early-repeat"]
        cli.validate(args)
        cli.validate(args[:-2] + args[-1:], "--app-early-repeat requires")
        cli.validate(args + ["--app-pcm"], "--app-orientation requires")
        stage = cli.module["stage_live_tools"]
        opts = dict(video=False, app=True, **{"app_" + k: v for k, v in TOOL.items()})
        for bad in ([{"app_early_repeat": v} for v in (1, 0, None, "yes")] +
                    [{k: False} for k in opts if k not in ("video", "app_early_repeat")]):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | bad))

        class Built(Exception):
            pass

        mock = Mock(side_effect=Built)
        modules = {
            "scripts": dict(verified_cdhash=Mock()),
            "tb321fu-telemetry27": dict(build=lambda path: dict(binary=path/"reader")),
            "tb321fu-app27": dict(build=mock),
        }
        loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
        with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
            stage([], None, **opts)
        self.assertEqual(mock.call_args.kwargs, TOOL)

    def test_replay_and_temperature(self):
        t = APP["TimingCapture"]()
        t.setUp()
        self.addCleanup(t.doCleanups)
        image = t.image(**FLAGS)
        self.assertEqual(image, t.image(**PREV["FLAGS"]) | dict(app_early_repeat=True))
        for flag in ("app_orientation", "app_mtu", "app_text_steps", "muted_adsp"):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | {flag: False}))
        for value in (None, 0, 1, "yes"):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | dict(app_early_repeat=value)))

        def replay(opts, row, *, audio=0, bind=True, missing=None, changed=None):
            data = t.fixture(opts, row, audio=audio)
            folder = t.capture.folder
            data["snapshots"] = [s for s in data["snapshots"] if s["compact"]["t"] != 45]
            for second in (40, 45, 50, 55):
                f = folder / f"t{second:03}.bin"
                if bind and missing != second:
                    args = (changed or {}).get(second, {})
                    raw = RAW_SAMPLE(second, **({"cpu": 55000} | args))
                    f.write_bytes(raw)
                    data["snapshots"].append(APP["RAW"]["DECODER"]["decode_live"](raw))
                else:
                    f.unlink(missing_ok=True)
            data["snapshots"].sort(key=lambda s: s["compact"]["t"])
            t.capture.save("live", data)
            return APP["summarize"](folder)

        self.assertTrue(replay(image, record())["capture_and_probes_ok"])
        self.assertTrue(replay(image, record(t=50))["capture_and_probes_ok"])
        for missing in (40,45,50,55):
            with self.subTest(missing=missing):
                self.assertFalse(replay(image, record(), missing=missing)["capture_and_probes_ok"])
        for second in (45,55):
            for bad in ({"critical":1},{"limit":1},{"speed":99},{"battery":43000},
                        {"battery":0},{"gpu":0},{"gpu":80000},{"count":(second-5)*10},
                        {"ms":second*1000+2001},{"change":(1,48,1)}):
                with self.subTest(second=second, bad=bad):
                    self.assertFalse(replay(image,record(),changed={second:bad})["capture_and_probes_ok"])
            with self.assertRaisesRegex(ValueError, "Invalid AUX5"):
                replay(image,record(),changed={second:{"change":(1,14,2)}})
        for second in (40,50):
            for bad in ({"count":0},{"valid":1},{"change":(1,48,0)}):
                with self.subTest(second=second, bad=bad):
                    self.assertFalse(replay(image,record(),changed={second:bad})["capture_and_probes_ok"])
        self.assertTrue(replay(image, record(), changed={55:dict(ms=57000, valid=3)})["capture_and_probes_ok"])
        self.assertFalse(replay(image, record(), audio=1)["capture_and_probes_ok"])
        self.assertFalse(replay(image, record(late=observation(cpu_mc=52001)))["capture_and_probes_ok"])
        self.assertFalse(replay(image, record(), bind=False)["capture_and_probes_ok"])
        self.assertFalse(replay(image, record(ok=False, status="repeat", late=None))["capture_and_probes_ok"])
        for flag in (False, 0, None, 1):
            with self.assertRaises(ValueError):
                replay(image | dict(app_early_repeat=flag), record())
        with self.assertRaises(ValueError):
            replay(image, V14["record"]())


if __name__ == "__main__":
    unittest.main()
