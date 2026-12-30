# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Stop at the end of CLI checks. Never create an image or access a device."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
BASE = '--muted --live-only --live-telemetry --autoreset 95 --extra-arg=tb-g2=2 --metal-lab=small'.split()
FRAME = ('--frame-probe --frame-progress --frame-deferred --frame-compact --frame-all '
         '--frame-profile --frame-pair --frame-poll --frame-notify').split()
APP = '--app-probe --app-suite --app-phases --app-mtu --app-text-steps --app-pcm'.split()


class Validated(Exception):
    pass


class MutedVariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, 'path', [str(SCRIPTS), *sys.path]):
            cls.module = runpy.run_path(str(SCRIPTS / 'pack-tb321fu-ipados27-gate2.py'))

    def validate(self, args, expected=''):
        err = StringIO()
        with (patch.object(sys, 'argv', ['pack', *BASE, *args]),
              patch.object(self.module['gate'], 'validate_extra', side_effect=Validated) as checked,
              redirect_stderr(err), self.assertRaises(SystemExit if expected else Validated) as stopped):
            self.module['main']()
        if expected:
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn(expected, err.getvalue())
            checked.assert_not_called()
        else:
            checked.assert_called_once_with(['tb-g2=2'], allow_audio=False)

    def test_separate_neon_control(self):
        neon = ['--frame-neon-pair']
        self.validate(FRAME + neon)
        self.validate(FRAME + ['--frame-color-pair'])
        self.validate(FRAME + ['--frame-full-res', '--frame-stripes', '--frame-single'])
        self.validate(FRAME[:-1] + neon, '--frame-neon-pair requires')
        for other in ('--frame-color-pair', '--frame-full-res', '--frame-stripes', '--frame-single'):
            with self.subTest(other=other):
                self.validate(FRAME + neon + [other], '--frame-neon-pair requires')

    def test_rate_only_after_pcm(self):
        rate = ['--app-rate']
        self.validate(APP)
        self.validate(APP + rate)
        self.validate(APP[:-1] + rate, '--app-rate requires --app-pcm')
        self.validate(FRAME + rate, '--app-rate requires --app-pcm')
        self.validate(APP + rate + FRAME, '--frame-probe requires')

    def test_per_stage_time_uses_complete_suite(self):
        timing = ['--app-text-timing']
        self.validate(APP + ['--app-rate'] + timing)
        self.validate(APP + timing, '--app-text-timing requires --app-rate')
        self.validate(FRAME + timing, '--app-text-timing requires --app-rate')
        self.validate(APP[:-1] + ['--app-rate'] + timing, '--app-rate requires --app-pcm')
        self.validate(APP + ['--app-rate'] + timing + FRAME, '--frame-probe requires')

    def test_two_row_color_comparison_only_for_single_pass(self):
        full = FRAME + ['--frame-full-res', '--frame-stripes', '--frame-single']
        pair = ['--frame-row-pair']
        self.validate(full + pair)
        self.validate(full[:-1] + pair, '--frame-row-pair requires')
        self.validate(FRAME + pair, '--frame-row-pair requires')
        self.validate(full + pair + ['--frame-neon-pair'], '--frame-neon-pair requires')
        self.validate(full + pair + ['--frame-color-pair'], '--frame-full-res requires')

    def test_scheduling_requires_vm(self):
        stats = '--sensor-stats --load-stats --kernel-time --startup-stats'.split()
        self.validate(stats + ['--host-vm'])
        self.validate(stats + ['--host-vm', '--host-sched', '--perf-probe'])
        self.validate(stats + ['--host-sched'], '--host-sched requires --host-vm')
        self.validate(['--host-vm', '--host-sched'], '--host-vm requires --startup-stats')

    def test_planar_input_is_a_single_pass(self):
        full = FRAME + ['--frame-full-res', '--frame-stripes', '--frame-single']
        gpu = ['--frame-yuv-gpu']
        self.validate(full + gpu)
        self.validate(full[:-1] + gpu, '--frame-yuv-gpu requires')
        self.validate(full + ['--frame-row-pair'] + gpu, '--frame-yuv-gpu requires')
        self.validate(FRAME + gpu, '--frame-yuv-gpu requires')
        self.validate(full + gpu + ['--perf-probe'], '--frame-probe requires')


if __name__ == '__main__':
    unittest.main()
