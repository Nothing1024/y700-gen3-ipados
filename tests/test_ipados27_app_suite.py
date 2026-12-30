# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay v5 against the same local mock sensor and loopback transport as v4."""
import json
from pathlib import Path
import runpy
import select
import socket
import subprocess
import sys
import tempfile
import unittest


OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_app27.py')))
TOOL, ENV, parse, sample = (OLD[key] for key in ('TOOL', 'ENV', 'parse', 'sample'))
BUILD = runpy.run_path(str(TOOL / 'build.py'))


def suite():
    return dict(ok=True, sqlite=dict(status='ok', rows=2),
                text=dict(status='ok', glyphs=6, missing=0, layout=True),
                pdf=dict(status='ok', checked=8192, errors=0))


def row(**changes):
    return json.loads(OLD['v4']()) | dict(version=5, suite=suite()) | changes


def line(obj):
    return json.dumps(obj, separators=(',', ':')).encode() + b'\n'


def failure(part, **fields):
    obj = row(status='suite', ok=False, late=OLD['later']())
    obj['suite']['ok'] = False
    obj['suite'][part].update(fields)
    return obj


class SuiteProtocol(unittest.TestCase):
    def test_wire_versions_and_boundaries(self):
        data = line(row(late=OLD['later']()))
        for raw, size in ((OLD['report'](), 2048), (OLD['v2'](), 2048), (OLD['v3'](), 2048),
                          (OLD['v4'](), 2048), (data, 4096)):
            self.assertTrue(parse(raw.rjust(size))['ok'])
            with self.assertRaises(ValueError):
                parse(raw.rjust(size + 1))
        for bad in (line(row(version=4)), OLD['v4'](version=5), line(row(suite=None)),
                    line(row(suite=suite() | {'extra': 1})), line(row(suite=suite() | {'ok': 1})),
                    line(row(late=OLD['later'](suite=suite()))), line(row(media=None)),
                    line(row(ok=False, status='suite')), line(row(platform='macos')),
                    data.replace(b'"rows":', b'"rows":0,"rows":'), data[:-1], data + data):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_independent_failures_and_missing_metrics(self):
        for part, fields in [
                ('sqlite', dict(status='verify', rows=1)), ('sqlite', dict(status='close')),
                ('sqlite', dict(status='transaction', rows=0)),
                ('text', dict(status='runs', glyphs=0, layout=False)),
                ('text', dict(status='missing', missing=2)),
                ('text', dict(status='layout', glyphs=5, layout=False)),
                ('pdf', dict(status='page', checked=0)), ('pdf', dict(status='pixels', errors=8192)),
                ('pdf', dict(status='budget', checked=0))]:
            obj = failure(part, **fields)
            self.assertEqual(parse(line(obj)), obj)
            with self.assertRaises(ValueError):
                parse(line(obj | dict(status='ok', ok=True)))
            with self.assertRaises(ValueError):
                parse(line(obj | dict(suite=obj['suite'] | dict(ok=True))))
            obj.update(late=None, status='js', js_result=0, js_ok=False)
            self.assertEqual(parse(line(obj))['status'], 'js')
        for part, fields in [
                ('sqlite', dict(status='open')), ('sqlite', dict(status='verify', rows=3)),
                ('sqlite', dict(status='budget', rows=0)), ('sqlite', dict(status='skipped', rows=0)),
                ('text', dict(status='layout')), ('text', dict(status='missing', missing=7)),
                ('text', dict(status='missing', missing=True)), ('text', dict(status='layout', layout=0)),
                ('text', dict(status='missing', missing=1, glyphs=5)),
                ('text', dict(status='layout', glyphs=33, layout=False)),
                ('text', dict(status='unknown', glyphs=0, layout=False)),
                ('pdf', dict(status='pixels', errors=0)), ('pdf', dict(status='pixels', errors=8193)),
                ('pdf', dict(status='pixels', checked=8191, errors=1)), ('pdf', dict(status='page')),
                ('pdf', dict(status='bitmap', checked=False)), ('pdf', dict(status=[])),
                ('pdf', dict(status='budget', checked=0, filename='foo'))]:
            with self.subTest(part=part, fields=fields), self.assertRaises(ValueError):
                parse(line(failure(part, **fields)))
        for part, key in (('sqlite', 'rows'), ('text', 'missing'), ('text', 'glyphs'),
                          ('text', 'layout'), ('pdf', 'checked'), ('pdf', 'errors')):
            obj = row()
            for bad in (None, -1, 0.0, '', {}):
                obj['suite'][part][key] = bad
                with self.assertRaises(ValueError):
                    parse(line(obj))
            del obj['suite'][part][key]
            with self.assertRaises(ValueError):
                parse(line(obj))


