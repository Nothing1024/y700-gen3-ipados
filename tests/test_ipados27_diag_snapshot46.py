# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compile the real JSON handler with mock counters. No device or live sysctl access."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


SOURCE = (Path(__file__).resolve().parents[1] / 'package/Tb321fuDiagSysctl.cpp').read_text()


def body(src):
    start = src.index('static uint32_t opt_u32(')
    end = src.index('static tb321fu_perf_reporter_t gExtraReporters', start)
    return src[start:end]


# All fake data lives in this ordinary local test. No kernel headers, sysctls,
# SDK internals, I/O callbacks, sensitive metadata, or physical device calls.
PRE = r"""
#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cerrno>
#include <initializer_list>
struct Req {
    unsigned calls=0;
    size_t bytes=0;
    char out[2048]={};
    int result=0;
};
static char kTb321fuBuildId[2400], gLastControl[64];
static uint32_t formatPass, nQueries, callbackTrace;
static unsigned mode, seed, failurePass;
static bool countStored;
static int failureValue;
static char *buffer;
static size_t written;
static bool ready(unsigned key) {
    assert(formatPass==0);
    ++nQueries;
    if (mode==0) return false;
    if (mode==1) return true;
    return ((key*3571u+mode*523u)%17)<8;
}
static uint32_t value(unsigned i){
    switch (seed) {
        case 0: return 0;
        case 1: return i;
        case 2: return UINT32_MAX;
        case 3: return uint32_t(INT32_MIN);
        case 4: return uint32_t(INT32_MAX);
        default: return (seed*2654435761u+i*1597334677u)^(i<<11);
    }
}
static int32_t tb321fu_sensors_get_lux_mlux(){
    assert(!formatPass);
    callbackTrace=callbackTrace*10+3;
    return static_cast<int32_t>(value(130));
}
static uint32_t native_adreno_publish_stats(uint32_t *p) {
    assert(!formatPass);
    *p=value(120);
    callbackTrace=callbackTrace*10+1;
    return value(121);
}
static bool native_adreno_fences(uint32_t *s,uint32_t *r) {
    assert(!formatPass);
    *s=value(122); *r=value(123);
    callbackTrace=callbackTrace*10+2;
    return (seed&1)!=0;
}
static int sink(Req *q,const char *s,size_t size) {
    assert(q->calls++==0 && size && size<=2048 && s[size-1]=='\0');
    assert(strlen(s)+1==size);
    memcpy(q->out,s,size);
    q->bytes=size;
    return q->result;
}
static void fill();
[[gnu::format(printf,3,4)]] static int format(char *dst,size_t room,const char *fmt,...) {
    if (!formatPass) {
        buffer=dst; written=0;
        // Change every mock counter at the first formatting call. Subsequent
        // segments must still use the original values.
        seed^=0x4587u;
        fill();
        seed^=0x4587u;
    }
    assert(room>1 && room==2048-written && dst==buffer+written);
    ++formatPass;
    if (formatPass==failurePass) return failureValue;
    va_list ap;
    va_start(ap,fmt);
    int n=vsnprintf(dst,room,fmt,ap);
    va_end(ap);
    assert(n>0);
    written+=static_cast<size_t>(n);
    return countStored && static_cast<size_t>(n)>=room ? int(room-1) : n;
}
#define SYSCTL_HANDLER_ARGS (void *oidp, void *arg1, int arg2, Req *req)
#define SYSCTL_OUT sink
#define snprintf format
"""

