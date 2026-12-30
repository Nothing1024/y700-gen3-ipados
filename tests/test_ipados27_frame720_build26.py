# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent full-size table, host draw and unsigned device compilation."""
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27'
BUILD = runpy.run_path(str(TOOL/'build.py'))
WIRE = runpy.run_path(str(TOOL/'protocol.py'))
DECODER = BUILD['DECODER']
FLAGS = dict(progress=True, deferred=True, compact=True, all_frames=True,
             profile=True, pair=True, poll=True, notify=True, full_res=True)
APPLE = platform.system() == 'Darwin' and platform.machine() == 'arm64'
ENV = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}


class Frame720Build(unittest.TestCase):
    def test_options(self):
        gpu = dict(FLAGS, stripes=True, single=True, yuv_gpu=True)
        for change in ({'single':False}, {'stripes':False}, {'full_res':False}, {'row_pair':True},
                       {'neon_pair':True}, {'color_pair':True}, {'yuv_gpu':1}, {'yuv_gpu':None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                BUILD['build_executable'](None, **(gpu | change))
        for change in ({'stripes':False}, {'single':1}, {'full_res':False}, {'color_pair':True}):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None, **{**FLAGS, 'stripes':True, 'single':True, **change})
        for change in ({'notify':False}, {'color_pair':True}, {'full_res':1}):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None, **dict(FLAGS, **change))
        for change in ({'full_res':False}, {'notify':False}, {'color_pair':True}, {'stripes':1}):
            with self.assertRaises(ValueError):
                BUILD['build_executable'](None, **{**FLAGS, 'stripes':True, **change})
        self.assertIn('FrameBytes = 90968', BUILD['frame_references']())
        self.assertIn('FrameBytes = 184070', BUILD['frame_references'](full_res=True))

    @unittest.skipUnless(shutil.which('ffmpeg'), 'Requires the local reference decoder')
    def test_independent_reference(self):
        reference = runpy.run_path(str(TOOL/'reference720.py'))['generate']()['clips']
        for i, expected in enumerate(reference):
            for k, field in (('rgba_frame','FULL_RGBA_FRAME'), ('rgba_prefix','FULL_RGBA_PREFIX'),
                             ('lengths','FULL_PACKED_SIZES')):
                self.assertEqual(tuple(expected[k]), WIRE[field][i])
        self.assertEqual([max(c['lengths']) for c in reference], [52,6980])
        self.assertEqual(sum(sum(c['lengths']) for c in reference), 184070)

    @unittest.skipUnless(APPLE, 'Requires the Mac compiler and sanitizers')
    def test_stripe_row_ranges(self):
        src = (TOOL/'TbFrame27.c').read_text()
        start = src.index('enum { Row =')
        codec = src[start:src.index('#else\nstruct Packed { uLongf',start)]
        program = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <zlib.h>
