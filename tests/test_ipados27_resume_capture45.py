# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The app may only report stream resumption in v13, still using muted memory-only PCM."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

BASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_optional_modes43.py')))
AUDIO, MUTED, FRAME = (BASE[k] for k in ('AUDIO', 'MUTED', 'FRAME'))


class ResumeCapture(unittest.TestCase):
    def setUp(self):
        t = self.t = AUDIO['TimingCapture']()
        t.setUp()
        self.addCleanup(t.doCleanups)

    def test_image_and_wire_version(self):
        t = self.t
        old = t.image(app_planar=True)
        current = t.image(app_planar=True, app_resume=True)
        self.assertEqual(current, dict(old, app_resume=True))
        self.assertEqual(t.image(app_planar=True, app_resume=False), old)
        flags = {'app_planar': True, 'app_resume': True}
        for key in (*AUDIO['MODES'], 'app_planar'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                t.image(**(flags | {key: False}))
        for bad in (None, 0, 1, 'resume'):
            with self.assertRaises(ValueError):
                t.image(app_planar=True, app_resume=bad)
        check = AUDIO['CAPTURE']['live'].check_probe_mode
        for opts, version in ((t.image(), 11), (old, 12), (current, 13)):
            for candidate in range(1, 15):
                row = dict(t=45, version=candidate)
                if candidate == version:
                    check('app', row, opts)
                else:
                    with self.assertRaises(ValueError):
                        check('app', row, opts)

    def test_archive_match_and_partial(self):
        t = self.t
        folder = t.capture.folder
        opts = t.image(app_planar=True, app_resume=True)
        old = t.image(app_planar=True)
        base = dict(AUDIO['record'](late=AUDIO['OLD']['later'](cpu_mc=55000)),
                    version=12, planar=dict(status='ok', code=0, passes=2, blocks=12, checked=256, errors=0))
        summary = AUDIO['summarize']
        t.fixture(opts)
        self.assertFalse(summary(folder)['capture_and_probes_ok'])
        for partial in (0, 2, 110, 166):
            row = dict(base, version=13,
                       resume=dict(status='ok', code=0, passes=2, checked=882, errors=0, partial=partial))
            for audio in (0, 1):
                t.fixture(opts, row, audio=audio)
                result = summary(folder)
                self.assertEqual(result['app']['resume'], row['resume'])
                self.assertIs(result['capture_and_probes_ok'], not audio)
        for image, report in ((opts, base), (old, row)):
            t.fixture(image, report)
            with self.assertRaises(ValueError):
                summary(folder)
        for key in (*AUDIO['MODES'], 'app_planar', 'app_resume'):
            for bad in (1, False):
                t.fixture(dict(opts, **{key: bad}), row)
                with self.assertRaises(ValueError):
                    summary(folder)
        data = t.fixture(opts, row)
        data['probes']['app']['resume']['partial'] = 165
        t.capture.save('live', data)
        with self.assertRaises(ValueError):
            summary(folder)

    def test_cli_and_build(self):
        args = MUTED['APP'] + ['--app-rate', '--app-text-timing', '--app-planar']
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        cli.validate(args + ['--app-resume'])
        cli.validate(args[:-1] + ['--app-resume'], '--app-resume requires --app-planar')
        opts = dict.fromkeys(('app', *AUDIO['MODES'][1:], 'app_planar'), True)
        stage = cli.module['stage_live_tools']
        for update in ({'app_resume': 1}, {'video': True}, {'frame': True},
                       *({key: False} for key in opts), *({key: 1} for key in opts)):
            with self.assertRaises(ValueError):
                stage([], None, **(opts | dict(app_resume=True, video=False) | update))
        for selected in (False, True):
            class Built(Exception):
                pass
            build = Mock(side_effect=Built)
            modules = {
                'scripts': dict(verified_cdhash=Mock()),
                'tb321fu-telemetry27': dict(build=lambda path: dict(binary=path/'reader')),
                'tb321fu-app27': dict(build=build),
            }
            loader = Mock(run_path=lambda f: modules[Path(f).parent.name])
            with patch.dict(stage.__globals__, runpy=loader), self.assertRaises(Built):
                stage([], None, video=False, **opts, app_resume=selected)
            expected = dict(suite=True, phases=True, mtu=True, text_steps=True, pcm=True, rate=True,
                            text_timing=True, planar=True)
            if selected:
                expected['resume'] = True
            self.assertEqual(build.call_args.kwargs, expected)
