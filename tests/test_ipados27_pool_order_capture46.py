# SPDX-License-Identifier: BSD-2-Clause-Patent
"""The eight first-image sessions are distinct from the eight negotiation sessions."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / 'test_ipados27_video_negotiation26.py'))
GATES = runpy.run_path(str(HERE / 'test_ipados27_video_negotiation_gates26.py'))
RAW = runpy.run_path(str(HERE / 'test_ipados27_results25.py'))
encode, evaluate, live = (BASE[k] for k in ('encode', 'evaluate', 'video_for_image'))
OPTIONS = dict(seconds=95, muted_adsp=True, video=True, video_pool_order=True)
ORDER = [('none1', 264), ('read1', 265), ('read1', 264), ('none1', 265),
         ('read2', 264), ('none2', 265), ('none2', 264), ('read2', 265)]


def control():
    return [dict(version=1, probe='pool_order', platform='ipados', mode=mode, codec=codec,
                 t=45, us=1000 + i, query=[0, 1] if mode.startswith('read') else None, hardware=True,
                 stage=0, status=0, skip=None, steps=[list(BASE['NORMAL'])])
            for i, (mode, codec) in enumerate(ORDER)]


class PoolOrderCapture(unittest.TestCase):
    def test_staging_and_image(self):
        helper = GATES['NegotiationGates']
        helper.setUpClass()
        gates = helper()
        flag = '--video-pool-order'
        args = GATES['BASE'] + [GATES['VIDEO'], flag]
        for missing in args[:-1]:
            gates.reject([a for a in args if a != missing])
        for key in ('--video-negotiation', '--video-colors', '--video-software', '--async-video',
                    '--vt-fixture', '--extra-arg=vt-direct=2', '--extra-arg=tb-vf=1',
                    '--perf-probe', '--app-probe', '--cv-probe', '--frame-probe', '--draw-probe',
                    '--swdecode-probe', '--av-probe'):
            gates.reject([*args, key])
        kwargs, report, opts = gates.simulate(flag)
        self.assertEqual(kwargs, dict(pool_order=True))
        self.assertTrue(report['video_pool_order'] is True and opts['video_pool_order'] is True)
        self.assertEqual(report['variants'], gates.simulate('--video-negotiation')[1]['variants'])
        self.assertEqual(len(live(encode(control()), opts)), 8)
        for flag in ('video_negotiation', 'video_colors', 'video_software', 'async_video', 'av_local', 'frame_local'):
            with self.assertRaises(ValueError):
                gates.options(dict(report, **{flag: True}))
        for wrong in (None, 0, 1, '1'):
            with self.assertRaises(ValueError):
                gates.options(dict(report, video_pool_order=wrong))

    def test_mode_and_identity(self):
        payload = encode(control())
        for change in (dict(seconds=90), dict(seconds=95.0), dict(video_pool_order=False),
                       dict(muted_adsp=False), dict(video=False), dict(video_colors=True), dict(app=True),
                       dict(video_negotiation=True), dict(video_pool_order=1), dict(vt_fixture=True)):
            with self.assertRaises(ValueError):
                live(payload, dict(OPTIONS, **change))
        with self.assertRaises(ValueError):
            live(payload, BASE['MODE'])
        with self.assertRaises(ValueError):
            live(encode(BASE['control']()), OPTIONS)
        for bad in (payload[:-1], payload.rjust(4097), encode(control()[1:]),
                    payload.replace(b'"stage":0', b'"stage":0,"stage":0', 1),
                    payload.replace(b'"ipados"', b'"macos"'), encode(control()[::-1])):
            with self.assertRaises(ValueError):
                live(bad, OPTIONS)

    def test_separate_query_image_hardware_and_pixels(self):
        rows = control()
        good = evaluate(live(encode(rows), OPTIONS), BASE['AUX'])
        self.assertTrue(good['ok'])
        self.assertEqual(set(good['required_minimum'].values()), {8})
        rows[1].update(query=[-12900, 0])
        rows[2].update(stage=9, status=-12911, steps=[[0, 0, 1, -12911, 0, 0, 7, 0, 0]])
        rows[3].update(hardware=None)
        parsed = live(encode(rows), OPTIONS)
        report = evaluate(parsed, BASE['AUX'])
        self.assertFalse(report['ok'])
        self.assertEqual(report['failed_clips'], ['read1/265', 'read1/264'])
        self.assertEqual(report['pool_order'], parsed)
        self.assertEqual(set(report['required_minimum'].values()), {7})
        self.assertIs(parsed[1]['query_ok'], False)
        self.assertIs(parsed[1]['decode_ok'], True)
        self.assertIs(parsed[2]['query_ok'], True)
        self.assertIs(parsed[2]['decode_ok'], False)
        self.assertEqual(parsed[2]['images'], 0)
        self.assertIs(parsed[2]['hardware'], True)
        self.assertIsNone(parsed[3]['hardware'])

    def test_replay_requires_identical_wire_types(self):
        case = RAW['Results']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.save('image', OPTIONS)
        case.capture(*(RAW['snapshot'](t, aux=BASE['AUX']) for t in range(5, 91, 5)))
        data = json.loads((case.folder / 'live.json').read_bytes())
        payload = encode(control())
        (case.folder / 'video.jsonl').write_bytes(payload)
        data['video'] = evaluate(live(payload, OPTIONS), data['snapshots'][-1]['auxiliaryTerminal'])
        case.save('live', data)
        result = RAW['summarize'](case.folder)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(result['video']['pool_order'], data['video']['pool_order'])
        for change in ({'images': True}, {'query_ok': 1}, {'t': 50}, {'steps': []}):
            modified = deepcopy(data)
            modified['video']['pool_order'][1].update(change)
            case.save('live', modified)
            with self.assertRaises(ValueError):
                RAW['summarize'](case.folder)
