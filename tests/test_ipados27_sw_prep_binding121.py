# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v13 image, live observer and archive checks. No packer or device."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


TESTS = Path(__file__).resolve().parent
BASE = runpy.run_path(str(TESTS / 'test_ipados27_sw_cost_capture94.py'))
COMPARE = runpy.run_path(str(TESTS / 'test_ipados27_compare25.py'))
WIRE = runpy.run_path(str(TESTS / 'test_ipados27_sw_prep_protocol121.py'))
pair, summarize = COMPARE['pair'], BASE['summarize']
sample, raw = WIRE['sample'], WIRE['raw']
PARENTS = (*BASE['STEPS'], 'asset_pixels', 'pixel_qos', 'pixel_user', 'pixel_map', 'pixel_hevc')


def report(prep=True):
    args = 'tb-g2=2 tb-live=1 tb-fb=3 autoreset=95 audio=0 adsp=2 battery=1'
    files = ['wifi-bin/tb321fu-telemetry27', pair.SW, 'wifi-bin/' + pair.HD_ASSET_NAME]
    return dict(variants=dict(live=dict(kernel_args=args)), kernel_sha256='b'*64, addon_files=files,
                audio_workers_disabled=True, muted_adsp=True, swdecode_probe=True,
                **dict.fromkeys(('swdecode_'+key for key in PARENTS), True),
                **({'swdecode_pixel_prep': True} if prep else {}))


