# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind synthetic v6 full-resolution first-frame colors to the exact software job."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / 'test_ipados27_sw_cores_capture95.py'))
V6 = runpy.run_path(str(TESTS / 'test_ipados27_sw_color104.py'))
with patch.object(sys, 'path', [str(TESTS), *sys.path]):
    COMPARE = runpy.run_path(str(TESTS / 'test_ipados27_compare25.py'))
sample, raw, summarize = V6['sample'], V6['raw'], OLD['summarize']
STEPS = (*OLD['OLD']['STEPS'], 'cost', 'cores', 'color')
FLAGS = (*OLD['FLAGS'], OLD['MODE'], '--swdecode-color')


class ColorBinding(unittest.TestCase):
    replay = OLD['CoreCapture'].replay

    @classmethod
    def setUpClass(cls):
        OLD['CoreCapture'].setUpClass()
        cls.gates = OLD['CoreCapture'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self):
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, report, opts = self.gates.simulate(*FLAGS, kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys(STEPS, True))
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        for obj in (report, opts):
            self.assertIs(obj['swdecode_color'], True)
            self.assertIs(obj['swdecode_cores'], True)
        return report, opts

    def test_no_change_to_existing_decoder_or_files(self):
        meta, opts = self.simulate()
        old, cfg = OLD['CoreCapture'].simulate(self)
        self.assertNotIn('swdecode_color', old)
        self.assertNotIn('swdecode_color', cfg)
        self.assertEqual(meta, old | dict(swdecode_color=True))
        self.assertEqual(opts, cfg | dict(swdecode_color=True))
        self.assertEqual(self.gates.options(old | dict(swdecode_color=False)), cfg)
        files = meta['addon_files']
        clip = 'wifi-bin/' + self.gate.HD_ASSET_NAME
        self.assertEqual([f for f in files if f.endswith('.mp4')], [clip])
        for bad in ([f for f in files if f != clip], files + ['wifi-bin/other.mp4']):
            with self.assertRaises(ValueError):
                self.gates.options(meta | dict(addon_files=bad))

    def test_complete_chain_even_when_no_data_returned(self):
        full = OLD['OLD']['CLI']['BASE'] + ['--swdecode-probe', *FLAGS]
        for flag in ('--swdecode-probe', *FLAGS[:-1], '--live-only', '--live-telemetry', '--muted'):
            self.gates.reject([item for item in full if item != flag])
        for extra in ('--autoreset=90', '--swdecode-local-url', '--swdecode-hevc-first',
                      '--swdecode-base-dispatch', '--av-probe', '--frame-probe', '--video-probe'):
            self.gates.reject(full + [extra])
        meta, opts = self.simulate()
        c, result = self.replay(opts, None)
        self.assertIsNone(result['swdecode'])
        self.assertFalse(result['capture_and_probes_ok'])
        stage = self.gates.pack['stage_live_tools']
        params = dict(video=False, swdecode=True, **{'swdecode_'+key: True for key in STEPS})
        changes = [dict(swdecode_color=v) for v in (1, 0, None, 'true', [])]
        changes += [{'swdecode_'+k: False} for k in STEPS[:-1]]
        changes += [dict(swdecode_cores=1), dict(swdecode_local_url=True),
                    dict(swdecode_hevc_first=True), dict(swdecode_base_dispatch=True)]
        for change in changes:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | change))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | change)
                c.save('image', opts | change)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for change in (dict(muted_adsp=False), dict(seconds=95.0), dict(seconds=90)):
            c.save('image', opts | change)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        live = meta['variants']['live']
        args = live['kernel_args']
        for key in ('audio=0', 'battery=1', 'adsp=2', 'autoreset=95'):
            live['kernel_args'] = args + ' ' + key
            with self.assertRaises(ValueError):
                self.gates.options(meta)

    def test_prefixes_and_final_reports_never_cross_versions(self):
        _, opts = self.simulate()
        _, old = OLD['CoreCapture'].simulate(self)
        for rows, expected, wrong, version in ((sample(), opts, old, 6), (OLD['sample'](), old, opts, 5)):
            self.assertTrue(self.replay(expected, rows)[1]['capture_and_probes_ok'])
            for i in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:i]), expected)
                self.live.check_probe_mode('swdecode', parsed, expected)
                self.assertEqual(parsed['version'], version)
                if i < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, wrong)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=5 if version == 6 else 6), expected)
            for cut in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(wrong, cut)
            rows[0]['step'] = 'cores' if version == 6 else 'color'
            with self.assertRaises(ValueError):
                self.replay(expected, rows)

    def test_live_and_missing_or_truncated_transport(self):
        _, opts = self.simulate()
        for rows, visible in ((sample(), True), (OLD['sample'](), False)):
            monitor = self.live.FrameProgress(opts, 'swdecode')
            source, receipt, text = Mock(), {}, StringIO()
            wire = raw(rows)
            source.recv.side_effect = [wire[:3], wire[3:111], wire[111:], b'']
            self.assertEqual(self.live.read_probe(source, 'swdecode', receipt, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            self.assertEqual(len(text.getvalue().splitlines()), len(rows)-1 if visible else 0)
            self.assertEqual(text.getvalue().startswith('Software progress color '), visible)
        source.recv.side_effect = [bytes(4097)]
        with self.assertRaises(ValueError):
            self.live.read_probe(source, 'swdecode', {})
        for changes in (dict(end='reset'), dict(end='timeout'), dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(opts, sample(), **changes)[1]['capture_and_probes_ok'])
        for cut in (sample()[:1], sample()[:-1]):
            _, report = self.replay(opts, cut)
            self.assertEqual(report['swdecode']['status'], 'interrupted')
            self.assertFalse(report['capture_and_probes_ok'])

    def test_stops_and_normalized_colors_are_bound_to_raw_archive(self):
        _, opts = self.simulate()
        for status in ('library', 'asset_error', 'thermal', 'snapshot'):
            _, result = self.replay(opts, sample(status=status))
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['status'], status)
            self.assertEqual([c['rgba'] for c in result['swdecode']['clips']], [None, None])
        for reason in ('input', 'alloc', 'guard', 'pixels', 'image', 'thermal', 'timeout', 'snapshot'):
            _, result = self.replay(opts, sample(color=reason))
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['clips'][1]['rgba'][0], reason)
        for n in (0, 1, 16, 30):
            _, result = self.replay(opts, sample(status='timeout', frames=n))
            self.assertFalse(result['capture_and_probes_ok'])
            clip = result['swdecode']['clips'][1]
            self.assertEqual(len(clip['frame_end_us']), n)
            self.assertEqual(clip['rgba'] is None, n == 0)
        rows = sample()
        c, result = self.replay(opts, rows)
        self.assertTrue(result['capture_and_probes_ok'])
        for clip, sent in zip(result['swdecode']['clips'], rows[-1]['clips']):
            self.assertNotIn('frame_end_hex', clip)
            self.assertEqual(V6['WIRE']['color_to_wire'](clip), sent)
        live = json.loads((c.folder / 'live.json').read_bytes())
        live['probes']['swdecode']['clips'][0]['rgba'][2] += 1
        c.save('live', live)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_archive_checks_unique_binary_and_mode(self):
        pair = COMPARE['pair']
        asset, avc, hevc = b'fixture-movie', b'avc-packets', b'hevc-packets'
        common = b'\0'.join((asset, avc, hevc, b'ffmpeg-9.0.2-neon', b'asset_error', b'"step":"%s"',
                             b'ready', b'denied', b'reject', b'sent', b'slice', b'mark', b'"prep_us"',
                             b'"cost_us"', b'"prefix16_us"', b'"kib":[%d,%d],"retry":%u',
                             b'_pthread_cpu_number_np', b'"cores":"%s"', b''))
        unique = (b'TB321FU_SW_COLOR_104', b'color', b'"version":6', b'"frame_end_hex":"', b'"rgba":')
        v6 = common + b'\0'.join(unique) + b'\0'
        v5 = common + b'cores\0"version":5"frame_end_us"'
        clipname = 'wifi-bin/' + pair.HD_ASSET_NAME
        def check(program, mode=0o755, **delta):
            files = {clipname: asset}
            if program is not None:
                files[pair.SW] = program
            data, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: mode}, **files)
            meta.update(dict.fromkeys(('swdecode_'+key for key in STEPS), True), muted_adsp=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)), patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(data, meta | delta, None)
        check(v6)
        check(v5, swdecode_color=False)
        for token in (*unique, b'"cores":"%s"', b'_pthread_cpu_number_np', hevc):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(v6.replace(token, bytes(len(token))))
        for body, change in ((v5, {}), (v6, dict(swdecode_color=False)), (v6, dict(swdecode_color=1)),
                             (v6, dict(swdecode_cores=False)), (v6, dict(mode=0o644)), (None, {}),
                             (v6+b'"version":5', {}), (v6+b'"frame_end_us"', {})):
            with self.assertRaises(ValueError):
                check(body, **change)


if __name__ == '__main__':
    unittest.main()
