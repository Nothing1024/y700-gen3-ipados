# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate measured HEIC pixels against the two possible initial values."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


V17 = runpy.run_path(str(Path(__file__).with_name("test_ipados27_image_pair69.py")))
V16, APP, MUTED, FRAME = (V17[k] for k in ('V16', 'APP', 'MUTED', 'FRAME'))
parse, line, image = (V17[k] for k in ('parse', 'line', 'image'))
FLAGS = dict(V17['FLAGS'], app_image_eager=True)
TOOL = dict(V17['TOOL'], image_eager=True)
ZERO = dict(create_us=0, fill_rgb=0, fill_alpha=0, fill_rgba=0)


def record(**extra):
    row = V17['record'](version=18)
    row['heic'].update(ZERO | dict(create_us=120000) | extra)
    return row


def failed(stage, **kw):
    item = image(stage) | ZERO | kw
    return V17['failed']('heic', item) | dict(version=18)


def all_bad(**kw):
    fields = dict(checked=8192, changed=8192, errors=8192, alpha_errors=8192,
                  peak_rgb=157, create_us=1001, elapsed_us=232886)
    return failed('pixels', **(fields | kw))


class Eager(unittest.TestCase):
    def valid(self, row):
        self.assertEqual(parse(line(row)), row)

    def invalid(self, row):
        with self.assertRaises(ValueError):
            parse(line(row))

    def test_strict_version_and_creation(self):
        self.valid(record())
        self.valid(record(create_us=1))
        self.valid(record(create_us=250000))
        self.invalid(record() | {'version': 17})
        self.invalid(V17['record'](version=18))
        self.invalid(record() | {'webp': V17['record']()['webp'] | ZERO})
        for k in ZERO:
            row = record()
            del row['heic'][k]
            self.invalid(row)
            for bad in (-1, True, None, 0., [], {}, 8193 if k!='create_us' else 250001):
                self.invalid(record(**{k: bad}))
        self.invalid(record(create_us=0))
        self.invalid(record(fill_alpha=1))
        for stage in ('budget', 'source', 'type', 'count'):
            fields = dict(elapsed_us=0 if stage=='budget' else 1)
            self.valid(failed(stage, **fields))
            self.invalid(failed(stage, **fields, create_us=1))
        for stage in ('decode', 'layout', 'memory', 'context', 'render', 'guard'):
            self.valid(failed(stage, elapsed_us=2, create_us=1))
            for bad in (0, 3):
                self.invalid(failed(stage, elapsed_us=2, create_us=bad))
            self.invalid(failed(stage, elapsed_us=2, create_us=1, fill_alpha=1))
        row=V17['failed']('webp', image('budget')) | dict(version=18)
        row['heic'].update(ZERO)
        self.valid(row)
        row['heic']['fill_rgb']=1
        self.invalid(row)

    def test_bounds_from_tiles(self):
        tiles = ((48,32,8), (212,196,173), (80,64,40), (240,224,201),
                 (151,135,111), (60,44,20), (182,166,142), (114,98,75))
        peaks = sorted(max(abs(x-fill) for x in tile) for tile in tiles for fill in (0x5a,0xa5))
        for i, peak in enumerate(peaks):
            for count in (512*i+1, 512*(i+1)):
                fields = dict(fill_rgb=count, fill_alpha=8192, fill_rgba=count)
                self.valid(all_bad(**fields, peak_rgb=peak))
                self.invalid(all_bad(**fields, peak_rgb=peak-1))
        self.invalid(all_bad(fill_rgb=8192, peak_rgb=158))
        self.invalid(all_bad(fill_rgb=1, fill_alpha=8192))
        self.invalid(all_bad(fill_rgb=4, fill_alpha=4, fill_rgba=5))
        self.invalid(all_bad(fill_alpha=1, alpha_errors=0))
        for k in (0,4096,8192):
            self.valid(all_bad(fill_rgb=k, fill_alpha=k, fill_rgba=k))

    def test_dependencies(self):
        cli = MUTED['MutedVariants']()
        harness = FRAME['pack']['LOCAL']['HARNESS']['PrefetchPack']
        harness.setUpClass()
        cli.module = harness.pack
        opts = dict(video=False, app=True, **{'app_' + k: v for k, v in TOOL.items()})
        args = MUTED['APP'][:-1] + ['--app-orientation', '--app-early-repeat', '--app-power-state',
                                    '--app-image-pair', '--app-image-eager']
        cli.validate(args)
        cli.validate(args[:-2] + args[-1:], '--app-image-eager requires')
        stage = cli.module['stage_live_tools']
        for bad in ([dict(app_image_eager=v) for v in (1, 0, None, 'yes')] +
                    [{k:False} for k in opts if k not in ('video','app_image_eager')]):
            with self.assertRaises(ValueError):
                stage([],None,**(opts | bad))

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

    def test_binding(self):
        t = APP['TimingCapture']()
        t.setUp()
        self.addCleanup(t.doCleanups)
        opts, old = t.image(**FLAGS), t.image(**V17['FLAGS'])
        self.assertEqual(opts, old | dict(app_image_eager=True))
        for bad in ([dict(app_image_eager=v) for v in (0, 1, [], None, 'true')] +
                    [{k: False} for k in ('app_image_pair', 'app_power_state', 'app_early_repeat',
                                          'app_orientation', 'app_mtu', 'app_text_steps', 'muted_adsp')]):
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
        self.assertTrue(replay(old, V17['record']())['capture_and_probes_ok'])
        for options, row in ((old, record()), (opts, V17['record']()), (opts | {'app_image_eager': 1}, record())):
            with self.assertRaises(ValueError):
                replay(options, row)
        self.assertFalse(replay(opts, record(), cpu=79999)['capture_and_probes_ok'])
        for row in (failed('budget'), all_bad(), failed('decode',elapsed_us=50,create_us=40)):
            self.assertFalse(replay(opts, row)['capture_and_probes_ok'])

