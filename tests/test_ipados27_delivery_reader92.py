# SPDX-License-Identifier: BSD-2-Clause-Patent
"""AV v10 reader observations. No movie, codec, system counter or external input."""
from hashlib import sha256
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
import zlib

# Use the existing in-memory AV and CoreVideo stand-ins. Only sample timing
# arithmetic, Foundation and the real reader/checksum logic run on the host.
STUB = runpy.run_path(str(Path(__file__).with_name('test_ipados27_system_reader83.py')))
APP, READER, extract = (STUB[key] for key in ('APP', 'READER', 'extract'))
HEADER = (APP.parent / 'tb321fu-av27/AvDelivery92.h').read_text()


def replay():
    fixture = STUB['HOST'].split('static void geometry(')[0]
    images = [bytes([16 + 100*i])*(320*180) + bytes([128+i])*(320*90) for i in range(3)]
    # Keep the setup through the actual pre-file gate. No real file is opened.
    entry = extract('static void run(', 'NSURL *url = checkedFile')
    entry = entry[entry.index('uint64_t begin ='):].replace('uint64_t begin = r->begin;', '')
    for key, value in (
        ('// RESULT', extract('struct Result {', 'static uint64_t now')),
        ('// GATE', FAKE + extract('static BOOL proceed(', 'static NSURL *checkedFile')),
        ('// LOAD', extract('static NSArray<AVAssetTrack *> *load(', 'static AVAssetTrack *onlyVideo')),
        ('// CHECKS', extract('static bool exact(', 'static void run(')),
        ('// ENTRY', READER[READER.index('static bool decoded('):]),
        ('assert(slot==0);', 'assert(slot==0);' + entry),
        ('++reads;', '++reads; if (emptyInput) return NULL;'),
        ('- (NSInteger)status {', '- (NSInteger)status { sawStatus=YES;'),
        ('++releases;', '++releases; if (stopOnRelease) cancelled=YES;'),
        ('FRAME_CRCS', ', '.join(str(zlib.crc32(p))+'u' for p in images)),
        ('ALL_CRC', str(zlib.crc32(b''.join(images)))+'u'),
        ('SHA_OF_ZERO_GRAY', sha256(bytes(160*90)).hexdigest()),
    ):
        if key not in fixture:
            raise ValueError('Update synthetic reader fixture for ' + key)
        fixture = fixture.replace(key, value)
    return '#include <sys/sysctl.h>\nstatic int emptyInput, sawStatus, stopOnRelease;\n' + fixture + CASES


class DeliveryReader(unittest.TestCase):
    def test_projection_and_gate(self):
        self.assertIn('TB_AV_HD89 != 1 || TB_AV_HEVC90 != 1', READER)
        self.assertNotIn('sysctlbyname', READER)
        self.assertEqual(HEADER.count('sysctlbyname('), 1)
        self.assertIn('sysctlbyname("kern.tb321fu.vtdelivery27", raw, &size, NULL, 0)', HEADER)
        self.assertIn('uint32_t raw[24]', HEADER)
        self.assertIn('size == sizeof raw', HEADER)
        keys = re.search(r'index\[\]\s*=\s*\{([\d, ]+)\}', HEADER).group(1)
        self.assertEqual(list(map(int, keys.split(','))), [i for i in range(24) if i not in (11,14,23)])
        self.assertLess(HEADER.index('proceed('), HEADER.index('sysctlbyname('))
        self.assertGreater(HEADER.rindex('proceed('), HEADER.index('sysctlbyname('))

    def test_points(self):
        pre = extract('static void run(', 'NSURL *url = checkedFile')
        loop = extract('static void readFrames(', 'static void run(')
        self.assertEqual(sorted(re.findall(r'observeDelivery92\(r, (\d), eligible\)', READER)),
                         ['0', '1', '2'])
        self.assertIn('observeDelivery92(r, 0', pre)
        self.assertLess(loop.index('reader.status'), loop.index('observeDelivery92(r, 2'))
        self.assertLess(loop.index('CFRelease(sample)'), loop.index('observeDelivery92(r, 1'))
        self.assertLess(loop.index('if (!valid) return'), loop.index('observeDelivery92(r, 1'))
        self.assertIn('r->frames + r->markers == 1', loop)
        host = replay()
        self.assertNotIn('open(', host)
        self.assertIn('#define sysctlbyname stubQuery', host)
        self.assertEqual(host.count('observeDelivery92(r,'), 3)

    @unittest.skipUnless(sys.platform == 'darwin', 'requires Foundation and CMTime')
    def test_synthetic_control_and_device(self):
        source = replay()
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HOME=td, TMPDIR=td, CLANG_MODULE_CACHE_PATH=td+'/modules')
            env.pop('SDKROOT', None)
            for device in (0, 1):
                with self.subTest(device=device):
                    exe = Path(td)/'synthetic'
                    subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-x', 'objective-c', '-',
                                    '-I', APP, '-fobjc-arc', '-fblocks', '-fno-modules',
                                    '-Wall', '-Wextra', '-Werror', '-O1', '-DTB_AV_HD89=1',
                                    '-DTB_AV_HEVC90=1', '-DTB_AV_DELIVERY92=1', f'-DFAKE_IOS={device}',
                                    '-framework', 'Foundation', '-framework', 'CoreMedia', '-lz', '-o', exe],
                                   input=source, text=True, env=env, cwd=td, check=True, timeout=30)
                    imports = subprocess.check_output(['nm', '-u', exe], env=env, cwd=td, text=True, timeout=8)
                    self.assertNotIn('_sysctl', imports)
                    subprocess.run([exe], env=env, cwd=td, check=True, timeout=8)


