# SPDX-License-Identifier: BSD-2-Clause-Patent
"""App v14. Only fixed in-memory thumbnail data. Never start the full probe."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app_text_steps26.py')))
TOOL, ENV, BUILD, parse, line = (BASE[k] for k in ('TOOL', 'ENV', 'BUILD', 'parse', 'line'))
FLAGS = dict(suite=True, phases=True, mtu=True, text_steps=True, orientation=True)
PASS = dict(status='ok', mask=255, checked=1024, errors=0, max_error=1)
BUDGET = dict(status='budget', mask=0, checked=0, errors=0, max_error=0)


def record(item=PASS, **changes):
    ok = item['status'] == 'ok'
    return BASE['record'](version=14, orientation=item, ok=ok, status='ok' if ok else 'orientation') | changes


class Orientation(unittest.TestCase):
    def test_selection(self):
        fn, mock = BUILD['build'], Mock()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(fn.__globals__, build_executable=mock):
                out = fn(tmp, **FLAGS)
                mock.assert_called_once_with(out, **FLAGS)
            for bad in ([{k:False} for k in FLAGS if k != 'orientation'] +
                        [{k:True} for k in ('pcm','rate','text_timing','planar','resume')] +
                        [dict(orientation=1),dict(orientation=None)]):
                with self.subTest(change=bad), self.assertRaises(ValueError):
                    fn(tmp, **(FLAGS | bad))

    def test_independent_reference(self):
        source = (TOOL/'TbApp27.m').read_text()
        data, rgb = BASE['V7']['V5']['OLD']['synthetic_jpeg']()
        def array(text, key):
            part = text.split(key,1)[1].split('};',1)[0]
            return [int(x,0) for x in re.findall(r'0x[0-9a-fA-F]+|[0-9]+',part)]
        self.assertEqual(bytes(array(source, 'synthetic_jpeg[] = {')), data)
        self.assertEqual(array(source, 'jpeg_rgb[8][3] = {'), [c for tile in rgb for c in tile])
        actual = array((TOOL/'AppOrientation51.h').read_text(), 'orientation_tiles[8][8] = {')
        # Forward transform of source coordinates, independent of the reverse lookup.
        expected = []
        for i in range(8):
            dst = [None]*8
            for origin in range(8):
                x, y = origin%4, origin//4
                u,v = ((x,y),(3-x,y),(3-x,1-y),(x,1-y),(y,x),(1-y,x),(1-y,3-x),(y,3-x))[i]
                dst[v*(4 if i<4 else 2)+u] = origin
            expected.extend(dst)
        self.assertEqual(actual, expected)

    def test_wire_and_legacy(self):
        legacy = BASE['record']()
        late = BASE['V7']['V5']['OLD']['later']()
        for d in (legacy, record(), record(BUDGET, late=late), record(BUDGET, status='js', js_ok=False, js_result=0)):
            self.assertEqual(parse(line(d)), d)
        for data in (line(record()).rjust(4097), line(record(version=13)), line(record(version=8)),
                     line(record()).replace(b'"mask":',b'"mask":255,"mask":'),line(legacy | dict(version=14)),
                     line(record(late=late | dict(orientation=PASS))),line(record(t=40))):
            with self.assertRaises(ValueError):
                parse(data)
        for k in ('pcm','rate','planar','text_timing','resume'):
            with self.assertRaises(ValueError):
                parse(line(record(**{k:{}})))
        skipped = BUDGET | dict(status='skipped')
        d = record(skipped,status='suite',text_steps=7)
        d['suite'].update(ok=False,text=dict(status='budget',glyphs=0,missing=0,layout=False))
        d['phases']['text'].update(state='call_timeout')
        self.assertEqual(parse(line(d)),d)
        for bad in (d | dict(orientation=BUDGET),record(skipped),record(BUDGET,ok=True,status='ok')):
            with self.assertRaises(ValueError):
                parse(line(bad))

    def test_prefix_and_pixel_bounds(self):
        for n in range(8):
            base = dict(mask=(1<<n)-1,checked=128*n,errors=0,max_error=0)
            for status in ('source','metadata','thumbnail','geometry','bitmap'):
                d = record(base | dict(status=status))
                self.assertEqual(parse(line(d)),d)
            for errors, peak in ((1,4),(128,255)):
                d = record(base | dict(status='pixels',checked=(n+1)*128,errors=errors,max_error=peak))
                self.assertEqual(parse(line(d)),d)
        for key in PASS:
            for x in (True,1.0,None,{},'invalid'):
                with self.assertRaises(ValueError):
                    parse(line(record(PASS | {key:x})))
        for change in (dict(mask=7),dict(max_error=4),dict(errors=1),dict(checked=1023),dict(extra=0),
                       dict(status='geometry'),dict(status='budget'),dict(status='pixels',errors=1,max_error=4)):
            with self.assertRaises(ValueError):
                parse(line(record(PASS | change)))
        mismatch = dict(status='pixels',mask=1,checked=256,errors=1,max_error=4)
        for change in (dict(mask=2),dict(mask=-1),dict(mask=256),dict(errors=129),dict(errors=0),
                       dict(max_error=3),dict(max_error=256),dict(checked=128)):
            with self.assertRaises(ValueError):
                parse(line(record(mismatch | change)))

    @unittest.skipUnless(sys.platform=='darwin','requires Apple SDKs')
    def test_real_thumbnails_and_faults(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports, controls = replay(Path(tmp))
        for item in reports.values():
            d = record(item['orientation'])
            self.assertEqual(parse(line(d)), d)
        self.assertEqual(reports['normal']['orientation']['status'],'ok')
        for stage in ('source','metadata','thumbnail','geometry','bitmap'):
            o = reports[stage]['orientation']
            self.assertEqual((o['status'],o['mask'],o['checked']), (stage,3,256))
        for tag in range(1,9):
            o = reports[f'pixel{tag}']['orientation']
            self.assertEqual(o,dict(status='pixels',mask=(1<<(tag-1))-1,checked=128*tag,errors=1,max_error=4))
        self.assertEqual(reports['tolerance']['orientation'], PASS | dict(max_error=3))
        for stage in ('blocked','expired'):
            self.assertEqual(reports[stage]['orientation'], BUDGET)
        self.assertEqual(controls, [('ok',128,0)]+[('pixels',128,128)]*3+[('geometry',0,0)]*4)


MODEL = r"""
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <ImageIO/ImageIO.h>
#include <assert.h>
// FIXTURE
enum { Normal, Source, Metadata, Thumbnail, Geometry, Bitmap, Pixel, Tolerance, Ignore, Blocked };
static int mode;
static unsigned call, target;
static dispatch_semaphore_t releaseWorker;
static BOOL inject(int fault) { return mode==fault && call==target; }
static CGImageSourceRef make_source(CFDataRef data, CFDictionaryRef opts) {
    ++call;
    if (inject(Blocked)) assert(!dispatch_semaphore_wait(releaseWorker,dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC)));
    return inject(Source) ? NULL : CGImageSourceCreateWithData(data,opts);
}
static CFDictionaryRef properties(CGImageSourceRef src, size_t i, CFDictionaryRef opts) {
    return inject(Metadata) ? NULL : CGImageSourceCopyPropertiesAtIndex(src,i,opts);
}
static CGImageRef thumbnail(CGImageSourceRef src, size_t i, CFDictionaryRef opts) {
    if (inject(Thumbnail)) return NULL;
    NSMutableDictionary *params = [(__bridge NSDictionary *)opts mutableCopy];
    if (inject(Geometry)) params[(__bridge NSString *)kCGImageSourceThumbnailMaxPixelSize] = @8;
    if (mode==Ignore) params[(__bridge NSString *)kCGImageSourceCreateThumbnailWithTransform] = @NO;
    return CGImageSourceCreateThumbnailAtIndex(src,i,(__bridge CFDictionaryRef)params);
}
static void flush(CGContextRef bitmap) {
    CGContextFlush(bitmap);
    if (inject(Pixel) || inject(Tolerance)) ((uint8_t *)CGBitmapContextGetData(bitmap))[3] = inject(Pixel) ? 251 : 252;
}
#define CGImageSourceCreateWithData make_source
#define CGImageSourceCopyPropertiesAtIndex properties
#define CGImageSourceCreateThumbnailAtIndex thumbnail
#define CGColorSpaceCreateWithName(name) (inject(Bitmap) ? NULL : CGColorSpaceCreateWithName(name))
#define CGContextFlush flush
#include "AppOrientation51.h"
#define TB_APP_TEXT_STEPS 1
#define TB_APP_ORIENTATION 1
struct AppSuite {
    const char *sql, *pdf, *text;
    uint64_t text_deadline;
    _Atomic unsigned text_steps;
    struct AppOrientation orientation;
};
static void suite_sql(struct AppSuite *s) { s->sql="ok"; }
static void suite_pdf(struct AppSuite *s) { s->pdf="ok"; }
static void suite_text(struct AppSuite *s) { s->text="ok"; }
#include "AppPhases26.h"
static void emit(const char *key, struct AppOrientation r, uint64_t start) {
    char text[180] = {0};
    assert(append_orientation(text,sizeof text,&r));
    printf("{\"case\":\"%s\",\"elapsed_us\":%llu%s}\n",key,
           (clock_gettime_nsec_np(CLOCK_MONOTONIC)-start)/1000ull,text);
    text[0]=0;
    assert(!append_orientation(text,4,&r));
}
int main(void) { @autoreleasepool {
    const char *keys[] = {"normal","source","metadata","thumbnail","geometry","bitmap"};
    target=3;
    for (mode=0;mode<=Bitmap;mode++) {
        call=0;
        uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC);
        emit(keys[mode],orientation_check(start+100*NSEC_PER_MSEC),start);
    }
    mode=Pixel;
    for (target=1;target<=8;target++) {
        call=0;
        char key[16];
        snprintf(key,sizeof key,"pixel%u",target);
        uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC);
        emit(key,orientation_check(start+100*NSEC_PER_MSEC),start);
    }
    mode=Tolerance; call=0; target=1;
    uint64_t now=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    emit("tolerance",orientation_check(now+100*NSEC_PER_MSEC),now);
    call=0;
    emit("expired",orientation_check(now),now);
    assert(!call);
    mode=Ignore;
    for (int tag=1;tag<=8;++tag) {
        struct AppOrientation r={0};
        const char *issue=orientation_one(&r,tag,UINT64_MAX);
        printf("control %s %u %u\n",issue ? issue : "ok",r.checked,r.errors);
    }
    mode=Blocked; call=0;
    releaseWorker=dispatch_semaphore_create(0);
    dispatch_group_t group=dispatch_group_create();
    struct AppPhase phases[3]={0};
    now=clock_gettime_nsec_np(CLOCK_MONOTONIC);
    struct AppSuite result=run_phases(UINT64_MAX,false,phases,group);
    char text[320]={0};
    assert(append_phases(text,sizeof text,phases) && phases[2].state==PhaseDone);
    assert(dispatch_group_wait(group,DISPATCH_TIME_NOW));
    dispatch_semaphore_signal(releaseWorker);
    assert(!dispatch_group_wait(group,dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC)));
    assert(call==1);
    emit("blocked",result.orientation,now);
} return 0; }
"""


def replay(tmp):
    source = (TOOL/'TbApp27.m').read_text()
    fixture = source[source.index('enum { JpegW'):source.index('static void jpeg(')]
    code = MODEL.replace('// FIXTURE',fixture)
    env = dict(ENV,HOME=str(tmp),TMPDIR=str(tmp),CLANG_MODULE_CACHE_PATH=str(tmp/'modules'))
    dev = Path(env.get('DEVELOPER_DIR','/Applications/Xcode.app/Contents/Developer'))
    compilers = dev/'Toolchains/XcodeDefault.xctoolchain/usr/bin'
    sdk = dev/'Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk'
    exe = tmp/'orientation'
    subprocess.run([compilers/'clang','-isysroot',sdk,'-Wall','-Wextra','-Werror','-fobjc-arc','-O2',
                    '-I',TOOL,'-framework','Foundation','-framework','CoreGraphics','-framework','ImageIO',
                    '-x','objective-c','-','-o',exe],input=code,text=True,env=env,check=True,timeout=60)
    linked = subprocess.check_output([compilers/'otool','-L',exe],env=env,text=True,timeout=10)
    if 'ImageIO.framework' not in linked or re.search(r'(UIKit|AudioToolbox|AVFoundation|Network)\.framework',linked):
        raise AssertionError('Unexpected thumbnail harness dependencies')
    lines = subprocess.check_output([exe],env=env,text=True,timeout=5).splitlines()
    reports, controls = {}, []
    for entry in lines:
        if entry.startswith('control '):
            _,status,n,bad = entry.split()
            controls.append((status,int(n),int(bad)))
        else:
            d = json.loads(entry)
            reports[d.pop('case')] = d
    return reports,controls


if __name__=='__main__':
    unittest.main()
