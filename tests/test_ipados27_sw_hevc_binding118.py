# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v12 image, reader and archive binding with HEVC before the AVC probe."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
V11 = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_map_binding113.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_hevc118.py'))
BASE, COMPARE = V11['BASE'], V11['COMPARE']
sample, raw, summarize = WIRE['sample'], WIRE['raw'], V11['summarize']
REQUIRED = (*V11['QOS']['STEPS'], 'pixel_user', 'pixel_map')


class HevcBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay
    v11 = V11['PixelMapBinding'].simulate

    @classmethod
    def setUpClass(cls):
        V11['PixelMapBinding'].setUpClass()
        cls.gates = V11['PixelMapBinding'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def reverse(self):
        # Reuse the pxmove mock artifact list. Only the v12 declaration changes.
        report, legacy = self.v11(True)
        meta = report | dict(swdecode_pixel_hevc=True)
        opts = self.gates.options(meta)
        self.assertEqual(opts, legacy | dict(swdecode_pixel_hevc=True))
        return meta, opts

    def test_only_the_full_pxmove_profile_can_be_extended(self):
        meta, opts = self.reverse()
        for user in (False, True):
            old, before = self.v11(user)
            self.assertNotIn('swdecode_pixel_hevc', old)
            self.assertNotIn('swdecode_pixel_hevc', before)
            self.assertEqual(self.gates.options(old | dict(swdecode_pixel_hevc=False)), before)
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        invalid = [dict(swdecode_pixel_hevc=v) for v in (0, 1, 0.0, None, [], 'true')]
        invalid += [{'swdecode_'+k: False} for k in REQUIRED]
        invalid += [{'swdecode_'+k: True} for k in V11['QOS']['CAP']['OTHER']]
        invalid += [dict(swdecode_pixel_map=1), dict(swdecode_pixel_user=1),
                    dict(swdecode_hevc_first=0), dict(muted_adsp=False)]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        for k in ('swdecode_pixel_map', 'swdecode_pixel_user', 'swdecode_early_asset'):
            with self.assertRaises(ValueError):
                self.gates.options({key: value for key, value in meta.items() if key != k})
        for seconds in (90, 95.0, True):
            c.save('image', opts | dict(seconds=seconds))
            with self.assertRaises(ValueError):
                summarize(c.folder)
        variant = meta['variants']['live']
        args = variant['kernel_args']
        for key in ('audio=0', 'battery=1', 'adsp=2', 'autoreset=95'):
            variant['kernel_args'] = args + ' ' + key
            with self.assertRaises(ValueError):
                self.gates.options(meta)

    def test_every_prefix_identifies_the_mode_in_both_directions(self):
        _, opts = self.reverse()
        _, old = self.v11(True)
        for rows, expected, wrong, major in ((sample(), opts, old, 12), (V11['sample'](user=True), old, opts, 11)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), expected)
                self.live.check_probe_mode('swdecode', parsed, expected)
                self.assertEqual(parsed['version'], major)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                    self.assertTrue({'core', 'qos'}.isdisjoint(parsed))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, wrong)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=11 if major == 12 else 12), expected)
            for cut in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(wrong, cut)
        # The old hevc1 profile observes the HEVC allocation. Keep it distinct.
        flags = ('--swdecode-neon', '--swdecode-hd', '--swdecode-progress', '--swdecode-alloc',
                 '--swdecode-footprint', '--swdecode-hevc-first')
        _, _, hevc1 = self.gates.simulate(*flags, kind='swdecode')
        marks = BASE['asset'](mode='parts')[:6]
        marks[0]['step'] = 'hevc1'
        for m in marks[2:]:
            m['codec'] = 265
            m.pop('retry', None)
        self.assertEqual(marks[-1]['step'], 'ready')
        seq = self.live.parse_probe('swdecode', raw(marks), hevc1)
        self.assertEqual(seq['version'], 3)
        self.live.check_probe_mode('swdecode', seq, hevc1)
        with self.assertRaises(ValueError):
            self.live.check_probe_mode('swdecode', seq, opts)
        with self.assertRaises(ValueError):
            self.replay(hevc1, sample(status='interrupted'))

    def test_observer_keeps_avc_allocation_without_crediting_a_prefix(self):
        _, opts = self.reverse()
        ready = sample(status='interrupted')
        self.assertEqual((ready[-1]['codec'], ready[-1]['step']), (264, 'ready'))
        source, text, wire = Mock(), StringIO(), raw(ready)
        source.recv.side_effect = [wire[:4], wire[4:127], wire[127:], b'']
        monitor = self.live.FrameProgress(opts, 'swdecode')
        self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
        with redirect_stdout(text):
            monitor.flush()
        self.assertTrue(text.getvalue().startswith('Software progress pxhevc '))
        self.assertLess(text.getvalue().index('done codec=265'), text.getvalue().index('ready codec=264'))
        for end in ('eof', 'reset', 'timeout', 'truncated'):
            result = self.replay(opts, ready, end=end)[1]
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['clips'], [])
            if end != 'eof':
                self.assertFalse(self.replay(opts, sample(), end=end)[1]['capture_and_probes_ok'])

    def test_preflight_failure_never_promises_a_decoded_frame(self):
        _, opts = self.reverse()
        for status in ('asset_error', 'qos_error', 'thermal', 'snapshot', 'library'):
            _, result = self.replay(opts, sample(status=status))
            self.assertFalse(result['capture_and_probes_ok'])
            sw = result['swdecode']
            self.assertEqual(sw['status'], status)
            self.assertEqual([c['stage'] for c in sw['clips']], ['skipped', 'skipped'])
            self.assertEqual(sw['core'], '.'*60)
            self.assertEqual(sw['qos'], [-1, 0]+[-1]*8)

    def test_execution_order_does_not_change_terminal_indices(self):
        _, opts = self.reverse()
        cases = ((sample(), (30, 30), True),
                 (WIRE['hevc_partial'](15, pending=True), (0, 14), False),
                 (sample(status='timeout', frames=5, pending=True), (4, 30), False),
                 (WIRE['hevc_partial'](1, pending=True, status='decode'), (30, 0), False),
                 (sample(status='decode', frames=1, pending=True), (0, 30), False))
        for rows, completed, success in cases:
            c, result = self.replay(opts, rows)
            self.assertIs(result['capture_and_probes_ok'], success)
            report = result['swdecode']
            self.assertEqual([clip['codec'] for clip in report['clips']], [264, 265])
            self.assertEqual(report['qos'], rows[-1]['qos'])
            self.assertEqual(report['core'], rows[-1]['core'])
            for i, clip in enumerate(report['clips']):
                n = completed[i]
                self.assertEqual(len(clip['rgb_end_us']), n)
                block = report['core'][30*i:30*(i+1)]
                self.assertEqual(block[n:], '.'*(30-n))
                self.assertNotIn('.', block[:n])
                if clip['stage'] == 'skipped':
                    self.assertEqual(report['qos'][4+i*3:7+i*3], [-1]*3)
            if success:
                progress = report['progress']
                self.assertEqual([m['codec'] for m in progress if m['step'] == 'open'], [265, 264])
                for step in ('buffer', 'ready', 'slice', 'mark', 'sent'):
                    self.assertEqual([m['codec'] for m in progress if m['step'] == step], [264])
        for delta in (dict(speed=75), dict(cpu=65001)):
            self.assertFalse(self.replay(opts, sample(), **delta)[1]['capture_and_probes_ok'])
        c, _ = self.replay(opts, sample())
        copied = json.loads((c.folder/'live.json').read_bytes())
        report = copied['probes']['swdecode']
        report['core'] = report['core'][30:] + report['core'][:30]
        c.save('live', copied)
        with self.assertRaises(ValueError):
            summarize(c.folder)

    def test_binary_keeps_v11_assets_and_rejects_both_old_first_steps(self):
        pair = COMPARE['pair']
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = (avc, hevc, asset, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied', b'reject',
                  b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b'"ends36":"', b'"rgb36":"',
                  b'"rgb_crc32":', b'asset_error', b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111',
                  b'TB321FU_SW_PIXEL_QOS_112', b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np',
                  b'qos_error', b',"qos":[', b'TB321FU_SW_PIXEL_USER_112', b'_pthread_set_qos_class_self_np',
                  b'TB321FU_SW_PIXEL_MAP_113', b',"core":"%s"}\n')
        marker, first = b'TB321FU_SW_PIXEL_HEVC_118', b'pxhevc'
        old = b'\0'.join((*common, b'pxmove', b'"version":11', b''))
        fields = (*common, marker, first, b'"version":12')
        body = b'\0'.join((*fields, b''))

        def check(program, *, movie=asset, reverse=True, **delta):
            files = {pair.SW: program, path: movie}
            blob, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: 0o755}, **files)
            meta.update(dict.fromkeys(('swdecode_'+k for k in REQUIRED), True), muted_adsp=True)
            if reverse:
                meta['swdecode_pixel_hevc'] = True
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        check(body)
        check(old, reverse=False)
        check(old, swdecode_pixel_hevc=False)
        for token in fields:
            with self.subTest(token=token), self.assertRaises(ValueError):
                check(body.replace(token, bytes(len(token))))
        for token in (b'hevc1', b'pxmove', b'pxstay', b'pxuser', b'pxkeep', b'pxasset', b'pixels', b'"version":11',
                      marker, first):
            with self.assertRaises(ValueError):
                check(body+token+b'\0')
        for token in (marker, first):
            with self.assertRaises(ValueError):
                check(old+token+b'\0', reverse=False)
        for bad in (old, body.replace(first, first+b'\0'+first), body.replace(first, b'x'+first),
                    body.replace(marker+b'\0', marker+b'X\0'), body.replace(b'"version":12', b'"version":120')):
            with self.assertRaises(ValueError):
                check(bad)
        for delta in (dict(swdecode_hevc_first=True), dict(swdecode_pixel_user=False), dict(movie=b'changed'),
                      dict(swdecode_pixel_map=False), dict(swdecode_pixel_hevc=1), dict(reverse=False)):
            with self.assertRaises(ValueError):
                check(body, **delta)


if __name__ == '__main__':
    unittest.main()