INJECT = r'''
#import <CoreText/CoreText.h>
#include <sqlite3.h>
#include <assert.h>
#include <time.h>
static bool inject(const char *stage) {
    const char *mode = getenv("TEST_SUITE");
    assert(!mode || strcmp(mode, "forbid"));
    return mode && !strcmp(stage, mode);
}
static int open_db(const char *name, sqlite3 **db, int flags, const char *vfs) {
    assert(!strcmp(name, ":memory:") && !vfs && flags == (SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE |
           SQLITE_OPEN_MEMORY | SQLITE_OPEN_PRIVATECACHE));
    if (inject("open")) return SQLITE_CANTOPEN;
    return sqlite3_open_v2(name, db, flags, vfs);
}
static const unsigned char *read_db(sqlite3_stmt *stmt, int column) {
    if (inject("verify") && sqlite3_column_int(stmt, 0) == 2) return NULL;
    return sqlite3_column_text(stmt, column);
}
static CTLineRef make_line(CFAttributedStringRef text) {
    if (inject("line")) return NULL;
    if (inject("slow")) nanosleep(&(struct timespec){.tv_sec=2}, NULL);
    return CTLineCreateWithAttributedString(text);
}
static void mock_glyphs(CTRunRef run, CFRange range, CGGlyph *out) {
    CTRunGetGlyphs(run, range, out);
    if (inject("missing")) out[0] = 0;
}
static void mock_advances(CTRunRef run, CFRange range, CGSize *out) {
    CTRunGetAdvances(run, range, out);
    if (inject("layout")) out[0].width = 0;
}
static CGPDFDocumentRef parse_pdf(CGDataProviderRef source) {
    assert(!inject("slow"));
    return inject("parse") ? NULL : CGPDFDocumentCreateWithProvider(source);
}
static void draw_pdf(CGContextRef target, CGPDFPageRef page) {
    CGContextDrawPDFPage(target, page);
    if (inject("pixels")) {
        CGContextFlush(target);
        ((uint8_t *)CGBitmapContextGetData(target))[77] ^= 1;
    }
}
#define sqlite3_open_v2 open_db
#define sqlite3_column_text read_db
#define CTLineCreateWithAttributedString make_line
#define CTRunGetGlyphs mock_glyphs
#define CTRunGetAdvances mock_advances
#define CGPDFDocumentCreateWithProvider parse_pdf
#define CGContextDrawPDFPage draw_pdf
'''


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple frameworks')
class SuiteProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.mock = cls.root / 'mock'
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                        '-fobjc-arc', '-I', TOOL, '-x', 'objective-c', '-', '-o', cls.mock,
                        *BUILD['LIBS'], *BUILD['SUITE_FLAGS'], '-fsanitize=address,undefined',
                        '-fno-sanitize-recover=all'], input=(INJECT + OLD['HARNESS']).encode(),
                       env=ENV, check=True)

    def observe(self, frames, stage='', **changes):
        with subprocess.Popen([self.mock, '--timed-probe'], env=ENV | dict(TEST_SUITE=stage) | changes,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
            try:
                p.stdin.write(b''.join(frames + (frames[-1],) * (6 - len(frames))))
                p.stdin.close()
                self.assertTrue(select.select([p.stdout], [], [], 10)[0])
                port = int(p.stdout.readline())
                with socket.create_connection(('127.0.0.1', port), timeout=3) as client:
                    with client.makefile('rb') as stream:
                        data = stream.read(4097)
                result = parse(data)
                self.assertEqual(result['version'], 5)
                self.assertEqual(p.wait(timeout=3), int(not result['ok']))
                return result
            finally:
                if p.poll() is None:
                    p.kill()

    def test_timing_and_real_apis(self):
        frames = (sample(45), sample(50), sample(70), sample(75))
        result = self.observe(frames, TEST_MEDIA='unfilled')
        self.assertTrue(result['ok'])
        self.assertEqual(result['suite'], suite())
        self.assertEqual(result['late']['t'], 75)
        self.assertEqual(result['media']['status'], 'unfilled')
        result = self.observe(frames, 'slow')
        self.assertEqual(result['status'], 'suite')
        self.assertEqual(result['late']['t'], 75)
        self.assertEqual(result['suite']['sqlite']['status'], 'ok')
        self.assertEqual(result['suite']['text']['status'], 'budget')
        self.assertEqual(result['suite']['pdf']['status'], 'budget')
        result = self.observe(frames, 'line', TEST_JPEG='missing')
        self.assertEqual(result['status'], 'jpeg')
        self.assertIsNone(result['late'])
        for frame, status in ((sample(85, link=1), 'snapshot'), (sample(85, 80000), 'thermal'),
                              (sample(85, battery=43000), 'thermal'), (sample(85, speed=76), 'thermal')):
            result = self.observe((sample(80), frame), 'forbid')
            self.assertEqual(result['status'], status)
            for item in ('sqlite', 'text', 'pdf'):
                self.assertEqual(result['suite'][item]['status'], 'skipped')
            with self.assertRaises(ValueError):
                parse(line(result | dict(suite=suite())))

    def test_failures_stay_independent(self):
        for item, stage, key, value in (
                ('sqlite', 'open', 'rows', 0), ('sqlite', 'verify', 'rows', 1),
                ('text', 'line', 'glyphs', 0), ('text', 'missing', 'layout', True),
                ('text', 'layout', 'layout', False), ('pdf', 'parse', 'checked', 0),
                ('pdf', 'pixels', 'errors', 1)):
            with self.subTest(stage=stage):
                result = self.observe((sample(70), sample(75)), stage)
                self.assertEqual(result['status'], 'suite')
                self.assertEqual(result['suite'][item]['status'], stage)
                self.assertEqual(result['suite'][item][key], value)
                for other in {'text', 'sqlite', 'pdf'} - {item}:
                    self.assertEqual(result['suite'][other], suite()[other])

    def test_default_and_optional_builds(self):
        for opt in (False, True):
            host = BUILD['build_executable'](self.root / 'host', host=True, suite=opt)
            data = subprocess.check_output([host, '--host-test'], env=ENV, timeout=12)
            with self.assertRaises(ValueError):
                parse(data)
            result = json.loads(data)
            self.assertEqual(result['version'], 5 if opt else 4)
            self.assertEqual(result.get('suite'), suite() if opt else None)
            result.update(platform='ipados', t=50, cpu_mc=66000)
            self.assertEqual(parse(line(result)), result)
            binary = self.root / 'app-arm64e'
            subprocess.run(['xcrun', '--sdk', 'iphoneos', 'clang', '-target', 'arm64e-apple-ios27.0',
                            '-O2', '-fobjc-arc', '-Wall', '-Wextra', '-Werror', TOOL / 'TbApp27.m',
                            *BUILD['LIBS'], *(BUILD['SUITE_FLAGS'] if opt else []),
                            '-Wl,-no_adhoc_codesign', '-o', binary], check=True, env=ENV)
            self.assertEqual(subprocess.check_output(['xcrun', 'lipo', '-archs', binary], env=ENV).strip(),
                             b'arm64e')
            imports = subprocess.check_output(['xcrun', 'nm', '-u', binary], env=ENV)
            for symbol in (b'_sqlite3_open_v2', b'_CTLineCreateWithAttributedString', b'_CGContextDrawPDFPage'):
                self.assertEqual(symbol in imports, opt)


if __name__ == '__main__':
    unittest.main()