class PrepBinding(unittest.TestCase):
    live = pair.live
    options = BASE['CLI']['NegotiationGates'].options
    replay = BASE['CostCapture'].replay

    def test_strict_extension_even_before_a_reply(self):
        meta = report()
        opts = self.options(meta)
        old = self.options(report(False))
        self.assertNotIn('swdecode_pixel_prep', old)
        self.assertEqual(self.options(meta | dict(swdecode_pixel_prep=False)), old)
        self.assertEqual(opts, old | dict(swdecode_pixel_prep=True))
        c, missing = self.replay(opts, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        invalid = [dict(swdecode_pixel_prep=v) for v in (0, 1, None, 'true', 1.0, [])]
        invalid += [{'swdecode_'+key: False} for key in PARENTS]
        invalid += [dict(swdecode_pixel_hevc=1), dict(swdecode_hevc_first=True),
                    dict(swdecode_local_url=True), dict(swdecode_cost=True), dict(muted_adsp=False)]
        for delta in invalid:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    self.options(meta | delta)
                c.save('image', opts | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
        with self.assertRaises(ValueError):
            self.options({k: v for k, v in meta.items() if k != 'swdecode_pixel_hevc'})
        for seconds in (90, 95.0, True):
            c.save('image', opts | dict(seconds=seconds))
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_each_prefix_is_bound_in_both_directions(self):
        old = self.options(report(False))
        new = self.options(report())
        v12 = runpy.run_path(str(TESTS / 'test_ipados27_sw_pixel_hevc118.py'))
        for rows, yes, no, version in ((sample(), new, old, 13), (v12['sample'](), old, new, 12)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), yes)
                self.live.check_probe_mode('swdecode', parsed, yes)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['ok'], parsed['status'], parsed['clips']), (False, 'interrupted', []))
                    self.assertTrue({'qos', 'core'}.isdisjoint(parsed))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, no)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=25-version), yes)
            for cut in (rows[:1], rows[:3], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(no, cut)
            self.assertTrue(self.replay(yes, rows)[1]['capture_and_probes_ok'])

    def test_observer_reports_optional_cpu_once_without_promoting_progress(self):
        opts = self.options(report())
        for cpu in (None, 0, 66000):
            rows = sample()
            rows[2]['prep'][-1] = cpu
            wire = raw(rows[:-1])
            source, text = Mock(), StringIO()
            source.recv.side_effect = [wire[:4], wire[4:129], wire[129:237], wire[237:], b'']
            monitor = self.live.FrameProgress(opts, 'swdecode')
            self.assertEqual(self.live.read_probe(source, 'swdecode', {}, monitor), wire)
            with redirect_stdout(text):
                monitor.flush()
            output = text.getvalue()
            self.assertTrue(output.startswith('Software progress pxprep '))
            self.assertEqual(output.count('asset_us='), 1)
            prep = 'asset_us=200000 dispatch_us=1000 file_us=5000 init_us=190000 cleanup_us=2000 init_cpu_us='
            self.assertIn(prep + ('unknown' if cpu is None else str(cpu)), output.splitlines()[2])
            self.assertIn('open codec=265', output.splitlines()[2])
            c, partial = self.replay(opts, rows[:-1])
            self.assertFalse(partial['capture_and_probes_ok'])
            self.assertEqual(partial['swdecode']['clips'], [])
            self.assertEqual(partial['swdecode']['progress'][2]['prep'], rows[2]['prep'])
            self.assertTrue(self.replay(opts, rows)[1]['capture_and_probes_ok'])
        for end in ('reset', 'timeout', 'truncated'):
            self.assertFalse(self.replay(opts, sample(), end=end)[1]['capture_and_probes_ok'])

    def test_raw_and_archived_types_bounds_and_locations(self):
        opts = self.options(report())
        rows = sample()
        c, result = self.replay(opts, rows)
        sw = result['swdecode']
        self.assertEqual([(m['step'], m['codec']) for m in sw['progress'] if 'prep' in m], [('open', 265)])
        self.assertNotIn('prep', sw)
        self.assertEqual([clip['codec'] for clip in sw['clips']], [264, 265])
        self.assertEqual(sw['core'], rows[-1]['core'])
        self.assertEqual(sw['qos'], rows[-1]['qos'])
        original = (c.folder/'live.json').read_bytes()
        for v in (None, 66000.0, 0, True):
            copied = json.loads(original)
            copied['probes']['swdecode']['progress'][2]['prep'][-1] = v
            c.save('live', copied)
            with self.assertRaises(ValueError):
                summarize(c.folder)
        c.save('live', json.loads(original))
        # Even a self-consistent archive must re-parse the raw wire before comparing.
        for key, value in ((0, 211001), (0, 197999), (1, True), (2, -1), (3, 1500000),
                           (4, 2000.0), (5, 190001), (5, False)):
            rows = sample()
            rows[2]['prep'][key] = value
            copied = json.loads(original)
            copied['probes']['swdecode']['progress'][2]['prep'][key] = value
            c.save('live', copied)
            (c.folder/'swdecode.jsonl').write_bytes(raw(rows))
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                summarize(c.folder)
        for i in (0, 1, 3, 10, -1):
            rows = sample()
            rows[i]['prep'] = rows[2].pop('prep')
            with self.assertRaises(ValueError):
                self.replay(opts, rows)

    def test_no_preparation_or_partial_preparation_can_satisfy_the_gate(self):
        opts = self.options(report())
        for status in ('asset_error', 'qos_error', 'library', 'snapshot', 'thermal'):
            _, summary = self.replay(opts, sample(status=status))
            self.assertFalse(summary['capture_and_probes_ok'])
            decoded = summary['swdecode']
            self.assertEqual(decoded['status'], status)
            self.assertEqual([c['stage'] for c in decoded['clips']], ['skipped']*2)
            self.assertFalse(any('prep' in m for m in decoded['progress']))
        for rows in (WIRE['hevc_partial'](4, pending=True), sample(status='decode', frames=3, pending=True)):
            _, summary = self.replay(opts, rows)
            self.assertFalse(summary['capture_and_probes_ok'])
            self.assertEqual(summary['swdecode']['progress'][2]['prep'], rows[2]['prep'])
        for delta in (dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(opts, sample(), **delta)[1]['capture_and_probes_ok'])

    def test_only_one_matching_step_marker_and_wire_format(self):
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = (avc, hevc, asset, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied', b'reject',
                  b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b'"ends36":"', b'"rgb36":"',
                  b'"rgb_crc32":', b'asset_error', b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111',
                  b'TB321FU_SW_PIXEL_QOS_112', b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np',
                  b'qos_error', b',"qos":[', b'TB321FU_SW_PIXEL_USER_112', b'_pthread_set_qos_class_self_np',
                  b'TB321FU_SW_PIXEL_MAP_113', b',"core":"%s"}\n', b'TB321FU_SW_PIXEL_HEVC_118')
        fmt = b',"prep":[%u,%u,%u,%u,%u,%s]}\n'
        prep = (b'TB321FU_SW_PIXEL_PREP_121', b'pxprep', b'"version":13', fmt)
        legacy = (b'pxhevc', b'"version":12')
        v12 = b'\0'.join((*common, *legacy, b''))
        v13 = b'\0'.join((*common, *prep, b''))

        def check(body, *, new=True, **delta):
            blob, meta = COMPARE['CompareTests'].addon_fixture({pair.SW: 0o755}, **{pair.SW: body, path: asset})
            meta.update({k: v for k, v in report(new).items() if k.startswith('swdecode_') or k == 'muted_adsp'})
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools)):
                return pair.addon(blob, meta | delta, None)

        check(v13)
        check(v12, new=False)
        check(v12, swdecode_pixel_prep=False)
        for token in (*common, *prep):
            with self.subTest(missing=token), self.assertRaises(ValueError):
                check(v13.replace(token, bytes(len(token))))
        for token in (*legacy, *prep, b'pxmove', b'hevc1', b',"prep":[0]'):
            with self.subTest(extra=token), self.assertRaises(ValueError):
                check(v13 + token + b'\0')
        for token in prep:
            with self.assertRaises(ValueError):
                check(v12 + token + b'\0', new=False)
        for invalid in (v12, v13.replace(fmt, fmt.replace(b'%s', b'%u')),
                        v13.replace(b'pxprep', b'xpxprep'), v13.replace(b'"version":13', b'"version":130')):
            with self.assertRaises(ValueError):
                check(invalid)
        for invalid in (dict(new=False), dict(swdecode_pixel_hevc=False), dict(swdecode_pixel_prep=1),
                        dict(swdecode_pixel_user=False), dict(swdecode_pixel_map=False), dict(swdecode_cost=True)):
            with self.assertRaises(ValueError):
                check(v13, **invalid)


if __name__ == '__main__':
    unittest.main()
