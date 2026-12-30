# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Output order, packet boundaries and the only legal delayed drain."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

folder = Path(__file__).resolve().parent
prior = runpy.run_path(str(folder/'test_ipados27_frame_reader_wake26.py'))
wire, parse, line, build, local, pack = (prior[k] for k in ('wire','parse','line','build','local','pack'))
flags = dict(prior['flags'], reorder=True)



def reordered():
    q = dict(prior['reader'](), version=25)
    for i,(src,c) in enumerate(zip(q['local'],q['clips'],strict=True)):
        src[:4] = [wire['REORDER_VERIFIED'][i],30,wire['REORDER_PAYLOAD'][i][-1],wire['REORDER_ANNEXB'][i][-1]]
        crc = wire['REORDER_RGBA_PREFIX'][i][-1]
        c.update(submitted=31,b_frames=14,eof=True,crc32=wire['REORDER_YUV_PREFIX'][i][-1],
                 source_crc32=crc,output_crc32=crc)
    return q


def data(q,stop='done'):
    return prior['data'](q,stop).replace(b'"v":24',b'"v":25')


class Reordered(unittest.TestCase):
    def test_pinned_references(self):
        q = reordered()
        self.assertEqual(parse(data(q)),q)
        self.assertLess(len(data(q)),4096)
        source = runpy.run_path(str(folder.parent/'tools/tb321fu-frame27/reorder.py'))
        for i,(_,raw,stream,offsets,row) in enumerate(source['_movies']()):
            self.assertEqual(len(raw),wire['REORDER_VERIFIED'][i])
            self.assertEqual(len(stream),offsets[-1])
            self.assertEqual(tuple(offsets),wire['REORDER_ANNEXB'][i])
            starts = row['offsets']
            self.assertEqual(tuple(v-starts[0] for v in starts),wire['REORDER_PAYLOAD'][i])
            for col,key in (('nvPrefix','YUV_PREFIX'),('rgbPrefix','RGBA_PREFIX'),('rgba','RGBA_FRAME')):
                self.assertEqual(tuple(row[col]),wire['REORDER_'+key][i])

    def test_counters_and_old_assets_rejected(self):
        for i in range(2):
            for k,vals in (('submitted',(30,32,True,31.0)),('eof',(0,1,False,None)),('b_frames',(13,15,True,14.0))):
                for v in vals:
                    q = reordered()
                    q['clips'][i][k] = v
                    with self.assertRaises(ValueError):
                        parse(data(q))
            for k in ('local','clips'):
                q = reordered()
                q[k][i] = prior['reader']()[k][i]
                with self.assertRaises(ValueError):
                    parse(data(q))
            q = reordered()
            q['local'][i][3] += 1
            with self.assertRaises(ValueError):
                parse(data(q))
        with self.assertRaises(ValueError):
            parse(prior['data'](dict(reordered(),version=24)))

    def test_partial_submission_counts(self):
        check = wire['_reordered']
        for n in range(31):
            for sent in range(33):
                q = dict(frames=n,drawn=n,stage='timeout',submitted=sent,b_frames=min(14,n//2),eof=False)
                if sent in ({0,1,2} if not n else {n+1,n+2} & set(range(32))):
                    check(q,30)
                else:
                    with self.assertRaises(ValueError):
                        check(q,30)
        q = dict(frames=30,drawn=30,stage='receive',submitted=31,b_frames=14,eof=False)
        check(q,30)
        with self.assertRaises(ValueError):
            check(dict(q,eof=True),30)
        with self.assertRaises(ValueError):
            check(dict(q,stage='ok'),30)

    @unittest.skipUnless(local['mac'] and (local['lab']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires Apple SDK and verified NEON libraries')
    def test_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            exe = build['build_executable'](d/'host',host=True,**flags)
            for i,(name, raw) in enumerate(sorted(build['fixtures'](motion=True,reorder=True).items())):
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
            self.assertEqual((r['version'],r['ok'],r['stripes']),(25,True,4))
            for timing,src in zip(r['reader_us'], r['local'], strict=True):
                self.assertEqual(sum(timing),src[-1])
                self.assertEqual(len(timing),8)
            for row in r['clips']:
                self.assertEqual((row['submitted'],row['b_frames'],row['eof']),(31,14,True))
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
            self.assertIn(b'"b_frames"',exe.read_bytes())


class ReorderPack(unittest.TestCase):
    def test_explicit_only(self):
        motion = pack['FrameMotion']()
        motion.setUpClass()
        base = motion.base
        old_args = pack['V21']+['--frame-rows180','--frame-lead','--frame-reader-wake']
        new_args = old_args+['--frame-reorder']
        with patch.dict(motion.simulate.__globals__,V21=old_args):
            old,before,opts = motion.simulate()
        with patch.dict(motion.simulate.__globals__,V21=new_args):
            clips = build['fixtures'](motion=True,reorder=True)
            new,after,current = motion.simulate(clips=clips)
            with self.assertRaises(ValueError):
                motion.simulate()
            first = next(iter(clips))
            with self.assertRaises(ValueError):
                motion.simulate(clips={**clips,first:clips[first][1:]})
            with self.assertRaises(ValueError):
                motion.simulate(clips=clips,stale='wifi-bin/'+next(iter(motion.clips)))
        self.assertEqual(new,dict(old,reorder=True))
        self.assertEqual(current,dict(opts,frame_reorder=True))
        self.assertEqual(before['variants'],after['variants'])
        self.assertEqual(sorted(x for x in after['addon_files'] if x.endswith('.mp4')),
                         sorted('wifi-bin/'+name for name in clips))
        for replaced in (dict(after,addon_files=before['addon_files']),dict(before,addon_files=after['addon_files'])):
            with self.assertRaises(ValueError):
                base.options(replaced)
        self.assertIs(after['frame_reorder'],True)
        for options, version in ((opts,24),(current,25)):
            base.live.check_probe_mode('frame',dict(t=45,version=version),options)
            for wrong in {19,20,21,22,23,24,25}-{version}:
                with self.assertRaises(ValueError):
                    base.live.check_probe_mode('frame',dict(t=45,version=wrong),options)
        for key in flags.keys()-{'reorder'}:
            with self.assertRaises(ValueError):
                build['build_executable'](None,**(flags|{key:False}))
        for bad in (None,1,'yes'):
            with self.assertRaises(ValueError):
                build['build_executable'](None, **(flags|{'reorder':bad}))
            with self.assertRaises(ValueError):
                base.options(dict(after,frame_reorder=bad))
            with self.assertRaises(ValueError):
                base.pack['stage_live_tools']([],None,video=False,frame_reorder=bad)
        for key in ('frame_reader_wake','frame_lead','frame_rows180','frame_motion','frame_deadlines','frame_paced','frame_local'):
            with self.assertRaises(ValueError):
                base.options(dict(after,**{key:False}))
        harness = pack['LOCAL']['HARNESS']
        full = harness['BASE']+harness['SINGLE']+new_args
        for flag in full[:-1]:
            base.reject([arg for arg in full if arg!=flag])


if __name__ == '__main__':
    unittest.main()
