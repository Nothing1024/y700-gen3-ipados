# SPDX-License-Identifier: BSD-2-Clause-Patent
"""v22 phase budgets, four 180-row commands and opt-in gates."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

folder = Path(__file__).resolve().parent
base = runpy.run_path(str(folder/'test_ipados27_frame_motion26.py'))
pack = runpy.run_path(str(folder/'test_ipados27_frame_motion_pack26.py'))
wire, build, parse, local, line = (base[k] for k in ('wire', 'build', 'parse', 'local', 'line'))
flags = dict(base['flags'], rows180=True)


def report():
    r = dict(base['report'](), version=22, stripes=4)
    for c in r['clips']:
        c.update(commands=120, first_us=[1000, 500, 1000, 2500, 1000])
    return r


def data(r, version=22):
    steps = base['base']['progress']()
    return b''.join(line(dict(s, v=version)) for s in steps) + line(r)


class Rows180(unittest.TestCase):
    def test_separate_timings(self):
        q = report()
        self.assertEqual(parse(data(q)), q)
        self.assertLess(len(data(q)), 4096)
        self.assertEqual(len(wire["parse_frame_memory"](data(q))), 28)
        for raw in (data(q, 21), data(dict(q, version=21), 21), data(dict(base['report'](), version=22))):
            with self.assertRaises(ValueError):
                parse(raw)
        for i in (0, 1):
            for bad in ([0]*5, [True]*5, [1]*4, [1]*6, None, [0, 1, 9, -1, 3],
                        [0, 0, 0, 114001, 0], q['clips'][i]['phase_us']):
                row = report()
                row['clips'][i]['first_us'] = bad
                with self.assertRaises(ValueError):
                    parse(data(row))
            row = report()
            del row['clips'][i]['first_us']
            with self.assertRaises(ValueError):
                parse(data(row))
            row = report()
            row['clips'][i]['commands'] = 240
            with self.assertRaises(ValueError):
                parse(data(row))
        with self.assertRaises(ValueError):
            parse(data(dict(q, stripes=8)))
        q['clips'][1]['first_us'] = [10000, 0, 0, 0, 1]  # ten ms interval
        with self.assertRaises(ValueError):
            parse(data(q))
        # Fits the aggregate and first slot. The remaining frames cannot fit.
        q = report()
        q['clips'][1].update(first_us=[1]*5, phase_us=[1, 1, 1, 290002, 1])
        with self.assertRaises(ValueError):
            parse(data(q))
        q['clips'][1]['phase_us'][3] -= 1
        self.assertEqual(parse(data(q)), q)

    def test_options(self):
        for key in flags.keys() - {'rows180'}:
            with self.assertRaises(ValueError):
                build['build_executable'](None, **(flags | {key:False}))
        for bad in (None, 1, 'yes'):
            with self.assertRaises(ValueError):
                build['build_executable'](None, **(flags | {'rows180':bad}))

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires Apple SDK and NEON libraries')
    def test_real_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            path = build['build_executable'](d/'host', host=True, **flags)
            files = build['fixtures'](motion=True)
            for name, raw in files.items():
                (d/name).write_bytes(raw)

            def execute(rc):
                p = subprocess.run([path, '--host-test'], env=local['BASE']['ENV'],
                                   capture_output=True, timeout=12)
                self.assertEqual(p.returncode, rc, (p.stderr, p.stdout[-240:]))
                return wire['_parse_stream'](p.stdout, host=True)

            r = execute(0)
            self.assertTrue(r['ok'])
            self.assertEqual((r['version'], r['stripes']), (22, 4))
            for c, ref in zip(r['clips'], report()['clips']):
                for key in ('commands','checked','drawn','source_crc32','output_crc32','crc32'):
                    self.assertEqual(c[key], ref[key])
                self.assertGreater(sum(c['first_us']), 0)
            (d/sorted(files)[1]).unlink()
            stop = execute(1)
            self.assertEqual(stop['clips'][1]['stage'], 'demux')
            self.assertEqual([c['first_us'] for c in stop['clips']], [[0]*5, [0]*5])

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-iphoneos-neon/receipt.json').exists(),
                         'Requires Apple SDK and NEON libraries')
    def test_device_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = build['build_executable'](Path(tmp)/'device', **flags).read_bytes()
            self.assertIn(b'"first_us":', data)


class Pack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.motion = pack['FrameMotion']()
        cls.motion.setUpClass()

    def test_unchanged_inputs_and_binding(self):
        old, before, prior = self.motion.simulate()
        args = pack['V21'] + ['--frame-rows180']
        with patch.dict(self.motion.simulate.__globals__, V21=args):
            new, after, current = self.motion.simulate()
        self.assertEqual(new, dict(old, rows180=True))
        self.assertEqual(current, dict(prior, frame_rows180=True))
        self.assertIs(after['frame_rows180'], True)
        self.assertEqual(after['variants'], before['variants'])
        self.assertEqual(after['addon_files'], before['addon_files'])
        base = self.motion.base
        for options, v in ((prior, 21), (current, 22)):
            for k in (0, 45):
                base.live.check_probe_mode('frame', dict(t=k, version=v), options)
            for wrong in {19, 20, 21, 22, 23} - {v}:
                with self.assertRaises(ValueError):
                    base.live.check_probe_mode('frame', dict(t=45, version=wrong), options)
        for bad in (1, 'yes', None):
            with self.assertRaises(ValueError):
                base.options(dict(after, frame_rows180=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([], None, video=False, frame_rows180=bad)
        for key in ('frame_motion','frame_deadlines','frame_paced','frame_local'):
            with self.assertRaises(ValueError):
                base.options(dict(after, **{key:False}))
        harness = pack['LOCAL']['HARNESS']
        full = harness['BASE'] + harness['SINGLE'] + args
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg != flag])


if __name__ == '__main__':
    unittest.main()
