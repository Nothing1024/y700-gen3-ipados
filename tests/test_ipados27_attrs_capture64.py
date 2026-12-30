# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Keep public pool attribute evidence bound to its selected image and callback."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

D = Path(__file__).resolve().parent
V1 = runpy.run_path(str(D/'test_ipados27_layout_capture62.py'))
V2 = runpy.run_path(str(D/'test_ipados27_vt_attrs64.py'))
read, CLI, RAW, POOL, evaluate, encode = (V1[k] for k in ('read', 'CLI', 'RAW', 'POOL', 'evaluate', 'encode'))
OPTIONS = dict(V1['OPTIONS'], video_attrs=True)


class Attributes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gates = CLI['NegotiationGates']()
        cls.gates.setUpClass()

    def test_bound_to_layout(self):
        flags = ['--video-layout', '--video-attrs']
        args = [*CLI['BASE'], CLI['VIDEO'], *flags]
        for opt in args[:-1]:
            self.gates.reject([s for s in args if s != opt])
        for conflict in ('--video-raster', '--video-pool-order', '--video-negotiation', '--video-colors',
                         '--no-iris', '--cv-probe', '--swdecode-probe', '--frame-probe', '--autoreset=90'):
            self.gates.reject([*args, conflict])
        build, report, opts = self.gates.simulate(*flags)
        self.assertEqual(build, dict(layout=True, attrs=True))
        self.assertIs(opts.get('video_attrs'), True)
        self.assertIs(report.get('video_attrs'), True)
        kwargs, prior, old = self.gates.simulate(flags[0])
        self.assertEqual(kwargs, dict(layout=True))
        self.assertNotIn('video_attrs', old)
        self.assertNotIn('video_attrs', prior)
        self.assertEqual(prior['variants'], report['variants'])
        for cfg in [dict(video_layout=False), *(dict(video_attrs=x) for x in (None, 1, 0, [], {}, 'yes'))]:
            with self.assertRaises(ValueError):
                self.gates.options(report | cfg)
            with self.assertRaises(ValueError):
                read(encode([V2['rejected']()]), OPTIONS | cfg)
        for c in (V1['missing'](), V1['control']()):
            with self.assertRaises(ValueError):
                read(encode([c]), opts)
            with self.assertRaises(ValueError):
                read(encode([dict(c, version=2, evidence=None)]), old)
            result = evaluate(read(encode([dict(c, version=2, evidence=None)]), opts), POOL['BASE']['AUX'])
            self.assertEqual(result['ok'], c['stage'] == 0)

    def test_projection_and_replay(self):
        case = RAW['Results']()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.save('image', OPTIONS)
        case.capture(*(RAW['snapshot'](t, aux=POOL['BASE']['AUX']) for t in range(5,91,5)))
        live = json.loads((case.folder/'live.json').read_bytes())
        report = V2['rejected']()
        buf = encode([report])
        path = case.folder/'video.jsonl'
        path.write_bytes(buf)
        live['video'] = evaluate(read(buf, OPTIONS), live['snapshots'][-1]['auxiliaryTerminal'])
        case.save('live', live)
        checked = RAW['summarize'](case.folder)
        self.assertFalse(checked['capture_and_probes_ok'])
        row, = checked['video']['layout']
        self.assertEqual(row['evidence'], report['evidence'])
        self.assertEqual((row['status'], row['images'], row['layout']['stop']), (-12911, 0, 'attributes'))
        wrong = deepcopy(live)
        wrong['video']['layout'][0]['evidence']['size'][0] += 1
        case.save('live', wrong)
        with self.assertRaises(ValueError):
            RAW['summarize'](case.folder)
        case.save('live', live)
        for bad in (encode([V1['control']()]), encode([report | dict(evidence=None)]), buf[:-1], buf + buf):
            path.write_bytes(bad)
            with self.assertRaises(ValueError):
                RAW['summarize'](case.folder)
