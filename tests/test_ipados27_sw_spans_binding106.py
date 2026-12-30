# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind v7 first-frame timing to one explicit software image using only synthetic data."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS / 'test_ipados27_sw_color_binding104.py'))
V7 = runpy.run_path(str(TESTS / 'test_ipados27_sw_spans106.py'))
sample, raw, summarize = V7['sample'], V7['raw'], OLD['summarize']
STEPS = (*OLD['STEPS'], 'spans')
FLAGS = (*OLD['FLAGS'], '--swdecode-spans')


class SpanBinding(unittest.TestCase):
    replay = OLD['ColorBinding'].replay

    @classmethod
    def setUpClass(cls):
        OLD['ColorBinding'].setUpClass()
        cls.gates = OLD['ColorBinding'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self):
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.gates.simulate(*FLAGS, kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys(STEPS, True))
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        return meta, opts

    def test_explicit_addition_to_complete_muted_v6_only(self):
        meta, opts = self.simulate()
        before, old = OLD['ColorBinding'].simulate(self)
        self.assertNotIn('swdecode_spans', before)
        self.assertNotIn('swdecode_spans', old)
        self.assertEqual(meta, before | dict(swdecode_spans=True))
        self.assertEqual(opts, old | dict(swdecode_spans=True))
        self.assertEqual(self.gates.options(before | dict(swdecode_spans=False)), old)
        full = ['--muted', '--live-only', '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2',
                '--swdecode-probe', *FLAGS]
        for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *OLD['FLAGS']):
            self.gates.reject([k for k in full if k != flag])
        for conflict in ('--autoreset=90', '--swdecode-local-url', '--swdecode-hevc-first',
                         '--swdecode-base-dispatch', '--frame-probe', '--av-probe'):
            self.gates.reject(full + [conflict])
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        args = dict(video=False, swdecode=True, **{'swdecode_'+k: True for k in STEPS})
        for delta in ([dict(swdecode_spans=v) for v in (0, 1, [], 'yes', None)] +
                      [dict(swdecode_color=1)] + [{'swdecode_'+k: False} for k in OLD['STEPS']]):
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    self.gates.pack['stage_live_tools']([], None, **(args | delta))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_every_prefix_and_terminal_require_the_selected_version(self):
        _, opts = self.simulate()
        _, old = OLD['ColorBinding'].simulate(self)
        for rows, cfg, other, version in ((sample(), opts, old, 7), (OLD['sample'](), old, opts, 6)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), cfg)
                self.live.check_probe_mode('swdecode', parsed, cfg)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, other)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=6 if version == 7 else 7), cfg)
            self.assertTrue(self.replay(cfg, rows)[1]['capture_and_probes_ok'])
            for cut in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(other, cut)
            rows[0]['step'] = 'color' if version == 7 else 'spans'
            with self.assertRaises(ValueError):
                self.replay(cfg, rows)

    def test_observer_and_transport(self):
        _, opts = self.simulate()
        for rows, visible in ((sample(), True), (OLD['sample'](), False)):
            monitor = self.live.FrameProgress(opts, 'swdecode')
            source, text, wire = Mock(), StringIO(), raw(rows)
            source.recv.side_effect = [wire[:4], wire[4:120], wire[120:], b'']
            self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            self.assertEqual(len(text.getvalue().splitlines()), len(rows)-1 if visible else 0)
            self.assertEqual(text.getvalue().startswith('Software progress spans '), visible)
        source.recv.side_effect = [bytes(4097)]
        with self.assertRaises(ValueError):
            self.live.read_probe(source, 'swdecode', {})
        for change in (dict(end='reset'), dict(end='timeout'), dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(opts, sample(), **change)[1]['capture_and_probes_ok'])
        _, partial = self.replay(opts, sample()[:-1])
        self.assertEqual(partial['swdecode']['status'], 'interrupted')
        self.assertFalse(partial['capture_and_probes_ok'])

    def test_stops_detail_and_normalized_archive(self):
        _, opts = self.simulate()
        stops = [sample(status=k) for k in ('library', 'asset_error', 'thermal', 'snapshot')]
        stops += [sample(status='timeout', frames=n) for n in (0, 1, 16, 30)]
        stops += [sample(color=k) for k in ('guard', 'pixels', 'image', 'thermal', 'snapshot', 'timeout')]
        stops.append(V7['avc_failure']('guard', halt_next=True))
        for rows in [*stops, sample()]:
            c, result = self.replay(opts, rows)
            self.assertIs(result['capture_and_probes_ok'], rows[-1]['ok'])
            sw = result['swdecode']
            self.assertEqual(sw['status'], rows[-1]['status'])
            for clip, encoded in zip(sw['clips'], rows[-1]['clips']):
                self.assertNotIn('ends36', clip)
                self.assertEqual(V7['color_to_wire'](clip, spans=True), encoded)
                if not clip['frames']:
                    self.assertIsNone(clip['rgba'])
                elif clip['rgba'][0] == 'ok':
                    self.assertEqual(len(clip['rgba'][4]), 8)
                else:
                    self.assertIsNone(clip['rgba'][4])
        # Even a valid alternative timing breakdown cannot replace the wire observation.
        live = json.loads((c.folder / 'live.json').read_bytes())
        detail = live['probes']['swdecode']['clips'][0]['rgba'][4]
        detail[0], detail[1] = detail[1], detail[0]
        c.save('live', live)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_exact_binary_and_no_cross_version_mix(self):
        pair = OLD['COMPARE']['pair']
        asset, avc, hevc = b'fixture-movie', b'avc-packets', b'hevc-packets'
        common = b'\0'.join((asset, avc, hevc, b'ffmpeg-9.0.2-neon', b'asset_error', b'"step":"%s"',
                             b'ready', b'denied', b'reject', b'sent', b'slice', b'mark', b'"prep_us"',
                             b'"cost_us"', b'"prefix16_us"', b'"kib":[%d,%d],"retry":%u',
                             b'_pthread_cpu_number_np', b'"cores":"%s"', b'TB321FU_SW_COLOR_104', b'"rgba":', b''))
        fields = (b'TB321FU_SW_SPANS_106', b'spans', b'"version":7', b'"ends36":"')
        v7 = common + b'\0'.join(fields) + b'\0'
        v6 = common + b'color\0"version":6"frame_end_hex":"'
        def check(body, **delta):
            payload = {pair.SW: body, 'wifi-bin/' + pair.HD_ASSET_NAME: asset}
            blob, meta = OLD['COMPARE']['CompareTests'].addon_fixture({pair.SW: 0o755}, **payload)
            meta.update(dict.fromkeys(('swdecode_'+k for k in STEPS), True), muted_adsp=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40), patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)), patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)
        check(v7)
        check(v6, swdecode_spans=False)
        for token in (*fields, b'TB321FU_SW_COLOR_104', b'"rgba":', b'"cores":"%s"', b'_pthread_cpu_number_np'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(v7.replace(token, bytes(len(token))))
        for extra in (b'color\0', b'"frame_end_hex":"', b'"frame_end_us":', b'"version":6', fields[0]+b'\0'):
            with self.assertRaises(ValueError):
                check(v7 + extra)
        for program, change in ((v6, {}), (v7, dict(swdecode_spans=False)), (v7, dict(swdecode_spans=1)),
                                (v7, dict(swdecode_color=False))):
            with self.assertRaises(ValueError):
                check(program, **change)


if __name__ == '__main__':
    unittest.main()
