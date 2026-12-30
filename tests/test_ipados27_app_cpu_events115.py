# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise v23 CPU event arithmetic and ownership with local C substitutes only."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

APP = Path(__file__).resolve().parents[1] / 'tools' / 'tb321fu-app27'

STUB = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define TB_APP_CPU_EVENTS 1
#define TB_APP_CPU_EVENTS_TEST 1
#define TARGET_OS_IOS 0
#define TARGET_OS_SIMULATOR 0
#define CLOCK_MONOTONIC 91
#define KERN_SUCCESS 0
#define MACH_PORT_VALID(x) ((x) != 0 && (x) != UINT32_MAX)
#define PROCESSOR_CPU_STAT 19
#define PROCESSOR_CPU_STAT_COUNT 9u
typedef uint32_t host_t, natural_t, mach_msg_type_number_t;
typedef int32_t integer_t;
typedef integer_t *processor_info_array_t;
typedef uintptr_t vm_address_t, vm_size_t;
typedef struct {
    uint32_t irq_ex_cnt, ipi_cnt, timer_cnt, ignored[6];
} processor_cpu_stat_data_t;

static struct {
    uint64_t clock[3];
    unsigned ticks, hosts, queries, returns, drops;
    host_t host;
    uint32_t cores, words;
    int no_data, query_failure, return_failure, drop_failure;
    integer_t data[72];
} fake;

