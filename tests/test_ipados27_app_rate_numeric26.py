# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline App27 v10 converter tests and unsigned arm64e links. Never launch the app."""
import io
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

TESTS=Path(__file__).resolve().parent
TOOL=TESTS.parent/'tools/tb321fu-app27'
BUILD=runpy.run_path(str(TOOL/'build.py'))
PARSE=runpy.run_path(str(TOOL/'protocol.py'))['parse_app']
OPTS=dict(suite=True,phases=True,mtu=True,text_steps=True,pcm=True,rate=True)
V9={'_AudioConverterConvertBuffer','_AudioConverterNewWithOptions','_AudioConverterDispose'}
RATE={'_AudioConverterFillComplexBuffer','_AudioConverterNewWithOptions','_AudioConverterDispose'}
EMPTY=dict(code=0,passes=0,checked=0,errors=0)
GOOD=dict(status='ok',code=0,passes=2,checked=960,errors=0)
CASES={
    'ok':GOOD,
    'expired':dict(status='budget'),'create':dict(status='create',code=-51),
    'create2':dict(status='create',code=-51,passes=1),'null':dict(status='create'),
    'convert':dict(status='convert',code=-52),'convert2':dict(status='convert',code=-52,passes=1),
    'dispose':dict(status='dispose',code=-53),'dispose2':dict(status='dispose',code=-53,passes=1),
    'input':dict(status='input'),'short':dict(status='short'),'extra':dict(status='extra'),
    'nonfinite':dict(status='channel',checked=960,errors=1),
    'swap':dict(status='channel',checked=960,errors=960),
    'shift':dict(status='ramp',checked=704,errors=1),
    'boundary':dict(status='continuity',passes=1,checked=960,errors=1),
    **{k:dict(status='guard') for k in ('before','after','input_guard','guard_and_rc')},
    **{'layout_'+k:dict(status='layout') for k in ('bytes','count','channels','buffers','ptr')},
    **{'late_'+k:dict(status='budget') for k in ('create','fill','callback','dispose')},
}

def worker():
    app=(TOOL/'TbApp27.m').read_text()
    suite=(TOOL/'AppSuite27.h').read_text()
    mtu=(TOOL/'AppMtu26.h').read_text()
    defs=(mtu[mtu.index('struct AppMtu {'):mtu.index('static struct AppMtu read_mtu')]
          +app[app.index('enum { W ='):app.index('#if TARGET_OS_IOS\n// Use')]
          +suite[suite.index('struct AppSuite {'):suite.index('static void suite_sql(')])
    fmt=(app[app.index('static const char *boolean('):app.index('#if TB_APP_SUITE\n#include "AppSuite27.h"')]
         +suite[suite.index('static bool suite_ok('):]+mtu[mtu.index('static bool append_mtu('):])
    main=('#if TB_APP_SUITE\n#define TB_APP_ORIENTATION 0\n'
          +app.split('#include "AppSuite27.h"\n',1)[1])
    return ((TESTS/'ipados27_app_rate_worker26.m').read_text().replace('// DECLARATIONS',defs)
            .replace('// FORMATTERS',fmt).replace('// ACTUAL_MAIN',main))

class RateOptions(unittest.TestCase):
    def test_requires_v9(self):
        with tempfile.TemporaryDirectory() as td:
            for key in OPTS.keys()-{'rate'}:
                with self.assertRaises(ValueError), patch('subprocess.run',side_effect=AssertionError):
                    BUILD['build'](td,**(OPTS|{key:False}))
            build=BUILD['build']
            runner=Mock()
            with patch.dict(build.__globals__,build_executable=runner):
                target=build(td,**OPTS)
                runner.assert_called_once_with(target,**OPTS)
            with self.assertRaises(SystemExit) as exc, patch.object(sys,'argv',['build','--rate','--output',td]), \
                    patch('subprocess.run',side_effect=AssertionError), patch.object(sys,'stderr',io.StringIO()):
                runpy.run_path(str(TOOL/'build.py'),run_name='__main__')
            self.assertEqual(exc.exception.code,2)
            class CommandCaptured(Exception): pass
            argv=['build','--output',td,'--suite','--phases','--mtu','--text-steps','--pcm','--rate']
            with self.assertRaises(CommandCaptured), patch.object(sys,'argv',argv), \
                    patch('subprocess.run',side_effect=CommandCaptured) as call:
                runpy.run_path(str(TOOL/'build.py'),run_name='__main__')
            self.assertEqual(call.call_count,1)
            self.assertIn('-DTB_APP_RATE=1',call.call_args.args[0])
            self.assertIn('-DTB_APP_PCM=1',call.call_args.args[0])
            self.assertEqual(call.call_args.args[0].count('AudioToolbox'),1)

