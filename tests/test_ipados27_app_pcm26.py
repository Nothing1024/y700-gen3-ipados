# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline v9 arithmetic, error injection, ordering and import checks."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


V8 = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_text_steps26.py')))
TOOL, ENV, BUILD, parse, line = (V8[k] for k in ('TOOL', 'ENV', 'BUILD', 'parse', 'line'))
OPTIONS = dict(suite=True, phases=True, mtu=True, text_steps=True, pcm=True)
IMPORTS = {'_AudioConverterNewWithOptions', '_AudioConverterConvertBuffer', '_AudioConverterDispose'}


def observation(state='ok', value=0, f=16, fe=0, i=16, ie=0):
    return dict(status=state, code=value, float_checked=f, float_errors=fe, int_checked=i, int_errors=ie)


def record(pcm=None, **changes):
    pcm = observation() if pcm is None else pcm
    ok = pcm['status'] == 'ok'
    return V8['record'](version=9, pcm=pcm, status='ok' if ok else 'pcm', ok=ok) | changes


class PcmProtocol(unittest.TestCase):
    def test_selection_and_version(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                BUILD['build'](td, pcm=True)
            fn, mock = BUILD['build'], Mock()
            with patch.dict(fn.__globals__, build_executable=mock):
                out = fn(td, **OPTIONS)
                mock.assert_called_once_with(out, **OPTIONS)
        self.assertTrue(parse(line(V8['record']()))['ok'])
        self.assertTrue(parse(line(record()).rjust(4096))['ok'])
        for raw in (line(record()).rjust(4097), line(record(version=8)), line(V8['record'](version=9)),
                    line(record(ok=False,status='pcm')), line(record(pcm={} | observation() | {'bad':0})),
                    line(record()).replace(b'"code":',b'"code":0,"code":')):
            with self.assertRaises(ValueError):
                parse(raw)

    def test_failed_or_unmeasured_cannot_pass(self):
        for pcm in (observation('budget', f=0, i=0), observation('float_mismatch', fe=2, i=0),
                    observation('int_mismatch', ie=16), observation('create_int', -50, i=0)):
            obj = record(pcm, late=V8['V7']['V5']['OLD']['later']())
            self.assertEqual(parse(line(obj)), obj)
            with self.assertRaises(ValueError):
                parse(line(obj | dict(ok=True, status='ok')))
            self.assertEqual(parse(line(obj | dict(js_result=0, js_ok=False, late=None, status='js')))['status'], 'js')
        skipped = observation('skipped',f=0,i=0)
        obj = V8['V7']['V6']['stopped']() | dict(version=9, text_steps=7, mtu=V8['V7']['GOOD'], pcm=skipped)
        self.assertEqual(parse(line(obj)), obj)
        with self.assertRaises(ValueError):
            parse(line(obj | dict(pcm=observation())))
        for pcm in (skipped, observation('budget'), observation('unknown'), observation('ok',1),
                    observation('ok',f=15), observation('ok',ie=True), observation('ok',fe=-1),
                    observation('ok',i=16.0), observation('size_int',1,i=0), observation('convert_int',0,i=0),
                    observation('create_float',-50,i=0), observation('float_mismatch',fe=1),
                    observation('int_mismatch',ie=0), observation('int_mismatch',ie=17),
                    observation('dispose_float',1<<31,f=0,i=0), observation('ok',value=False)):
            with self.subTest(pcm=pcm), self.assertRaises(ValueError):
                parse(line(record(pcm)))


MATH = r"""
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
static const char *mode;
static bool forward;
static unsigned opened, released;
static bool is(const char *s) { return !strcmp(mode,s); }
static OSStatus make(const AudioStreamBasicDescription *a, const AudioStreamBasicDescription *b,
                     AudioConverterOptions options, AudioConverterRef *out) {
    assert(opened==released && opened<2 && !*out && options==kAudioConverterOption_Unbuffered);
    forward = !opened;
    for (unsigned j=0; j<2; j++) {
        const AudioStreamBasicDescription *d = j ? b : a;
        bool fp = forward==j;
        assert(d->mFormatID==kAudioFormatLinearPCM && d->mSampleRate==48000 && d->mChannelsPerFrame==2);
        assert(d->mBitsPerChannel==(fp?32u:16u) && d->mFramesPerPacket==1 && !d->mReserved);
        assert(d->mBytesPerFrame==(fp?8u:4u) && d->mBytesPerPacket==d->mBytesPerFrame);
        assert(d->mFormatFlags==(kAudioFormatFlagsNativeEndian|kAudioFormatFlagIsPacked|
               (fp?kAudioFormatFlagIsFloat:kAudioFormatFlagIsSignedInteger)));
    }
    if (is(forward?"create_float":"create_int")) return -50;
    if (is(forward?"null_float":"null_int")) return 0;
    OSStatus code=AudioConverterNewWithOptions(a,b,options,out);
    if (!code) opened++;
    return code;
}
static OSStatus convert(AudioConverterRef c, UInt32 count, const void *src, UInt32 *n, void *dest) {
    assert(c && count==(forward?32u:64u) && *n==(forward?64u:32u));
    if (is(forward?"convert_float":"convert_int")) return 1234;
    OSStatus code=AudioConverterConvertBuffer(c,count,src,n,dest);
    if (!code && is(forward?"size_float":"size_int")) --*n;
    if (!code && forward && is("float_mismatch")) ((float*)dest)[4]=0;
    if (!code && !forward && is("int_mismatch")) ((int16_t*)dest)[1]=0;
    return code;
}
static OSStatus dispose(AudioConverterRef c) {
    OSStatus code=AudioConverterDispose(c);
    released++;
    return is(forward?"dispose_float":"dispose_int") ? -4 : code;
}
#define AudioConverterNewWithOptions make
#define AudioConverterConvertBuffer convert
#define AudioConverterDispose dispose
#include "AppPcm26.h"
int main(int argc, char **argv) {
    assert(argc==2);
    mode=argv[1];
    struct AppPcm p=pcm_check(is("budget") ? 0 : UINT64_MAX);
    assert(opened==released && (!is("budget") || !opened));
    printf("%s %d %u %u %u %u\n",p.status,p.code,p.float_checked,p.float_errors,p.int_checked,p.int_errors);
    return 0;
}
"""


TIMED = r"""
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#include <AudioToolbox/AudioConverter.h>
#include <assert.h>
#include <stdatomic.h>
static dispatch_semaphore_t gate;
static int mode;
static _Atomic unsigned opens, releases;
static CTLineRef text_line(CFAttributedStringRef text) {
    if (mode==1) assert(!dispatch_semaphore_wait(gate,dispatch_time(DISPATCH_TIME_NOW,4*NSEC_PER_SEC)));
    return CTLineCreateWithAttributedString(text);
}
static OSStatus make(const AudioStreamBasicDescription *a, const AudioStreamBasicDescription *b,
                     AudioConverterOptions flags, AudioConverterRef *out) {
    assert(mode!=1);
    ++opens;
    if (mode==2) assert(!dispatch_semaphore_wait(gate,dispatch_time(DISPATCH_TIME_NOW,4*NSEC_PER_SEC)));
    return AudioConverterNewWithOptions(a,b,flags,out);
}
static OSStatus dispose(AudioConverterRef c) {
    ++releases;
    return AudioConverterDispose(c);
}
#define CTLineCreateWithAttributedString text_line
#define AudioConverterNewWithOptions make
#define AudioConverterDispose dispose
#include "AppSuite27.h"
int main(int argc, char **argv) {
    assert(argc==2);
    mode=atoi(argv[1]);
    @autoreleasepool {
        gate=dispatch_semaphore_create(0);
        dispatch_group_t group=dispatch_group_create();
        struct AppPhase phases[3]={0};
        struct AppSuite s=run_phases(UINT64_MAX,mode==1,phases,group);
        char line[768];
        assert(suite_fields(line,sizeof line,&s) && append_phases(line,sizeof line,phases));
        assert(s.rows==2 && s.checked==8192 && !s.errors);
        if (mode==1) assert(!opens && phases[2].state==CallTimeout && !s.pcm.status && s.text_steps==7);
        else assert(phases[2].state==PhaseDone && s.text_steps==31 && suite_ok(&s));
        if (!mode) assert(opens==2 && !strcmp(s.pcm.status,"ok"));
        if (mode==2) assert(opens==1 && !strcmp(s.pcm.status,"budget") && !s.pcm.float_checked);
        if (mode) {
            assert(dispatch_group_wait(group,DISPATCH_TIME_NOW));
            dispatch_semaphore_signal(gate);
            assert(!dispatch_group_wait(group,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
            if (mode==2) assert(!strcmp(s.pcm.status,"budget") && !s.pcm.float_checked && opens==1);
            else assert(!opens && s.text_steps==7);
        }
        assert(opens==releases);
    }
    return 0;
}
"""


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple SDKs')
class NumericConversion(unittest.TestCase):
    def imports(self, binary, expect=True, isolated=True):
        symbols = set(subprocess.check_output(['xcrun','nm','-uj',binary],env=ENV,text=True).split())
        self.assertEqual({k for k in symbols if 'Audio' in k}, IMPORTS if expect else set())
        self.assertFalse(any(s.startswith(('_AVCapture','_AVPlayer','_Music','_MIDI')) for s in symbols))
        if isolated:
            self.assertFalse(symbols & {'_connect','_send','_socket','_open','_fopen','_write','_statfs','_getifaddrs'})

    def test_direct_arithmetic_and_failures(self):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/'numeric'
            subprocess.run(['xcrun','--sdk','macosx','clang','-O1','-Wall','-Wextra','-Werror','-fno-autolink',
                            '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',TOOL,
                            '-x','c','-','-framework','AudioToolbox','-o',exe],input=MATH.encode(),env=ENV,check=True)
            self.imports(exe)
            cases = {'ok':observation(), 'budget':observation('budget',f=0,i=0),
                     'float_mismatch':observation('float_mismatch',fe=1,i=0),
                     'int_mismatch':observation('int_mismatch',ie=1)}
            for key, checked in (('float',0), ('int',16)):
                for stage,code in (('create',-50),('null',0),('convert',1234),('size',0),('dispose',-4)):
                    name = stage+'_'+key
                    cases[name] = observation(name.replace('null','create'),code,f=checked,i=0)
            for mode, expected in cases.items():
                with self.subTest(mode=mode):
                    status,*fields = subprocess.check_output([exe,mode],env=ENV,text=True,timeout=4).split()
                    result = observation(status,*map(int,fields))
                    self.assertEqual(result,expected)
                    self.assertEqual(parse(line(record(result)))['pcm'],expected)

    def test_does_not_compete_with_text_or_publish_late_values(self):
        src = (TOOL/'TbApp27.m').read_text()
        pieces = ('enum { W=64, H=32, Bytes=8192 };\n'
                  'static const char *boolean(_Bool b) { return b ? "true" : "false"; }\n'
                  +src[src.index('static unsigned check_pixels'):src.index('static void graphics(')])
        code = TIMED.replace('#include "AppSuite27.h"', pieces+'#include "AppSuite27.h"')
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/'timed'
            subprocess.run(['xcrun','--sdk','macosx','clang','-O1','-Wall','-Wextra','-Werror',
                            '-fobjc-arc','-fno-autolink','-I',TOOL,'-x','objective-c','-',
                            '-framework','Foundation','-framework','CoreGraphics','-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all',*V8['FLAGS'][len(BUILD['LIBS']):],*BUILD['PCM_FLAGS'],
                            '-o',exe],input=code.encode(),env=ENV,check=True)
            self.imports(exe)
            for n in range(3):
                subprocess.run([exe,str(n)],env=ENV,check=True,timeout=6)

    def test_terminal_formatter_without_live_io(self):
        source = (TOOL/'AppPcm26.h').read_text()
        declaration = source[source.index('struct AppPcm {'):source.index('static bool pcm_convert')]
        stub = '#include <stdatomic.h>\n#define TB_APP_TEXT_STEPS 1\n#define TB_APP_PCM 1\n' + V8['V7']['harness']()
        stub = stub.replace('struct AppSuite {', declaration+'struct AppSuite {')
        stub = stub.replace('6, 0, Bytes, 0, true};', '''6, 0, Bytes, 0, true, 31, 0,
        mode("ok") ? (struct AppPcm){"ok",0,16,0,16,0} : (struct AppPcm){.status="budget"}};''')
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td)/'format'
            subprocess.run(['xcrun','--sdk','macosx','clang','-std=c11','-Wall','-Wextra','-Werror',
                            '-I',TOOL,'-x','c','-','-o',exe],input=stub.encode(),env=ENV,check=True)
            self.imports(exe,False)
            for mode, expected in (('ok','ok'),('budget','pcm'),('thermal','thermal'),('snapshot','snapshot'),
                                   ('late_start','pcm'),('query_error','mtu'),('unavailable','interface')):
                p = subprocess.run([exe,'--timed-probe'],env=ENV|{'MTU_CASE':mode},
                                   stdout=subprocess.PIPE,timeout=3)
                obj = parse(p.stdout)
                self.assertEqual((obj['version'],obj['status'],p.returncode),(9,expected,int(expected!='ok')))
                self.assertEqual(obj['pcm']['status'],'ok' if mode=='ok' else
                                 'skipped' if mode in ('thermal','snapshot') else 'budget')

    def test_compile_only_and_unchanged_older_imports(self):
        with tempfile.TemporaryDirectory() as td:
            host = BUILD['build_executable'](Path(td)/'host',host=True,**OPTIONS)
            self.imports(host,isolated=False)
            exe = Path(td)/'app'
            flags = list(BUILD['LIBS'])
            for group in (None,'SUITE_FLAGS','PHASE_FLAGS','MTU_FLAGS','TEXT_FLAGS','PCM_FLAGS'):
                if group:
                    flags.extend(BUILD[group])
                subprocess.run(['xcrun','--sdk','iphoneos','clang','-target','arm64e-apple-ios27.0',
                                '-Wall','-Wextra','-Werror','-O2','-fobjc-arc',TOOL/'TbApp27.m',*flags,
                                '-Wl,-no_adhoc_codesign','-o',exe],env=ENV,check=True)
                self.imports(exe,expect=group=='PCM_FLAGS',isolated=False)
                self.assertEqual(subprocess.check_output(['xcrun','lipo','-archs',exe],env=ENV).strip(),b'arm64e')
                self.assertNotIn(b'LC_CODE_SIGNATURE',subprocess.check_output(['xcrun','otool','-l',exe],env=ENV))


if __name__ == '__main__':
    unittest.main()
