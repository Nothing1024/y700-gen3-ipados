# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind synthetic v12 IDR counters to one explicit HEVC probe. No device or SDK."""
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / 'test_ipados27_av_idr_binding101.py'))
V12 = runpy.run_path(str(TESTS / 'test_ipados27_av_handoff_protocol109.py'))
FLAGS = (*OLD['FLAGS'], OLD['MODE'], '--av-handoff')
summarize = OLD['summarize']


def report(status='ok'):
    return V12['report'](status) | dict(cpu_mc=55000)


class HandoffBinding(unittest.TestCase):
    replay = OLD['IDRBinding'].replay

    @classmethod
    def setUpClass(cls):
        OLD['IDRBinding'].setUpClass()
        cls.gates = OLD['IDRBinding'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self):
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.gates.simulate(*FLAGS, kind='av')
        load.assert_called_once_with(hevc=True)
        self.assertEqual(args, dict(local=True, hd=True, hd_hevc=True, idr=True, handoff=True))
        self.assertEqual(self.live.enabled_probes(opts), ['av'])
        for obj in (meta, opts):
            self.assertIs(obj['av_handoff'], True)
            self.assertIs(obj['av_idr'], True)
            self.assertNotIn('av_delivery', obj)
        return meta, opts

    def test_only_explicit_selection_changes_the_existing_idr_job(self):
        meta, opts = self.simulate()
        before, old = OLD['IDRBinding'].simulate(self)
        self.assertNotIn('av_handoff', before)
        self.assertNotIn('av_handoff', old)
        self.assertEqual(meta, before | dict(av_handoff=True))
        self.assertEqual(opts, old | dict(av_handoff=True))
        self.assertEqual(self.gates.options(before | dict(av_handoff=False)), old)
        files = meta['addon_files']
        clip = 'wifi-bin/' + self.gate.HD_HEVC_NAME
        self.assertEqual([f for f in files if f.lower().endswith('.mp4')], [clip])
        for bad in ([f for f in files if f != clip], files + ['wifi-bin/other.MP4'],
                    [f for f in files if f != 'wifi-bin/tb321fu-av27']):
            with self.assertRaises(ValueError):
                self.gates.options(meta | dict(addon_files=bad))

    def test_strict_gates_apply_before_first_receipt(self):
        full = OLD['HD']['V8']['CLI']['BASE'] + ['--av-probe', *FLAGS]
        for key in ('--av-probe', *FLAGS[:-1], '--muted', '--live-only', '--live-telemetry'):
            self.gates.reject([k for k in full if k != key])
        for extra in ('--av-delivery', '--autoreset=90', '--no-iris', '--vt-sequence', '--vt-fixture',
                      '--app-probe', '--frame-probe', '--video-probe', '--extra-arg=vt-direct=2'):
            self.gates.reject(full + [extra])
        meta, _ = self.simulate()
        c, opts, summary = self.replay(None)
        self.assertIsNone(summary['av'])
        self.assertFalse(summary['capture_and_probes_ok'])
        settings = dict(av=True, av_local=True, av_hd=True, av_hd_hevc=True, av_idr=True, av_handoff=True, video=False)
        changes = [dict(av_handoff=v) for v in (0, 1, None, [], 'true')]
        changes += [dict(av_idr=v) for v in (False, 1)]
        changes += [dict(av_delivery=True), dict(av_hd_hevc=False), dict(av_local=False), dict(av_hd=False),
                    dict(vt_sequence=True), dict(swdecode_local_url=True)]
        for change in changes:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.gates.pack['stage_live_tools']([], None, **(settings | change))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | change)
                c.save('image', opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        live = meta['variants']['live']
        args = live['kernel_args']
        for key in ('audio=0', 'battery=1', 'adsp=2', 'autoreset=95', 'tb321fu-iris33=1'):
            live['kernel_args'] = args + ' ' + key
            with self.assertRaises(ValueError):
                self.gates.options(meta)

    def test_v11_v12_and_v10_cannot_be_substituted(self):
        _, opts = self.simulate()
        _, old = OLD['IDRBinding'].simulate(self)
        delivery = {k: v for k,v in old.items() if k != 'av_idr'} | dict(av_delivery=True)
        for status in ('ok', 'vt', 'timeout'):
            raw = V12['line'](report(status))
            source = Mock()
            source.recv.side_effect = [raw[:7], raw[7:], b'']
            parsed = self.live.parse_probe('av', self.live.read_probe(source, 'av'), opts)
            self.live.check_probe_mode('av', parsed, opts)
            c, _, _ = self.replay(parsed)
            for other in (old, delivery):
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('av', parsed, other)
                c.save('image', other)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
            with self.assertRaises(ValueError):
                self.replay(OLD['report'](status))
        with self.assertRaises(ValueError):
            self.replay(OLD['OLD']['V10']['packet'](status='timeout', cpu_mc=55000))

    def test_missing_counters_do_not_hide_reader_or_callback_failure(self):
        for status in ('reader', 'vt', 'ok', 'counters', 'thermal', 'snapshot', 'timeout', 'reader_exception'):
            receipt = report(status)
            _, _, result = self.replay(receipt)
            self.assertEqual(result['av']['results'], receipt['results'])
            self.assertEqual(result['av']['status'], status)
            self.assertIs(result['capture_and_probes_ok'], status == 'ok')
        failed = report('vt')
        failed['results'][0]['handoff'][0][0] = None
        _, _, result = self.replay(failed)
        self.assertEqual(result['av']['status'], 'vt')
        self.assertEqual(result['av']['results'][0]['vt']['callback'], -12911)
        self.assertFalse(result['capture_and_probes_ok'])
        for change in (dict(points=(45, 90)), dict(gate=dict(speedLimitPct=75)), dict(gate=dict(thermalSamples=320))):
            _, _, result = self.replay(report(), **change)
            self.assertFalse(result['av']['temperature_matches'])
            self.assertFalse(result['capture_and_probes_ok'])
        c, _, _ = self.replay(report())
        saved = json.loads((c.folder / 'live.json').read_bytes())
        saved['probes']['av']['results'][0]['handoff'][1][0][21] += 1
        c.save('live', saved)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_handoff_binary_requires_all_four_tokens_and_original_manifest(self):
        pair = OLD['COMPARE']['pair']
        binary, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + pair.HD_HEVC_NAME
        media = b'mock-hevc'
        meta, _ = self.simulate()
        opts = {k:v for k,v in meta.items() if k.startswith('av_') or k in ('muted_adsp', 'vt_sequence', 'vt_fixture')}
        pins = (pair.HD_HEVC_NAME.encode(), pair.sha(media).encode())
        old = (*pins, b'AVAssetReaderTrackOutput', b'_VTDecompressionSessionDecodeFrameWithOutputHandler',
               b'reader_us', b'vt_us', b'pixel_status', b'hardware_status')
        added = (b'handoff', b'counters', b'kern.tb321fu.vtraster27', b'kern.tb321fu.vtdelivery27')
        legacy = b''.join(k + b'\0' for k in old)
        code = legacy + b''.join(k + b'\0' for k in added)
        def check(program=code, file=media, mode=0o755, **delta):
            blob, data = OLD['COMPARE']['CompareTests'].addon_fixture({binary: mode}, **{binary: program, clip: file})
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'HD_HEVC_SHA', pair.sha(media))):
                return pair.addon(blob, opts | data | delta, None)
        check()
        check(legacy, av_handoff=False)
        for key in (*old, *added):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(code.replace(key + b'\0', key + b'x\0'))
        for bad in (dict(program=legacy), dict(av_handoff=False), dict(av_handoff=1), dict(av_idr=False),
                    dict(av_delivery=True), dict(mode=0o644), dict(file=b'other'), dict(program=code+b'delivery\0')):
            with self.assertRaises(ValueError):
                check(**bad)


if __name__ == '__main__':
    unittest.main()
