# SPDX-License-Identifier: BSD-2-Clause-Patent
"""FNS1. Exercise actual timed sampler branches and archive writer with memory stubs."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

PKG = Path(__file__).resolve().parents[1] / 'package'


def program():
    src = (PKG/'Tb321fuIpados27Progress.c').read_text()

    def section(start, end):
        pos = src.index(start)
        return src[pos:src.index(end, pos)]

    return (STUB.replace('// OPTION', section('static unsigned progress_option(', 'static void progress_thread('))
            .replace('// CONFIG', section('    unsigned scan_test = 0, trace = 0;', '    int scan_result ='))
            .replace('// CLASSIFY', section('static __attribute__((noinline)) uint8_t progress_fences(',
                                           'static int observe_service('))
            .replace('// SAMPLE', section('        uint32_t opened = native_adreno_publish_stats(',
                                         '        uint32_t fc ='))
            .replace('// EXPOSE', section('unsigned tb321fu_ipados27_load_history(', 'static uint64_t load_microseconds('))
            .replace('// RECORD', section('    if (load_history.fence_enabled)\n', '    tb_load_commit(&load_history, r);')))


STUB = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"

// These legacy configurations do not include the muted GOV2 prerequisites.
int tb321fu_ipados27_gov2_enabled(void) { return 0; }
static struct tb_load_history load_history;
static unsigned stream_enabled,load_enabled,kernel_time_enabled,tb321fu_autoreset_deadline_sec;
static const char *keys[]={"tb-g2","tb-live","tb-sn","tb-ld","tb-kt","tb-su","tb-go",
                           "tb-tp","tb-gi","tb-th","tb-bm","tb-fn"};
static unsigned enabled[]={2,1,1,1,1,1,1,1,1,1,3,1};
static unsigned params[12];
static bool PE_parse_boot_argn(const char *name, unsigned *out, size_t size) {
    assert(size==sizeof(*out));
    if (!strcmp(name,"tb-ws")) return false;
    for(unsigned i=0;i<12;i++) if(!strcmp(name,keys[i])) {
        if(params[i]==~0u) return false;
        *out=params[i];
        return true;
    }
    assert(false);
    return false;
}
static uint64_t counter_now(void) { return 100; }
static void tb321fu_ipados27_bt_timing(unsigned n) { (void)n; }
// OPTION
static void configure(unsigned index, unsigned val, unsigned seconds) {
    memset(&load_history,0,sizeof(load_history));
    memcpy(params,enabled,sizeof(params));
    params[index]=val;
    tb321fu_autoreset_deadline_sec=seconds;
// CONFIG
    (void)start;
}

static unsigned stats,plain,details,reason,clients;
static uint32_t wantedSub,wantedRet;
static bool success;
static uint32_t native_adreno_publish_stats(uint32_t *closed) {
    ++stats;
    *closed=0;
    return clients;
}
static bool native_adreno_fences(uint32_t *s,uint32_t *r) {
    ++plain;
    if(success){ *s=wantedSub; *r=wantedRet; }
    return success;
}
static bool native_adreno_fences_detail(uint32_t *s,uint32_t *r,uint32_t *d) {
    ++details;
    assert(d && d[0]==0 && d[1]==0 && d[2]==4);
    d[0]=0xabcdef98u; d[1]=0x4321fedcu;
    if(reason!=4) d[2]=reason;
    if(success){ *s=wantedSub; *r=wantedRet; }
    return success;
}
// CLASSIFY
// EXPOSE

static void take(unsigned sec, unsigned count, bool ok, unsigned state,
                 uint32_t sub, uint32_t ret, unsigned want) {
    clients=count; success=ok; reason=state; wantedSub=sub; wantedRet=ret;
    stats=plain=details=0;
    uint32_t closed=0,submitted=0,retired=0;
// SAMPLE
    assert(stats==1 && plain+details==!!count);
    assert(details==(want && count));
    if(want) assert(load_history.fence_pending==want);
    assert(submitted==(count && ok ? sub : 0u));
    assert(retired==(count && ok ? ret : 0u));
}

static void options(void) {
    for(unsigned i=0;i<12;i++) {
        const unsigned values[]={0,1,2,3,4,~0u};
        for(unsigned j=0;j<6;j++) {
            configure(i,values[j],95);
            const bool on=values[j]==enabled[i] || (i==8 && values[j]==2);
            assert(load_history.fence_enabled==on);
            take(5,1,true,2,6,6,on ? 5 : 0);
            take(5,0,true,2,6,6,on ? 1 : 0);
        }
    }
    for(unsigned t=74;t<=96;t++) {
        configure(11,1,t);
        assert(load_history.fence_enabled==(t==95));
    }
    configure(11,1,95);
    for(unsigned code=0;code<6;code++) {
        const unsigned failures[]={2,3,7,4,7,7};
        take(65,1,false,code,6,6,failures[code]);
        take(65,1,true,code,6,6,code==2 ? 5 : 7);
    }
    take(70,1,true,2,0,0,5);
    take(70,1,false,1,6,6,3);
    take(75,1,true,2,7,6,5);
    take(80,1,true,2,6,7,6);
    take(90,1,true,2,~0u,~0u,5);
    take(95,1,true,2,9,9,0);
}

enum { Max=TB_LOAD_FENCE_ARCHIVE_WORDS, Old=TB_LOAD_BT3_ARCHIVE_WORDS };
static uint32_t before[Max],guard[Max+2];
static void produce(unsigned n,unsigned code) {
    uint32_t sum[64]={0};
    sum[2]=n*5; sum[3]=n*5000; sum[63]=0x12340000u+n;
    uint32_t *r=tb_load_begin(&load_history,sum,0);
    assert(r);
    tb_load_kernel_task(r,n);
    load_history.fence_pending=(uint8_t)code;
// RECORD
    // Stop after staging this slot, before publication. Already released
    // prefix bytes and the previous status word must not change.
    const unsigned bytes=tb321fu_ipados27_load_history(guard+1);
    if(n==1) assert(!bytes);
    else assert(bytes && !memcmp(guard+1,before,bytes));
    tb_load_commit(&load_history,r);
}

static void archive(bool holes) {
    configure(11,1,95);
    assert(Max==Old+7 && Max*4==11260 && Max*4+1024==12284 && Max*4+1024<=12288);
    for(unsigned n=1;n<=TB_LOAD_ROWS;n++) {
        if(holes && (n==3 || n==9 || n==16)) {
            uint32_t missing[64]={0};
            missing[2]=n*5;
            load_history.fence_pending=5;
            assert(!tb_load_begin(&load_history,missing,0));
            continue;
        }
        produce(n,(n-1)%7+1);
        assert(tb321fu_ipados27_load_history(before)==4*Max);
        assert(fwrite(before+Old,4,7,stdout)==7);
        for(unsigned cap=Old;cap<=Max;cap++) {
            memset(guard,0x5a,sizeof(guard));
            unsigned words=cap==Max ? Max : Old;
            assert(tb_load_archive_sized(&load_history,guard+1,cap)==4*words);
            assert(!memcmp(guard+1,before,4*words) && guard[0]==0x5a5a5a5a);
            for(unsigned j=words+1;j<Max+2;j++) assert(guard[j]==0x5a5a5a5a);
        }
    }
}

static void legacy(void) {
    for(unsigned mode=0;mode<=3;mode++) {
        configure(10,mode,95);
        load_history.fence_enabled=0;
        const unsigned words=TB_LOAD_ARCHIVE_WORDS+(mode ? 18*(9+mode) : 0);
        for(unsigned i=1;i<=18;i++) {
            produce(i,7);
            memset(before,0xa5,sizeof(before));
            assert(tb321fu_ipados27_load_history(before)==4*words);
            for(unsigned j=words;j<Max;j++) assert(before[j]==0xa5a5a5a5);
        }
    }
}

int main(void) {
    options();
    archive(false);
    archive(true);
    legacy();
    return 0;
}
'''


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'C and C++ compilers required')
class FenceStatus(unittest.TestCase):
    def test_both_languages(self):
        src = program()
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        for compiler, standard, lang in (('clang', 'c11', 'c'), ('clang++', 'c++17', 'c++')):
            with self.subTest(compiler=compiler), tempfile.TemporaryDirectory() as folder:
                exe = Path(folder)/'model'
                subprocess.run([compiler, '-std='+standard, '-O1', '-Wall', '-Wextra', '-Werror',
                                '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                '-I', PKG, '-x', lang, '-', '-o', exe], input=src, text=True,
                               env=env, check=True, timeout=30)
                records = iter(struct.iter_unpack('<8s5I', subprocess.check_output([exe], env=env, timeout=10)))
                for gaps in (set(), {3, 9, 16}):
                    packed = 0
                    for n in range(1, 19):
                        if n in gaps:
                            continue
                        packed |= ((n-1) % 7 + 1) << (4*(n-1))
                        raw = struct.pack('<8s', b'TBG2FNS1') + (packed | n << 72).to_bytes(12, 'little')
                        raw += struct.pack('<I', 0x12340000+n)
                        self.assertEqual(struct.pack('<8s5I', *next(records)),
                                         raw + struct.pack('<I', zlib.crc32(raw)))
                self.assertIsNone(next(records, None))


if __name__ == '__main__':
    unittest.main()