FAKE = r"""
#undef TARGET_OS_IOS
#define TARGET_OS_IOS FAKE_IOS
#undef TARGET_OS_SIMULATOR
#define TARGET_OS_SIMULATOR 0
#define CMGetAttachment(s,key,mode) NULL
#define sysctlbyname stubQuery
enum Probe { Normal, Short, Long, Unavailable, Zero, Past, Pressure, Revoke };
static enum Probe inject;
static unsigned point, attempts;
static int __attribute__((unused)) stubQuery(const char *key, void *p, size_t *size, void *in, size_t n) {
    assert(!strcmp(key,"kern.tb321fu.vtdelivery27") && p && *size==96 && !in && !n);
    const unsigned i = !starts ? 0 : sawStatus ? 2 : 1;
    assert(!(attempts & (1u<<i)) && !hot && !cancelled && clockNS<until);
    if (i==0) assert(!callbacks && !reads);
    if (i==1) assert(reads==1 && releases==1 && locks==unlocks);
    if (i==2) assert(reads==releases+1);
    attempts |= 1u<<i;
    for (unsigned j=0;j<24;j++) ((uint32_t *)p)[j] = UINT32_MAX-i*100-j;
    if (i==point) switch (inject) {
        case Short: --*size; break;
        case Long: ++*size; break;
        case Unavailable: return -1;
        case Zero: memset(p,0,*size); break;
        case Past: clockNS=until; break;
        case Pressure: hot=YES; break;
        case Revoke: cancelled=YES; break;
        default: break;
    }
    return 0;
}
"""

CASES = r"""
static void test(enum Case scenario, NSString *stage, unsigned tried, unsigned valid) {
    sawStatus=attempts=0;
    NSDictionary *row=attempt(scenario,6ull*NSEC_PER_SEC,stage);
    assert(attempts==(FAKE_IOS ? tried : 0));
    NSArray *a=row[@"delivery"];
    assert(a.count==3 && [NSJSONSerialization isValidJSONObject:a]);
    for (unsigned i=0;i<3;i++) {
        if (!FAKE_IOS || !(valid & (1u<<i))) { assert(a[i]==NSNull.null); continue; }
        NSArray *cells=a[i];
        assert(cells.count==21);
        for (unsigned j=0,k=0;j<24;++j) if (j!=11 && j!=14 && j!=23) {
            uint32_t expected=inject==Zero && i==point ? 0 : UINT32_MAX-i*100-j;
            assert([cells[k++] isEqual:@(expected)]);
        }
    }
}
int main(void) {
    @autoreleasepool {
        test(Good,@"ok",7,7);
        test(Markers,@"ok",7,7);
        test(Missing,@"decoded_pts",7,7);
        test(BadCRC,@"crc",7,7);
        test(NoEOF,@"read",7,7);
        test(StartFailure,@"start",1,1);
        test(TrackFailure,@"load_tracks",1,1);
        test(Hot,@"thermal",0,0);
        test(BadMarker,@"marker",1,1);
        test(BadLayout,@"nv12",1,1);
        test(Extra,@"sample",3,3);
        test(LateEOF,@"deadline",3,3);
        emptyInput=1;
        test(Good,@"count",5,5);
        test(NoEOF,@"read",5,5);
        emptyInput=0;
        stopOnRelease=1;
        test(Good,@"cancelled",1,1);
        stopOnRelease=0;
#if FAKE_IOS
        for (point=0;point<3;++point) {
            for (inject=Short;inject<=Unavailable;inject++) test(Markers,@"ok",7,7^(1u<<point));
            inject=Zero; test(Good,@"ok",7,7);
            unsigned tried=(2u<<point)-1, valid=(1u<<point)-1;
            inject=Past; test(Good,@"deadline",tried,valid);
            inject=Pressure; test(Good,@"thermal",tried,valid);
            inject=Revoke; test(Good,@"cancelled",tried,valid);
            assert(reads==(point==0?0u:point==1?1u:4u));
        }
#endif
    }
}
"""

if __name__ == '__main__':
    unittest.main()
