# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Memory-only GOV2 checks using the governor publisher, timed cache and C archive."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib


PKG = Path(__file__).resolve().parents[1] / 'package'


def part(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def units():
    cpu = (PKG / 'Tb321fuCpuFreq.cpp').read_text()
    progress = (PKG / 'Tb321fuIpados27Progress.c').read_text()
    arch = ARCH.replace('// OPTION', part(progress, 'static unsigned progress_option(', 'static void progress_thread('))
    arch = arch.replace('// GATE', part(progress, '    unsigned scan_test = 0, trace = 0;',
                                        '    int scan_result ='))
    cpp = HOST.replace('// PUBLISH', part(cpu, 'bool observeVotes;', '#endif'))
    cpp = cpp.replace('// ARGS', part(cpu, 'bool trialFlag(', 'bool coolingTrialActive()'))
    cpp = cpp.replace('// OPT', part(cpu, 'extern "C" int tb321fu_ipados27_gov2_enabled(', '#endif'))
    cpp = cpp.replace('// MODE', part(cpu, '    observeVotes = tb321fu_ipados27_gov2_enabled();',
                                      '    static tb321fu_gov27::Watch watch'))
    return arch, cpp


ARCH = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "Tb321fuLoad27.h"
static struct tb_load_history load_history;
static unsigned stream_enabled, load_enabled, kernel_time_enabled;
extern volatile uint32_t tb321fu_autoreset_deadline_sec;
extern const char *args;
static bool PE_parse_boot_argn(const char *name, unsigned *out, size_t size) {
    assert(size==sizeof(*out));
    size_t n=strlen(name);
    for (const char *p=args; p && *p;) {
        if (!strncmp(name,p,n) && p[n]=='=') {
            *out=(unsigned)strtoul(p+n+1, NULL, 10);
            return true;
        }
        p=strchr(p,' ');
        if (p) ++p;
    }
    return false;
}
static uint64_t counter_now(void) { return 11; }
static void tb321fu_ipados27_bt_timing(unsigned n) { assert(n==3); }
// OPTION
unsigned configure(void) {
    memset(&load_history,0,sizeof(load_history));
// GATE
    (void)start;
    return load_history.governor_enabled;
}
void emit(unsigned mode,unsigned idle,const struct tb_gov_window *w,uint64_t age) {
    struct tb_load_history h={0};
    h.startup_enabled=h.peaks_enabled=h.runs_enabled=h.fence_enabled=1;
    h.governor_enabled=mode; h.idle_enabled=idle; h.bt_enabled=3;
    uint32_t cpu[48]={[2]=5,[3]=5001,[46]=0x90345678u};
    tb_governor_record(&h,cpu,w,age);
    tb_load_commit(&h,cpu);
    uint32_t out[TB_LOAD_FENCE_ARCHIVE_WORDS];
    unsigned bytes=tb_load_archive_sized(&h,out,TB_LOAD_FENCE_ARCHIVE_WORDS);
    assert(bytes==11260 && 1024+bytes==12284);
    assert(fwrite(out,1,bytes,stdout)==bytes);
}
'''


HOST = r'''
#include <cassert>
#include <cstring>
#include <string>
#include "Tb321fuDailyPower27.cpp"
#include "Tb321fuGovWatch27.h"
static_assert(timedWords==24);
extern "C" {
volatile uint32_t tb321fu_thermal_stage, tb321fu_thermal_samples, tb321fu_thermal_sequence;
volatile int32_t tb321fu_thermal_now[PAD_THERMAL_GROUPS];
volatile uint32_t tb321fu_autoreset_deadline_sec=95;
const char *args;
unsigned configure();
void emit(unsigned,unsigned,const tb_gov_window *,uint64_t);
}
static const char *PE_boot_args() { return args; }
static volatile uint32_t gGovMeanMHz[4]={456,345,234,123},gGovMeanBusy[4]={1,2,3,4};
static unsigned busy, timeout, nb, nt;
static struct { bool ready; uint32_t votesOk,votesFail; } gDdr;
extern "C" uint32_t tb321fu_rpmh_cpu_busy_count() { ++nb; return busy; }
extern "C" uint32_t tb321fu_rpmh_cpu_timeout_count() { ++nt; return timeout; }
static void absolutetime_to_nanoseconds(uint64_t t, uint64_t *ns) { *ns=t; }
// PUBLISH
// ARGS
// OPT
static bool active(bool pairs=true) {
// MODE
    return observeGovernor && observePairs==pairs && observeVotes;
}
static void gates() {
    const std::string opts="tb-go=2 tb-g2=2 tb-live=1 tb-su=1 tb-kt=1 tb-ld=1 tb-sn=1 adsp=2 battery=1 audio=0 ";
    const std::string tail="tb-gi=2 tb-tp=1 tb-th=1 tb-bm=3 tb-fn=1";
    std::string all=opts+tail;
    args=all.c_str();
    for (unsigned t=74;t<=96;++t) {
        tb321fu_autoreset_deadline_sec=t;
        assert(configure()==(t==95?2u:0u));
        assert(active()==(t==95));
    }
    tb321fu_autoreset_deadline_sec=95;
    args=opts.c_str();
    assert(configure()==2 && active(false));
    for (size_t i=0;i<opts.size();) {
        const size_t j=opts.find(' ',i);
        std::string missing=opts.substr(0,i)+opts.substr(j+1)+tail;
        args=missing.c_str();
        assert(!configure());
        if (i<opts.find("tb-kt=") || i>=opts.find("adsp=")) assert(!active());
        i=j+1;
    }
    for(const char *key:{"adsp=2","battery=1","audio=0"}) {
        std::string bad=all;
        bad[bad.find(key)+strlen(key)-1]='3';
        args=bad.c_str();
        assert(!configure() && !active());
    }
    for(const char *extra:{"audio=1","audio=0","audio","tb-go=2","battery=0","adsp=0"}) {
        std::string bad=all+" "+extra;
        args=bad.c_str();
        assert(!configure() && !active());
    }
    args="tb-go=2 tb-g2=2 tb-live=1 tb-su=1 tb-kt=1 tb-ld=1 tb-sn=1";
    assert(!configure() && !active(false));
    args="tb-go=1 tb-g2=2 tb-live=1 tb-su=1 tb-kt=1 tb-ld=1 tb-sn=1";
    assert(configure()==1 && !active());
}
static void countCases() {
    tb321fu_gov27::Watch watch={};
    uint64_t raw[8]={};
    watch.prime(raw);
    uint32_t power[12], cache[timedWords];
    unsigned n=0;
    for (unsigned i=0;i<17;++i) {
        observeVotes=i!=0;
        gDdr.ready=i!=1;
        uint32_t counts[]={1234,321,123,42};
        if(i==2) for(auto &x:counts)x=0;
        if(i==3) { counts[0]=65534;counts[1]=65534;counts[2]=65534;counts[3]=0; }
        if(i>=5) counts[(i-5)/3]=(i-5)%3==0?65535u:(i-5)%3==1?65536u:UINT32_MAX;
        gDdr.votesOk=counts[0];gDdr.votesFail=counts[1];busy=counts[2];timeout=counts[3];
        nb=nt=0;
        watch.observe(raw,100,5,true);
        publishGovernorWindow(watch,1000+i,5000000000ULL);
        assert(nb==(i>=2) && nt==nb);
        tb_gov_window w={};
        tb321fu_ipados27_power_stats_timed(power,&w);
        assert(w.seq==++n && w.ticks==1);
        assert(timedCpu[timedIndex].read(cache));
        const unsigned pos[]={15,16,19,22};
        for (unsigned j=0;j<4;++j) {
            uint32_t want=!i?0u:(i==1 || i>=5)?65535u:counts[j];
            assert((cache[pos[j]]>>16)==want && ((w.ddr_votes>>(16*j))&65535u)==want);
        }
    }
}
int main() {
    gates();
    countCases();
    uint32_t power[12];
    for (unsigned n=0;n<4096;n++) {
        tb_gov_window w={};
        w.seq=n+1;w.idle_pairs=n*0x9e3779b9u;
        w.unavailable_mask=0x12;w.regressed_mask=0x34;w.excess_mask=0x56;w.outside_mask=0x78;
        w.ddr_votes=uint64_t(n+1)*0xba5eba11f00dcafeULL;
        tb321fu_ipados27_power_cpu_timed(gGovMeanMHz,gGovMeanBusy,&w);
        tb_gov_window r={};
        tb321fu_ipados27_power_stats_timed(power,&r);
        assert(r.seq==n+1 && r.ddr_votes==w.ddr_votes && r.idle_pairs==w.idle_pairs);
        assert(r.unavailable_mask==0x12 && r.regressed_mask==0x34 &&
               r.excess_mask==0x56 && r.outside_mask==0x78);
    }
    for(unsigned idle:{1,2}) for(unsigned k=0;k<8;k++) {
        tb_gov_window w={};
        w.seq=k?1:0;w.window_us=5000000;w.ticks=k==1?65536:k==2?UINT32_MAX:65535;
        w.excess_ticks=w.ticks;w.paired_ticks=w.ticks-1;w.incomplete_ticks=w.ticks;
        w.idle_pairs=0x12345678;w.unavailable_mask=0x11;w.regressed_mask=0x22;
        w.excess_mask=0x33;w.outside_mask=0x44;w.first_incomplete=1;
        w.ddr_votes=k==3?UINT64_MAX:k==4?0:0x003100420078fffeULL;
        tb321fu_ipados27_power_cpu_timed(gGovMeanMHz,gGovMeanBusy,&w);
        tb321fu_ipados27_power_stats_timed(power,&w);
        for (unsigned mode:{1,2}) emit(mode,idle,k==6?nullptr:&w,k==7?UINT64_MAX:55);
    }
}
'''


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'clang required')
class GovernorVotes(unittest.TestCase):
    def test_gate_cache_and_rows(self):
        env = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp)/'archive.o'
            exe = Path(tmp)/'test'
            flags = ['-I', str(PKG), '-Wall', '-Wextra', '-Werror', '-O1',
                     '-fsanitize=address,undefined', '-fno-sanitize-recover=all']
            c, cpp = units()
            subprocess.run(['clang', *flags, '-std=c11', '-x', 'c', '-', '-c', '-o', obj],
                           input=c, text=True, env=env, timeout=60, check=True)
            subprocess.run(['clang++', *flags, '-std=c++20', '-DTB321FU_IPADOS27=1',
                            obj, '-x', 'c++', '-', '-o', exe],
                           input=cpp, text=True, env=env, timeout=60, check=True)
            out = subprocess.check_output([exe], env=env, timeout=30)
        self.assertEqual(len(out), 2*8*2*11260)
        for idle in (1,2):
            for k in range(8):
                old,new,out = out[:11260],out[11260:22520],out[22520:]
                self.assertEqual(old[:5760],new[:5760])
                self.assertEqual(old[5824:],new[5824:])
                for history in (old,new):
                    for start in (5760,7992):
                        r = history[start:start+64]
                        self.assertEqual(struct.unpack_from('<I',r,60)[0],zlib.crc32(r[:-4]))
                g1 = struct.unpack_from('<16I',old,5760)
                g2 = struct.unpack_from('<16I',new,5760)
                self.assertEqual(old[5760:5768],b'TBG2GOV1')
                self.assertEqual(new[5760:5768],b'TBG2GOV1' if k in (1,2) else b'TBG2GOV2')
                row = struct.unpack_from('<16I',new,7992)
                self.assertEqual(new[7992:8000],b'TBG2IDL'+str(idle).encode())
                self.assertTrue(all(row[j] <= (255 if idle==1 else 65535) for j in (5,6,9,12)))
                if k in (0,6,7):
                    self.assertEqual(g2[4:14],(0,)*10)
                    self.assertEqual(row[4:14],(0,)*10)
                else:
                    self.assertEqual(tuple(row[j] for j in (5,6,9,12)),
                                     (0x11,0x22,0x33,0x44) if idle==1 else
                                     (0x7811,0x5622,0x3433,0x1244))
                if k in (0,6,7):
                    self.assertEqual(g1[4:14],(0,)*10)
                elif k in (1,2):
                    self.assertEqual(g1,g2)
                    self.assertEqual(g1[7],65536 if k==1 else 0xffffffff)
                else:
                    votes = [0xffff]*4 if k==3 else [0]*4 if k==4 else [65534,120,66,49]
                    words = list(g1)
                    words[1] = int.from_bytes(b'GOV2','little')
                    for j,v in zip((7,9,10,13),votes):
                        self.assertLessEqual(words[j],65535)
                        words[j] |= v << 16
                    self.assertEqual(tuple(words[:15]),g2[:15])
        self.assertFalse(out)
