# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Sidecar and timed-report agreement for isolated CV and dual frame checks."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_live as live

MODES = ('frame_progress', 'frame_deferred', 'frame_compact', 'frame_all', 'frame_profile', 'frame_pair',
         'frame_poll', 'frame_notify', 'frame_color_pair')


class CaptureModes(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.image = Path(td.name) / 'check_live.img'

    def read(self, kind, *, extra='', **updates):
        args = 'autoreset=95 tb-g2=2 tb-live=1 tb-fb=3 adsp=2 battery=1 audio=0'
        data = dict(kernel_sha256='a'*64, audio_workers_disabled=True, muted_adsp=True,
                    metal_lab='small', metal_executable_sha256='b'*64,
                    variants=dict(live=dict(kernel_args=args + extra)),
                    addon_files=[f'wifi-bin/tb321fu-{k}27' for k in ('telemetry', kind)])
        data.update(updates)
        self.image.with_name('check_report.json').write_text(json.dumps(data))
        with mock.patch.object(live, 'verify_live_image', return_value='c'*64):
            return live.config(self.image)

    def test_cv_pairing(self):
        self.assertNotIn('cv_surface', self.read('cv'))
        self.assertTrue(self.read('cv', extra=' tb-sf=1', cv_surface=True)['cv_surface'])
        for changes in (dict(cv_surface=True), dict(extra=' tb-sf=1'), dict(cv_surface=0),
                        dict(extra=' tb-sf=1', cv_surface=True, muted_adsp=False),
                        dict(extra=' tb-sf=1', cv_surface=True, addon_files=[
                            f'wifi-bin/tb321fu-{k}27' for k in ('telemetry', 'cv', 'app')])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read('cv', **changes)

    def test_conservative_clock_cap(self):
        self.assertNotIn('cap2500',self.read('cv'))
        old = self.read('cv',extra=' tb321fu-cpufreq-cap=2700')
        self.assertTrue(old['cap2700'])
        self.assertNotIn('cap2500',old)
        lower = self.read('cv',extra=' tb321fu-cpufreq-cap=2500')
        self.assertTrue(lower['cap2500'])
        self.assertFalse(lower['cap2700'])

    def test_frame_selection(self):
        for v in range(1, len(MODES) + 2):
            opts = self.read('frame', frame_probe=True, **dict.fromkeys(MODES[:v-1], True))
            for report in range(1, len(MODES) + 2):
                args = ('frame', dict(t=45, version=report), opts)
                if report == v:
                    live.check_probe_mode(*args)
                else:
                    with self.subTest(mode=v, report=report), self.assertRaises(ValueError):
                        live.check_probe_mode(*args)
        full = dict(frame_probe=True, **dict.fromkeys(MODES, True))
        for key in (*MODES, 'frame_probe', 'muted_adsp', 'audio_workers_disabled'):
            for value in (False, 1):
                if key == MODES[-1] and value is False:
                    continue
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.read('frame', **{**full, key: value})

    def test_original_size_uses_v9_without_color_timing(self):
        flags = dict(frame_probe=True, frame_full_res=True, **dict.fromkeys(MODES[:-1], True))
        chosen = self.read('frame', **flags)
        self.assertTrue(chosen['frame_full_res'])
        sample = dict(t=45, version=11)
        live.check_probe_mode('frame', sample, chosen)
        for old in range(1,11):
            with self.subTest(old=old), self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=old), chosen)
            legacy = self.read('frame', frame_probe=True, **dict.fromkeys(MODES[:old-1], True))
            with self.subTest(old=old), self.assertRaises(ValueError):
                live.check_probe_mode('frame', sample, legacy)
        for changes in (dict(frame_full_res=1), dict(frame_color_pair=True),
                        *({k: False} for k in MODES[:-1])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read('frame', **dict(flags, **changes))

    def test_stripes_require_original_size_and_v12(self):
        base = dict(frame_probe=True, frame_full_res=True, **dict.fromkeys(MODES[:-1], True))
        flags = dict(base, frame_stripes=True)
        chosen = self.read('frame', **flags)
        self.assertTrue(chosen['frame_stripes'] and chosen['frame_full_res'])
        live.check_probe_mode('frame', dict(t=45, version=12), chosen)
        for old in range(1, 12):
            with self.subTest(old=old), self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=old), chosen)
        with self.assertRaises(ValueError):
            live.check_probe_mode('frame', dict(t=45, version=12), self.read('frame', **base))
        for changes in (dict(frame_stripes=1), dict(frame_color_pair=True),
                        *({k: False} for k in base)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read('frame', **dict(flags, **changes))

    def test_one_pass_requires_full_size_stripes_and_v13(self):
        base = dict(frame_probe=True, frame_full_res=True, frame_stripes=True, **dict.fromkeys(MODES[:-1], True))
        flags = dict(base, frame_single=True)
        chosen = self.read('frame', **flags)
        self.assertTrue(chosen['frame_single'] and chosen['frame_stripes'] and chosen['frame_full_res'])
        live.check_probe_mode('frame', dict(t=45, version=13), chosen)
        for old in range(1,13):
            with self.subTest(old=old), self.assertRaises(ValueError):
                live.check_probe_mode('frame', dict(t=45, version=old), chosen)
        with self.assertRaises(ValueError):
            live.check_probe_mode('frame', dict(t=45, version=13), self.read('frame', **base))
        for changes in (dict(frame_single=1), dict(frame_color_pair=True),
                        *({k: False} for k in base)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read('frame', **dict(flags, **changes))

    def test_mtu_selection(self):
        flags = dict(app_media=True, app_suite=True, app_phases=True, app_mtu=True, app_text_steps=True, app_pcm=True)
        self.assertTrue(self.read('app', **flags)['app_pcm'])
        for key in flags:
            for value in (False, 1):
                if key == 'app_pcm' and value is False:
                    continue
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.read('app', **{**flags, key: value})

    def test_rate_requires_pcm_and_all_previous_modes(self):
        flags = dict(app_media=True, app_suite=True, app_phases=True, app_mtu=True, app_text_steps=True, app_pcm=True)
        self.assertNotIn('app_rate', self.read('app', **flags))
        self.assertTrue(self.read('app', **flags, app_rate=True)['app_rate'])
        full = self.read('app', **flags, app_rate=True)
        for key in (*flags, 'app_rate'):
            with self.subTest(field=key), self.assertRaises(ValueError):
                live.check_probe_mode('app', dict(t=45, version=10), full | {key: 1})
        for changes in (*({k: False} for k in flags), *(dict(app_rate=x) for x in (0, 1, None, 'yes'))):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read('app', **(flags | dict(app_rate=True) | changes))

    def test_changed_bitmap_stays_in_android(self):
        root = self.image.parent
        prior = root / 'after.json'
        meta = dict(ok=True, build='24A446', sda17_header_matches_backup=True,
                    data=dict(generation=1, first_block_in_sda18=1, pages=100, present_pages=8,
                              bitmap_sha256='a'*64, seed_identity_sha256='b'*64))
        prior.write_text(json.dumps(meta))
        new = copy.deepcopy(meta)
        new['data']['bitmap_sha256'] = 'd'*64
        with (mock.patch.object(live, 'config', return_value={}),
              mock.patch.object(live.shutil, 'which', return_value='mock'),
              mock.patch.object(live, 'records', return_value=[{}]),
              mock.patch.object(live.usb, 'serial', return_value=live.usb.SERIAL),
              mock.patch.object(live.usb, 'Route'),
              mock.patch.object(live, 'check_data', return_value=new),
              mock.patch.object(live, 'pmsg') as log,
              mock.patch.object(live, 'enter_bootloader') as switch,
              mock.patch('builtins.print')):
            with self.assertRaisesRegex(ValueError, 'staying in Android'):
                live.trial(live.usb.SERIAL, self.image, root/'trial', boot=True, previous=prior)
            log.assert_not_called()
            switch.assert_not_called()
