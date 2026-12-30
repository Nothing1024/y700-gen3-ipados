# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v17 fixed ImageIO samples, synthetic wire and capture tests only."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch


V16 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_power_state56.py')))
V14, APP, MUTED, FRAME = (V16[k] for k in ('V14', 'APP', 'MUTED', 'FRAME'))
parse, line = V14['parse'], V14['line']
FLAGS = dict(V16['FLAGS'], app_image_pair=True)
TOOL = dict(V16['TOOL'], image_pair=True)


def image(stage='ok', **kw):
    return dict(stage=stage, checked=0, changed=0, errors=0, peak_rgb=0, alpha_errors=0,
                elapsed_us=0, late=stage == 'budget') | kw


def record(**kw):
    return V16['record'](version=17,
                         webp=image(checked=512, elapsed_us=100000),
                         heic=image(checked=8192, elapsed_us=250000, changed=6144, peak_rgb=1)) | kw


def failed(name, item):
    row = record(status=name, ok=False, power_state=[None]*5)
    row[name] = item
    if name == 'webp':
        row['heic'] = image('skipped')
    return row


class ImagePair(unittest.TestCase):
    def valid(self, row):
        self.assertEqual(parse(line(row)), row)

    def invalid(self, row):
        with self.assertRaises(ValueError):
            parse(line(row))

    def test_versions_and_order(self):
        self.valid(record())
        self.valid(record(power_state=[None]*5, late=None, ok=False, status='repeat'))
        for row in (record(version=16), V16['record'](version=17), record(late=None),
                    record(webp=image('skipped')), record(heic=image('skipped')),
                    failed('webp', image('budget')) | {'heic': record()['heic']},
                    failed('heic', image('budget')) | {'power_state': record()['power_state']},
                    failed('webp', image('budget')) | {'status': 'heic'}):
            self.invalid(row)
        skip = failed('orientation', dict(status='budget', mask=0, checked=0, errors=0, max_error=0))
        self.invalid(skip)
        skip.update(webp=image('skipped'), heic=image('skipped'))
        self.valid(skip)
        self.invalid(skip | {'webp': image('budget')})
        raw = line(record())
        self.assertIn(b'"webp"', raw)
        with self.assertRaises(ValueError):
            parse(raw.replace(b'"webp"', b'"webp":{},"webp"', 1))

    def test_job_stages_and_deadline(self):
        for fmt, size, cap in (('webp', 512, 100000), ('heic', 8192, 250000)):
            self.valid(failed(fmt, image('budget')))
            self.valid(failed(fmt, image('budget')) | {'late': None})
            for bad in (image('budget', late=False), image('budget', elapsed_us=1),
                        image('finish', elapsed_us=cap+1), image('skipped'),
                        image('pixels', checked=size, elapsed_us=1)):
                self.invalid(failed(fmt, bad))
            for step in ('source', 'type', 'count', 'decode', 'layout', 'memory',
                         'context', 'render', 'guard'):
                self.valid(failed(fmt, image(step, elapsed_us=1)))
                if step != 'guard':
                    self.invalid(failed(fmt, image(step, checked=size, elapsed_us=1)))
            self.valid(failed(fmt, image('guard', checked=size, elapsed_us=cap)))
            for stage in ('guard', 'pixels'):
                err = image(stage, checked=size, changed=1, errors=1, alpha_errors=1, elapsed_us=cap)
                self.valid(failed(fmt, err))
                self.invalid(failed(fmt, err | {'errors': 0}))
                self.invalid(failed(fmt, err | {'alpha_errors': 0}))
            good = image(checked=size, elapsed_us=cap)
            self.valid(record(**{fmt: good}))
            for k in good:
                for v in (None, {}, [], 1., 0 if k == 'late' else True):
                    self.invalid(record(**{fmt: good | {k: v}}))
                self.invalid(record(**{fmt: {j: v for j, v in good.items() if j != k}}))
            for change in (dict(extra=True), dict(checked=size-1), dict(late=True),
                           dict(elapsed_us=0), dict(elapsed_us=cap+1), dict(peak_rgb=1),
                           dict(changed=1), dict(changed=size+1), dict(peak_rgb=256),
                           dict(changed=-1), dict(errors=1), dict(alpha_errors=1)):
                self.invalid(record(**{fmt: good | change}))

    def test_rgb_and_alpha(self):
        for fmt, size in (('webp', 512), ('heic', 8192)):
            for gap in (1, 2, 255):
                bad = image('pixels', checked=size, peak_rgb=gap, changed=1, errors=1, elapsed_us=4)
                if fmt == 'webp' or gap > 1:
                    self.valid(failed(fmt, bad))
                else:
                    self.invalid(failed(fmt, bad))
                self.valid(failed(fmt, bad | {'alpha_errors': 1}))
                self.invalid(failed(fmt, bad | {'changed': 0}))
                if fmt == 'webp':
                    self.invalid(failed(fmt, bad | {'changed': 2}))
                self.invalid(failed(fmt, bad | {'changed': size+1}))
            self.invalid(record(**{fmt: image(checked=size, peak_rgb=2, changed=1, elapsed_us=1)}))
        self.invalid(record(webp=image(checked=512, changed=1, peak_rgb=1, elapsed_us=1)))

    def test_dependency(self):
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        args = MUTED['APP'][:-1] + ['--app-orientation', '--app-early-repeat', '--app-power-state']
        cli.validate(args + ['--app-image-pair'])
        cli.validate(args[:-1] + ['--app-image-pair'], '--app-image-pair requires')
        stage = cli.module['stage_live_tools']
        opts = dict(video=False, app=True, **{'app_' + k: v for k, v in TOOL.items()})
        for bad in ([{'app_image_pair': v} for v in (1, 0, None, 'yes')] +
                    [{k: False} for k in opts if k not in ('video', 'app_image_pair')]):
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

    def test_build(self):
        build, mock = V14['BUILD']['build'], Mock()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(build.__globals__, build_executable=mock):
            out = build(tmp, **TOOL)
            mock.assert_called_once_with(out, **TOOL)
            for bad in ([{k: False} for k in V16['TOOL']] +
                        [dict(image_pair=v) for v in (None, 0, 1, 'yes')]):
                with self.assertRaises(ValueError):
                    build(tmp, **(TOOL | bad))

    def test_binding(self):
        t = APP['TimingCapture']()
        t.setUp()
        self.addCleanup(t.doCleanups)
        opts, old = t.image(**FLAGS), t.image(**V16['FLAGS'])
        self.assertEqual(opts, old | dict(app_image_pair=True))
        for bad in ([{'app_image_pair': v} for v in (1, 0, None, 'yes')] +
                    [{k: False} for k in ('app_power_state', 'app_early_repeat', 'app_orientation',
                                          'app_mtu', 'app_text_steps', 'muted_adsp')]):
            with self.assertRaises(ValueError):
                t.image(**(FLAGS | bad))

        def replay(settings, row, cpu=55000):
            data = t.fixture(settings, row)
            folder = t.capture.folder
            times = [40, 45, 50, 55] + V16['TIMES']
            data['snapshots'] = [s for s in data['snapshots'] if s['compact']['t'] not in times]
            for second in times:
                raw = V16['OLD']['RAW_SAMPLE'](second, cpu=cpu if second == 55 else 55000)
                (folder / f't{second:03}.bin').write_bytes(raw)
                data['snapshots'].append(APP['RAW']['DECODER']['decode_live'](raw))
            data['snapshots'].sort(key=lambda s: s['compact']['t'])
            t.capture.save('live', data)
            return APP['summarize'](folder)

        self.assertTrue(replay(opts, record())['capture_and_probes_ok'])
        self.assertTrue(replay(old, V16['record']())['capture_and_probes_ok'])
        for options, row in ((old, record()), (opts, V16['record']()),
                             (opts | {'app_image_pair': 1}, record())):
            with self.assertRaises(ValueError):
                replay(options, row)
        self.assertFalse(replay(opts, record(), cpu=79999)['capture_and_probes_ok'])
        for fmt in ('webp', 'heic'):
            self.assertFalse(replay(opts, failed(fmt, image('budget')))['capture_and_probes_ok'])

