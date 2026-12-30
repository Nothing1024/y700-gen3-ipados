# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Mock-only v9 asset/pixel gates, binary identity and capture replay."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
V8 = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixels_binding110.py'))
V9 = runpy.run_path(str(TESTS / 'test_ipados27_sw_asset_pixels111.py'))
BASE, COMPARE = V8['BASE'], V8['V6']['COMPARE']
sample, raw, summarize = V9['sample'], V9['raw'], BASE['summarize']
STEPS, FLAGS = BASE['STEPS'], BASE['FLAGS']
MODE = '--swdecode-asset-pixels'
OTHER = ('pixels', 'base_dispatch', 'hevc_first', 'local_url', 'cost', 'cores', 'color', 'spans')


class AssetPixelBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay

    @classmethod
    def setUpClass(cls):
        BASE['CostCapture'].setUpClass()
        cls.gates = BASE['CostCapture'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self):
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.gates.simulate(*FLAGS, MODE, kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys((*STEPS, 'asset_pixels'), True))
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        return meta, opts

    def test_v9_extends_only_the_ordinary_asset_mode(self):
        meta, opts = self.simulate()
        old, before = BASE['CostCapture'].simulate(self, False)
        plain, pure = V8['PixelBinding'].simulate(self)
        for legacy in (old, before, plain, pure):
            self.assertNotIn('swdecode_asset_pixels', legacy)
        self.assertEqual(meta, old | dict(swdecode_asset_pixels=True))
        self.assertEqual(opts, before | dict(swdecode_asset_pixels=True))
        self.assertEqual(self.gates.options(plain | dict(swdecode_asset_pixels=False)), pure)
        self.assertEqual(self.gates.options(meta | dict(swdecode_pixels=False)), opts)
        path = 'wifi-bin/' + self.gate.HD_ASSET_NAME
        self.assertEqual([f for f in meta['addon_files'] if f.lower().endswith('.mp4')], [path])
        other = [f for f in meta['addon_files'] if f != path]
        for files in (other, other + ['wifi-bin/'+self.gate.HD_HEVC_NAME], other+[path, path],
                      meta['addon_files']+['extra.MP4'], meta['addon_files']+['wifi-bin/tb321fu-av27-other']):
            with self.assertRaises(ValueError):
                self.gates.options(meta | dict(addon_files=files))
        full = BASE['CLI']['BASE'] + ['--swdecode-probe', *FLAGS, MODE]
        for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *FLAGS):
            self.gates.reject([k for k in full if k != flag])
        for key in OTHER:
            self.gates.reject(full + ['--swdecode-' + key.replace('_', '-')])
        for flag in ('--autoreset=90', '--av-probe', '--frame-probe', '--video-probe'):
            self.gates.reject(full + [flag])

    def test_missing_reply_still_requires_the_full_profile(self):
        meta, opts = self.simulate()
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        params = dict(video=False, swdecode=True, **{'swdecode_'+k: True for k in (*STEPS, 'asset_pixels')})
        stage = self.gates.pack['stage_live_tools']
        invalid = [dict(swdecode_asset_pixels=v) for v in (1, 0, [], 'true', None)]
        invalid += [{'swdecode_'+k: False} for k in STEPS]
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
        for delta in (dict(seconds=95.0), dict(muted_adsp=False), dict(seconds=90),
                      dict(av_local=True), dict(frame_local=True), dict(vt_fixture=True)):
            c.save('image', opts | delta)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_prefix_and_terminal_match_one_image_only(self):
        _, current = self.simulate()
        _, plain = V8['PixelBinding'].simulate(self)
        _, old = BASE['CostCapture'].simulate(self, False)
        for rows, expected, wrong, version in ((sample(), current, (plain, old), 9),
                                               (V8['sample'](), plain, (current,), 8),
                                               (BASE['asset'](), old, (current,), 3)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), expected)
                self.live.check_probe_mode('swdecode', parsed, expected)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                for other in wrong:
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode('swdecode', parsed, other)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=8 if version == 9 else 9), expected)
            for other in wrong:
                for cut in (rows[:1], rows[:-1], rows):
                    with self.assertRaises(ValueError):
                        self.replay(other, cut)

    def test_ready_means_interrupted_until_a_verified_terminal(self):
        _, opts = self.simulate()
        ready = sample(status='interrupted')
        self.assertEqual(ready[-1]['step'], 'ready')
        source = Mock()
        for rows, visible in ((ready, True), (sample(), True), (V8['sample'](), False), (BASE['asset'](), False)):
            monitor = self.live.FrameProgress(opts, 'swdecode')
            text, wire = StringIO(), raw(rows)
            source.recv.side_effect = [wire[:4], wire[4:120], wire[120:], b'']
            self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            self.assertEqual(text.getvalue().startswith('Software progress pxasset '), visible)
        for end in ('eof', 'reset', 'timeout', 'truncated'):
            result = self.replay(opts, ready, end=end)[1]
            self.assertFalse(result['capture_and_probes_ok'])
            r = result['swdecode']
            self.assertEqual((r['status'], r['version'], r['clips']), ('interrupted', 9, []))
            if end != 'eof':
                self.assertFalse(self.replay(opts, sample(), end=end)[1]['capture_and_probes_ok'])
        for delta in (dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(opts, sample(), **delta)[1]['capture_and_probes_ok'])

    def test_asset_and_pixel_failures_are_distinct(self):
        _, opts = self.simulate()
        for status in ('asset_error', 'library', 'thermal', 'snapshot', 'timeout', 'decode', 'ok'):
            pending = status in ('timeout', 'decode')
            rows = sample(status=status, pending=pending, frames=1 if status == 'decode' else 16)
            c, result = self.replay(opts, rows)
            self.assertIs(result['capture_and_probes_ok'], status == 'ok')
            report = result['swdecode']
            self.assertEqual(report['status'], status)
            self.assertTrue({'cores', 'prep_us'}.isdisjoint(report))
            for clip, encoded in zip(report['clips'], rows[-1]['clips']):
                self.assertEqual(V9['pixels_to_wire'](clip), encoded)
                if status == 'asset_error':
                    self.assertEqual((clip['frame_end_us'], clip['rgb_end_us']), ([], []))
            if pending:
                last = report['clips'][1]
                self.assertEqual(len(last['frame_end_us']), len(last['rgb_end_us'])+1)
        live = json.loads((c.folder / 'live.json').read_bytes())
        live['probes']['swdecode']['clips'][0]['rgb_end_us'][0] += 1
        c.save('live', live)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_binary_uses_exact_step_and_both_embedded_markers(self):
        pair = COMPARE['pair']
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = b'\0'.join((avc, hevc, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied',
                             b'reject', b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b''))
        markers = b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111', b'pxasset'
        fields = b'"version":9', b'"ends36":"', b'"rgb36":"', b'"rgb_crc32":', b'asset_error'
        body = common + b'\0'.join((*markers, *fields, asset, b'rgba', b''))

        def check(program, *, movie=asset, extra=None, mode=0o755, movie_mode=0o644, **delta):
            files = {} if program is None else {pair.SW: program}
            if movie is not None:
                files[path] = movie
            if extra:
                files[extra] = b'unexpected'
            blob, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: mode, path: movie_mode}, **files)
            meta.update(dict.fromkeys(('swdecode_'+k for k in (*STEPS, 'asset_pixels')), True), muted_adsp=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        check(body)
        for token in (*markers, *fields, asset, avc, hevc):
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(body.replace(token, bytes(len(token))))
        for token in markers:
            with self.assertRaises(ValueError):
                check(body + token + b'\0')
            with self.assertRaises(ValueError):
                check(body.replace(token+b'\0', token+b'X\0'))
        for mixed in (b'pixels\0', b'parts\0', b'asset\0', b'"version":8', b'"prep_us"', b'"cores":"%s"',
                      b'"rgba":', b'"frame_end_us"', b'"frame_end_hex":"', asset):
            with self.assertRaises(ValueError):
                check(body + mixed)
        for bad in (body.replace(b'pxasset', b'xpxasset'), body.replace(b'pxasset', b'pxasset\0pxasset'), None):
            with self.assertRaises(ValueError):
                check(bad)
        for delta in (dict(swdecode_asset_pixels=1), dict(swdecode_asset_pixels=False), dict(swdecode_pixels=True),
                      dict(swdecode_early_asset=False), dict(swdecode_cost=True), dict(muted_adsp=False),
                      dict(mode=0o644), dict(movie_mode=0o755), dict(movie=None), dict(movie=b'changed'),
                      dict(extra='extra.MP4'), dict(extra='wifi-bin/tb321fu-av27-other')):
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                check(body, **delta)


if __name__ == '__main__':
    unittest.main()