static void prepare(uint64_t start, uint64_t elapsed) {
    memset(&fake, 0, sizeof fake);
    fake.clock[0] = start;
    fake.clock[1] = start + elapsed / 2;
    fake.clock[2] = start + elapsed;
    fake.host = 7;
    fake.cores = 8;
    fake.words = 72;
}
static void fill(unsigned index, uint32_t irq, uint32_t ipi, uint32_t timer) {
    const uint32_t values[3] = {irq,ipi,timer};
    assert(index < 8);
    memcpy(fake.data + index*9, values, sizeof values);
}
static uint64_t clock_gettime_nsec_np(int domain) {
    assert(domain == CLOCK_MONOTONIC && fake.ticks < 3);
    return fake.clock[fake.ticks++];
}
static host_t mach_host_self(void) {
    assert(fake.ticks == 1 && !fake.hosts++);
    return fake.host;
}
static unsigned mach_task_self(void) { return 17; }
static int host_processor_info(host_t host, int kind, natural_t *cores,
                               processor_info_array_t *data, mach_msg_type_number_t *words) {
    assert(fake.ticks == 2 && fake.hosts == 1 && !fake.queries++);
    assert(host == 7 && kind == PROCESSOR_CPU_STAT);
    if (fake.query_failure) return 1;
    *cores = fake.cores;
    *words = fake.words;
    *data = fake.no_data ? NULL : fake.data;
    return KERN_SUCCESS;
}
static int vm_deallocate(unsigned task, vm_address_t data, vm_size_t bytes) {
    assert(fake.queries == 1 && fake.ticks == 2 && !fake.returns++);
    assert(task == 17 && data == (vm_address_t)fake.data &&
           bytes == (vm_size_t)fake.words*sizeof(integer_t));
    memset(fake.data, 0xa5, sizeof fake.data); // reuse immediately after release
    return fake.return_failure;
}
static int mach_port_deallocate(unsigned task, host_t host) {
    assert(fake.hosts == 1 && fake.ticks == 2 && !fake.drops++);
    assert(task == 17 && host == 7);
    return fake.drop_failure;
}
#include "AppCpuEvents115.h"
typedef struct AppEventCursor115 Cursor;
typedef struct AppEvent115 Point;
static const uint64_t T = 150000000000ull;
static Point take(Cursor *cur, unsigned slot) {
    return app_event115(cur,slot,UINT64_MAX,250000);
}
static void blank(Point p, const char *stage, unsigned duration) {
    assert(stage ? p.stage && !strcmp(p.stage,stage) : !p.stage);
    assert(p.query_us == duration && !p.span_us && !p.irq && !p.ipi && !p.timer && !p.max_irq);
}
static void resources(unsigned ticks,unsigned hosts,unsigned queries,unsigned returns,unsigned drops) {
    assert(fake.ticks==ticks && fake.hosts==hosts && fake.queries==queries &&
           fake.returns==returns && fake.drops==drops);
}
static void series(void) {
    Cursor c={0};
    for (unsigned i=0;i<5;++i) {
        prepare(T+i*5000000001ull, 1000+i);
        for (unsigned j=0;j<8;++j) {
            fill(j,(j+1)*i,i*i,7);
            fake.data[j*9+8] = (integer_t)(50-i);
        }
        Point p=take(&c,i);
        if (!i) blank(p,"base",1);
        else {
            assert(!strcmp(p.stage,"ok") && p.span_us==5000001 && p.query_us==2);
            assert(p.irq==36 && p.max_irq==8 && p.ipi==8*(2*i-1) && !p.timer);
        }
        resources(3,1,1,1,1);
    }
    blank(take(&c,5),NULL,0);
    resources(3,1,1,1,1);
    c=(Cursor){0};
    prepare(T,1);
    blank(take(&c,0),"base",1);
    prepare(T+10000000000ull,250000000);
    for (unsigned j=0;j<8;++j) fill(j,UINT32_MAX,UINT32_MAX,UINT32_MAX);
    Point p=take(&c,1);
    assert(!strcmp(p.stage,"ok") && p.span_us==10000000 && p.query_us==250000);
    assert(p.irq==34359738360ull && p.max_irq==UINT32_MAX && p.ipi==p.irq && p.timer==p.irq);
    resources(3,1,1,1,1);
}
static void failures(void) {
    for (int field=0;field<4;++field) {
        Cursor c={0};
        prepare(T,100);
        fill(7,UINT32_MAX,5,5);
        blank(take(&c,0),"base",1);
        prepare(T+10000,1001);
        fill(0,field==3?0:4,22,22);
        fill(7,field==0?0:UINT32_MAX,field==1?4:5,field==2?4:5);
        blank(take(&c,1),field==3?"inactive":"counter",2);
        blank(take(&c,1),NULL,0);
        blank(take(&c,2),NULL,0);
        resources(3,1,1,1,1);
    }
    for (int k=0;k<8;++k) {
        Cursor c={0};
        prepare(T,2000);
        if (k==0) fake.host=0;
        if (k==1) fake.query_failure=1;
        if (k==2) fake.words=71;
        if (k==3) fake.cores=7;
        if (k==4) fake.no_data=1;
        if (k==5) fake.return_failure=1;
        if (k==6) fake.drop_failure=1;
        if (k==7) fake.drop_failure=1,fake.words=36;
        blank(take(&c,0),k==0?"host":k==1?"query":k<5?"shape":"release",k?2:1);
        blank(take(&c,0),NULL,0);
        resources(k?3:2,1,k!=0,k>=2 && k!=4,k!=0);
    }
}
static void timing(void) {
    for (int k=0;k<3;++k) {
        Cursor c={0};
        prepare(T,1000);
        blank(take(&c,0),"base",1);
        prepare(T+(k==0?0:k==1?1:10000000001ull),1000);
        blank(take(&c,1),"clock",1);
        resources(2,0,0,0,0);
    }
    for (int k=0;k<5;++k) {
        Cursor c={0};
        prepare(T,1000);
        if (k==4) fake.clock[0]=0;
        blank(app_event115(&c,k==0?1:0,k==1?T:UINT64_MAX,k==2?0:k==3?250001:200),NULL,0);
        resources(k==1||k==4,0,0,0,0);
    }
    for (int k=0;k<7;++k) {
        Cursor c={0};
        prepare(T,k==0?0:2001);
        if (k==1) fake.clock[1]=T-1;
        if (k==2) fake.clock[2]=T+999;
        if (k==6) fake.clock[1]=fake.clock[2]=T+2000;
        blank(app_event115(&c,0,k==3?T+1000:k==4?T+2001:UINT64_MAX,k>=5?2:100),NULL,0);
        unsigned read=k!=1 && k!=3 && k!=6;
        resources(3,1,read,read,1);
    }
}
int main(void) { series(); failures(); timing(); }
"""


class Events(unittest.TestCase):
    @unittest.skipUnless(shutil.which('clang'), 'requires local Clang for C doubles')
    def test_isolated_clock_and_processor_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'synthetic'
            env = dict(os.environ, HOME=tmp, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop('SDKROOT', None)
            subprocess.run(['clang', '-std=c11', '-x', 'c', '-', '-I', APP, '-Wall',
                            '-Wextra', '-Werror', '-O1', '-fno-modules',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-o', exe], input=STUB, cwd=tmp, env=env,
                           check=True, text=True, timeout=30)
            subprocess.run([exe], cwd=tmp, env=env, check=True, timeout=10)


if __name__ == '__main__':
    unittest.main()
