# SPDX-License-Identifier: BSD-2-Clause-Patent
"""ImageIO orientation is an alternative to the in-memory audio branch."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

BASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_resume_capture45.py')))
APP, MUTED, FRAME = (BASE[k] for k in ('AUDIO', 'MUTED', 'FRAME'))
FLAGS = dict(app_pcm=False, app_rate=False, app_text_timing=False, app_orientation=True)
GOOD = dict(status='ok', mask=255, checked=1024, errors=0, max_error=1)


class OrientationCapture(unittest.TestCase):
    def setUp(self):
        self.t = APP['TimingCapture']()
        self.t.setUp()
        self.addCleanup(self.t.doCleanups)

    def test_mutually_exclusive_protocol_branches(self):
        t = self.t
        current = t.image(**FLAGS)
        old = t.image(**(FLAGS | dict(app_orientation=False)))
        self.assertEqual(current, old | dict(app_orientation=True))
        for k in (*APP['MODES'][:5], 'audio_workers_disabled', 'muted_adsp'):
            with self.subTest(k=k), self.assertRaises(ValueError):
                t.image(**(FLAGS | {k: False}))
        for k in ('app_pcm', 'app_rate', 'app_text_timing', 'app_planar', 'app_resume'):
            with self.subTest(k=k), self.assertRaises(ValueError):
                t.image(**(FLAGS | {k: True}))
        for bad in (1, 0, None, 1.0, '1'):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | dict(app_orientation=bad)))
        check = APP['CAPTURE']['live'].check_probe_mode
        for options, expected in ((old, 8), (t.image(), 11), (current, 14)):
            for version in range(1, 16):
                row = dict(t=45, version=version)
                if version == expected:
                    check('app', row, options)
                else:
                    with self.assertRaises(ValueError):
                        check('app', row, options)

    def test_pack_and_staging(self):
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        args = MUTED['APP'][:-1] + ['--app-orientation']
        cli.validate(args)
        cli.validate(args[:-2] + args[-1:], '--app-orientation requires')
        for extra in ('--app-pcm', '--app-rate', '--app-text-timing', '--app-planar', '--app-resume'):
            cli.validate(args + [extra], '--app-orientation requires')
        stage = cli.module['stage_live_tools']
        opts = dict.fromkeys(('app', 'app_suite', 'app_phases', 'app_mtu', 'app_text_steps'), True)
        for bad in ({'app_orientation': 1}, {'video': True}, {'perf': True}, {'frame': True},
                    *({k: False} for k in opts), *({k: 1} for k in opts),
                    *({k: True} for k in ('app_pcm', 'app_rate', 'app_text_timing', 'app_planar', 'app_resume'))):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | dict(video=False, app_orientation=True) | bad))

        class Built(Exception):
            pass

        build = Mock(side_effect=Built)
        modules = {
            'scripts': dict(verified_cdhash=Mock()),
            'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path/'reader')),
            'tb321fu-app27': dict(build=build),
        }
        loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
        for enabled in (False, True):
            with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
                stage([], None, video=False, **opts, app_orientation=enabled)
            expected = dict(suite=True, phases=True, mtu=True, text_steps=True)
            if enabled:
                expected['orientation'] = True
            self.assertEqual(build.call_args.kwargs, expected)

    def test_archive_and_replay(self):
        t = self.t
        image = t.image(**FLAGS)
        folder = t.capture.folder
        summary = APP['summarize']
        source = APP['record'](late=APP['OLD']['later'](cpu_mc=55000))
        v8 = {k: v for k, v in source.items() if k not in ('pcm', 'rate', 'text_timing')}
        v8['version'] = 8
        row = v8 | dict(version=14, orientation=GOOD)
        t.fixture(image)
        self.assertFalse(summary(folder)['capture_and_probes_ok'])
        for audio in (0, 1):
            t.fixture(image, row, audio=audio)
            info = summary(folder)
            self.assertIs(info['capture_and_probes_ok'], not audio)
            self.assertEqual(info['app']['orientation'], GOOD)
        for flags, payload in ((image, v8), (image, source), (t.image(), row)):
            t.fixture(flags, payload)
            with self.assertRaises(ValueError):
                summary(folder)
        for name in ('app_orientation', *APP['MODES'][:5], 'app', 'muted_adsp'):
            for bad in (False, 1):
                t.fixture(image | {name: bad}, row)
                with self.assertRaises(ValueError):
                    summary(folder)
        for name in ('app_pcm', 'app_rate', 'app_planar', 'app_resume', 'app_text_timing', 'frame', 'video'):
            t.fixture(image | {name: True}, row)
            with self.assertRaises(ValueError):
                summary(folder)
        data = t.fixture(image, row)
        data['probes']['app']['orientation']['max_error'] = True
        t.capture.save('live', data)
        with self.assertRaises(ValueError):
            summary(folder)
