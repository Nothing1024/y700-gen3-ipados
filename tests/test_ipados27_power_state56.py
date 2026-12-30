# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay v16 without invoking any system or network service."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch


OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_early_repeat53.py')))
V14, APP, MUTED, FRAME = (OLD[k] for k in ('V14', 'APP', 'MUTED', 'FRAME'))
FLAGS = dict(OLD['FLAGS'], app_power_state=True)
TOOL = dict(OLD['TOOL'], power_state=True)
TIMES = list(range(60, 85, 5))


def record(**kw):
    points = [[t, t*1000, 55000, 51000, 100, i % 4, i % 2, 1] for i, t in enumerate(TIMES)]
    return OLD['record'](version=16, power_state=points) | kw


class AppPower(unittest.TestCase):
    def test_wire(self):
        parse, line = V14['parse'], V14['line']
        for mask in range(32):
            a = record()
            for i in range(5):
                if mask & 1 << i:
                    a['power_state'][i] = None
            self.assertEqual(parse(line(a)), a)
        for val in (None, 0, {}, [None]*4, [None]*6, [1]*5, [[0]*7]*5, [[0]*9]*5):
            with self.assertRaises(ValueError):
                parse(line(record(power_state=val)))
        for i, bounds in enumerate(((60,60), (60000,62000), (1,150000), (1,150000),
                                    (1,100), (0,3), (0,1), (1,250000))):
            for value in (*bounds, None, True, 1., [], bounds[0]-1, bounds[1]+1):
                a = record()
                a['power_state'][0][i] = value
                with self.subTest(i=i, value=value):
                    if type(value) is int and value in bounds:
                        self.assertEqual(parse(line(a)), a)
                    else:
                        with self.assertRaises(ValueError):
                            parse(line(a))
        for bad in (record(version=15), OLD['record'](version=16),
                    record(status='repeat', ok=False, late=None), record(late=None)):
            with self.assertRaises(ValueError):
                parse(line(bad))
        fail = record(status='repeat', ok=False, late=None, power_state=[None]*5)
        self.assertEqual(parse(line(fail)), fail)

    def test_mode_binding(self):
        build, mock = V14['BUILD']['build'], Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(build.__globals__, build_executable=mock):
            out = build(tmp, **TOOL)
            mock.assert_called_once_with(out, **TOOL)
            for changes in ([{k: False} for k in OLD['TOOL']] +
                            [dict(power_state=v) for v in (None, 0, 1, 'yes')]):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    build(tmp, **(TOOL | changes))
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        args = MUTED['APP'][:-1] + ['--app-orientation', '--app-early-repeat', '--app-power-state']
        cli.validate(args)
        cli.validate(args[:-2] + args[-1:], '--app-power-state requires')
        cli.validate(args + ['--app-pcm'], '--app-orientation requires')
        stage = cli.module['stage_live_tools']
        opts = dict(video=False, app=True, **{'app_' + k: v for k, v in TOOL.items()})
        for bad in ([{'app_power_state': v} for v in (1, 0, None, 'yes')] +
                    [{k: False} for k in opts if k not in ('video', 'app_power_state')]):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | bad))
        class Built(Exception):
            pass
        mock = Mock(side_effect=Built)
        modules = {
            'scripts': dict(verified_cdhash=Mock()),
            'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path/'reader')),
            'tb321fu-app27': dict(build=mock),
        }
        loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
        with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
            stage([], None, **opts)
        self.assertEqual(mock.call_args.kwargs, TOOL)

    def test_replay(self):
        t = APP['TimingCapture']()
        t.setUp()
        self.addCleanup(t.doCleanups)
        image = t.image(**FLAGS)
        v15 = t.image(**OLD['FLAGS'])
        self.assertEqual(image, v15 | dict(app_power_state=True))
        for flag in ('app_early_repeat', 'app_orientation', 'app_mtu', 'app_text_steps', 'muted_adsp'):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | {flag: False}))
        for value in (None, 0, 1, 'yes'):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | dict(app_power_state=value)))

        def replay(opts, row, *, audio=0, omit=None, changes=None, absent=False):
            data = t.fixture(opts, row, audio=audio)
            folder = t.capture.folder
            times = [40, 45, 50, 55] + TIMES
            data['snapshots'] = [s for s in data['snapshots'] if s['compact']['t'] not in times]
            for second in times:
                f = folder / f't{second:03}.bin'
                if omit == second:
                    f.unlink(missing_ok=True)
                    continue
                args = (changes or {}).get(second, {})
                raw = OLD['RAW_SAMPLE'](second, **({'cpu': 55000} | args))
                f.write_bytes(raw)
                data['snapshots'].append(APP['RAW']['DECODER']['decode_live'](raw))
            if absent:
                (folder / 'app.jsonl').unlink()
                del data['probes']['app']
            data['snapshots'].sort(key=lambda s: s['compact']['t'])
            t.capture.save('live', data)
            return APP['summarize'](folder)

        full = dict(valid_s=TIMES, missing_s=[], mismatch_s=[], complete=True)
        empty = dict(valid_s=[], missing_s=TIMES, mismatch_s=[], complete=False)
        key = 'app_power_state'
        result = replay(image, record())
        self.assertEqual(result[key], full)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertNotIn(key, replay(v15, OLD['record']()))
        for bad, row in ((image, OLD['record']()), (v15, record()), (image | {key: 1}, record())):
            with self.assertRaises(ValueError):
                replay(bad, row)
        self.assertEqual(replay(image, record(), absent=True)[key], empty)
        absent = replay(image, record(power_state=[None]*5))
        self.assertEqual(absent[key], empty)
        self.assertTrue(absent['capture_and_probes_ok'])
        for second in TIMES:
            with self.subTest(t=second):
                rest = [t for t in TIMES if t != second]
                mismatch = dict(valid_s=rest, missing_s=[], mismatch_s=[second], complete=False)
                self.assertEqual(replay(image, record(), omit=second)[key], mismatch)
                for changes in (dict(speed=99), dict(ms=second*1000+1), dict(gpu=51001),
                                dict(cpu=55001), dict(count=0), dict(valid=2), dict(valid=1)):
                    r = replay(image, record(), changes={second: changes})
                    self.assertEqual(r[key], mismatch)
        for changes in (dict(critical=1), dict(speed=99), dict(battery=43000)):
            self.assertFalse(replay(image, record(), changes={55:changes})['capture_and_probes_ok'])
        self.assertFalse(replay(image, record(), audio=1)['capture_and_probes_ok'])
        self.assertFalse(replay(image, record(ok=False, status='repeat', late=None,
                                             power_state=[None]*5))['capture_and_probes_ok'])
