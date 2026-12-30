# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline binding of the two v10 pixel jobs, including prefixes without a terminal."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

TESTS = Path(__file__).resolve().parent
CAP = runpy.run_path(str(TESTS / 'test_ipados27_sw_asset_pixels_binding111.py'))
V10 = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_qos112.py'))
BASE, COMPARE = CAP['BASE'], CAP['COMPARE']
sample, raw, summarize = V10['sample'], V10['raw'], CAP['summarize']
STEPS = (*CAP['STEPS'], 'asset_pixels', 'pixel_qos')
FLAGS = (*CAP['FLAGS'], CAP['MODE'], '--swdecode-pixel-qos')
USER = '--swdecode-pixel-user'


class QoSBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay

    @classmethod
    def setUpClass(cls):
        CAP['AssetPixelBinding'].setUpClass()
        cls.gates = CAP['AssetPixelBinding'].gates
        cls.live, cls.gate = cls.gates.live, cls.gates.pack['gate']

    def simulate(self, user):
        with patch.object(self.gate, 'hd_asset', return_value=b'mock') as load:
            args, meta, opts = self.gates.simulate(*FLAGS, *([USER] if user else []), kind='swdecode')
        load.assert_called_once_with()
        self.assertEqual(args, dict.fromkeys((*STEPS, 'pixel_user') if user else STEPS, True))
        self.assertEqual(self.live.enabled_probes(opts), ['swdecode'])
        return meta, opts

    def test_only_selected_flags_are_propagated(self):
        old, before = CAP['AssetPixelBinding'].simulate(self)
        for d in (old, before):
            self.assertTrue({'swdecode_pixel_qos', 'swdecode_pixel_user'}.isdisjoint(d))
        self.assertEqual(self.gates.options(old | dict(swdecode_pixel_qos=False, swdecode_pixel_user=False)), before)
        for user in (False, True):
            meta, opts = self.simulate(user)
            extra = dict(swdecode_pixel_qos=True)
            if user:
                extra['swdecode_pixel_user'] = True
            self.assertEqual(meta, old | extra)
            self.assertEqual(opts, before | extra)
            full = BASE['CLI']['BASE'] + ['--swdecode-probe', *FLAGS] + ([USER] if user else [])
            for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *FLAGS[:-1]):
                self.gates.reject([k for k in full if k != flag])
            for key in CAP['OTHER']:
                self.gates.reject(full + ['--swdecode-' + key.replace('_', '-')])
            for flag in ('--autoreset=90', '--av-probe', '--frame-probe', '--video-probe'):
                self.gates.reject(full + [flag])
        self.gates.reject([k for k in full if k != '--swdecode-pixel-qos'])

    def test_malformed_selection_is_rejected_without_a_reply(self):
        meta, opts = self.simulate(True)
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        params = dict(video=False, swdecode=True, **{'swdecode_'+k: True for k in (*STEPS, 'pixel_user')})
        stage = self.gates.pack['stage_live_tools']
        invalid = [{'swdecode_'+k: v} for k in ('pixel_qos', 'pixel_user') for v in (1, 0, [], 'true', None)]
        invalid += [{'swdecode_'+k: False} for k in STEPS]
        invalid += [{'swdecode_'+k: True} for k in CAP['OTHER']]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    stage([], None, **(params | delta))
                with self.assertRaises(ValueError):
                    self.gates.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)

    def test_every_prefix_binds_version_and_declared_step(self):
        cases = [(self.simulate(user)[1], sample(user=user), 10) for user in (False, True)]
        cases.append((CAP['AssetPixelBinding'].simulate(self)[1], CAP['sample'](), 9))
        for opts, rows, version in cases:
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), opts)
                self.live.check_probe_mode('swdecode', parsed, opts)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['status'], parsed['ok'], parsed['clips']), ('interrupted', False, []))
                    self.assertNotIn('qos', parsed)
                for wrong, _, _ in cases:
                    if opts != wrong:
                        with self.assertRaises(ValueError):
                            self.live.check_probe_mode('swdecode', parsed, wrong)
                for v in (1, 9 if version == 10 else 10):
                    with self.assertRaises(ValueError):
                        self.live.check_probe_mode('swdecode', parsed | dict(version=v), opts)
            for wrong, _, _ in cases:
                if opts != wrong:
                    for cut in (rows[:1], rows[:-1], rows):
                        with self.assertRaises(ValueError):
                            self.replay(wrong, cut)

    def test_identical_readbacks_never_identify_a_mode(self):
        # A thread already in class 25 can give identical terminal values for both modes.
        for user in (False, True):
            opts = self.simulate(user)[1]
            other = self.simulate(not user)[1]
            rows = sample(user=user)
            rows[-1]['qos'][:4] = [25, 0, 25, 25]
            c, result = self.replay(opts, rows)
            self.assertTrue(result['capture_and_probes_ok'])
            self.assertEqual(result['swdecode']['qos'], rows[-1]['qos'])
            c.save('image', other)
            with self.assertRaises(ValueError):
                summarize(c.folder)
            c.save('image', opts)
            copied = json.loads((c.folder / 'live.json').read_bytes())
            copied['probes']['swdecode']['qos'][1] = False
            c.save('live', copied)
            with self.assertRaises(ValueError):
                summarize(c.folder)
            for delta in (dict(end='reset'), dict(end='timeout'), dict(cpu=65001), dict(speed=75)):
                self.assertFalse(self.replay(opts, rows, **delta)[1]['capture_and_probes_ok'])

    def test_interrupted_and_skipped_jobs_have_no_observed_qos(self):
        for user, step in ((False, 'pxkeep'), (True, 'pxuser')):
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
            self.assertNotIn('qos', result['swdecode'])
            for status in ('qos_error', 'asset_error', 'library', 'thermal', 'snapshot', 'timeout', 'decode'):
                pending = status in ('timeout', 'decode')
                rows = sample(user=user, status=status, pending=pending, frames=1 if status == 'decode' else 16)
                result = self.replay(opts, rows)[1]
                self.assertFalse(result['capture_and_probes_ok'])
                report = result['swdecode']
                self.assertEqual(report['status'], status)
                self.assertFalse({'cores', 'prep_us'} & report.keys())
                self.assertEqual(report['qos'], rows[-1]['qos'] if pending else [-1, 0]+[-1]*8)
                if pending:
                    self.assertEqual(V10['pixels_to_wire'](report['clips'][1]), rows[-1]['clips'][1])

    def test_exact_markers_and_named_thread_calls(self):
        pair = COMPARE['pair']
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = (avc, hevc, asset, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied', b'reject',
                  b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b'"ends36":"', b'"rgb36":"',
                  b'"rgb_crc32":', b'asset_error', b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111')
        qos, requested = b'TB321FU_SW_PIXEL_QOS_112', b'TB321FU_SW_PIXEL_USER_112'
        symbols = b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np'
        setter = b'_pthread_set_qos_class_self_np'

        def check(program, *, movie=asset, **delta):
            files = {pair.SW: program, path: movie}
            blob, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: 0o755}, **files)
            meta.update(dict.fromkeys(('swdecode_'+k for k in STEPS), True), muted_adsp=True)
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        old = b'\0'.join((*common, b'pxasset', b'"version":9', b''))
        check(old, swdecode_pixel_qos=False)
        for user, step, other in ((False, b'pxkeep', b'pxuser'), (True, b'pxuser', b'pxkeep')):
            delta = dict(swdecode_pixel_user=user)
            extra = (requested, setter) if user else ()
            fields = (*common, qos, step, *symbols, *extra, b'qos_error', b'"version":10', b',"qos":[')
            body = b'\0'.join((*fields, b''))
            check(body, **delta)
            for token in fields:
                with self.subTest(token=token), self.assertRaises(ValueError):
                    check(body.replace(token, bytes(len(token))), **delta)
            for token in (*common[-2:], qos, step, *((requested,) if user else ())):
                for bad in (body+token+b'\0', body.replace(token+b'\0', token+b'X\0')):
                    with self.assertRaises(ValueError):
                        check(bad, **delta)
            for token in (other, b'pixels', b'pxasset', b'asset', b'qos_error', b'"version":1', b'"version":9',
                          b'"cores":"%s"', b'"prep_us"', b',"qos":[', *((setter, requested) if not user else ())):
                with self.assertRaises(ValueError):
                    check(body+token+b'\0', **delta)
            for bad in (old, body.replace(step, b'x'+step), body.replace(step, step+b'\0'+step),
                        body.replace(b'"version":10', b'"version":100'), body.replace(b'"version":10', b'"version":1')):
                with self.assertRaises(ValueError):
                    check(bad, **delta)
            for change in (dict(swdecode_pixel_user=not user), dict(swdecode_pixel_qos=False),
                           dict(swdecode_asset_pixels=False), dict(swdecode_pixel_user=1),
                           dict(swdecode_pixel_qos=1), dict(movie=b'changed')):
                with self.assertRaises(ValueError):
                    check(body, **(delta | change))


if __name__ == '__main__':
    unittest.main()
