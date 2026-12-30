# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bounded preroll of a single HEVC packet. All image deadlines stay fixed."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

folder = Path(__file__).resolve().parent
prior = runpy.run_path(str(folder/'test_ipados27_frame_rows180_26.py'))
wire, parse, line, build, local, pack = (prior[k] for k in ('wire','parse','line','build','local','pack'))
flags = dict(prior['flags'], lead=True)


def handoff(early):
    q = dict(prior['report'](), version=23)
    slot = q['clips'][1]['slots'][0]
    due = slot[0]
    slot[0] -= early
    verified = slot[0] + q['clips'][1]['first_us'][0]
    q['switch_us'] = [verified, max(due, verified)]
    return q


def data(q, stop='done'):
    marks = prior['base']['base']['progress'](stop)
    for row in marks:
        row['v'] = 23
        if row['step'] == 'pace265-0':
            row['us'] -= 12000
    return b''.join(map(line, marks)) + line(q)


class Lead(unittest.TestCase):
    def test_exact_boundaries(self):
        for n in (12000, 11999, 1001, 1000, 999, 1, 0, -1):
            r = handoff(n)
            self.assertEqual(parse(data(r)), r)
            self.assertLess(len(data(r)), 4096)
        for n in (12001, 13000, 90000):
            with self.assertRaises(ValueError):
                parse(data(handoff(n)))
        r = handoff(12000)
        r['clips'][1]['slots'][1][0] -= 1
        with self.assertRaises(ValueError):
            parse(data(r))
        r = handoff(12000)
        r['clips'][0]['slots'][-1][1] = r['clips'][1]['slots'][0][0]+1
        with self.assertRaises(ValueError):
            parse(data(r))
        with self.assertRaises(ValueError):
            parse(prior['data'](dict(r, version=22)))
        with self.assertRaises(ValueError):
            parse(data(dict(prior['report'](), version=23)))

    def test_no_early_draw_or_hidden_hold(self):
        for n, k, delta in ((12000,0,-1),(12000,0,1),(12000,1,-1),
                            (12000,1,6000),(0,1,1),(0,1,-1)):
            r = handoff(n)
            r['switch_us'][k] += delta
            with self.assertRaises(ValueError):
                parse(data(r))
        for s in ([0,0], [], True, [False,1], [1,2,3], [None,0], [1,2.0]):
            with self.assertRaises(ValueError):
                parse(data(dict(handoff(12000), switch_us=s)))
        # A held interval cannot also count as execution.
        q = handoff(12000)
        q['clips'][1]['first_us'][3] = 10000
        with self.assertRaises(ValueError):
            parse(data(q))

    def test_clock_stop_with_a_checked_raw_frame(self):
        q = dict(handoff(12000), ok=False, status='clock', pairs_us=[], switch_us=[0,0])
        c = q['clips'][1]
        c.update(stage='clock', frames=1, crc32=wire['MOTION_YUV_PREFIX'][1][1], drawn=0,
                 output_crc32=0, source_crc32=0, checked=0, commands=0, phase_us=[0]*5,
                 first_us=[0]*5, slots=[])
        self.assertEqual(parse(data(q, 'pace265-0')), q)
        with self.assertRaises(ValueError):
            parse(data(dict(q,switch_us=[1151665,1151666]),'pace265-0'))
        c.update(frames=2, crc32=wire['MOTION_YUV_PREFIX'][1][2])
        with self.assertRaises(ValueError):
            parse(data(q, 'pace265-0'))

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires Apple SDK and verified NEON libraries')
    def test_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            exe = build['build_executable'](d/'host',host=True,**flags)
            for name, raw in build['fixtures'](motion=True).items():
                (d/name).write_bytes(raw)
            p = subprocess.run([exe,'--host-test'], env=local['BASE']['ENV'],
                               check=True, capture_output=True, timeout=12)
            r = wire['_parse_stream'](p.stdout,host=True)
            self.assertEqual((r['version'],r['ok'],r['stripes']),(23,True,4))
            left,right = r['clips']
            due = left['slots'][0][1]+29*1000000//30
            start,end = right['slots'][0]
            self.assertGreaterEqual(start,max(left['slots'][-1][1],due-12000))
            verified,draw = r['switch_us']
            self.assertEqual(verified,start+right['first_us'][0])
            self.assertGreaterEqual(draw,max(verified,due))
            self.assertLess(draw,end)
            self.assertEqual(left['checked']+right['checked'],221184000)
            self.assertEqual(left['commands']+right['commands'],240)

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-iphoneos-neon/receipt.json').exists(),
                         'Requires Apple SDK and verified NEON libraries')
    def test_device_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = build['build_executable'](Path(tmp)/'ios',**flags)
            self.assertIn(b'"switch_us"',exe.read_bytes())


class LeadPack(unittest.TestCase):
    def test_explicit_only(self):
        motion = pack['FrameMotion']()
        motion.setUpClass()
        base = motion.base
        old_args = pack['V21']+['--frame-rows180']
        new_args = old_args+['--frame-lead']
        with patch.dict(motion.simulate.__globals__,V21=old_args):
            old,before,opts = motion.simulate()
        with patch.dict(motion.simulate.__globals__,V21=new_args):
            new,after,current = motion.simulate()
        self.assertEqual(new,dict(old,lead=True))
        self.assertEqual(current,dict(opts,frame_lead=True))
        self.assertEqual(before['variants'],after['variants'])
        self.assertEqual(before['addon_files'],after['addon_files'])
        self.assertIs(after['frame_lead'],True)
        for options, version in ((opts,22),(current,23)):
            base.live.check_probe_mode('frame',dict(t=45,version=version),options)
            for wrong in {19,20,21,22,23,24}-{version}:
                with self.assertRaises(ValueError):
                    base.live.check_probe_mode('frame',dict(t=45,version=wrong),options)
        for key in flags.keys()-{'lead'}:
            with self.assertRaises(ValueError):
                build['build_executable'](None,**(flags|{key:False}))
        for bad in (None,1,'yes'):
            with self.assertRaises(ValueError):
                build['build_executable'](None, **(flags|{'lead':bad}))
            with self.assertRaises(ValueError):
                base.options(dict(after,frame_lead=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([],None,video=False,frame_lead=bad)
        for key in ('frame_rows180','frame_motion','frame_deadlines','frame_paced','frame_local'):
            with self.assertRaises(ValueError):
                base.options(dict(after,**{key:False}))
        harness = pack['LOCAL']['HARNESS']
        full = harness['BASE']+harness['SINGLE']+new_args
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg!=flag])


if __name__ == '__main__':
    unittest.main()
