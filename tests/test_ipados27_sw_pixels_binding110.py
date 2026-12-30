# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v8 pure-decoder gates, pixel prefixes, archive and marker binding."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
BASE = runpy.run_path(str(TESTS / 'test_ipados27_sw_cost_capture94.py'))
V6 = runpy.run_path(str(TESTS / 'test_ipados27_sw_color_binding104.py'))
V7 = runpy.run_path(str(TESTS / 'test_ipados27_sw_spans_binding106.py'))
V8 = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel110.py'))
sample, raw, summarize = V8['sample'], V8['raw'], BASE['summarize']
PARTS = ('neon', 'hd', 'progress', 'alloc', 'footprint', 'parts')
FLAGS = tuple('--swdecode-' + k for k in PARTS)
MODE = '--swdecode-pixels'
OTHER = ('base_dispatch', 'hevc_first', 'early_asset', 'local_url', 'cost', 'cores', 'color', 'spans')


class PixelBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay

    @classmethod
    def setUpClass(cls):
        BASE['CostCapture'].setUpClass()
        cls.gates = BASE['CostCapture'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self, pixels=True):
        extra = [MODE] if pixels else []
        with patch.object(self.gate, 'hd_asset', side_effect=AssertionError('unexpected movie read')):
            args, meta, opts = self.gates.simulate(*FLAGS, *extra, kind='swdecode')
        expected = dict.fromkeys(PARTS, True)
        if pixels:
            expected['pixels'] = True
        self.assertEqual(args, expected)
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        self.assertFalse(any(n.lower().endswith('.mp4') for n in meta['addon_files']))
        return meta, opts

    def test_full_frames_are_a_branch_of_plain_parts(self):
        meta, opts = self.simulate()
        old, cfg = self.simulate(False)
        self.assertNotIn('swdecode_pixels', old)
        self.assertNotIn('swdecode_pixels', cfg)
        self.assertEqual(meta, old | dict(swdecode_pixels=True))
        self.assertEqual(opts, cfg | dict(swdecode_pixels=True))
        self.assertEqual(self.gates.options(old | dict(swdecode_pixels=False)), cfg)
        full = BASE['CLI']['BASE'] + ['--swdecode-probe', *FLAGS, MODE]
        for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *FLAGS):
            self.gates.reject([k for k in full if k != flag])
        for key in OTHER:
            self.gates.reject(full + ['--swdecode-' + key.replace('_', '-')])
        for extra in ('--autoreset=90', '--av-probe', '--frame-probe', '--video-probe'):
            self.gates.reject(full + [extra])

    def test_missing_receipt_still_requires_valid_settings(self):
        meta, opts = self.simulate()
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        params = dict(video=False, swdecode=True, **{'swdecode_'+k: True for k in (*PARTS, 'pixels')})
        stage = self.gates.pack['stage_live_tools']
        invalid = [dict(swdecode_pixels=v) for v in (1, 0, [], 'true', None)]
        invalid += [{'swdecode_'+k: False} for k in PARTS]
        invalid += [{'swdecode_'+k: True} for k in OTHER]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | delta))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for name in ('any.MP4', 'wifi-bin/'+self.gate.HD_ASSET_NAME, 'wifi-bin/tb321fu-av27-unexpected'):
            with self.assertRaises(ValueError):
                stage([(name, 0o644, b'')], None, **params)
            with self.assertRaises(ValueError):
                self.gates.options(meta | dict(addon_files=meta['addon_files']+[name]))
        for delta in (dict(seconds=95.0), dict(muted_adsp=False), dict(seconds=90), dict(av_local=True),
                      dict(frame_local=True), dict(vt_sequence=True), dict(vt_fixture=True)):
            c.save('image', opts | delta)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_each_progress_prefix_and_terminal_require_the_same_mode(self):
        _, opts = self.simulate()
        _, old = self.simulate(False)
        plain = BASE['asset'](mode='parts')
        for rows, expected, wrong, version in ((sample(), opts, old, 8), (plain, old, opts, 3)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), expected)
                self.live.check_probe_mode('swdecode', parsed, expected)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, wrong)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=3 if version == 8 else 8), expected)
            self.assertTrue(self.replay(expected, rows)[1]['capture_and_probes_ok'])
            for cut in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(wrong, cut)
        for make in (BASE['sample'], V6['OLD']['sample'], V6['sample'], V7['sample']):
            for rows in (make()[:1], make()):
                with self.assertRaises(ValueError):
                    self.replay(opts, rows)

    def test_observer_handles_missing_terminal_without_credit_for_pixels(self):
        _, opts = self.simulate()
        rows = sample()
        for stream, visible in ((rows, True), (BASE['asset'](mode='parts'), False), (V7['sample'](), False)):
            monitor = self.live.FrameProgress(opts, 'swdecode')
            source, text, wire = Mock(), StringIO(), raw(stream)
            source.recv.side_effect = [wire[:4], wire[4:120], wire[120:], b'']
            self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            self.assertEqual(len(text.getvalue().splitlines()), len(stream)-1 if visible else 0)
            self.assertEqual(text.getvalue().startswith('Software progress pixels '), visible)
        source.recv.side_effect = [bytes(4097)]
        with self.assertRaises(ValueError):
            self.live.read_probe(source, 'swdecode', {})
        # A complete YUV milestone cannot prove the corresponding RGBA work.
        n = next(i+1 for i,m in enumerate(rows) if m.get('step') == 'frame')
        for cut in (rows[:1], rows[:n], rows[:-1]):
            receipt = {}
            source.recv.side_effect = [raw(cut) + b'{"', b'']
            self.assertEqual(self.live.read_probe(source, 'swdecode', receipt, Mock()), raw(cut))
            self.assertEqual(receipt['end'], 'truncated')
            _, result = self.replay(opts, cut, end='truncated')
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['clips'], [])
        for change in (dict(end='reset'), dict(end='timeout'), dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(opts, sample(), **change)[1]['capture_and_probes_ok'])

    def test_rgb_and_yuv_are_bound_independently(self):
        _, opts = self.simulate()
        for status in ('library', 'snapshot', 'thermal'):
            _, result = self.replay(opts, sample(status=status))
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['status'], status)
        for status, frames, pending in (('timeout', 16, True), ('timeout', 16, False),
                                         ('decode', 1, True), ('ok', 30, False)):
            rows = sample(status=status, frames=frames, pending=pending)
            c, result = self.replay(opts, rows)
            self.assertIs(result['capture_and_probes_ok'], status == 'ok')
            record = result['swdecode']
            self.assertEqual(record['status'], status)
            self.assertTrue({'cores', 'prep_us'}.isdisjoint(record))
            for clip, encoded in zip(record['clips'], rows[-1]['clips']):
                self.assertTrue({'cost_us', 'prefix16_us', 'rgba', 'ends36', 'rgb36'}.isdisjoint(clip))
                self.assertEqual(V8['pixels_to_wire'](clip), encoded)
            second = record['clips'][1]
            self.assertEqual(len(second['frame_end_us']), frames)
            self.assertEqual(len(second['rgb_end_us']), frames - int(pending))
        live = json.loads((c.folder / 'live.json').read_bytes())
        live['probes']['swdecode']['clips'][0]['rgb_end_us'][0] += 1
        c.save('live', live)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_binary_is_pure_parts_with_two_pixel_clock_strings(self):
        pair = V6['COMPARE']['pair']
        avc, hevc = b'avc-packets', b'hevc-packets'
        common = b'\0'.join((avc, hevc, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied',
                             b'reject', b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b''))
        fields = (b'TB321FU_SW_PIXELS_110', b'pixels', b'"version":8', b'"ends36":"',
                  b'"rgb36":"', b'"rgb_crc32":')
        new = common + b'\0'.join(fields) + b'\0rgba\0'
        old = common + b'parts\0"version":3"frame_end_us"'

        def check(body, *, extra=None, mode=0o755, **delta):
            files = {} if body is None else {pair.SW: body}
            if extra:
                files[extra] = b'unexpected'
            blob, meta = V6['COMPARE']['CompareTests'].addon_fixture({pair.SW: mode}, **files)
            meta.update(dict.fromkeys(('swdecode_'+k for k in PARTS), True), muted_adsp=True, swdecode_pixels=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', side_effect=AssertionError('unexpected movie read')),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        check(new)
        check(old, swdecode_pixels=False)
        for token in (*fields, avc, hevc, b'slice', b'mark', b'"retry":%u'):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(new.replace(token, bytes(len(token))))
        for mixed in (b'parts\0', b'"frame_end_hex":"', b'"frame_end_us"', b'"version":7', fields[0]+b'\0',
                      b'"prep_us"', b'"prefix16_us"', b'"cost_us"', b'"cores":"%s"', b'"rgba":',
                      b'TB321FU_SW_COLOR_104\0', b'TB321FU_SW_SPANS_106\0', b'asset_error\0', b'url_error\0'):
            with self.assertRaises(ValueError):
                check(new + mixed)
        for body, delta in ((old, {}), (new, dict(swdecode_pixels=False)), (None, {}),
                            (new, dict(swdecode_pixels=1)), (new, dict(swdecode_early_asset=True)),
                            (new, dict(extra='unrelated.MP4')), (new, dict(mode=0o644))):
            with self.assertRaises(ValueError):
                check(body, **delta)


if __name__ == '__main__':
    unittest.main()
