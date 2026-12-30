# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Explicit completion and disjoint elapsed spans for the local reader."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

folder = Path(__file__).resolve().parent
prior = runpy.run_path(str(folder/'test_ipados27_frame_lead26.py'))
wire, parse, line, build, local, pack = (prior[k] for k in ('wire','parse','line','build','local','pack'))
flags = dict(prior['flags'], reader_wake=True)


def reader():
    q = dict(prior['handoff'](12000), version=24)
    q['reader_us'] = [[5,10,37,100,0,0,1,row[-1]-153] for row in q['local']]
    return q


def data(q, stop='done'):
    return prior['data'](q, stop).replace(b'"v":23', b'"v":24')


class ReaderWake(unittest.TestCase):
    def test_partition(self):
        r = reader()
        self.assertEqual(parse(data(r)),r)
        self.assertLess(len(data(r)),4096)
        invalid = [True,None,'1',0.0,-1]
        for i in range(2):
            for j in range(8):
                for bad in invalid:
                    r = reader()
                    r['reader_us'][i][j] = bad
                    with self.assertRaises(ValueError):
                        parse(data(r))
                r = reader()
                r['reader_us'][i][j] += 1
                with self.assertRaises(ValueError):
                    parse(data(r))
            for group in (None, 0, [0]*8, [0]*7, [0]*9, {'v':1}):
                r = reader()
                r['reader_us'][i] = group
                with self.assertRaises(ValueError):
                    parse(data(r))

    def test_schema(self):
        for bad in (None, [], {}, [[0]*8], [[0]*8]*3):
            with self.assertRaises(ValueError):
                parse(data(dict(reader(),reader_us=bad)))
        q = reader()
        del q['reader_us']
        with self.assertRaises(ValueError):
            parse(data(q))
        with self.assertRaises(ValueError):
            parse(prior['data'](dict(reader(),version=23)))
        for field in ('switch_us','pairs_us','timer_us','local'):
            q = reader()
            del q[field]
            with self.assertRaises(ValueError):
                parse(data(q))

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires Apple SDK and verified NEON libraries')
    def test_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            exe = build['build_executable'](d/'host',host=True,**flags)
            for i,(name, raw) in enumerate(sorted(build['fixtures'](motion=True).items())):
                for damaged in (None, raw[:-1]+bytes([raw[-1]^1])):
                    if damaged is not None:
                        (d/name).write_bytes(damaged)
                    fail = subprocess.run([exe,'--host-test'],env=local['BASE']['ENV'],
                                          capture_output=True,timeout=12)
                    self.assertEqual(fail.returncode,1)
                    result = wire['_parse_stream'](fail.stdout,host=True)
                    self.assertEqual(result['clips'][i]['stage'],'demux')
                    self.assertEqual(result['reader_us'][i],[0]*8)
                    if i:
                        self.assertEqual(sum(result['reader_us'][0]),result['local'][0][-1])
                        result['reader_us'][0] = [0]*8
                        self.assertFalse(wire['_consistent_paced'](result,'mp265'))
                (d/name).write_bytes(raw)
            p = subprocess.run([exe,'--host-test'], env=local['BASE']['ENV'],
                               check=True, capture_output=True, timeout=12)
            r = wire['_parse_stream'](p.stdout,host=True)
            self.assertEqual((r['version'],r['ok'],r['stripes']),(24,True,4))
            for timing,src in zip(r['reader_us'], r['local'], strict=True):
                self.assertEqual(sum(timing),src[-1])
                self.assertEqual(len(timing),8)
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
            self.assertIn(b'"reader_us"',exe.read_bytes())


class ReaderPack(unittest.TestCase):
    def test_explicit_only(self):
        motion = pack['FrameMotion']()
        motion.setUpClass()
        base = motion.base
        old_args = pack['V21']+['--frame-rows180','--frame-lead']
        new_args = old_args+['--frame-reader-wake']
        with patch.dict(motion.simulate.__globals__,V21=old_args):
            old,before,opts = motion.simulate()
        with patch.dict(motion.simulate.__globals__,V21=new_args):
            new,after,current = motion.simulate()
        self.assertEqual(new,dict(old,reader_wake=True))
        self.assertEqual(current,dict(opts,frame_reader_wake=True))
        self.assertEqual(before['variants'],after['variants'])
        self.assertEqual(before['addon_files'],after['addon_files'])
        self.assertIs(after['frame_reader_wake'],True)
        for options, version in ((opts,23),(current,24)):
            base.live.check_probe_mode('frame',dict(t=45,version=version),options)
            for wrong in {19,20,21,22,23,24,25}-{version}:
                with self.assertRaises(ValueError):
                    base.live.check_probe_mode('frame',dict(t=45,version=wrong),options)
        for key in flags.keys()-{'reader_wake'}:
            with self.assertRaises(ValueError):
                build['build_executable'](None,**(flags|{key:False}))
        for bad in (None,1,'yes'):
            with self.assertRaises(ValueError):
                build['build_executable'](None, **(flags|{'reader_wake':bad}))
            with self.assertRaises(ValueError):
                base.options(dict(after,frame_reader_wake=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([],None,video=False,frame_reader_wake=bad)
        for key in ('frame_lead','frame_rows180','frame_motion','frame_deadlines','frame_paced','frame_local'):
            with self.assertRaises(ValueError):
                base.options(dict(after,**{key:False}))
        harness = pack['LOCAL']['HARNESS']
        full = harness['BASE']+harness['SINGLE']+new_args
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg!=flag])


if __name__ == '__main__':
    unittest.main()
