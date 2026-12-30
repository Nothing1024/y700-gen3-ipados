# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the probe launchd jobs offline, without an Apple image or build tree."""
import contextlib
import io
import json
from pathlib import Path
import plistlib
import runpy
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
PACK = runpy.run_path(str(SCRIPTS / 'pack-tb321fu-ipados27-gate2.py'))
import tb321fu_ipados27_live as live


class GpuModes(unittest.TestCase):
    @mock.patch.object(live, 'verify_live_image', return_value='1' * 64)
    def test_offline_controls_and_incompatible_options(self, verify):
        def load(**fields):
            report = dict(kernel_sha256='2' * 64, audio_workers_disabled=True,
                          variants=dict(live=dict(kernel_args='autoreset=95 tb-fb=3 tb-live=1 tb-g2=2 tb321fu-iris33=1')),
                          addon_files=[f'wifi-bin/tb321fu-{n}27' for n in ('telemetry', 'gpu', 'cpu')])
            sidecar.write_text(json.dumps({**report, **fields}))
            return live.config(image)

        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / 'test_live.img'
            sidecar = Path(td) / 'test_report.json'
            vsc = load(gpu_no_vsc=True)
            self.assertTrue(vsc['gpu_no_vsc'])
            self.assertFalse(vsc['gpu_no_ubwc'])
            metal = dict(metal_lab='nodraw', metal_executable_sha256='a' * 64)
            self.assertEqual(load(**metal)['metal_lab'], 'nodraw')
            av_files = ['wifi-bin/tb321fu-telemetry27', 'wifi-bin/tb321fu-av27']
            local_files = av_files + ['wifi-bin/' + f for f in live.av_fixtures()]
            local = load(addon_files=local_files, av_probe=True, av_local=True)
            live.check_probe_mode('av', dict(version=3, t=45), local)
            markers = load(addon_files=local_files, av_probe=True, av_local=True, av_marker_stats=True)
            live.check_probe_mode('av', dict(version=4, t=45), markers)
            for option, version in ((markers, 3), (local, 4)):
                with self.assertRaises(ValueError):
                    live.check_probe_mode('av', dict(version=version, t=45), option)
            with self.assertRaises(ValueError):
                live.check_probe_mode('av', dict(version=2, t=45), local)
            self.assertEqual(live.enabled_probes(load(addon_files=av_files, av_probe=True)), ['av'])
            self.assertEqual(live.enabled_probes(load(**metal, addon_files=av_files, av_probe=True)), ['av'])
            self.assertEqual(live.enabled_probes(load(**metal, addon_files=av_files[:1])), [])
            vt_files = ['wifi-bin/tb321fu-telemetry27', 'wifi-bin/tb321fu-video27']
            sw_files = [vt_files[0], 'wifi-bin/tb321fu-swdecode27']
            frame_files = [vt_files[0], 'wifi-bin/tb321fu-frame27']
            frame_metal = dict(metal, metal_lab='small')
            frame = load(**frame_metal, addon_files=frame_files, frame_probe=True)
            self.assertEqual(live.enabled_probes(frame), ['frame'])
            self.assertEqual(live.PORTS['frame'], 43281)
            opts = dict(frame_metal, addon_files=frame_files, frame_probe=True, frame_progress=True,
                        frame_deferred=True, frame_compact=True, frame_all=True)
            self.assertNotIn('frame_all', frame)
            live.check_probe_mode('frame', dict(version=5, t=45), load(**opts))
            for flag in ('frame_progress', 'frame_deferred', 'frame_compact', 'frame_probe'):
                with self.subTest(flag=flag), self.assertRaises(ValueError):
                    load(**dict(opts, **{flag: False}))
            for bad in (1, None, 'true'):
                with self.assertRaises(ValueError):
                    load(**dict(opts, frame_all=bad))
            self.assertEqual(live.enabled_probes(load(addon_files=sw_files, swdecode_probe=True)), ['swdecode'])
            for neon in (False, True):
                cfg = load(addon_files=sw_files, swdecode_probe=True, swdecode_neon=neon)
                for version, engine in ((1, 'ffmpeg-9.0.2-software'), (2, 'ffmpeg-9.0.2-neon')):
                    record = dict(version=version, engine=engine, t=45)
                    if neon == (version == 2):
                        live.check_probe_mode('swdecode', record, cfg)
                    else:
                        with self.assertRaises(ValueError):
                            live.check_probe_mode('swdecode', record, cfg)
            soft = load(addon_files=vt_files, video_software=True)
            self.assertTrue(soft['video_software'])
            with mock.patch.object(live, 'parse_video', return_value=[{'probe': 'software'}] * 4):
                self.assertEqual(len(live.video_for_image(b'', soft)), 4)
                with self.assertRaises(ValueError):
                    live.video_for_image(b'', {})
            draw_files = ['wifi-bin/tb321fu-telemetry27', 'wifi-bin/tb321fu-draw27']
            draw = load(addon_files=draw_files, draw_probe=True, draw_no_vsc=True)
            self.assertEqual(live.enabled_probes(draw), ['draw'])
            self.assertTrue(draw['draw_no_vsc'])
            self.assertEqual(live.PORTS['draw'], 43278)
            offline = load(addon_files=draw_files, draw_probe=True, draw_offline=True)
            live.check_probe_mode('draw', dict(version=2, t=70), offline)
            triple = load(addon_files=draw_files, draw_probe=True, draw_offline=True, draw_triple=True)
            live.check_probe_mode('draw', dict(version=3, t=45), triple)
            for cfg, version in ((triple, 2), (triple, 1), (offline, 3)):
                with self.assertRaises(ValueError):
                    live.check_probe_mode('draw', dict(version=version, t=45), cfg)
            with self.assertRaises(ValueError):
                live.check_probe_mode('draw', dict(version=1, t=70), offline)
            for invalid in (dict(gpu_no_vsc=True, gpu_copy=True),
                            dict(gpu_no_ubwc=True, gpu_no_vsc=True),
                            dict(gpu_no_vsc=1), dict(metal_lab='nodraw'),
                            dict(**metal, gpu_no_vsc=True), dict(**metal, gpu_submit='gcd'),
                            dict(addon_files=av_files),
                            dict(addon_files=av_files, av_probe=True, av_marker_stats=True),
                            dict(addon_files=local_files, av_probe=True, av_local=True, av_marker_stats=1),
                            dict(addon_files=av_files, av_probe=True, av_local=True),
                            dict(addon_files=local_files, av_probe=True),
                            dict(addon_files=local_files * 2, av_probe=True, av_local=True),
                            dict(addon_files=draw_files), dict(draw_no_vsc=True),
                            dict(video_software=True), dict(video_software=1, addon_files=vt_files),
                            dict(addon_files=sw_files), dict(swdecode_probe=True),
                            dict(**frame_metal, addon_files=frame_files),
                            dict(**frame_metal, addon_files=frame_files, frame_probe=1),
                            dict(**metal, addon_files=frame_files, frame_probe=True),
                            dict(**frame_metal, addon_files=frame_files + sw_files[1:],
                                 frame_probe=True, swdecode_probe=True),
                            dict(swdecode_neon=True), dict(swdecode_probe=True, swdecode_neon=1, addon_files=sw_files),
                            dict(swdecode_probe=True, addon_files=sw_files + vt_files[1:]),
                            dict(addon_files=vt_files, video_software=True, async_video=True),
                            dict(draw_offline=True), dict(early_telemetry=1),
                            dict(addon_files=draw_files, draw_probe=True, draw_triple=True),
                            dict(addon_files=draw_files, draw_probe=True, draw_triple=1, draw_offline=True),
                            dict(addon_files=draw_files, draw_probe=True, draw_triple=True,
                                 draw_offline=True, draw_no_vsc=True),
                            dict(**metal, addon_files=draw_files, draw_probe=True, draw_no_vsc=True),
                            dict(addon_files=draw_files, draw_probe=True, draw_no_vsc=1),
                            dict(addon_files=draw_files + av_files[1:], draw_probe=True, av_probe=True),
                            dict(av_probe=True, addon_files=av_files+['wifi-bin/tb321fu-cv27']),
                            dict(av_probe=True, addon_files=av_files, cpu_qos=True)):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    load(**invalid)

    def test_same_boot_and_workload(self):
        opts = dict(seconds=95)
        gpu = dict(version=4, mode='poll', work='full', t=70, status='ok', ok=True)
        live.check_probe_mode('gpu', gpu, opts)
        live.check_probe_mode('gpu', dict(gpu, status='thermal', ok=False), dict(opts, gpu_supervise=True))
        live.check_probe_mode('gpu', dict(gpu, version=5, child='exit_ok'), dict(opts, gpu_supervise=True))
        for kind, sample, flags in [
                ('cpu', dict(t=50, v=2), {}), ('cpu', dict(t=45), dict(cpu_qos=True)),
                ('app', dict(t=45, late=dict(t=80)), dict(seconds=75)),
                ('av', dict(t=100), {}), ('gpu', gpu, dict(gpu_callback=True)),
                ('gpu', gpu, dict(gpu_copy=True)), ('gpu', gpu, dict(gpu_supervise=True)),
                ('gpu', dict(gpu, version=5), dict(gpu_supervise=True)),
                ('gpu', dict(gpu, version=5, child='exit_ok'), {}), ('gpu', dict(gpu, t=-5), {})]:
            with self.subTest(sample=sample, flags=flags), self.assertRaises(ValueError):
                live.check_probe_mode(kind, sample, {**opts, **flags})

    def test_mute_and_transport(self):
        for end in ('reset', 'timeout', None, 'eof'):
            record = dict(transport=dict(gpu=dict(end=end)))
            self.assertEqual(live.complete_stream(record, 'gpu'), end == 'eof')
        self.assertFalse(live.complete_stream({}, 'gpu'))
        def row(**audio):
            return dict(radio_samples=[dict(audio=audio)])
        self.assertTrue(live.audio_silent([row(sent=0, done=0)]))
        self.assertFalse(live.audio_silent([row(sent=0), row(starts=1), row(done=0)]))
        self.assertFalse(live.audio_silent([]))

    def test_probe_only_options(self):
        for args in (['--cpu-qos'], ['--gpu-copy'], ['--gpu-submit=inline'], ['--gpu-submit=gcd'],
                     ['--swdecode-neon'], ['--frame-progress'], ['--frame-deferred'], ['--frame-compact'],
                     ['--frame-all'], ['--frame-probe', '--frame-progress', '--frame-deferred', '--frame-all',
                                       '--metal-lab=small', '--live-only', '--live-telemetry',
                                       '--extra-arg=tb-g2=2', '--autoreset=95'],
                     ['--frame-probe'], ['--frame-probe', '--live-only', '--live-telemetry',
                                         '--extra-arg=tb-g2=2', '--autoreset=95'],
                     ['--frame-probe', '--metal-lab=small', '--swdecode-probe', '--live-only',
                      '--live-telemetry', '--extra-arg=tb-g2=2', '--autoreset=95'],
                     ['--draw-triple'], ['--draw-triple', '--draw-probe', '--live-telemetry', '--live-only',
                                        '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--gpu-no-ubwc'], ['--gpu-no-vsc'], ['--av-probe'], ['--metal-lab=nodraw'],
                     ['--draw-offline'], ['--video-software'], ['--draw-no-vsc'], ['--draw-probe'],
                     ['--av-local'], ['--swdecode-probe'], ['--swdecode-probe', '--draw-probe', '--live-only',
                      '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--video-software', '--video-probe', '--async-video', '--live-only',
                      '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--draw-probe', '--perf-probe', '--live-only',
                      '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--metal-lab=nodraw', '--full', '--live-only', '--live-telemetry', '--autoreset=95',
                      '--extra-arg=tb-g2=2'],
                     ['--metal-lab=nodraw', '--muted', '--live-only', '--live-telemetry', '--autoreset=90',
                      '--extra-arg=tb-g2=2'],
                     ['--gpu-no-ubwc', '--gpu-no-vsc', '--perf-probe', '--live-only',
                      '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--av-probe', '--app-probe', '--live-only', '--live-telemetry',
                      '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--gpu-no-ubwc', '--gpu-submit=gcd', '--perf-probe', '--live-only',
                      '--live-telemetry', '--autoreset=95', '--extra-arg=tb-g2=2'],
                     ['--perf-probe', '--gpu-copy', '--gpu-callback'],
                     ['--gpu-supervise'], ['--gpu-submit=INVALID'],
                     ['--gpu-supervise', '--gpu-submit=inline', '--perf-probe', '--live-telemetry',
                      '--live-only', '--autoreset=95', '--extra-arg=tb-g2=2']):
            with self.subTest(args=args), mock.patch.object(sys, 'argv', ['pack', *args]), \
                 contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                PACK['main']()
            self.assertEqual(e.exception.code, 2)

    def test_gpu_environment_is_local_to_one_job(self):
        def merge(src, daemons, cache):
            cache.parent.mkdir()
            cache.write_bytes(b'test cache')
            cache.with_suffix('.plist.sig').write_bytes(b'test sig')
            jobs.update({f.stem.split('.')[-1]: plistlib.loads(f.read_bytes())
                         for f in daemons.glob('*.plist')})
            return dict(original_entries_preserved=True, added_jobs=list(jobs))

        def loader(script):
            if script.endswith('build-boot-runtime.py'):
                return dict(verified_cdhash=mock.Mock(), merge_launchd_cache=merge,
                            sign_launchd_cache=mock.Mock())
            name = Path(script).parent.name

            def build(path, **kwargs):
                binary = path / 'bin' / name
                binary.parent.mkdir(exist_ok=True)
                binary.write_bytes(b'test')
                builds[name] = kwargs
                if name.endswith('telemetry27'):
                    (path / 'daemons').mkdir()
                    (path / 'daemons/telemetry27.plist').write_bytes(plistlib.dumps({}))
                    return dict(binary=binary)
                return binary

            return dict(build=build)

        for mode, env in (('default', {}), ('inline', {'NM_V2_INLINE_COMMIT_MAX_OPS': '1'}),
                          ('gcd', {'NM_V2_GCD_SUBMIT': '1'})):
            jobs, builds = {}, {}
            supervise = mode == 'default'
            with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
                PACK['stage_live_tools']([], root, video=False, perf=True, cpu_qos=True,
                                         gpu_supervise=supervise, gpu_copy=not supervise,
                                         gpu_submit=mode)
            self.assertEqual(set(jobs), {'telemetry27', 'gpu27', 'cpu27'})
            self.assertEqual(builds['tb321fu-gpu27'], {'supervise' if supervise else 'copy_only': True})
            self.assertEqual(builds['tb321fu-cpu27'], {'qos_pair': True})
            for name, job in jobs.items():
                self.assertEqual(job.get('EnvironmentVariables', {}), env if name == 'gpu27' else {})
                if name != 'telemetry27':
                    self.assertEqual(job['UserName'], 'mobile')
                    self.assertFalse(job['KeepAlive'])
        for av, ubwc, vsc in ((False, True, False), (False, False, True), (True, False, False)):
            jobs, builds = {}, {}
            with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
                PACK['stage_live_tools']([], root, video=False, perf=not av,
                                         gpu_no_ubwc=ubwc, gpu_no_vsc=vsc, av=av)
            self.assertEqual(set(jobs), {'telemetry27', 'av27'} if av else
                             {'telemetry27', 'cpu27', 'gpu27'})
            key = 'NATIVE_METAL_DISABLE_HW_VSC' if vsc else 'NATIVE_METAL_DISABLE_UBWC'
            for name, job in jobs.items():
                self.assertEqual(job.get('EnvironmentVariables', {}),
                                 {key: '1'} if name == 'gpu27' else {})
            if av:
                self.assertEqual(jobs['av27']['UserName'], 'mobile')
                self.assertEqual(jobs['av27']['ProgramArguments'], ['/usr/libexec/tb321fu-av27', '--timed-probe'])
        for vsc in (True, False):
            jobs, builds = {}, {}
            with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
                PACK['stage_live_tools']([], root, video=False, draw=True, draw_no_vsc=vsc, draw_offline=not vsc)
            self.assertEqual(builds['tb321fu-draw27'], {} if vsc else {'offline': True})
            self.assertEqual(set(jobs), {'telemetry27', 'draw27'})
            self.assertEqual(jobs['draw27']['UserName'], 'mobile')
            self.assertEqual(jobs['draw27']['ProgramArguments'], ['/usr/libexec/tb321fu-draw27', '--timed-probe'])
            self.assertEqual(jobs['draw27'].get('EnvironmentVariables', {}),
                             {'NATIVE_METAL_DISABLE_HW_VSC': '1'} if vsc else {})
            self.assertNotIn('EnvironmentVariables', jobs['telemetry27'])
        jobs, builds = {}, {}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
            PACK['stage_live_tools']([], root, video=True, video_software=True)
        self.assertEqual(builds['tb321fu-video27'], {'compare_software': True})
        self.assertEqual(set(jobs), {'telemetry27', 'video27'})
        jobs, builds = {}, {}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
            PACK['stage_live_tools']([], root, video=False, swdecode=True)
        self.assertEqual(set(jobs), {'telemetry27', 'swdecode27'})
        self.assertEqual(jobs['swdecode27']['UserName'], 'mobile')
        self.assertEqual(builds['tb321fu-swdecode27'], {})
        jobs, builds = {}, {}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
            PACK['stage_live_tools']([], root, video=False, swdecode=True, swdecode_neon=True)
        self.assertEqual(builds['tb321fu-swdecode27'], {'neon': True})
        self.assertEqual(set(jobs), {'telemetry27', 'swdecode27'})
        jobs, builds = {}, {}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
            PACK['stage_live_tools']([], root, video=False, draw=True, draw_offline=True, draw_triple=True)
        self.assertEqual(builds['tb321fu-draw27'], {'offline': True, 'triple': True})
        self.assertEqual(set(jobs), {'telemetry27', 'draw27'})
        jobs, builds = {}, {}
        with tempfile.TemporaryDirectory() as root, mock.patch.object(runpy, 'run_path', loader):
            PACK['stage_live_tools']([], root, video=False, frame=True)
        self.assertEqual(set(jobs), {'telemetry27', 'frame27'})
        self.assertEqual(jobs['frame27']['UserName'], 'mobile')
        self.assertEqual(jobs['frame27']['ProgramArguments'], ['/usr/libexec/tb321fu-frame27', '--timed-probe'])
        self.assertNotIn('EnvironmentVariables', jobs['frame27'])