RUN = r"""
#undef snprintf
static void reset(unsigned present, unsigned counter, size_t label) {
    assert(label < sizeof(kTb321fuBuildId));
    memset(kTb321fuBuildId,'a',label);
    kTb321fuBuildId[label]=0;
    strcpy(gLastControl,"test");
    mode=present; seed=counter;
    callbackTrace=formatPass=nQueries=failurePass=0;
    fill();
}
static Req emit(unsigned present, unsigned counter, size_t label) {
    reset(present,counter,label);
    Req q{};
    q.result=ENOMEM;
    assert(sysctl_tb321fu_telemetry(nullptr,nullptr,0,&q)==ENOMEM);
    assert(q.calls==1);
    assert(callbackTrace==(present ? 123u : 0u));
    assert(formatPass>=1 && formatPass<=4);
    return q;
}
int main(int argc, char **) {
    countStored=argc==2;
    for (unsigned m : {0u,1u}) {
        for (unsigned v : {1u,2u,3u,4u,7u}) {
            auto base=emit(m,v,1);
            assert(formatPass==4 && base.bytes<sizeof(base.out));
            if (v<=3) puts(base.out);
            const size_t start=strstr(base.out,"\"build_id\":\"a\"")-base.out+12;
            assert(base.out[start]=='a');
            for (unsigned n=0;n<=2100;++n) {
                auto q=emit(m,v,n);
                size_t bytes=base.bytes-1+n;
                if(bytes>sizeof(q.out)) bytes=sizeof(q.out);
                assert(q.bytes==bytes && !memcmp(q.out,base.out,start));
                for(size_t j=start;j<bytes-1;++j) {
                    const char expected=j<start+n ? 'a' : base.out[j-n+1];
                    assert(q.out[j]==expected);
                }
            }
        }
    }
    for (int rc : {-1,0}) for(unsigned step=1;step<=4;++step) {
        Req q{};
        reset(1,1,15);
        failurePass=step; failureValue=rc;
        assert(sysctl_tb321fu_telemetry(nullptr,nullptr,0,&q)==EINVAL);
        assert(formatPass==step && !q.calls);
    }
}
"""


def model():
    """Replace only the optional-link availability tests and kernel-facing interfaces."""
    original = body(SOURCE)
    declarations, initializers, optionals = [], [], []
    pattern = r'extern (?:volatile )?(int32_t|int|uint32_t|unsigned int) (\w+)(?:\[(\d+)\])?(.*?);'
    for kind, name, dimension, flags in re.findall(pattern, SOURCE):
        if not re.search(r'\b' + name + r'\b', original):
            continue
        suffix = f'[{dimension}]' if dimension else ''
        declarations.append(f'static volatile {kind} {name}{suffix};')
        for j in range(int(dimension or 1)):
            target = name + (f'[{j}]' if dimension else '')
            initializers.append(f'{target}=static_cast<{kind}>(value({len(initializers) + 1}));')
        if 'weak_import' in flags:
            optionals.append((name, bool(dimension)))
    for i, (name, array) in enumerate(optionals):
        if array:
            original = original.replace('&' + name + '[0]', f'ready({i})')
        else:
            original = re.sub('&' + name + r'\b', f'(ready({i}) ? &{name} : nullptr)', original)
    for i, key in enumerate(('native_adreno_publish_stats', 'native_adreno_fences', 'tb321fu_sensors_get_lux_mlux')):
        original = original.replace('&' + key, f'ready({i+120})')
    return '\n'.join([PRE, *declarations, 'static void fill(){', *initializers, '}', original, RUN])


class Snapshot(unittest.TestCase):
    def test_clipping_snapshot_and_return_value(self):
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as root:
            exe = Path(root) / 'snapshot'
            subprocess.run(['clang++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-Wformat=2',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-x', 'c++',
                            '-', '-o', exe], env=env, text=True, input=model(), check=True, timeout=60)
            data = subprocess.check_output([exe], env=env, text=True, timeout=60)
            self.assertEqual(data, subprocess.check_output([exe, 'stored'], env=env, text=True, timeout=60))
        missing, _, _, normal, high, low = map(json.loads, data.splitlines())
        self.assertEqual(missing['buttons'], {'stage': -999, 'irqs': 0, 'reports': 0})
        self.assertEqual(missing['backlight'], {'stage': -999, 'shown': 0, 'writes': 0, 'als_mlux': -1})
        self.assertEqual(missing['touch']['error'], -999)
        self.assertEqual(missing['usb']['stage'], -999)
        self.assertFalse(any(missing['gpu'].values()))
        self.assertEqual((normal['gpu']['clients_opened'], normal['gpu']['clients_closed'],
                          normal['backlight']['als_mlux']), (121, 120, 130))
        self.assertEqual((high['usb']['dma_maps'], high['ethernet_state']), (0xffffffff, -1))
        self.assertEqual((low['usb']['dma_maps'], low['ethernet_state']), (0x80000000, -0x80000000))
        self.assertEqual(set(missing), set(normal))


if __name__ == '__main__':
    unittest.main()
