# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic v14 gates, payloads, progress and captures. No SDK, device or image required."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_sw_prep_binding121.py')))
BASE, pair, WIRE = (OLD[key] for key in ('BASE', 'pair', 'WIRE'))
raw, summarize = OLD['raw'], OLD['summarize']
KEY = 'swdecode_sample420'
PARENTS = (*OLD['PARENTS'], 'pixel_prep')
FLAGS = ['--swdecode-' + k.replace('_', '-') for k in PARENTS]


def sample(rows=None, **options):
    rows = OLD['sample'](**options) if rows is None else rows
    rows[0]['step'] = 'px420v'
    if 'version' in rows[-1]:
        rows[-1]['version'] = 14
        for i, c in enumerate(rows[-1]['clips']):
            c['buf36'] = c.pop('rgb36')
            del c['rgb_crc32']
            c['buf_crc32'] = WIRE['WIRE']['HD_PREFIX'][i][len(c['buf36']) // 5]
            if c['stage'] == 'rgba':
                c['stage'] = 'sbuf'
    return rows


class SampleBinding(unittest.TestCase):
    replay = BASE['CostCapture'].replay

    @classmethod
    def setUpClass(cls):
        cls.gates = BASE['CLI']['NegotiationGates']()
        cls.gates.setUpClass()
        cls.live = cls.gates.live

    def setUp(self):
        self.old = self.gates.options(OLD['report']())
        self.options = self.gates.options(OLD['report']() | {KEY: True})

    def test_mocked_pack_only_adds_one_explicit_selection(self):
        with patch.object(self.gates.pack['gate'], 'hd_asset', return_value=b'mock'):
            old, before, opts = self.gates.simulate(*FLAGS, kind='swdecode')
            new, after, current = self.gates.simulate(*FLAGS, '--swdecode-sample420', kind='swdecode')
        self.assertEqual(old, dict.fromkeys(PARENTS, True))
        self.assertEqual(new, old | dict(sample420=True))
        for obj, updated in ((before, after), (opts, current), (self.old, self.options)):
            self.assertNotIn(KEY, obj)
            self.assertEqual(updated, obj | {KEY: True})
        self.assertEqual(current['seconds'], 95)
        self.assertEqual(self.live.enabled_probes(current), ['swdecode'])
        full = [*BASE['CLI']['BASE'], '--swdecode-probe', *FLAGS, '--swdecode-sample420']
        for flag in ('--muted', '--live-only', '--live-telemetry', '--swdecode-probe', *FLAGS):
            self.gates.reject([f for f in full if f != flag])
        for flag in ('--autoreset=90', '--frame-probe', '--av-probe', '--perf-probe', '--video-probe',
                     '--app-probe', '--cv-probe', '--draw-probe', '--swdecode-pixels', '--swdecode-cost',
                     '--swdecode-base-dispatch', '--swdecode-local-url', '--swdecode-hevc-first'):
            self.gates.reject([*full, flag])

    def test_require_explicit_true_in_images_even_before_first_line(self):
        c, missing = self.replay(self.options, None)
        self.assertIsNone(missing['swdecode'])
        self.assertFalse(missing['capture_and_probes_ok'])
        bad = [{KEY: v} for v in (False, None, 1, 0, 'true', 1.0, [])]
        bad += [{'swdecode_' + k: v} for k in PARENTS for v in (False, 1)]
        bad += [dict(swdecode_hevc_first=True), dict(swdecode_cost=True), dict(swdecode_pixels=True),
                dict(swdecode_local_url=True), dict(swdecode_base_dispatch=True)]
        settings = dict(video=False, swdecode=True, swdecode_sample420=True,
                        **dict.fromkeys(('swdecode_' + k for k in PARENTS), True))
        for delta in bad:
            with self.subTest(delta=delta):
                with self.assertRaises(ValueError):
                    self.gates.options(OLD['report']() | {KEY: True} | delta)
                c.save('image', self.options | delta)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
                if delta.get(KEY) is not False:
                    self.assertRaises(ValueError, self.gates.pack['stage_live_tools'], [], None, **(settings | delta))
        for delta in (dict(seconds=90), dict(seconds=95.0), dict(muted_adsp=False)):
            c.save('image', self.options | delta)
            with self.assertRaises(ValueError):
                summarize(c.folder)

    def test_every_prefix_in_both_directions(self):
        for rows, yes, no, version in ((OLD['sample'](), self.old, self.options, 13),
                                       (sample(), self.options, self.old, 14)):
            for n in range(1, len(rows)+1):
                parsed = self.live.parse_probe('swdecode', raw(rows[:n]), yes)
                self.live.check_probe_mode('swdecode', parsed, yes)
                self.assertEqual(parsed['version'], version)
                if n < len(rows):
                    self.assertEqual((parsed['ok'], parsed['status'], parsed['clips']), (False, 'interrupted', []))
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed, no)
                with self.assertRaises(ValueError):
                    self.live.check_probe_mode('swdecode', parsed | dict(version=27-version), yes)
            for cut in (rows[:1], rows[:-1], rows):
                with self.assertRaises(ValueError):
                    self.replay(no, cut)
            self.assertTrue(self.replay(yes, rows)[1]['capture_and_probes_ok'])
        for options, visible in ((self.options, True), (self.old, False)):
            monitor = self.live.FrameProgress(options, 'swdecode')
            wire = raw(sample())
            recv, output = Mock(), StringIO()
            recv.recv.side_effect = [wire[:3], wire[3:105], wire[105:], b'']
            self.assertEqual(self.live.read_probe(recv, 'swdecode', {}, monitor), wire)
            with redirect_stdout(output):
                monitor.flush()
            self.assertEqual(output.getvalue().startswith('Software progress px420v '), visible)
            self.assertEqual(output.getvalue().count('asset_us='), int(visible))

    def test_wire_and_archive_cannot_swap_completion_fields(self):
        rows = sample()
        c, result = self.replay(self.options, rows)
        sw = result['swdecode']
        self.assertTrue(sw['ok'])
        self.assertEqual([len(clip['buf_end_us']) for clip in sw['clips']], [30, 30])
        for clip, encoded in zip(sw['clips'], rows[-1]['clips'], strict=True):
            self.assertEqual(WIRE['pixels_to_wire'](clip, sample420=True), encoded)
            with self.assertRaises(ValueError):
                WIRE['pixels_to_wire'](clip)
        original = (c.folder / 'live.json').read_bytes()
        for i in (0, 1):
            for key in ('buf_crc32', 'buf_end_us'):
                copy = json.loads(original)
                clip = copy['probes']['swdecode']['clips'][i]
                clip[key.replace('buf', 'rgb')] = clip.pop(key)
                c.save('live', copy)
                with self.assertRaises(ValueError):
                    summarize(c.folder)
            mixed = sample()
            mixed[-1]['clips'][i] = OLD['sample']()[-1]['clips'][i]
            with self.assertRaises(ValueError):
                self.replay(self.options, mixed)
        for end in ('reset', 'timeout', 'truncated'):
            self.assertFalse(self.replay(self.options, sample(), end=end)[1]['capture_and_probes_ok'])
        for delta in (dict(cpu=65001), dict(speed=75)):
            self.assertFalse(self.replay(self.options, sample(), **delta)[1]['capture_and_probes_ok'])

    def test_no_partial_or_skipped_result_counts_as_complete(self):
        for status in ('asset_error', 'qos_error', 'library', 'thermal', 'snapshot', 'interrupted'):
            _, summary = self.replay(self.options, sample(status=status))
            self.assertFalse(summary['capture_and_probes_ok'])
            self.assertEqual(summary['swdecode']['status'], status)
        for i, rows in enumerate((sample(status='decode', frames=3, pending=True),
                                  sample(WIRE['hevc_partial'](3, status='decode', pending=True)))):
            _, summary = self.replay(self.options, rows)
            self.assertFalse(summary['capture_and_probes_ok'])
            failed = summary['swdecode']['clips'][i]
            self.assertEqual((failed['stage'], failed['error'], len(failed['buf_end_us'])), ('sbuf', 0, 2))
            rows[-1]['clips'][i]['stage'] = 'rgba'
            with self.assertRaises(ValueError):
                self.replay(self.options, rows)

    def test_binary_bindings_and_imports(self):
        avc, hevc, asset = b'avc-packets', b'hevc-packets', b'fixed-mp4'
        path = 'wifi-bin/' + pair.HD_ASSET_NAME
        common = (avc, hevc, asset, b'ffmpeg-9.0.2-neon', b'"step":"%s"', b'ready', b'denied', b'reject',
                  b'sent', b'slice', b'mark', b'"kib":[%d,%d],"retry":%u', b'asset_error',
                  b'TB321FU_SW_PIXELS_110', b'TB321FU_SW_ASSET_PIXELS_111', b'TB321FU_SW_PIXEL_QOS_112',
                  b'_pthread_cpu_number_np', b'_pthread_get_qos_class_np', b'qos_error', b',"qos":[',
                  b'TB321FU_SW_PIXEL_USER_112', b'_pthread_set_qos_class_self_np', b'TB321FU_SW_PIXEL_MAP_113',
                  b',"core":"%s"}\n', b'TB321FU_SW_PIXEL_HEVC_118', b'TB321FU_SW_PIXEL_PREP_121',
                  b',"prep":[%u,%u,%u,%u,%u,%s]}\n')
        rgb = (b'pxprep', b'"version":13', b'"rgb36":"', b'"rgb_crc32":')
        buf = (b'TB321FU_SW_SAMPLE420_133', b'px420v', b'"version":14', b'"buf36":"', b'"buf_crc32":', b'sbuf')
        old = b'\0'.join((*common, b'"ends36":"', *rgb, b''))
        new = b'\0'.join((*common, b'TB321FU_SW_SAMPLE420_133', b'px420v', b'sbuf',
                          b'"platform":"ipados","version":14,"engine":"ffmpeg-9.0.2-neon"',
                          b',"ends36":"%s","buf36":"%s","buf_crc32":%u', b''))
        imports = (b'_CVPixelBufferCreateWithPlanarBytes', b'_CVPixelBufferLockBaseAddress',
                   b'_CMVideoFormatDescriptionCreateForImageBuffer', b'_CMVideoFormatDescriptionMatchesImageBuffer',
                   b'_CMSampleBufferCreateReadyWithImageBuffer', b'_CMSampleBufferGetImageBuffer',
                   b'_CMSampleBufferGetPresentationTimeStamp', b'_CMSampleBufferGetDuration')

        def check(body, *, enabled=True, symbols=imports, code=0, mode=0o755, **delta):
            blob, meta = OLD['COMPARE']['CompareTests'].addon_fixture({pair.SW: mode}, **{pair.SW: body, path: asset})
            meta.update({k: v for k, v in OLD['report']().items() if k.startswith('swdecode_') or k == 'muted_adsp'})
            if enabled:
                meta[KEY] = True
            tools = dict(RELEASE='ffmpeg-9.0.2', clips=lambda: [dict(data=avc), dict(data=hevc)])
            nm = Mock(returncode=code, stdout=b'\n'.join(symbols))
            with (patch.object(pair, 'code_hash', return_value='5'*40),
                  patch.object(pair, 'hd_asset', return_value=asset),
                  patch.object(pair, 'HD_ASSET_SHA', pair.sha(asset)),
                  patch.object(pair.runpy, 'run_path', return_value=tools),
                  patch.object(pair.subprocess, 'run', return_value=nm) as run):
                pair.addon(blob, meta | delta, None)
            if enabled:
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][:-1], ['nm', '-arch', 'arm64e', '-uj'])
            else:
                run.assert_not_called()

        check(new)
        check(old, enabled=False)
        for token in (*common, *buf):
            with self.subTest(missing=token), self.assertRaises(ValueError):
                check(new.replace(token, bytes(len(token))))
        for token in (*rgb, *buf):
            with self.subTest(extra=token), self.assertRaises(ValueError):
                check(new + token + b'\0')
        for token in buf:
            with self.assertRaises(ValueError):
                check(old + token + b'\0', enabled=False)
        for wrong in (new.replace(b'"version":14', b'"version":14.0'),
                      new.replace(b'"buf_crc32":%u', b'"buf_crc32":%s')):
            with self.assertRaises(ValueError):
                check(wrong)
        for symbol in imports:
            with self.assertRaises(ValueError):
                check(new + symbol + b'\0', symbols=[s if s != symbol else s+b'X' for s in imports])
        for bad in (dict(enabled=False), dict(swdecode_pixel_prep=False), dict(swdecode_pixel_hevc=1),
                    dict(swdecode_pixel_user=False), dict(mode=0o644), dict(code=1),
                    dict(symbols=(*imports, b'_CGImageCreate'))):
            with self.assertRaises(ValueError):
                check(new, **bad)
        with self.assertRaises(ValueError):
            check(old, enabled=False, swdecode_sample420=False)
        with self.assertRaises(ValueError):
            check(old)


if __name__ == '__main__':
    unittest.main()
