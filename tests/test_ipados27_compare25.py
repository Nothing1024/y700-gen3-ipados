# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline controls using fixture captures, fake signed payloads and real protocol decoders."""
import base64
import copy
import json
from pathlib import Path
import plistlib
import struct
import sys
import tempfile
import tomllib
import unittest
from unittest import mock
import zlib

from test_ipados27_results25 import snapshot

BOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOARD / 'scripts'))
import tb321fu_ipados27_compare as pair
import tb321fu_ipados27_gate2 as gate
from tb321fu_ipados27_results import DECODER


def save(path, data):
    path.write_text(json.dumps(data))


def swdecode(neon):
    return dict(platform='ipados', version=2 if neon else 1, t=45, cpu_mc=55000, status='ok', ok=True,
                engine='ffmpeg-9.0.2-' + ('neon' if neon else 'software'),
                clips=[dict(codec=264+i, stage='ok', error=0, frames=30, checked=41472000,
                            crc32=value, elapsed_us=25000) for i, value in enumerate((0x7fc98ce4, 0xced04a05))])


def gpu_stream(complete):
    header = dict(platform='ipados', version=4, mode='poll', work='full', t=70, gpu_mc=45000)
    rows = [dict(header, stage=s, command=-1) for s in
            'load device queue buffer command render blit ready commit status'.split()]
    rows.append(dict(header, stage='observed', command=2))
    if complete:
        rows.extend(dict(header, stage=s, command=4) for s in ('observed', 'error', 'readback'))
        rows.append(dict(header, status='ok', ok=True, init_us=25000, commit_us=30000, command=4,
                         error_code=0, checked=65536, mismatches=0, clear_errors=0, blit_errors=0))
    return ''.join(json.dumps(r) + '\n' for r in rows).encode()


class CompareTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.base = Path(root.name)
        self.packs = {}
        self.args = tomllib.loads((BOARD / 'board.toml').read_text())['os_overrides'][
            'ipados-27.0.1-24A446']['payload']['kernel_args']
        self.features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1, audio=0)
        extraction = mock.patch.object(pair, 'payload', side_effect=lambda path, meta: self.packs[meta['tag']])
        extraction.start()
        self.addCleanup(extraction.stop)

    def make(self, tag, mode='timing', changed=False, times=(35, 45, 90), audio=0, flag='tb-rr=1'):
        folder = self.base / tag
        folder.mkdir()
        path = self.base / ('tb321fu_ipados27_' + tag + '_live.img')
        data = b'ANDROID!' + tag.encode()
        path.write_bytes(data)
        args = [s for s in self.args if not s.startswith('autoreset=')] + self.features
        args.extend(['autoreset=95', 'tb-g2=2', 'tb-fb=3', 'tb-rp=1', 'tb-live=1'])
        if mode == 'timing' and changed:
            args.append(flag)
        line = ' '.join(args)
        live = dict(image=str(path), image_bytes=len(data), image_sha256=pair.sha(data),
                    kernel_args=line, kernel_args_len=len(line))
        change = mode != 'timing' and changed
        jobs = ['telemetry'] + ([] if mode == 'timing' else [mode])
        if mode == 'perf':
            jobs = ['cpu', 'gpu', 'telemetry']
        names = ['wifi-bin/tb321fu-' + k + '27' for k in jobs]
        if mode in ('draw', 'perf'):
            names += sorted(pair.METAL_FILES)
        code = ('b' if change else 'a') * 40
        cd = ['0' * 40, code]
        report = dict(tag=tag, build_id='test', os='ipados-27.0.1-24A446', partition='sda18 (ipados)',
                      muted_adsp=True, audio_workers_disabled=True, features=self.features, variants=dict(live=live),
                      addon_files=names, addon_cdhashes=cd, kernel_sha256='1' * 64, fd_sha256='2' * 64,
                      data_seed_sha256='3' * 64, vroot_policies_sha256='4' * 64,
                      owner_trust_sha256=('5' if change else '6') * 64, addon_sha256=('7' if change else '8') * 64,
                      trust_info=dict(appended_cdhashes=cd), draw_probe=mode == 'draw', draw_offline=mode == 'draw',
                      timed_tools=dict(original_entries_preserved=True, added_jobs=[
                          '/System/Library/LaunchDaemons/org.unixnu.tb321fu.' + k + '27.plist' for k in jobs]),
                      swdecode_probe=mode == 'swdecode', swdecode_neon=mode == 'swdecode' and changed)
        if mode in ('draw', 'perf'):
            variant = 'small' if mode == 'draw' else 'nodraw'
            report.update(metal_lab=variant if changed else 'reference',
                          metal_executable_sha256=('b' if change else 'a') * 64)
        if mode == 'perf':
            report.update(gpu_callback=False, cpu_qos=False)
            for key in ('draw_probe', 'draw_offline', 'swdecode_probe', 'swdecode_neon'):
                del report[key]
        save(self.report_path(folder), report)
        cfg = pair.live.config(path)
        if mode == 'perf':
            cfg = {k: v for k, v in cfg.items() if k not in pair.PERF_DEFAULTS}
        save(folder / 'image.json', cfg)
        varied = pair.METAL_FILES if mode in ('draw', 'perf') else {pair.SW}
        self.packs[tag] = dict(base='same', menu={}, hashes={pair.SW: code, pair.DRIVER: code},
                               files={k: (0o755, code if k in varied else 'constant') for k in names})
        for filename in ('before.json', 'after.json'):
            save(folder / filename, dict(build='24A446', ok=True, sda17_header_matches_backup=True,
                                         data=dict(seed_identity_sha256='f' * 64, pages=200, generation=1,
                                                   present_pages=10)))
        probes, transport, rows = {}, {}, []
        for t in times:
            body = snapshot(t, audio=audio if t == times[0] else 0)
            rows.append(DECODER['decode_live'](body))
            (folder / f't{t:03}.bin').write_bytes(body)
        if mode == 'swdecode':
            probe = swdecode(changed)
            (folder / 'swdecode.jsonl').write_text(json.dumps(probe) + '\n')
            probes[mode] = probe
        if mode == 'draw':
            probe = dict(platform='ipados', version=2, stage='load', t=45, command=-1, gpu_mc=45000, elapsed_us=1)
            raw = (json.dumps(probe) + '\n').encode()
            (folder / 'draw.jsonl').write_bytes(raw)
            probes[mode] = pair.live.parse_probe('draw', raw)
            transport[mode] = dict(end='eof')
        if mode == 'perf':
            cpu = dict(platform='ipados', status='ok', ok=True, t=45, cpu_mc=55000, int_us=8100,
                       copy_us=4100, check=57099291)
            (folder / 'cpu.jsonl').write_text(json.dumps(cpu) + '\n')
            gpu = gpu_stream(changed)
            (folder / 'gpu.jsonl').write_bytes(gpu)
            probes.update(cpu=cpu, gpu=pair.live.parse_probe('gpu', gpu))
            transport['gpu'] = dict(end='eof')
        save(folder / 'live.json', dict(snapshots=rows, read_diagnostics={}, probes=probes, transport=transport))
        return folder

    def report_path(self, folder):
        return self.base / ('tb321fu_ipados27_' + folder.name + '_report.json')

    def test_timing_common_seconds_and_anonymity(self):
        a = self.make('private1', times=(30, 35, 45, 90))
        b = self.make('private2', changed=True)
        image = pair.read(a / 'image.json')
        del image['frame']
        save(a / 'image.json', image)
        result = pair.compare(a, b, self.base)
        self.assertEqual(result['mode'], 'tb-rr=1')
        self.assertEqual(result['common_samples_s'], [35, 45, 90])
        self.assertNotIn(30, result['baseline']['samples'])
        self.assertIn('fp16Latch', result['changed']['samples'][45])
        for token in ('private1', 'private2', str(self.base), 'f' * 64, 'kernel_args', 'seed_identity'):
            self.assertNotIn(token, json.dumps(result))

    def test_edge_phase_uses_separate_matched_mode(self):
        a = self.make('control')
        b = self.make('edge', changed=True, flag='tb-ep=1')
        self.assertEqual(pair.compare(a, b, self.base)['mode'], 'tb-ep=1')
        self.assertNotIn('edge_phase', pair.read(a / 'image.json'))
        self.assertIs(pair.read(b / 'image.json')['edge_phase'], True)
        save(b / 'image.json', dict(pair.read(b / 'image.json'), edge_phase=False))
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)

    def test_reject_order_duplicate_digest_unsafe_mismatch(self):
        a, b = self.make('a'), self.make('b', changed=True)
        report_path = self.report_path(b)
        src = pair.read(report_path)
        report_path.write_text('{"tag":"other",' + json.dumps(src)[1:])
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            pair.compare(a, b, self.base)
        for key in ('kernel_sha256', 'fd_sha256', 'data_seed_sha256', 'vroot_policies_sha256',
                    'owner_trust_sha256', 'addon_sha256'):
            save(report_path, dict(src, **{key: '9'*64}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                pair.compare(a, b, self.base)
        changed = copy.deepcopy(src)
        v = changed['variants']['live']
        v['kernel_args'] = v['kernel_args'].replace('tb-g2=2 tb-fb=3', 'tb-fb=3 tb-g2=2')
        save(report_path, changed)
        with self.assertRaisesRegex(ValueError, 'Ordered'):
            pair.compare(a, b, self.base)
        save(report_path, dict(src, audio_workers_disabled=False))
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)
        save(report_path, src)
        wrong = pair.read(b / 'image.json')
        save(b / 'image.json', dict(wrong, repeat_retry=False))
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)
        save(b / 'image.json', {k: v for k, v in wrong.items() if k != 'repeat_retry'})
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)
        save(b / 'image.json', wrong)
        path = Path(v['image'])
        path.write_bytes(b'X' + path.read_bytes()[1:])
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            pair.compare(a, b, self.base)

    def test_unmatched_metadata_and_mode(self):
        a, b = self.make('a'), self.make('b', changed=True)
        meta = pair.read(self.report_path(b))
        save(self.report_path(b), dict(meta, timed_tools=dict(meta['timed_tools'], serializer='unmatched')))
        with self.assertRaisesRegex(ValueError, 'controls'):
            pair.compare(a, b, self.base)
        save(self.report_path(b), meta)
        self.packs['b']['base'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'trust base'):
            pair.compare(a, b, self.base)
        self.packs['b']['base'] = 'same'
        (b / 'swdecode.jsonl').write_bytes(b'{}\n')
        with self.assertRaisesRegex(ValueError, 'unexpected probes'):
            pair.compare(a, b, self.base)

    def test_metadata_audio_capture_and_overlap(self):
        a, b = self.make('a'), self.make('b', changed=True)
        for f in ('before.json', 'after.json'):
            meta = pair.read(b / f)
            meta['data']['generation'] = 2
            save(b / f, meta)
        for candidate in (b, self.make('loud', changed=True, audio=1),
                          self.make('short', changed=True, times=(30, 90))):
            with self.assertRaises(ValueError):
                pair.compare(a, candidate, self.base)
        c = self.make('corrupt', changed=True)
        frame = c / 't045.bin'
        frame.write_bytes(frame.read_bytes()[:-1] + b'x')
        with self.assertRaises(ValueError):
            pair.compare(a, c, self.base)

    def test_decoder_changes_exactly_one_program(self):
        a, b = self.make('a', 'swdecode'), self.make('b', 'swdecode', True)
        result = pair.compare(a, b, self.base)
        self.assertTrue(result['baseline']['capture_and_probes_ok'])
        self.assertEqual(result['changed']['swdecode']['version'], 2)
        self.assertEqual(result['mode'], 'swdecode_neon')
        with self.assertRaises(ValueError):
            pair.compare(b, a, self.base)
        r = pair.read(self.report_path(b))
        save(self.report_path(b), dict(r, addon_cdhashes=['0'*40, '8'*40]))
        with self.assertRaisesRegex(ValueError, 'signature'):
            pair.compare(a, b, self.base)
        save(self.report_path(b), r)
        key = 'wifi-bin/tb321fu-telemetry27'
        self.packs['b']['files'][key] = (0o755, 'other')
        with self.assertRaisesRegex(ValueError, 'content'):
            pair.compare(a, b, self.base)
        self.packs['b']['files'][key] = self.packs['a']['files'][key]
        (b / 'swdecode.jsonl').write_bytes((a / 'swdecode.jsonl').read_bytes())
        report = pair.read(b / 'live.json')
        report['probes']['swdecode'] = swdecode(False)
        save(b / 'live.json', report)
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)

    def test_draw_valid_controls_and_interruption(self):
        a, b = self.make('a', 'draw'), self.make('b', 'draw', True)
        check = mock.Mock()
        run = pair.runpy.run_path
        with mock.patch.object(pair.runpy, 'run_path',
                               side_effect=lambda p: {'check': check} if p.endswith('metal-pair.py') else run(p)):
            result = pair.compare(a, b, self.base)
            check.assert_called_once()
        self.assertTrue(result['controls_match'])
        self.assertEqual(result['baseline']['draw']['status'], 'interrupted')
        self.assertFalse(result['baseline']['capture_and_probes_ok'])
        (b / 'draw.jsonl').unlink()
        with self.assertRaises(ValueError):
            pair.compare(a, b, self.base)

    def test_decoder_embedded_clips_and_engine(self):
        fixture = pair.read(BOARD / 'patches/video/Tb321fuVideoClips.json')
        units = b''.join(b'\0\0\0\1' + base64.b64decode(u) for m in fixture[:2] for u in m['units'])
        code = b'ffmpeg-9.0.2-neon' + units
        pair.verify_clips(code, True)
        for data, neon in ((code, False), (code[:-1], True), (code + b'ffmpeg-9.0.2-software', True)):
            with self.assertRaises(ValueError):
                pair.verify_clips(data, neon)

    def test_1080p_streams_and_timing_are_bound_to_the_variant(self):
        import runpy
        clips = runpy.run_path(str(BOARD / 'tools/tb321fu-swdecode27/hd.py'))['clips']()
        marker = b'ffmpeg-9.0.2-neon"version":3"frame_end_us"'
        code = marker + b''.join(c['data'] for c in clips)
        pair.verify_clips(code, True, hd=True)
        for data, neon, hd in ((code, False, True), (code, True, False), (code, True, 1),
                              (code[:-1], True, True), (code+clips[0]['data'], True, True),
                              (code.replace(b'frame_end_us', b'elapsed_us'), True, True),
                              (code.replace(b'version":3', b'version":2'), True, True)):
            with self.assertRaises(ValueError):
                pair.verify_clips(data, neon, hd=hd)

    def test_historical_metal_full_and_thermal_skip(self):
        hours = (30, 45, 70, 85, 90)
        a = self.make('a', 'perf', False, hours)
        b = self.make('b', 'perf', True, hours)
        check = mock.Mock()
        run = pair.runpy.run_path
        with mock.patch.object(pair.runpy, 'run_path',
                               side_effect=lambda p: {'check': check} if p.endswith('metal-pair.py') else run(p)):
            result = pair.compare(a, b, self.base)
            check.assert_called_once()
            self.assertEqual(result['mode'], 'metal_nodraw')
            self.assertEqual(result['baseline']['perf']['gpu']['status'], 'interrupted')
            self.assertEqual(result['baseline']['perf']['gpu']['command'], 2)
            self.assertFalse(result['baseline']['capture_and_probes_ok'])
            self.assertEqual(result['changed']['perf']['gpu']['checked'], 65536)
            self.assertTrue(result['changed']['capture_and_probes_ok'])
            # The fixture has a zero speed ceiling. A skipped CPU workload
            # leaves valid GPU evidence, but cannot pass the full trial.
            cpu = dict(platform='ipados', status='skip_thermal', ok=False, t=85, cpu_mc=55000,
                       int_us=0, copy_us=0, check=0)
            (b / 'cpu.jsonl').write_text(json.dumps(cpu) + '\n')
            live = pair.read(b / 'live.json')
            live['probes']['cpu'] = cpu
            save(b / 'live.json', live)
            sample = pair.compare(a, b, self.base)['changed']
            self.assertTrue(sample['perf']['gpu']['ok'])
            self.assertEqual(sample['perf']['cpu']['status'], 'skip_thermal')
            self.assertFalse(sample['capture_and_probes_ok'])
            live['transport']['gpu']['end'] = 'reset'
            save(b / 'live.json', live)
            with self.assertRaisesRegex(ValueError, 'transport'):
                pair.compare(a, b, self.base)

    def test_perf_does_not_infer_missing_active_or_declared_modes(self):
        a = self.make('a', 'perf', times=(35, 45, 70, 90))
        meta = pair.read(self.report_path(a))
        for flag in ('early_telemetry', 'frame_probe', 'swdecode_probe', 'video_software', 'draw_probe'):
            with self.subTest(flag=flag):
                save(self.report_path(a), dict(meta, **{flag: False}))
                with self.assertRaisesRegex(ValueError, 'Recorded modes'):
                    pair.record(a, self.base)
        save(self.report_path(a), dict(meta, early_telemetry=True))
        with self.assertRaisesRegex(ValueError, 'Recorded modes'):
            pair.record(a, self.base)
        save(self.report_path(a), meta)
        cfg = pair.read(a / 'image.json')
        del cfg['gpu_callback']
        save(a / 'image.json', cfg)
        with self.assertRaisesRegex(ValueError, 'Recorded modes'):
            pair.record(a, self.base)

    def test_perf_jobs_verify_embedded_launch_arguments(self):
        jobs, hashes = {}, {}
        for k in ('cpu', 'gpu', 'telemetry'):
            label = 'org.unixnu.tb321fu.' + k + '27'
            exe = 'tb321fu-' + k + '27'
            args = ['/usr/libexec/' + exe] + ([] if k == 'telemetry' else ['--timed-probe'])
            jobs['/System/Library/LaunchDaemons/' + label + '.plist'] = dict(
                Label=label, KeepAlive=False, RunAtLoad=True, ProcessType='Background', UserName='mobile',
                ProgramArguments=args)
            hashes['wifi-bin/' + exe] = 'a' * 40
        meta = dict(timed_tools=dict(original_jobs=0))
        pair.perf_jobs(plistlib.dumps(dict(LaunchDaemons=jobs)), meta, hashes)
        next(iter(jobs.values()))['ProgramArguments'].append('--unexpected')
        with self.assertRaises(ValueError):
            pair.perf_jobs(plistlib.dumps(dict(LaunchDaemons=jobs)), meta, hashes)

    @staticmethod
    def addon_fixture(modes=None, **extra):
        modes = modes or {}
        entries = {'xpc/launchd.plist': b'cache', 'xpc/launchd.plist.sig': b'sig', **extra}
        contents = bytearray()
        for name, body in entries.items():
            key, packed = name.encode() + b'\0', zlib.compress(body)
            contents.extend(struct.pack('<IIQQ', len(key), modes.get(name, 0o644), len(body), len(packed)))
            for buf in (key, packed):
                contents.extend(buf + bytes(-len(buf) % 8))
        blob = struct.pack('<8sIIQ', b'NGPUADD2', len(entries), 0, 24 + len(contents)) + contents
        meta = dict(addon_bytes=len(blob), addon_files=list(entries), addon_cdhashes=['5'*40],
                    timed_tools={'output_sha256': pair.sha(b'cache')})
        return blob, meta

    def test_hd_reader_requires_its_own_binary_and_file(self):
        exe = 'wifi-bin/tb321fu-av27'
        avc, hevc = ('wifi-bin/' + name for name in (gate.HD_ASSET_NAME, gate.HD_HEVC_NAME))
        a, b = gate.hd_asset(), gate.hd_asset(hevc=True)
        # Both binaries contain the complete manifest. v9 adds marker_info.
        common = b'luma_verified\0AVAssetReaderTrackOutput\0' + b''.join(
            token.encode() + b'\0' for token in (
                gate.HD_ASSET_NAME, gate.HD_ASSET_SHA, gate.HD_HEVC_NAME, gate.HD_HEVC_SHA))
        v9 = common + b'marker_info\0'
        def check(reader, media, *, mode=0o755, **flags):
            archive, meta = self.addon_fixture({exe: mode}, **{exe: reader, **media})
            with mock.patch.object(pair, 'code_hash', return_value='5'*40):
                return pair.addon(archive, meta | dict(av_hd=True) | flags, self.base)

        check(common, {avc: a})
        check(v9, {hevc: b}, av_hd_hevc=True)
        for reader, media, flags in (
                (common, {hevc: b}, dict(av_hd_hevc=True)), (v9, {avc: a}, {}),
                (v9, {avc: a}, dict(av_hd_hevc=True)), (v9, {hevc: a}, dict(av_hd_hevc=True)),
                (v9, {hevc: b, avc: a}, dict(av_hd_hevc=True)), (v9, {}, dict(av_hd_hevc=True)),
                (v9, {hevc: b}, dict(av_hd_hevc=True, av_hd=False)), (v9, {hevc: b}, dict(av_hd_hevc=1)),
                (v9, {hevc: b}, dict(av_hd_hevc=True, mode=0o644)),
                (v9.replace(gate.HD_HEVC_SHA.encode(), b''), {hevc: b}, dict(av_hd_hevc=True))):
            with self.assertRaises(ValueError):
                check(reader, media, **flags)

    def test_delivery_counter_reader_matches_packed_hevc_flags(self):
        import runpy
        wire = runpy.run_path(str(BOARD / 'tests/test_ipados27_av_delivery_capture92.py'))
        case = wire['DeliveryCapture']()
        case.setUpClass()
        packed, _ = case.simulate()
        opts = {k: v for k, v in packed.items() if k.startswith('av_') or k == 'muted_adsp'}
        name, clip = 'wifi-bin/tb321fu-av27', 'wifi-bin/' + gate.HD_HEVC_NAME
        media = gate.hd_asset(hevc=True)
        v9 = b'luma_verified\0AVAssetReaderTrackOutput\0marker_info\0' + b''.join(
            v.encode() + b'\0' for v in (gate.HD_HEVC_NAME, gate.HD_HEVC_SHA))
        flag, counter = b'delivery\0', b'kern.tb321fu.vtdelivery27\0'
        v10 = v9 + flag + counter

        def check(code, **flags):
            body, meta = self.addon_fixture({name: 0o755}, **{name: code, clip: media})
            with mock.patch.object(pair, 'code_hash', return_value='5'*40):
                pair.addon(body, meta | opts | flags, self.base)

        check(v10)
        check(v9, av_delivery=False)
        for key in ('av_probe', 'av_local', 'av_hd', 'av_hd_hevc', 'muted_adsp', 'av_delivery'):
            for value in (False, 1, None):
                with self.assertRaises(ValueError, msg=(key, value)):
                    check(v10, **{key: value})
        for code in (v9, v9 + counter, v9 + flag, v10.replace(b'marker_info', b'')):
            with self.assertRaises(ValueError):
                check(code)
        with self.assertRaises(ValueError):
            check(v10, av_marker_stats=True)

    def test_heic_provider_requires_the_corresponding_image(self):
        # Keep the report dialect tied to the real CLI. app_probe is
        # an argparse destination, whereas the persisted key is app_media.
        import runpy
        rgb = runpy.run_path(str(BOARD / 'tests/test_ipados27_app_rgb_capture91.py'))
        case = rgb['RGBCapture']()
        case.setUpClass()
        _, packed, _ = case.pack(rgb['PAIR'], rgb['MODE'])
        opts = {k: v for k, v in packed.items() if k.startswith('app_')}
        self.assertIs(opts['app_media'], True)
        self.assertNotIn('app_probe', opts)
        name = 'wifi-bin/tb321fu-app27'
        code = b'heic_rgb\0rgbOK\0rgbPixels\0_CGDataProviderCopyData\0'
        def check(data, mode=0o755, **flags):
            blob, meta = self.addon_fixture({name: mode}, **({name: data} if data is not None else {}))
            with mock.patch.object(pair, 'code_hash', return_value='5'*40):
                pair.addon(blob, meta | opts | flags, self.base)
        check(code)
        check(b'old', app_heic_rgb=False)
        for body in (None, b'old', code + b'fill_rgba', code.replace(b'rgbOK', b''),
                     code.replace(b'CGDataProviderCopyData', b'')):
            with self.assertRaises(ValueError):
                check(body)
        for change in (dict(mode=0o644), dict(app_heic_rgb=1), dict(app_image_pair=False),
                       dict(app_media=False, app_probe=True), dict(app_media=1),
                       dict(app_text_profile=True), dict(app_image_eager=True), dict(app_heic_rgb=False)):
            with self.assertRaises(ValueError):
                check(code, **change)

    def test_local_code_digest_matches_archive(self):
        blob, meta = self.addon_fixture()
        with mock.patch.object(pair, 'code_hash', return_value='5'*40):
            pair.addon(blob, meta, self.base)
            with self.assertRaises(ValueError):
                pair.addon(blob, dict(meta, addon_cdhashes=['6'*40]), self.base)
            with self.assertRaises(ValueError):
                pair.addon(blob, dict(meta, addon_files=list(reversed(meta['addon_files']))), self.base)


if __name__ == '__main__':
    unittest.main()
