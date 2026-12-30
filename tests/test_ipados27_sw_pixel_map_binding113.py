# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic pack, identity and replay tests for both full-resolution v11 jobs."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
QOS = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_qos_binding112.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_map113.py'))
BASE, COMPARE = QOS['BASE'], QOS['COMPARE']
sample, raw, summarize = WIRE['sample'], WIRE['raw'], QOS['summarize']
MODE = '--swdecode-pixel-map'


class PixelMapBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay
    old = QOS['QoSBinding'].simulate

    @classmethod
    def setUpClass(cls):
        QOS['QoSBinding'].setUpClass()
        cls.gates = QOS['QoSBinding'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self, user):
        extra = [QOS['USER']] if user else []
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.gates.simulate(*QOS['FLAGS'], MODE, *extra, kind='swdecode')
        load.assert_called_once_with()
        keys = (*QOS['STEPS'], 'pixel_map')
        self.assertEqual(args, dict.fromkeys((*keys, 'pixel_user') if user else keys, True))
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        return meta, opts

    def test_explicit_only_and_all_parents(self):
        legacy, legacy_opts = QOS['CAP']['AssetPixelBinding'].simulate(self)
        self.assertEqual(self.gates.options(legacy | dict(swdecode_pixel_map=False)), legacy_opts)
        for user in (False, True):
            old, before = self.old(user)
            meta, opts = self.simulate(user)
            for v in (old, before):
                self.assertNotIn('swdecode_pixel_map', v)
            self.assertEqual(meta, old | dict(swdecode_pixel_map=True))
            self.assertEqual(opts, before | dict(swdecode_pixel_map=True))
            self.assertEqual(self.gates.options(meta | dict(swdecode_pixel_map=False)), before)
            self.assertEqual(self.gates.options(meta | dict(swdecode_pixel_user=user)), opts)
            full = BASE['CLI']['BASE'] + ['--swdecode-probe', *QOS['FLAGS'], MODE]
            if user:
                full.append(QOS['USER'])
            for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *QOS['FLAGS']):
                self.gates.reject([k for k in full if k != flag])
            for key in QOS['CAP']['OTHER']:
                self.gates.reject(full + ['--swdecode-' + key.replace('_', '-')])
            for flag in ('--autoreset=90', '--av-probe', '--frame-probe', '--video-probe'):
                self.gates.reject(full + [flag])

    def test_bad_map_or_missing_parent_even_without_a_reply(self):
        # Omitting the user selector is valid, omitting the QoS selector is not.
        meta, opts = self.simulate(False)
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        stage = self.gates.pack['stage_live_tools']
        params = dict(video=False, swdecode=True,
                      **{'swdecode_'+k: True for k in (*QOS['STEPS'], 'pixel_map')})
        invalid = [dict(swdecode_pixel_map=v) for v in (1, 0, 1.0, [], 'false', None)]
        invalid += [{'swdecode_'+k: False} for k in QOS['STEPS']]
        invalid += [{'swdecode_'+k: True} for k in QOS['CAP']['OTHER']]
        invalid += [dict(swdecode_pixel_user=0), dict(swdecode_pixel_qos=1)]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | delta))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        with self.assertRaises(ValueError):
            self.gates.options({k:v for k,v in meta.items() if k != 'swdecode_pixel_qos'})

    def test_steps_version_and_image_must_match_for_every_prefix(self):
        cases = [(simulate(user)[1], make(user=user), version)
                 for simulate, make, version in ((self.simulate, sample, 11), (self.old, QOS['sample'], 10))
                 for user in (False, True)]
        for opts, rows, version in cases:
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), opts)
                self.live.check_probe_mode('swdecode', parsed, opts)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                    self.assertTrue({'core', 'qos'}.isdisjoint(parsed))
                for wrong, _, _ in cases:
                    if opts != wrong:
                        with self.assertRaises(ValueError):
                            self.live.check_probe_mode('swdecode', parsed, wrong)
                for v in (1, 10 if version == 11 else 11):
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode('swdecode', parsed | dict(version=v), opts)
            # The thread can already be in class 25. The terminal values alone cannot identify the mode.
            rows[-1]['qos'][:4] = [25, 0, 25, 25]
            c, result = self.replay(opts, rows)
            self.assertTrue(result['capture_and_probes_ok'])
            self.assertIs('core' in result['swdecode'], version == 11)
            for wrong, _, _ in cases:
                if opts != wrong:
                    c.save('image', wrong)
                    with self.assertRaises(ValueError):
                        summarize(c.folder)
                    with self.assertRaises(ValueError):
                        self.replay(wrong, rows[:1])

    def test_ready_without_a_terminal_has_no_cpu_map(self):
        for user, step in ((False, 'pxstay'), (True, 'pxmove')):
            opts = self.simulate(user)[1]
            ready = sample(user=user, status='interrupted')
            self.assertEqual(ready[-1]['step'], 'ready')
            source, text, wire = Mock(), StringIO(), raw(ready)
            source.recv.side_effect = [wire[:4], wire[4:120], wire[120:], b'']
            monitor = self.live.FrameProgress(opts, 'swdecode')
            self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            self.assertTrue(text.getvalue().startswith('Software progress ' + step + ' '))
            result = self.replay(opts, ready)[1]
            self.assertFalse(result['capture_and_probes_ok'])
            self.assertTrue({'core', 'qos'}.isdisjoint(result['swdecode']))
            for delta in (dict(end='reset'), dict(end='timeout'), dict(cpu=65001), dict(speed=75)):
                self.assertFalse(self.replay(opts, sample(user=user), **delta)[1]['capture_and_probes_ok'])

    def test_archive_preserves_only_completed_rgba_samples(self):
        for user in (False, True):
            opts = self.simulate(user)[1]
            for status in ('qos_error', 'asset_error', 'thermal', 'snapshot'):
                result = self.replay(opts, sample(user=user, status=status))[1]
                self.assertFalse(result['capture_and_probes_ok'])
                self.assertEqual(result['swdecode']['core'], '.' * 60)
            for rows in (WIRE['avc_partial'](5, user=user, pending=True),
                         sample(user=user, status='timeout', frames=16, pending=True),
                         sample(user=user, status='decode', frames=1, pending=True),
                         sample(user=user, status='ok')):
                c, result = self.replay(opts, rows)
                r = result['swdecode']
                self.assertIs(result['capture_and_probes_ok'], r['status'] == 'ok')
                self.assertEqual(r['core'], rows[-1]['core'])
                self.assertNotIn('cores', r)
                for i, clip in enumerate(r['clips']):
                    n = len(clip['rgb_end_us'])
                    code = r['core'][30*i:30*(i+1)]
                    self.assertTrue(set(code[:n]) <= set('01234567?'))
                    self.assertEqual(code[n:], '.' * (30-n))
            copied = json.loads((c.folder / 'live.json').read_bytes())
            copied['probes']['swdecode']['core'] = '?' * 60
            c.save('live', copied)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_pinned_qos_program_rejects_mixed_steps_or_map_fields(self):
        pair = COMPARE['pair']
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = (avc, hevc, asset, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied', b'reject',
                  b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b'"ends36":"', b'"rgb36":"',
                  b'"rgb_crc32":', b'asset_error', b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111',
                  b'TB321FU_SW_PIXEL_QOS_112', b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np',
                  b'qos_error', b',"qos":[')
        user_tokens = (b'TB321FU_SW_PIXEL_USER_112', b'_pthread_set_qos_class_self_np')
        marker, field = b'TB321FU_SW_PIXEL_MAP_113', b',"core":"%s"}\n'

        def check(program, **delta):
            files = {pair.SW: program, path: asset}
            blob, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: 0o755}, **files)
            meta.update(dict.fromkeys(('swdecode_'+k for k in QOS['STEPS']), True), muted_adsp=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        for user, step, legacy in ((False, b'pxstay', b'pxkeep'), (True, b'pxmove', b'pxuser')):
            flags = dict(swdecode_pixel_map=True, swdecode_pixel_user=user)
            extra = user_tokens if user else ()
            old = b'\0'.join((*common, *extra, legacy, b'"version":10', b''))
            fields = (*common, *extra, marker, step, field, b'"version":11')
            body = b'\0'.join((*fields, b''))
            check(body, **flags)
            check(old, swdecode_pixel_user=user, swdecode_pixel_map=False)
            for tok in fields:
                with self.subTest(tok=tok), self.assertRaises(ValueError):
                    check(body.replace(tok, bytes(len(tok))), **flags)
            for tok in (marker, field, b'pxmove', b'pxstay', b'pxasset', b'pixels', b'pxuser', b'pxkeep',
                        b'"version":10', b'"version":1', b'"cores":"%s"'):
                with self.assertRaises(ValueError):
                    check(body+tok+b'\0', **flags)
            for tok in (marker, field, step, b'"core":"%s"'):
                with self.assertRaises(ValueError):
                    check(old+tok+b'\0', swdecode_pixel_user=user)
            for bad in (old, body.replace(step, step+b'\0'+step), body.replace(step, b'x'+step),
                        body.replace(marker+b'\0', marker+b'X\0'), body.replace(field, b',"core":"%d"'),
                        body.replace(b'"version":11', b'"version":110')):
                with self.assertRaises(ValueError):
                    check(bad, **flags)
            for change in (dict(swdecode_pixel_user=not user), dict(swdecode_pixel_qos=False),
                           dict(swdecode_pixel_map=False), dict(swdecode_pixel_map=1)):
                with self.assertRaises(ValueError):
                    check(body, **(flags | change))
            with self.assertRaises(ValueError):
                check(body, swdecode_pixel_user=user)


if __name__ == '__main__':
    unittest.main()
