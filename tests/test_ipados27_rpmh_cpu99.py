"""Host-only CPU vote accounting against the unmodified send and merge paths. No kernel mapping, delay or device I/O."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PKG = Path(__file__).resolve().parents[1] / 'package'


class CpuVoteTelemetry(unittest.TestCase):
    def test_opt_in_target(self):
        targets = ['ipados']
        if (PKG.parent / 'scripts/build-tb321fu-macos27.py').is_file():
            targets.append('macos')
        for target in targets:
            src = (PKG.parent / 'scripts' / f'build-tb321fu-{target}27.py').read_text()
            block = src[src.index('rpmh_vote_obj = compile_cpp('):src.index('thermal_src =', src.index('rpmh_vote_obj ='))]
            self.assertIn("STAGE / 'PadRpmhVote.o'", block)
            self.assertEqual(block.count("'-DTB321FU_IPADOS27=1'"), int(target == 'ipados'))

    def test_counters_and_controller_trace(self):
        src = (PKG / 'PadRpmhVote.cpp').read_text()

        def part(start, end):
            i = src.index(start)
            return src[i:src.index(end, i)]

        table = part('constexpr uint32_t kRscTcsOff', 'IOLock *gDbLock')
        merge = part('static uint32_t mergeBcmLocked', 'extern "C" bool opd2404_rpmh_lookup(')
        send = part('#if defined(TB321FU_IPADOS27)', 'extern "C" unsigned opd2404_rpmh_report(')
        barrier = '__asm__ volatile("dsb sy" ::: "memory");'
        self.assertEqual(send.count(barrier), 2)
        send = send.replace(barrier, 'check(platform && !locked); trace(5,0,0);')
        for token in ('__asm__', 'withPhysicalAddress', 'getVirtualAddress', 'reinterpret_cast'):
            self.assertNotIn(token, table + merge + send)
        text = HOST.replace('TABLE_CODE', table).replace('MERGE_CODE', merge).replace('SEND_CODE', send)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop('SDKROOT', None)
            exe = str(Path(tmp) / 'test')
            outputs = []
            for flags in ([], ['-DTB321FU_IPADOS27=1']):
                subprocess.run(['clang++', '-std=c++17', '-O1', *flags, '-Wall', '-Wextra', '-Werror',
                                '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                '-I', str(PKG), '-x', 'c++', '-', '-o', exe],
                               input=text, text=True, env=env, check=True, timeout=60)
                outputs.append(subprocess.check_output([exe], env=env, timeout=15))
            self.assertTrue(outputs[0])
            self.assertEqual(outputs[0], outputs[1])


HOST = r"""
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
#include "PadRpmhVote.h"
#define check(x) do {if (!(x)) {std::fprintf(stderr,"failed at %d: %s\n",__LINE__,#x); std::exit(1);}} while (0)
static bool platform, locked, guardOK;
using IOSimpleLock=int;
using IOInterruptState=unsigned;
enum class PadPlatformResource { Rpmh };
struct PadPlatformGuard {
    explicit PadPlatformGuard(PadPlatformResource) {check(!platform && !locked); platform=true;}
    ~PadPlatformGuard(){check(platform && !locked); platform=false;}
    explicit operator bool() const {return guardOK;}
};
static IOInterruptState IOSimpleLockLockDisableInterrupt(int*) {
    check(platform && !locked); locked=true; return 1;
}
static void IOSimpleLockUnlockEnableInterrupt(int*,unsigned x) {
    check(platform && locked && x==1); locked=false;
}
namespace {
TABLE_CODE
static void ensureLocks(){static int lock; gTableLock=&lock;}
MERGE_CODE

enum Outcome { Unmapped, NoGuard, Busy, Rejected, Success, Late, Timeout, Incomplete };
static Outcome outcome;
static unsigned status, plans, writes, delays, finishes, commands, count;
static uint32_t gSendStats[3];
static void trace(unsigned event, unsigned x, unsigned y) {
    // Record exact operations and data. Repeated polling is checked by count below.
    std::printf("%u %u %u\n",event,x,y);
}
struct QcomRscLayout {unsigned tcs_stride=256, cmd_stride=4, status=8, control=12, wait_for_cmpl=16, irq_clear=20;};
struct QcomRpmhWrite {unsigned offset,value;};
static QcomRscLayout qcom_rsc_layout(unsigned){return {};}
static volatile uint32_t *ensureRsc(){
    check(!platform && !locked);
    static uint32_t token;
    return outcome==Unmapped?nullptr:&token;
}
static uint32_t rd32(volatile uint32_t*,unsigned off){
    if (!off) {check(!platform && !locked);return 0;}
    check(platform && !locked && guardOK);
    const unsigned own = kRscTcsOff+kOwnedTcs*256;
    if (off==own+8) {
        if (!status++) return outcome!=Busy;
        return outcome!=Timeout && (outcome!=Late || status==3001);
    }
    check(off==own+0x40+(commands%count)*4);
    ++commands;
    return (outcome==Incomplete && commands%count==0) ? (1u<<16) : (1u<<16)|(1u<<8);
}
static void wr32(volatile uint32_t*,unsigned off,unsigned val){
    check(platform && !locked && guardOK);
    ++writes;
    trace(1,off,val);
}
static void IODelay(unsigned d){check(platform && !locked && d==10); ++delays;}
template<size_t N>
static unsigned qcom_rpmh_active_request(const QcomRscLayout*,unsigned,const uint32_t*,const uint32_t *v,
                                        unsigned n,QcomRpmhWrite (&ops)[N],unsigned cap){
    check(platform && !locked && n==count && cap==N && cap>=3*n+6);
    ++plans;
    if(outcome==Rejected)return 0;
    for(unsigned i=0;i<n;++i)trace(2,i,v[i]);
    for(unsigned i=0;i<3*n+6;i++)ops[i]={i,i};
    return 3*n+6;
}
template<size_t N>
static unsigned qcom_rpmh_finish(const QcomRscLayout*,unsigned,QcomRpmhWrite (&ops)[N],unsigned cap){
    check(platform && !locked && cap==N && cap>=3);
    ++finishes;
    for(unsigned i=0;i<3;i++)ops[i]={i,i};
    return 3;
}
SEND_CODE

static void run(Outcome mode, unsigned writer, unsigned n) {
    static unsigned expected[3]={};
    constexpr uint32_t group[]={0x50114,0x50118,0x50114,0x50110};
    constexpr uint32_t v[]={0x60004001,0x60008002,0x60010007,0x60014004};
    outcome=mode;
    guardOK=(mode!=NoGuard);
    status=plans=writes=delays=finishes=commands=0;
    count=n;
    trace(3,writer,n);
    const bool ok=opd2404_rpmh_send(writer,group,v,n);
    check(!platform && !locked && ok==(mode==Success || mode==Late));
    ++expected[ok?0:(mode==Busy?2:1)];
    check(std::memcmp(expected,gSendStats,sizeof expected)==0);
    check(plans==unsigned(mode>=Rejected));
    check(status==(mode<=NoGuard?0u:mode<=Rejected?1u:mode==Success?2u:3001u));
    check(writes==(mode>=Success?3*n+12:0u) && finishes==unsigned(mode>=Success));
    check(delays==(mode<=Success?0u:mode==Late?2999u:3000u));
    check(commands==(mode==Incomplete?3000*n:ok?n:0));
    trace(4,status,commands);
    for (unsigned i=0;i<gTrackedCount;++i) {
        trace(6,gTracked[i].addr,gTracked[i].lastAgg);
        for (auto vote:gTracked[i].votes) trace(7,i,vote);
    }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    static uint32_t busy, timeout;
    if (writer==OPD2404_RPMH_CLIENT_CPU) {
        busy+=mode==Busy;
        timeout+=mode==Timeout || mode==Incomplete;
    }
    check(tb321fu_rpmh_cpu_busy_count()==busy);
    check(tb321fu_rpmh_cpu_timeout_count()==timeout);
#endif
}
int main(){
    constexpr unsigned cpu=OPD2404_RPMH_CLIENT_CPU;
    uint32_t v=0;
    check(!opd2404_rpmh_send(cpu,nullptr,&v,1));
    check(!opd2404_rpmh_send(cpu,&v,nullptr,1));
    check(!opd2404_rpmh_send(cpu,&v,&v,0));
    check(!opd2404_rpmh_send(cpu,&v,&v,5));
    for(unsigned n=1;n<=4;++n)
        for(unsigned c=0;c<OPD2404_RPMH_CLIENT_COUNT;++c)
            for(auto r:{Unmapped,NoGuard,Busy,Rejected,Success,Late,Timeout,Incomplete})
                run(r,c,n);
    check(gSendStats[0]==40 && gSendStats[1]==100 && gSendStats[2]==20);
}
"""


if __name__ == '__main__':
    unittest.main()