#define TB_FRAME_FULL_RES 1
#define TB_FRAME_STRIPES 1
enum { Width=1280, Height=720, TbTargetHeight=180, Band=Width*4*TbTargetHeight };
struct Draw { unsigned source, prefix[4]; };
typedef struct { uint8_t data[Band*4]; } AVFrame;
static AVFrame frame;
static void convert_row(const AVFrame *f, unsigned y, uint8_t *p) {
    memcpy(p,f->data+y*Width*4,Width*4);
}
''' + codec + r'''
int main(void) {
    struct Packed p;
    struct Draw d;
    rows=malloc(2*Row);
    uint8_t *dst=malloc(Band);
    assert(rows && dst);
    // Repeated rows straddle one, two or all three stripe boundaries.
    unsigned spans[]={1,2,3,7,89,90,91,179,180,181,359,360,361,539,540,541,719,720};
    for(unsigned i=0;i<sizeof spans/sizeof spans[0];++i) {
        for(unsigned y=0;y<Height;++y) {
            uint8_t *r=frame.data+y*Row;
            memset(r,y/spans[i],Row);
            if(spans[i]>1) memset(r+4*(y/spans[i]%Width),0x57,4);
        }
        assert(pack_rows(&frame,&p,&d));
        for(unsigned s=0;s<4;++s) {
            memset(dst,0x3a,Band);
            assert(unpack_range(&p,dst,s*180,180) && !memcmp(dst,frame.data+s*Band,Band));
            assert(crc32(0,frame.data,(s+1)*Band)==d.prefix[s]);
        }
        assert(d.prefix[3]==d.source);
        --p.size;
        assert(!unpack_range(&p,dst,0,180));
    }
    assert(!unpack_range(&p,dst,0,0) && !unpack_range(&p,dst,Height,1));
    assert(!unpack_range(&p,dst,541,180) && !unpack_range(&p,dst,0,~0u));
    assert(!unpack_range(&p,dst,~0u,180));
    free(dst);
    free(rows);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder)/'stripes'
            subprocess.run(['xcrun','--sdk','macosx','clang','-x','c','-','-Wall','-Wextra','-Werror',
                            '-fsanitize=address,undefined','-fno-sanitize-recover=all','-lz','-o',exe],
                           input=program,text=True,env=ENV,check=True,timeout=30)
            subprocess.run([exe],env=ENV,check=True,timeout=12)

    @unittest.skipUnless(APPLE and (DECODER['LAB']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires the verified host decoder cache')
    def test_real_host_and_partial(self):
        builder = BUILD['build_executable']
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            binary = builder(tmp/'good', host=True, **FLAGS)
            raw = subprocess.check_output([binary,'--host-test'], env=ENV, timeout=12)
            self.assertLessEqual(len(raw), 4096)
            result = WIRE['_parse_stream'](raw, host=True)
            self.assertTrue(result['ok'] and result['version'] == 11)
            self.assertNotIn('color_us', result)
            for group in ('baseline','clips'):
                self.assertEqual(sum(x['checked'] for x in result[group]),221184000)
                self.assertEqual([x['readback_crc32'] for x in result[group]], [0x4bd8b28b,0x5add4727])
                self.assertEqual([x['mismatches'] for x in result[group]], [0,0])
            # With a 6979-byte temporary instead of 8192 the first 6532-byte
            # HEVC image fits but the next one must fail without publication.
            src = (TOOL/'TbFrame27.c').read_text()
            self.assertEqual(src.count('bytes[8192]'),1)
            (tmp/'TbFrame27.c').write_text(src.replace('bytes[8192]','bytes[6979]'))
            for name in ('TbFrameMetal27.h','TbFrameMetal27.m','protocol.py'):
                shutil.copyfile(TOOL/name,tmp/name)
            with patch.dict(builder.__globals__, HERE=tmp):
                small = builder(tmp/'small', host=True, **FLAGS)
            failed = subprocess.run([small,'--host-test'], env=ENV, capture_output=True, timeout=12)
            report = WIRE['_parse_stream'](failed.stdout, host=True)
            self.assertFalse(report['ok'])
            row = report['clips'][1]
            self.assertEqual((report['status'],row['packed'],row['failed_frame']), ('pack',1,1))
            self.assertFalse(any(x['drawn'] for x in report['clips'] + report['baseline']))

    @unittest.skipUnless(APPLE and (DECODER['LAB']/'decoder-iphoneos-neon/receipt.json').exists(),
                         'Requires the verified arm64e decoder cache')
    def test_arm64e_full(self):
        for stripes, single in ((False,False), (True,False), (True,True)):
            with self.subTest(stripes=stripes, single=single):
                self.check_arm64e(stripes, single)

        self.check_arm64e(True, True, row_pair=True)
        self.check_arm64e(True, True, yuv_gpu=True)

    def check_arm64e(self, stripes, single, row_pair=False, yuv_gpu=False):
        work = DECODER['LAB']/'decoder-iphoneos-neon'
        DECODER['verify_config'](work, neon=True)
        self.assertEqual(json.loads((work/'receipt.json').read_bytes()),
                         DECODER['receipt'](work, neon=True, host=False))
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            (tmp/'Fixtures.h').write_text(DECODER['header']())
            (tmp/'FrameRefs.h').write_text(BUILD['frame_references'](full_res=True))
            BUILD['SHADER'](tmp, 'iphoneos', ENV, yuv_gpu=yuv_gpu)
            binary = tmp/'arm64e'
            flags = ['-DTB_FRAME_'+k+'=1' for k in ('PROGRESS','DEFERRED','COMPACT','ALL',
                                                     'PROFILE','PAIR','POLL','NOTIFY','FULL_RES')]
            if stripes:
                flags.append('-DTB_FRAME_STRIPES=1')
            if single:
                flags.append('-DTB_FRAME_SINGLE=1')
            if row_pair:
                flags.append('-DTB_FRAME_ROW_PAIR=1')
            if yuv_gpu:
                flags.append('-DTB_FRAME_YUV_GPU=1')
            subprocess.run(['xcrun','--sdk','iphoneos','clang',*DECODER['target_flags'](False,True),
                            *flags,'-O2','-Wall','-Wextra','-Werror','-fno-autolink','-fobjc-arc',
                            '-Wl,-dead_strip','-Wl,-dead_strip_dylibs','-I',tmp,'-I',work,
                            '-I',work/DECODER['RELEASE'],TOOL/'TbFrame27.c', TOOL/'TbFrameMetal27.m',
                            *(work/x for x in DECODER['ARCHIVES']),'-lz','-o',binary],
                           env=ENV, check=True, timeout=45)
            DECODER['audit_neon'](binary,False)
            self.assertNotIn(b'LC_CODE_SIGNATURE', subprocess.check_output(['xcrun','otool','-l',binary],env=ENV))
            symbols = set(subprocess.check_output(['xcrun','nm','-uj',binary],env=ENV).split())
            self.assertIn(b'_dispatch_semaphore_wait',symbols)
            self.assertFalse(any(b'Audio' in sym for sym in symbols))

    @unittest.skipUnless(APPLE and (DECODER['LAB']/'decoder-macosx-neon/receipt.json').exists(),
                         'Requires the verified host decoder cache')
    def test_stripe_pipeline(self):
        for single in (False,True):
            with self.subTest(single=single):
                self.check_stripes(single)
        self.check_stripes(True, yuv_gpu=True)

    def check_stripes(self, single, yuv_gpu=False):
        builder = BUILD['build_executable']
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            opts = dict(FLAGS, host=True, stripes=True, single=single, yuv_gpu=yuv_gpu)
            binary = builder(tmp/'stripes', **opts)
            raw = subprocess.check_output([binary, '--host-test'], env=ENV, timeout=12)
            report = WIRE['_parse_stream'](raw, host=True)
            self.assertLessEqual(len(raw), 4096)
            self.assertTrue(report['ok'] and report['version'] == (16 if yuv_gpu else 13 if single else 12))
            if yuv_gpu:
                self.assertEqual(report['nv12_bytes'], [3572,96242])
                self.assertIs(report['yuv_gpu'], True)
            self.assertEqual('baseline' in report, not single)
            for group in (('clips',) if single else ('baseline', 'clips')):
                rows = report[group]
                self.assertEqual([x['checked'] for x in rows], [110592000]*2)
                self.assertEqual([x['readback_crc32'] for x in rows], [0x4bd8b28b,0x5add4727])
                self.assertEqual([x['mismatches'] for x in rows], [0,0])
            # Alter a throwaway source copy. Exercise the second H.264 image
            # in the paired comparison and the last HEVC image in single mode.
            clip, pick = (1,29) if single else (0,1)
            src = (TOOL/'TbFrame27.c').read_text()
            call = ('if (!tb_frame_metal_profile(readback, Width,' if yuv_gpu else
                    'if (!tb_frame_metal_profile(rgba, Row,')
            for needle, action in [
                ('if (!unpack_range(&scratch,', 'if (hit && *mode == \'U\') { stopped="unpack"; return false; }\n'),
                (call, 'if (hit && *mode == \'M\') part.deadline_us=1;\n'),
                ('if (checking >= limit)', 'if (hit && *mode == \'T\') { stopped="timeout"; return false; }\n'),
                ('if (memcmp(pixels, rgba, TargetBytes))', 'if (hit && *mode == \'R\') rgba[TargetBytes-1] ^= 1;\n'),
            ]:
                self.assertEqual(src.count(needle),1)
                src = src.replace(needle, action + '        ' + needle)
            src = src.replace('if (hit && *mode == \'U\')',
                              'const char *mode = getenv("TEST_STRIPE");\n'
                              f'        bool hit = mode && index=={clip} && pick=={pick} && s==(unsigned)(mode[1]-\'0\');\n'
                              '        if (hit && *mode == \'U\')')
            if yuv_gpu:
                shutil.copyfile(TOOL/'TbFrameNV1227.h', tmp/'TbFrameNV1227.h')
                src = src.replace('if (!tb_nv12_stripe(index,',
                                  "if (hit && *mode == 'V') tb_nv12_archive.crc[236+s] ^= 1;\n"
                                  "        if (!tb_nv12_stripe(index,")
                src = src.replace('if (!tb_nv12_save(index,',
                                  'if ((index==1 && pick==29 && getenv("FAIL_SAVE")) || !tb_nv12_save(index,')
            (tmp/'TbFrame27.c').write_text(src)
            for name in ('TbFrameMetal27.h','TbFrameMetal27.m','protocol.py'):
                shutil.copyfile(TOOL/name,tmp/name)
            with patch.dict(builder.__globals__, HERE=tmp):
                fault = builder(tmp/'fault', **opts)
            cases = dict(U='unpack', M='metal', T='timeout', R='readback')
            if yuv_gpu:
                fail = subprocess.run([fault,'--host-test'], env=dict(ENV,FAIL_SAVE='yes'),
                                      capture_output=True, timeout=12)
                self.assertNotEqual(fail.returncode,0)
                partial = WIRE['_parse_stream'](fail.stdout, host=True)
                self.assertEqual(partial['status'], 'pack')
                self.assertEqual(partial['clips'][1]['packed'], 29)
                self.assertEqual(partial['nv12_bytes'], [3572,96242-1676])
                cases['V'] = 'unpack'
            for letter, status in cases.items():
                for s in range(4):
                    with self.subTest(status=status, stripe=s):
                        failed = subprocess.run([fault,'--host-test'], env=dict(ENV,TEST_STRIPE=letter+str(s)),
                                                capture_output=True, timeout=12)
                        self.assertNotEqual(failed.returncode,0)
                        result = WIRE['_parse_stream'](failed.stdout, host=True)
                        row = result['clips' if single else 'baseline'][clip]
                        self.assertEqual((result['status'],row['drawn'],row['failed_frame']), (status,pick,pick))
                        self.assertEqual(row['checked'], (4*pick+s+(letter=='R'))*921600)
                        self.assertEqual(row['mismatches'], int(letter=='R'))
                        self.assertEqual(row['readback_crc32'], WIRE['FULL_RGBA_PREFIX'][clip][pick])


if __name__ == '__main__':
    unittest.main()