@unittest.skipUnless(sys.platform=='darwin','requires the local Apple SDKs')
class RateMath(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.env=dict(os.environ,TMPDIR=td.name,CLANG_MODULE_CACHE_PATH=td.name)
        self.env.pop('SDKROOT',None)

    def invoke(self,*args,**opts):
        return subprocess.check_output(list(args),cwd=self.root,env=self.env,timeout=20,**opts)

    def check_imports(self,exe,audio,isolated=True):
        names=set(self.invoke('xcrun','nm','-uj',exe,text=True).split())
        self.assertEqual({n for n in names if 'Audio' in n},audio)
        self.assertFalse(any(n.startswith(('_AV','_Music','_MIDI','_capture')) for n in names))
        if isolated:
            self.assertFalse(names & {'_socket','_connect','_open','_fopen','_openat','_read','_write','_send',
                                      '_sysctlbyname','_ioctl','_getifaddrs','_statfs'})

    def host(self,source,objc):
        exe=self.root/'host'
        extra=['-fobjc-arc','-framework','Foundation'] if objc else []
        self.invoke('xcrun','--sdk','macosx','clang','-Wall','-Wextra','-Werror','-O1',
                    '-fno-autolink','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                    '-fno-omit-frame-pointer','-I',TOOL,*extra,'-x','objective-c' if objc else 'c','-',
                    '-framework','AudioToolbox','-o',exe,input=source.encode())
        self.check_imports(exe,V9|RATE if objc else RATE)
        return exe

    def test_numeric_failures(self):
        exe=self.host((TESTS/'ipados27_app_rate_faults26.c').read_text(),False)
        for key,expected in CASES.items():
            with self.subTest(key=key):
                r=json.loads(self.invoke(exe,key))
                self.assertEqual(r['opened'],r['disposed'])
                self.assertEqual(r['rate'],EMPTY|expected)

    def test_worker_and_wire(self):
        exe=self.host(worker(),True)
        for key,status,pcm,rate in [
            ('ok','ok','ok','ok'),('late_start','ok','ok','ok'),
            ('rate_error','rate','ok','create'),('pcm_error','pcm','create_float','skipped'),
            ('snapshot','snapshot','skipped','skipped'),('thermal','thermal','skipped','skipped'),
            ('hold_pcm','pcm','budget','skipped'),('hold_rate','rate','ok','budget'),
            ('js_error','js','ok','create'),('mtu_error','mtu','ok','create')]:
            with self.subTest(case=key):
                p=subprocess.run([exe,'--timed-probe'],env=self.env|dict(RATE_CASE=key),
                                 cwd=self.root,capture_output=True,timeout=5)
                self.assertEqual(p.returncode,int(status!='ok'),p.stderr)
                self.assertTrue(len(p.stdout)<=4096 and p.stdout.endswith(b'\n'))
                r=json.loads(p.stdout)
                self.assertEqual(PARSE(p.stdout), r)
                self.assertEqual((r['version'],r['ok'],r['status'],r['pcm']['status']),(10,status=='ok',status,pcm))
                expected=GOOD if rate=='ok' else EMPTY|dict(status=rate,code=-52 if rate=='create' else 0)
                self.assertEqual(r['rate'],expected)
                self.assertEqual(bool(r['late']),key in ('ok','rate_error','pcm_error','mtu_error'))
                self.assertNotIn('rate',r['late'] or {})

    def test_unsigned_device_links_only(self):
        flags=list(BUILD['LIBS'])
        baseline=None
        for group in (None,'SUITE_FLAGS','PHASE_FLAGS','MTU_FLAGS','TEXT_FLAGS','PCM_FLAGS','RATE_FLAGS'):
            if group:flags.extend(BUILD[group])
            exe=self.root/(group or 'basic')
            self.invoke('xcrun','--sdk','iphoneos','clang','-target','arm64e-apple-ios27.0',
                        '-Wl,-no_adhoc_codesign','-O2','-fobjc-arc','-Wall','-Wextra','-Werror',
                        TOOL/'TbApp27.m',*flags,'-o',exe)
            self.assertNotIn(b'LC_CODE_SIGNATURE',self.invoke('xcrun','otool','-l',exe))
            magic,cpu,subtype,kind=struct.unpack_from('<4I',exe.read_bytes())
            self.assertEqual((magic,cpu,subtype&0xffffff,kind),(0xfeedfacf,0x0100000c,2,2))
            self.check_imports(exe,V9|RATE if group=='RATE_FLAGS' else V9 if group=='PCM_FLAGS' else set(),False)
            deps=self.invoke('xcrun','otool','-L',exe).splitlines()[1:]
            if group=='PCM_FLAGS':baseline=deps
            if group=='RATE_FLAGS':self.assertEqual(deps,baseline)

if __name__=='__main__':unittest.main()
