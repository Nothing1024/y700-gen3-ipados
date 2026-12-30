# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v22. Synthetic HEVC receipts and counter reads only. No real media or device."""
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
OLD = runpy.run_path(str(TESTS/'test_ipados27_av_sync271.py'))
AV, BUILD, PROTO, MAX = [OLD[k] for k in ('AV', 'BUILD', 'PROTO', 'MAX')]
OPTIONS = dict(OLD['OPTIONS'], sync271=True)
line = OLD['PORT']['line']


def sample(stage='ok'):
    receipt = dict(OLD['sample'](stage), version=22)
    if receipt['results']:
        row = receipt['results'][0]
        row['format305'] = [None if sync is None else [2*p, p, 2*p, 0, p, 0]
                            for p, sync in enumerate(row['sync271'])]
    return receipt


class Format305(unittest.TestCase):
    def classify(self, row, expected):
        pair, sync, handoff = [row[k] for k in ('format305', 'sync271', 'handoff')]
        self.assertIs(PROTO['format305_valid'](pair, sync, handoff), expected)
        for stage in ('ok', 'vt'):
            obj = sample(stage)
            obj['results'][0].update(format305=pair, sync271=sync, handoff=handoff)
            status = 'counters' if not expected and stage == 'ok' else stage
            for claimed in ('ok', 'vt', 'counters'):
                case = dict(obj,status=claimed,ok=claimed == 'ok')
                if claimed == status:
                    self.assertEqual(PROTO['parse_av'](line(case)), case)
                else:
                    with self.assertRaises(ValueError):
                        PROTO['parse_av'](line(case))

    def test_version_reader_halts_and_strict_fields(self):
        parse = PROTO['parse_av']
        for stage in ('ok','vt','reader','counters','timeout','thermal','snapshot','reader_exception'):
            obj = sample(stage)
            self.assertEqual(parse(line(obj)), obj)
            with self.assertRaises(ValueError):
                parse(line(dict(obj, format305=[None,None])))
            if not obj['results']:
                continue
            row = obj['results'][0]
            with self.assertRaises(ValueError):
                parse(line(dict(obj,version=21)))
            del row['format305']
            with self.assertRaises(ValueError):
                parse(line(obj))
            self.assertEqual(parse(line(dict(obj,version=21)))['version'], 21)
        for p in range(2):
            obj = sample('reader')
            row = obj['results'][0]
            row['format305'][p],row['sync271'][p] = [0]*6,[0]*12
            with self.assertRaises(ValueError):
                parse(line(obj))
        for key,value in (('images',0),('callback',-12911),('matched',False),('wait',-1),('crc',0)):
            obj = sample()
            obj['results'][0]['vt'][key] = value
            with self.assertRaises(ValueError):
                parse(line(obj))
        blob = line(sample())
        for bad in (blob.replace(b'"format305":', b'"format305":null,"format305":'),
                    blob.rjust(4096), blob+blob):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_both_points_groups_and_partial_observations(self):
        row = sample()['results'][0]
        self.classify(row, True)
        for mask in range(64):
            obj = deepcopy(row)
            for i in range(6):
                if mask & (1 << i):
                    if i < 2:
                        obj['sync271'][i] = obj['format305'][i] = None
                    else:
                        obj['handoff'][(i-2)//2][i%2] = None
            self.classify(obj, not mask)
        for p in (0,1):
            for i in range(6):
                obj = deepcopy(row)
                obj['format305'][p][i] += 1
                self.classify(obj,False)
        # A single class can fall even when both group totals remain valid.
        for i in range(6):
            obj = deepcopy(row)
            for p in (0,1):
                obj['sync271'][p] = [0]*3 + [1,0,0] + [0]*3 + [1,0,0]
                obj['handoff'][p][0][7] = obj['handoff'][p][1][0] = 1
                obj['format305'][p] = [1,0,0,1,0,0]
                j = i//3*3
                obj['format305'][p][j:j+3] = [int(k == (i+p)%3) for k in range(3)]
            self.assertTrue(PROTO['sync271_valid'](obj['sync271'], obj['handoff']))
            self.classify(obj,False)
        edge = deepcopy(row)
        edge['sync271'][1][3:6] = [MAX-1,0,1]
        edge['format305'][1][:3] = [0,MAX,0]
        self.classify(edge,True)
        for field,offset in (('sync271',3),('format305',0),('format305',3)):
            obj = deepcopy(row)
            obj[field][1][offset:offset+3] = [MAX,1,1]
            self.classify(obj,False)
        edge['sync271'][1][3:6] = edge['format305'][1][:3] = [MAX,1,1]
        self.classify(edge,False)

    def test_malformed_or_one_sided_missing_always_rejected(self):
        def reject(pair, sync, handoff):
            obj = sample('vt')
            obj['results'][0].update(format305=pair,sync271=sync,handoff=handoff)
            with self.assertRaises(ValueError):
                PROTO['format305_valid'](pair,sync,handoff)
            with self.assertRaises(ValueError):
                PROTO['parse_av'](line(obj))
        row = sample()['results'][0]
        h = row['handoff']
        h[0][0] = None
        for bad in (None,[],{},True,[None],[None]*3,[[0]*5,None],[None,[0]*7],
                    *[[None,[0]*5+[v]] for v in (True,False,None,1.5,MAX+1,-1,'1',{},[])]):
            reject(bad,[None,None],h)
        for p in (0,1):
            for key in ('sync271','format305'):
                obj = deepcopy(row)
                obj[key][p] = None
                reject(obj['format305'],obj['sync271'],h)
        reject([None,None],[None,[0]*11],h)
        reject([None,None],[None,None],[[None,None],[None,[False]*8]])


    def test_build_modes(self):
        build = BUILD['build']
        with patch.dict(build.__globals__, build_executable=lambda path, **kw: kw):
            self.assertNotIn('format305',build('.',**OPTIONS))
            self.assertIs(build('.',**OPTIONS,format305=True)['format305'],True)
        with patch.object(subprocess,'run',side_effect=AssertionError('Unexpected compiler call')):
            for bad in (1,0,None,'1',[],{}):
                with self.assertRaises(ValueError):
                    build('.',**OPTIONS,format305=bad)
            for key in OPTIONS:
                with self.assertRaises(ValueError):
                    build('.',**dict(OPTIONS,**{key:False}),format305=True)
            for key in ('sequence','delivery'):
                with self.assertRaises(ValueError):
                    build('.',**OPTIONS,**{key:True},format305=True)
        flags = ['--'+key.replace('_','-') for key in OPTIONS if key != 'local']
        with tempfile.TemporaryDirectory() as d:
            argv = ['build','--host','--output',str(Path(d)/'fixture')]
            for on in (False,True):
                def capture(cmd, **kwargs):
                    self.assertEqual(cmd[:4], ['xcrun','--sdk','macosx','clang'])
                    self.assertNotIn('SDKROOT',kwargs['env'])
                    self.assertEqual(cmd.count('-DTB_AV_FORMAT305=1'),int(on))
                    self.assertIn('-DTB_AV_SYNC271=1',cmd)
                    Path(cmd[-1]).touch()
                with patch.object(subprocess,'run',side_effect=capture), \
                        patch.object(sys,'argv',argv+flags+(['--format305'] if on else [])):
                    runpy.run_path(str(AV/'build.py'),run_name='__main__')
            for bad in (['--format305'],flags+['--format305']*2,flags+['--format30'],
                        flags+['--format30','--format305']):
                err = StringIO()
                with patch.object(subprocess,'run',side_effect=AssertionError('Unexpected build')), \
                        patch.object(sys,'argv',argv+bad), redirect_stderr(err), self.assertRaises(SystemExit) as stop:
                    runpy.run_path(str(AV/'build.py'),run_name='__main__')
                self.assertEqual(stop.exception.code,2)
                self.assertIn('--format305',err.getvalue())

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'Apple SDK required')
    def test_synthetic_worker(self):
        base = runpy.run_path(str(TESTS/'test_ipados27_av_idr_worker101.py'))
        prefix = base['HARNESS'].split('#define main unused_cli',1)[0]
        defs = ['-DTB_AV_'+m+'=1' for m in ('HANDOFF109','SHARED126','ELIGIBILITY136',
                'MAIN720145','SURFACE185','WAIT215','ASYNC215','PORT227','RECORD227','SYNC271','FORMAT305')]
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ,TMPDIR=tmp,HOME=tmp,CLANG_MODULE_CACHE_PATH=tmp+'/cache')
            env.pop('SDKROOT',None)
            out = Path(tmp)/'worker'
            cmd = ['xcrun','--sdk','macosx','clang',*base['COMMON'],*defs,'-I',AV,
                   '-I',AV.parent/'tb321fu-check27','-x','objective-c','-',
                   '-framework','Foundation','-framework','CoreFoundation','-o',out]
            subprocess.run(cmd,input=prefix+worker(),text=True,cwd=tmp,env=env,timeout=30,check=True)
            imports = subprocess.check_output(['xcrun','nm','-uj',out],env=env,timeout=10).splitlines()
            self.assertFalse({b'_sysctlbyname', b'_VTDecompressionSessionDecodeFrame'} & set(imports))
            inputs = [sample(s)['results'][0] for s in ('ok','vt','reader')]
            lines = subprocess.check_output([out],input=json.dumps(inputs).encode('ascii'),
                                            cwd=tmp,env=env,timeout=8).splitlines(keepends=True)
        self.assertEqual(len(lines),106)
        for raw in lines:
            self.assertLess(len(raw),4096)
            obj = json.loads(raw)
            self.assertEqual((obj['version'],obj['platform']),(22,'macos'))
            with self.assertRaises(ValueError):
                PROTO['parse_av'](raw)
            sim = dict(obj,platform='ipados')
            self.assertEqual(PROTO['parse_av'](line(sim)), sim)
        row = json.loads(lines[0])['results'][0]
        self.assertEqual(row['sync271'],[list(range(1+p,10+p))+[p,0,0] for p in (0,1)])
        self.assertEqual(row['format305'],[[4,5,6,0,0,0],[5,6,7,0,1,0]])
        self.assertEqual(json.loads(lines[1])['results'][0]['format305'],[None,None])
        for k in range(4):
            row = json.loads(lines[70+k])['results'][0]
            self.assertIsNone(row['format305'][k//2])
            self.assertIsNone(row['sync271'][k//2])


def worker():
    # Keep the entire v21 gate, single packet, six queries and timing assertions.
    src = OLD['WORKER'].replace('96,32,48','96,32,72')
    src = src.replace('Overflow, Hot','Overflow, OldSize, Mix, Reset, BothWide, Wrapped, Hot')
    src = src.replace('unsigned direct=fault==Fall', 'unsigned direct=fault==Reset ? 1 : fault==Fall')
    src = src.replace('    }\n    bool hit=query++==where;', READ)
    src = src.replace('    return 0;\n}}', CASES+'    return 0;\n}}')
    return src


READ = r"""
        for (unsigned k=0;k<3;k++) v[12+k]=v[3+k];
        v[16]=direct;
        if (fault==Mix && where/6==p) ++v[12+where%6];
        if (fault==Reset) {
            if (where<3 && p) {
                v[12+(where+1)%3]+=v[12+where]; v[12+where]=0;
            } else if (where>=3) {
                v[16]=0; v[15+(where+p)%3]=1;
            }
        }
        if (fault==BothWide) v[3]=v[12]=UINT32_MAX;
        if (fault==Wrapped) {v[12]=UINT32_MAX; v[13]=16+3*p; v[14]=0;}
    }
    bool hit=query++==where;
    if (hit && fault==OldSize) *size=48;
"""

CASES = r"""
    for (unsigned p=0;p<2;p++) {
        one(Good,OldSize,2+3*p,6,"counters");
        one(EmptyImage,OldSize,2+3*p,6,"vt");
    }
    for (unsigned i=0;i<12;i++) {
        one(Good,Mix,i,6,"counters");
        one(EmptyImage,Mix,i,6,"vt");
    }
    for (unsigned i=0;i<6;i++) one(Good,Reset,i,6,"counters");
    one(Good,BothWide,0,6,"counters");
    one(Good,Wrapped,0,6,"counters");
"""


if __name__ == '__main__':
    unittest.main()
