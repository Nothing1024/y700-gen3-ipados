# SPDX-License-Identifier: BSD-2-Clause-Patent
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tb321fu_ipados27_gate2 as gate


class Gate2Tests(unittest.TestCase):
    def setUp(self):
        config = tomllib.loads((ROOT / 'board.toml').read_text())
        self.os = config['os_overrides']['ipados-27.0.1-24A446']
        self.base = self.os['payload']['kernel_args']
        self.features = gate.feature_args(wifi=True, bluetooth=True, iris=True)

    def test_isolate_default_on_drivers(self):
        off = gate.feature_args(wifi=False, bluetooth=False, iris=False)
        for flag in ('wifi=0', 'bluetooth=0', 'tb321fu-iris33=0', 'vt-paravirt=0'):
            self.assertIn(flag, off)
        for flag in ('wifi=1', 'wifi-hw-csum=0', 'bluetooth=1', 'tb321fu-iris33=1', 'vt-paravirt=1'):
            self.assertIn(flag, self.features)
        for group in (off, self.features):
            for init in (True, False):
                args = self.base + group + ['-v'] + (['data-reset=1'] if init else [])
                gate.validate_args(' '.join(args), init=init, features=group)

    def test_no_unsafe_extra_or_effective_args(self):
        for arg in ('data-reset=1', 'data-reset=2', 'adsp=2', 'audio=1', 'audio-pa=1',
                    'serial=3', 'wifi=0', 'log-reserve=0', 'data-persist=1', 'autoreset=0',
                    'touch-split=0', '-v audio=1', 'nt01-auto-swipe=1', 'ramoops=0x0', 'tb321fu-wdt-pet=0'):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                gate.validate_extra([arg])
            with self.subTest(effective=arg), self.assertRaises(ValueError):
                gate.validate_args(' '.join(self.base + self.features + [arg]),
                                   init=False, features=self.features)
        gate.validate_extra(['-v', 'tb-g2=1'])
        with self.assertRaises(ValueError):
            gate.validate_args(' '.join(self.base + self.features), init=True, features=self.features)

    def test_timer_and_reserved_ram(self):
        args = ' '.join([a for a in self.base if not a.startswith('autoreset=')] + self.features)
        gate.validate_args(args + ' autoreset=0', init=False, features=self.features)
        for suffix in ('autoreset=4294967296', 'autoreset=0175', 'autoreset=0 tb-g2=1', 'autoreset=175 tb-g2=2'):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                gate.validate_args(args + ' ' + suffix, init=False, features=self.features)
        for key in ('ramoops=', 'tb321fu-wdt-pet='):
            reduced = ' '.join(a for a in args.split() if not a.startswith(key))
            with self.assertRaises(ValueError):
                gate.validate_args(reduced + ' autoreset=175', init=False, features=self.features)

    def test_dedicated_digitizer(self):
        self.assertIn('touch-split=1', self.base)
        self.assertIn('touch-hid=1', self.base)
        self.assertIn('nt01-auto-swipe=0', self.base)

    def test_display_profiles(self):
        common = list(self.features)
        self.assertEqual(gate.live_extras(common), common + ["tb-fb=3"])
        self.assertEqual(common, self.features)
        self.assertEqual(gate.live_extras(common + ["tb-g2=1"]), common + ["tb-g2=1"])
        for mode in range(4):
            args = [f"tb-fb={mode}"]
            self.assertEqual(gate.live_extras(args), args)
            gate.validate_extra(args)
        for invalid in (["tb-fb"], ["tb-fb=01"], ["tb-fb=4"], ["tb-fb=3","tb-fb=1"]):
            with self.assertRaises(ValueError):
                gate.validate_extra(invalid)
        live = [x for x in self.base if not x.startswith("autoreset=")] + common
        gate.validate_extra(["tb-rp=0"])
        gate.validate_extra(["tb-rp=1"])
        for invalid_rp in (["tb-rp"], ["tb-rp=2"], ["tb-rp=0", "tb-rp=1"]):
            with self.assertRaises(ValueError):
                gate.validate_extra(invalid_rp)
        gate.validate_args(" ".join(live + ["autoreset=0","tb-fb=3"]), init=False, features=common)
        gate.validate_args(" ".join(live + ["autoreset=0","tb-fb=3","tb-rp=1"]), init=False, features=common)
        for suffix in ("autoreset=0 tb-fb=2", "autoreset=90 tb-fb=2", "autoreset=0 tb-fb=4",
                       "autoreset=0 tb-fb=1 tb-rp=1", "autoreset=90 tb-fb=3 tb-rp=1"):
            with self.assertRaises(ValueError):
                gate.validate_args(" ".join(live) + " " + suffix, init=False, features=common)

    def test_daily_measurement_only_on_timed_direct_live(self):
        base = [arg for arg in self.base if not arg.startswith("autoreset=")] + self.features
        self.assertEqual(gate.live_extras(["tb-g2=2"]), ["tb-g2=2", "tb-fb=3"])
        for seconds in (20, 105, 135, 180):
            line = " ".join(base + [f"autoreset={seconds}", "tb-g2=2", "tb-fb=3"])
            gate.validate_args(line, init=False, features=self.features)
            gate.validate_args(line + " tb-rp=1", init=False, features=self.features)
            for changed in (line.replace("tb-g2=2", "tb-g2=1") + " tb-rp=1",
                            line.replace("tb-g2=2", "") + " tb-rp=1", line + " tb-rp=2"):
                with self.assertRaises(ValueError):
                    gate.validate_args(changed, init=False, features=self.features)
            for suffix, init in ((" tb-ws=1", False), (" data-reset=1", True)):
                with self.assertRaises(ValueError):
                    gate.validate_args(line + suffix, init=init, features=self.features)
        for suffix in ("autoreset=0 tb-fb=3", "autoreset=105", "autoreset=90 tb-fb=2",
                       "autoreset=15 tb-fb=3", "autoreset=181 tb-fb=3", "autoreset=99 tb-fb=3"):
            with self.assertRaises(ValueError):
                gate.validate_args(" ".join(base + ["tb-g2=2", suffix]), init=False, features=self.features)

    def test_optional_wifi_probe(self):
        enabled = ' '.join(self.base + self.features)
        gate.validate_args(enabled + ' tb-g2=1 tb-ws=1', init=False, features=self.features)
        for suffix in ('tb-ws=1', 'tb-g2=1 tb-ws=2'):
            with self.assertRaises(ValueError):
                gate.validate_args(enabled + ' ' + suffix, init=False, features=self.features)
        disabled = gate.feature_args(wifi=False, bluetooth=False, iris=False)
        with self.assertRaises(ValueError):
            gate.validate_args(' '.join(self.base + disabled + ['tb-g2=1', 'tb-ws=1']),
                               init=False, features=disabled)

    def live_fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        image = Path(temp.name) / 'tb321fu_ipados27_test_live.img'
        sidecar = image.with_name('tb321fu_ipados27_test_report.json')
        data = b'ANDROID!' + bytes(1024)
        image.write_bytes(data)
        args = ' '.join(self.base + self.features)
        live = dict(image=str(image), image_bytes=len(data), image_sha256=hashlib.sha256(data).hexdigest(),
                    kernel_args=args, kernel_args_len=len(args))
        report = dict(tag='test', os='ipados-27.0.1-24A446', partition='sda18 (ipados)',
                      audio_workers_disabled=True, features=self.features, variants={'live': live})
        sidecar.write_text(json.dumps(report))
        return image, sidecar, report

    def test_unattended_mute_is_independent_of_adsp(self):
        from tb321fu_ipados27_live import config
        image, sidecar, report = self.live_fixture()
        report.update(kernel_sha256="f"*64, addon_files=["wifi-bin/tb321fu-telemetry27"])
        base = [a for a in self.base if not a.startswith("autoreset=")]
        for adsp, audio, declared, muted, allowed in (
            (2, 0, True, True, True), (0, 0, True, False, True),
            (2, 1, False, False, False), (2, 1, True, True, False),
            (2, 0, False, True, False), (2, 0, True, 1, False),
            (2, 0, True, False, False), (0, 0, True, True, False),
        ):
            features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=adsp,
                                         battery=int(bool(adsp)), audio=audio)
            args = " ".join(base + features + ["autoreset=95", "tb-fb=3", "tb-g2=2", "tb-live=1"])
            report["variants"]["live"].update(kernel_args=args, kernel_args_len=len(args))
            report.update(audio_workers_disabled=declared, muted_adsp=muted, features=features)
            sidecar.write_text(json.dumps(report))
            if allowed:
                self.assertIs(config(image)["muted_adsp"], muted)
            else:
                with self.assertRaises(ValueError):
                    config(image)

    def test_live_report_bound_to_file(self):
        image, sidecar, report = self.live_fixture()
        self.assertEqual(gate.verify_live_image(image), report['variants']['live']['image_sha256'])
        image.write_bytes(image.read_bytes()[:-1] + b'X')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            gate.verify_live_image(image)
        sidecar.unlink()
        with self.assertRaises(FileNotFoundError):
            gate.verify_live_image(image)

    def test_wrong_or_unsafe_report(self):
        image, sidecar, report = self.live_fixture()
        for field, value in [('audio_workers_disabled', None), ('audio_workers_disabled', 1),
                             ('tag', 'old'), ('os', 'other'), ('partition', 'sda17 (macOS)'),
                             ('features', None), ('features', self.features + ['data-persist=0']),
                             ('variants', {'initdata': report['variants']['live']})]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                sidecar.write_text(json.dumps({**report, field: value}))
                gate.verify_live_image(image)
        live = report['variants']['live']
        original = live['kernel_args']
        timer = next(arg for arg in self.base if arg.startswith('autoreset='))
        for args in [original + ' ' + arg for arg in ('data-reset=0', 'data-reset=1', 'audio=1',
                                                       'adsp=2', 'touch-native=1', 'tb321fu-capture-sec=5')] + [
                original.replace('wifi=1', 'wifi=0'), original.replace('ramoops_reset=1', ''),
                original.replace(timer, 'autoreset=-1')]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                live.update(kernel_args=args, kernel_args_len=len(args))
                sidecar.write_text(json.dumps(report))
                gate.verify_live_image(image)

    def test_wrapper_rejects_before_device_discovery(self):
        image, sidecar, _ = self.live_fixture()
        mock = image.parent / 'fastboot'
        mock.write_text('#!/bin/sh\necho "$@" > "$0.calls"\n')
        mock.chmod(0o700)
        env = {**os.environ, 'PATH': str(mock.parent) + os.pathsep + os.environ['PATH']}
        cmd = ['bash', str(ROOT / 'scripts' / 'boot-tb321fu-ipados27.sh'), '--dry-run', '--image', str(image)]
        result = subprocess.run(cmd, env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--serial', result.stderr)
        with_serial = cmd + ['--serial', 'TEST001']
        sidecar_text = sidecar.read_text()
        sidecar_unlink = sidecar.unlink
        sidecar_unlink()
        result = subprocess.run(with_serial, env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(mock.with_suffix('.calls').exists())
        sidecar.write_text(sidecar_text)
        result = subprocess.run(with_serial, env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(mock.with_suffix('.calls').read_text().strip(), '-s TEST001 devices')

    def test_full_profile_adsp_battery_audio_and_dp_altmode(self):
        # 1. Quiet profile (allow_audio=False, default) rejects adsp, battery, audio, audio-vol
        #    while accepting dp-altmode=0|1.
        gate.validate_extra(['dp-altmode=0'])
        gate.validate_extra(['dp-altmode=1'])
        for bad_dp in (['dp-altmode'], ['dp-altmode=2'], ['dp-altmode=0', 'dp-altmode=1']):
            with self.subTest(bad_dp=bad_dp), self.assertRaises(ValueError):
                gate.validate_extra(bad_dp)
        for quiet_forbidden in ('adsp=2', 'battery=1', 'audio=1', 'audio-vol=50', 'battery-poll=1'):
            with self.subTest(quiet_extra=quiet_forbidden), self.assertRaises(ValueError):
                gate.validate_extra([quiet_forbidden], allow_audio=False)
            with self.subTest(quiet_args=quiet_forbidden), self.assertRaises(ValueError):
                gate.validate_args(' '.join(self.base + self.features + [quiet_forbidden]),
                                   init=False, features=self.features, allow_audio=False)

        # 2. Full profile (allow_audio=True): managed adsp/battery/audio flags cannot be passed via
        #    --extra-arg directly (must come from feature_args), while audio-vol=0..100 & dp-altmode=0|1 can.
        for managed in ('adsp=2', 'battery=1', 'audio=1', 'serial=3', 'log-reserve=1',
                        'audio-pa=1', 'adsp-fw=1', 'battery-fake=1'):
            with self.subTest(full_managed_extra=managed), self.assertRaises(ValueError):
                gate.validate_extra([managed], allow_audio=True)
        for vol in ('0', '50', '75', '100'):
            gate.validate_extra([f'audio-vol={vol}', 'dp-altmode=1'], allow_audio=True)
        for bad_vol in (['audio-vol'], ['audio-vol='], ['audio-vol=-1'], ['audio-vol=101'],
                        ['audio-vol=050'], ['audio-vol=50', 'audio-vol=60']):
            with self.subTest(bad_vol=bad_vol), self.assertRaises(ValueError):
                gate.validate_extra(bad_vol, allow_audio=True)

        # 3. Effective boot-arg validation for --full (adsp=2 battery=1 audio=1)
        full_features = gate.feature_args(wifi=True, bluetooth=True, iris=True,
                                          adsp=2, battery=1, audio=1)
        self.assertEqual(full_features[-3:], ['adsp=2', 'battery=1', 'audio=1'])
        base_no_timer = [a for a in self.base if not a.startswith('autoreset=')]
        full_live = base_no_timer + full_features + ['autoreset=0', 'tb-fb=3', 'tb-rp=1']
        gate.validate_args(' '.join(full_live), init=False, features=full_features, allow_audio=True)
        gate.validate_args(' '.join(full_live + ['audio-vol=65', 'dp-altmode=0']),
                           init=False, features=full_features, allow_audio=True)

        full_daily = base_no_timer + full_features + ['autoreset=95', 'tb-g2=2', 'tb-fb=3', 'tb-rp=1']
        gate.validate_args(' '.join(full_daily), init=False, features=full_features, allow_audio=True)

        # 4. Dependency invariants: battery=1 or audio=1 REQUIRES adsp=2; audio-vol requires audio=1.
        for bad_combo in (
            dict(adsp=0, battery=1, audio=0),
            dict(adsp=1, battery=1, audio=0),
            dict(adsp=0, battery=0, audio=1),
            dict(adsp=1, battery=0, audio=1),
            dict(adsp=1, battery=1, audio=1),
        ):
            bad_feat = gate.feature_args(wifi=True, bluetooth=True, iris=True, **bad_combo)
            with self.subTest(bad_combo=bad_combo), self.assertRaisesRegex(ValueError, 'adsp=2'):
                gate.validate_args(' '.join(base_no_timer + bad_feat + ['autoreset=95']),
                                   init=False, features=bad_feat, allow_audio=True)

        adsp_only = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1, audio=0)
        gate.validate_args(' '.join(base_no_timer + adsp_only + ['autoreset=95']),
                           init=False, features=adsp_only, allow_audio=True)
        with self.assertRaisesRegex(ValueError, 'audio-vol'):
            gate.validate_args(' '.join(base_no_timer + adsp_only + ['autoreset=95', 'audio-vol=50']),
                               init=False, features=adsp_only, allow_audio=True)

        # 5. verify_live_image report binding for --full (audio_workers_disabled=False) & strict bool check
        image, sidecar, report = self.live_fixture()
        full_args_str = ' '.join(full_live)
        report['audio_workers_disabled'] = False
        report['features'] = full_features
        report['variants']['live']['kernel_args'] = full_args_str
        report['variants']['live']['kernel_args_len'] = len(full_args_str)
        sidecar.write_text(json.dumps(report))
        self.assertEqual(gate.verify_live_image(image), report['variants']['live']['image_sha256'])

        # Strict type(disabled) is bool check: 0, 1, "false", "true", None must all be rejected!
        for non_bool in (0, 1, 'false', 'true', [], {}):
            with self.subTest(non_bool=non_bool), self.assertRaisesRegex(ValueError, 'audio shutdown declaration'):
                sidecar.write_text(json.dumps({**report, 'audio_workers_disabled': non_bool}))
                gate.verify_live_image(image)
        # Mismatch: audio_workers_disabled=True with adsp=2/battery=1/audio=1 in kernel_args -> rejected!
        sidecar.write_text(json.dumps({**report, 'audio_workers_disabled': True}))
        with self.assertRaises(ValueError):
            gate.verify_live_image(image)

    def test_packer_full_vs_quiet_cli_and_lpass_fw_staging_contract(self):
        import ast
        packer_path = ROOT / 'scripts/pack-tb321fu-ipados27-gate2.py'
        packer_txt = packer_path.read_text(encoding='utf-8')
        tree = ast.parse(packer_txt)

        # Verify LPASS_FW_STAGE constant points to .cache/tb321fu-lpass-fw-stage/firmware
        self.assertIn('LPASS_FW_STAGE = DEVICE / ".cache/tb321fu-lpass-fw-stage/firmware"', packer_txt)
        # Verify mutually exclusive --quiet / --full flags & LPASS firmware preflight check
        self.assertIn('"--quiet"', packer_txt)
        self.assertIn('"--full"', packer_txt)
        self.assertIn('("lpass/adsp.mbn", "lpass/adsp_dtb.mbn")', packer_txt)
        self.assertIn('Missing required LPASS firmware for --full', packer_txt)
        self.assertIn('add_dir_entries(entries, "firmware", LPASS_FW_STAGE)', packer_txt)
        self.assertIn('"audio_workers_disabled": not args.full', packer_txt)
        self.assertIn('adsp=2 if args.full or args.muted else 0', packer_txt)
        self.assertIn('battery=1 if args.full or args.muted else 0', packer_txt)
        self.assertIn('audio=1 if args.full else 0', packer_txt)
        self.assertIn('"--muted"', packer_txt)
        self.assertIn('"muted_adsp": args.muted', packer_txt)
        # Ensure AST parses cleanly and mutually_exclusive_group is used for --quiet/--full
        self.assertTrue(any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'add_mutually_exclusive_group'
            for n in ast.walk(tree)
        ))
