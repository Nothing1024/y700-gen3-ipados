# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline tests. No I/O on a device and no actual media."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'scripts'))
import tb321fu_ipados27_gate2 as gate
import tb321fu_ipados27_live as live

old = runpy.run_path(str(HERE / 'test_ipados27_cv27.py'))
parse, encode = old['parse'], old['line']


def sample():
    r = old['v3']()
    stats = [[0]*13, [0]*13]
    for count in (1, 12, 14):
        stats.append([2, 1, 1, 1, 1, 0, 1, 1, 0, count, count, 0, 0])
    return dict(r, version=4, observe=dict(read_errno=[0]*5, stats=stats, metal=[0, 1, 0, 1, 0, 1, 1, 1]))


class Observation(unittest.TestCase):
    def test_round_trip_and_gate(self):
        for report in (old['report'](), old['v2'](), old['v3'](), sample()):
            parsed = parse(encode(report))
            self.assertEqual(parsed, report)
            mode = report['version'] == 4
            live.check_probe_mode('cv', parsed, dict(cv_surface=mode))
            with self.assertRaises(ValueError):
                live.check_probe_mode('cv', parsed, dict(cv_surface=not mode))
        r = sample()
        r['observe']['stats'][-1][11:] = [2, 0xe00002c1]
        self.assertEqual(parse(encode(r)), r)

    def test_missing_read_or_failed_allocation(self):
        for key in ('observe', 'metal'):
            r = sample()
            if key == 'observe':
                r['observe']['read_errno'][2] = 2
                r['observe']['stats'][2] = [0]*13
            else:
                r['observe']['metal'][4:] = [-6662, 0, 0, 0]
            with self.assertRaises(ValueError):
                parse(encode(r))
            r.update(status=key, ok=False)
            self.assertEqual(parse(encode(r)), r)
        r['observe']['metal'][4:] = [0, 1, 0, 1]
        self.assertFalse(parse(encode(r))['ok'])

    def test_inconsistent_data(self):
        for key, index, value in [('metal', 0, True), ('metal', 0, -(2**31)),
                                  ('metal', 5, 0), ('metal', 2, 5), ('metal', 3, False),
                                  ('read_errno', 0, False), ('read_errno', 4, 5),
                                  ('read_errno', 1, -10), ('stats', 3, [0]*13),
                                  ('stats', 3, [1]*12), ('stats', 1, None)]:
            r = sample()
            r['observe'][key][index] = value
            with self.subTest(key=key, index=index), self.assertRaises(ValueError):
                parse(encode(r))
        for index, value in [(0, 0), (1, 4), (2, 0), (3, 0), (4, 2), (5, True), (6, 0),
                             (7, 0), (8, 1), (9, 13), (10, 15), (11, 2), (12, 2**32)]:
            r = sample()
            r['observe']['stats'][-1][index] = value
            with self.subTest(counter=index), self.assertRaises(ValueError):
                parse(encode(r))
        r = sample()
        r['observe']['extra'] = 1
        with self.assertRaises(ValueError):
            parse(encode(r))

    def test_boot_profile(self):
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True, adsp=2, battery=1, audio=0)
        args = [*features, 'tb-sf=1', 'tb-g2=2', 'tb-fb=3', 'tb-live=1', 'autoreset=95']
        args += [f'{k}={v}' if v else k for k, v in gate.REQUIRED.items()]
        line = ' '.join(args)
        gate.validate_args(line, init=False, features=features, allow_audio=True)
        for x, y in [('tb-sf=1', 'tb-sf=0'), ('autoreset=95', 'autoreset=90'),
                     ('tb-live=1', ''), ('tb-g2=2', 'tb-g2=1'), ('tb-fb=3', 'tb-fb=2'),
                     ('audio=0', 'audio=1'), ('tb-sf=1', 'tb-sf=1 tb-vf=1 vt-direct=2')]:
            with self.subTest(key=x), self.assertRaises(ValueError):
                gate.validate_args(line.replace(x, y), init=False, features=features, allow_audio=True)
        with self.assertRaises(ValueError):
            gate.validate_extra(['tb-sf=1'])

    def test_continuity(self):
        initial = dict(ok=True, build='24A446', sda17_header_matches_backup=True,
                       data=dict(generation=1, pages=100, present_pages=14, first_block_in_sda18=90,
                                 seed_identity_sha256='a'*64, bitmap_sha256='b'*64))
        live.check_continuity(initial, json.loads(json.dumps(initial)))
        for k, v in initial['data'].items():
            r = deepcopy(initial)
            r['data'][k] = v+1 if type(v) is int else 'c'*64
            with self.subTest(changed=k), self.assertRaises(ValueError):
                live.check_continuity(initial, r)
            del r['data'][k]
            with self.subTest(missing=k), self.assertRaises(ValueError):
                live.check_continuity(r, initial)
        initial['data']['generation'] = True
        with self.assertRaises(ValueError):
            live.check_continuity(initial, initial)
