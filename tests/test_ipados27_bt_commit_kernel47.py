# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT3. Fixed counter ticks and memory-only producer/consumer fixtures."""
from pathlib import Path
import runpy
import shutil
import struct
import unittest
import zlib

OLD = runpy.run_path(str(Path(__file__).with_name('test_ipados27_bt_timing_kernel26.py')))
PKG, run_source, section = (OLD[k] for k in ('PKG', 'run_source', 'section'))
START = 1 << 40
HZ = 19200000

READERS = r'''
static uint64_t accepted, committed;
static unsigned commit_reads;
static uint64_t tb321fu_ipados27_bt_accept_tick(void) {
    assert(armed==2 || armed==3);
    assert(++accept_reads==reads);
    return accepted;
}
static uint64_t tb321fu_ipados27_bt_commit_tick(void) {
    assert(armed==3 && accepted && accepted!=UINT64_MAX && accept_reads==reads);
    ++commit_reads;
    return committed;
}
'''

EMIT = r'''
_Static_assert(4*TB_LOAD_BT3_ARCHIVE_WORDS==11232 && TB_BT3_WORDS==12, "BTT3 size");
_Static_assert(4*TB_LOAD_BT3_ARCHIVE_WORDS+1024==12256 && 12256<=12*1024, "packet cap");
static void emit(unsigned mode) {
    exclude=11;
    replacement=0;
    mode_override=mode;
    tb321fu_autoreset_deadline_sec=95;
    configure();
    assert(armed==mode);
    commit_reads=0;
    const uint64_t start=1ull<<40, hz=19200000;
    static uint32_t guard[TB_LOAD_BT3_ARCHIVE_WORDS+2];
    uint32_t *out=guard+1;
    const unsigned size=mode==3?11232:mode==2?11160:11088;
    assert(!tb321fu_ipados27_load_history(out));
    raw[0]=start-1; raw[1]=start+6*hz; raw[2]=start+20*hz;
    accepted=start+5*hz+1; // Same microsecond as cut. Still in the future.
    committed=start+4*hz;
    for(unsigned t=5;t<=90;t+=5) {
        if(t==15) continue;
        uint32_t p[64]={[2]=t,[3]=t*1000,[63]=0xb7000000u+t};
        unsigned prior=reads;
        for(unsigned i=0;i<2;++i) publish_load(p,NULL,0,start,start+t*hz,hz);
        assert(reads==prior+1 && accept_reads==(mode>=2?reads:0));
        assert(commit_reads==(mode==3 && t>=10));
        if(t==10) { accepted=start+7*hz; committed=start+7*hz; }
        memset(guard,0xa5,sizeof guard);
        if(mode==3) {
            for(unsigned n=TB_LOAD_ARCHIVE_WORDS;n<TB_LOAD_BT3_ARCHIVE_WORDS;++n) {
                assert(tb_load_archive_sized(&load_history,out,n)==10368);
                assert(out[2592]==0xa5a5a5a5u);
            }
        }
        assert(tb321fu_ipados27_load_history(out)==size);
        assert(out[size/4]==0xa5a5a5a5u && guard[0]==0xa5a5a5a5u);
        unsigned stride=mode+9;
        for(unsigned i=2592+t/5*stride;i<size/4;++i) assert(!out[i]);
    }
    assert(fwrite(out,1,size,stdout)==size);
}
static void pair(uint64_t accept,uint64_t commit,uint32_t flags,uint32_t want,uint32_t when) {
    const uint64_t start=1ull<<40,hz=19200000;
    configure();
    assert(armed==3);
    commit_reads=0;
    accepted=accept;committed=commit;
    memset(raw,0,sizeof(raw));
    for(unsigned t=5;t<=90;t+=5) {
        uint32_t p[64]={[2]=t,[3]=t*1000,[63]=42};
        publish_load(p,NULL,0,start,start+t*hz,hz);
        const uint32_t *row=load_history.bt[t/5-1];
        assert(row[7]==when && row[8]==want && row[9]==flags && row[10]==42);
        assert(commit_reads==(accept && accept!=UINT64_MAX));
        accepted=start+hz;committed=start+hz-1; // Must not fill in a later attribution.
    }
}
int main(void) {
    emit(1);emit(2);emit(3);
    const uint64_t a=1ull<<40;
    pair(UINT64_MAX,a-1,0x28,0,0);
    pair(UINT64_MAX,UINT64_MAX,0x28,0,0);
    pair(a-2,a-1,0x28,0,0);
    pair(a-1,a-2,0x18,0,0);
    pair(a+1,UINT64_MAX,0x10,0,1);
    pair(a+1,UINT64_MAX-1,0x20,0,1);
    pair(a+1,0,0x20,0,1);
    pair(a+1,a+2,0x20,0,1); // Reversed, even though the quantized times coincide.
    pair(a+1,a+1,0,1,1);
    pair(a+1,a,0,1,1);
    configure();commit_reads=0;
    committed=a+1;
    for(unsigned t=5;t<=90;t+=5) {
        uint32_t p[64]={[2]=t,[3]=t*1000,[63]=42};
        accepted=t==5?0:a+19200000;
        publish_load(p,NULL,0,a,a+19200000*t,19200000);
        const uint32_t *row=load_history.bt[t/5-1];
        assert(row[7]==(t==5?0u:1000000u) && row[8]==(t==5?0u:1u) && !row[9]);
        assert(commit_reads==(t!=5));
    }
}
'''

MATRIX = r'''
#include <stdio.h>
#include "Tb321fuLoad27.h"
int main(void) {
    const uint64_t a=1ull<<40, c=a+5*19200000;
    const uint64_t v[]={0,UINT64_MAX,UINT64_MAX-1,a-2,a-1,a,a+1,a+2,c-1,c,c+1,c+19200};
    const unsigned n=sizeof(v)/sizeof(v[0]);
    for(unsigned h=0;h<2;++h)
        for(unsigned i=0;i<n;++i)
            for(unsigned j=0;j<n;++j) {
                struct tb_load_history r={.startup_enabled=1,.governor_enabled=1,.peaks_enabled=1,
                                          .idle_enabled=1,.runs_enabled=1,.bt_enabled=3};
                uint64_t stamps[5]={UINT64_MAX,a-2,a-1,v[i],v[j]};
                for(unsigned k=0;k<3;++k) {
                    uint32_t cpu[48]={[2]=5*(k+1),[3]=5000*(k+1),[46]=0x7700+k};
                    if(k==2) {stamps[3]=a+300;stamps[4]=a+200;}
                    tb_bt_record(&r,cpu,stamps,a,c+k*5ull*19200000,(!k && !h)?0:19200000);
                    tb_load_commit(&r,cpu);
                    if(fwrite(r.bt[k],4,12,stdout)!=12)return 1;
                }
            }
}
'''


def expected(a, b, cut, hz):
    before = 2**64 - 1
    if not a or a >= START and a != before and (a > cut or not hz):
        return None
    accepted = 0 if a == before or a < START else max(1, (a - START)*1000000//hz)
    flags = 0 if accepted else 8
    if a == before or b in (0, before-1) or b != before and b > a:
        return accepted, 0, flags | 32
    if b == before or b < START:
        return accepted, 0, flags | 16
    return accepted, max(1, (b - START)*1000000//hz), flags


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'clang required')
class CommitTiming(unittest.TestCase):
    def test_cut_gate_and_binding(self):
        src = (PKG / 'Tb321fuIpados27Progress.c').read_text()
        gate = section(src, 'PE_parse_boot_argn("tb-g2", &trace', 'const uint64_t start = daily')
        publisher = section(src, 'static __attribute__((noinline)) void publish_load(',
                            'static __attribute__((noinline)) void checksum(')
        archive = section(src, 'unsigned tb321fu_ipados27_load_history(', 'static uint64_t load_microseconds(')
        stub = OLD['PROGRESS'].split('static void gate(void)')[0]
        readers = section(stub, 'static uint64_t tb321fu_ipados27_bt_accept_tick(', 'static void configure(void)')
        data = run_source(stub.replace(readers, READERS).replace('// GATE', gate).replace('// PUBLISH', publisher)
                          .replace('// ARCHIVE', archive) + EMIT)
        self.assertEqual(len(data), 11088+11160+11232)
        first, second, last = data[:11088], data[11088:22248], data[22248:]
        self.assertEqual(first[:10368], last[:10368])
        self.assertEqual(second[:10368], last[:10368])
        for i, t in enumerate(range(5, 91, 5)):
            for mode, buf in enumerate((first, second, last), 1):
                n = 4 * (9+mode)
                row = buf[10368+n*i:10368+n*(i+1)]
                if t == 15:
                    self.assertEqual(row, bytes(n))
                    continue
                times = [0, 6000000 if t >= 10 else 0, 20000000 if t >= 20 else 0,
                         5000000 if t >= 10 else 0, 4000000 if t >= 10 else 0]
                self.assertEqual(struct.unpack(f'<8s{7+mode}I', row),
                                 (f'TBG2BTT{mode}'.encode(), t, t*1000, *times[:mode+2],
                                  1, 0xb7000000+t, zlib.crc32(row[:-4])))

    def test_paired_clocks(self):
        c = START + 5*HZ
        v = (0, 2**64-1, 2**64-2, START-2, START-1, START, START+1, START+2, c-1, c, c+1, c+19200)
        data = iter(struct.iter_unpack('<8s10I', run_source(MATRIX)))
        for hz in (0, HZ):
            for a in v:
                for b in v:
                    pair = None
                    for k in range(3):
                        stamps = (a, b) if k < 2 else (START+300, START+200)
                        pair = pair or expected(*stamps, c + k*5*HZ, hz if not k else HZ)
                        accept, commit, flags = pair or (0, 0, 0)
                        row = next(data)
                        self.assertEqual(row[:-1], (b'TBG2BTT3', 5*(k+1), 5000*(k+1), 0, 0, 0,
                                                    accept, commit, 7 | flags, 0x7700+k))
                        self.assertEqual(row[-1], zlib.crc32(struct.pack('<8s9I', *row[:-1])))
                        self.assertEqual(int(bool(accept or flags & 8)),
                                         int(bool(commit)) + int(bool(flags & 16)) + int(bool(flags & 32)))
                        self.assertLessEqual(commit, accept)
        self.assertIsNone(next(data, None))

    def test_handler_bounds(self):
        src = (PKG / 'Tb321fuDiagSysctl.cpp').read_text()
        body = section(src, 'static int sysctl_tb321fu_load_history SYSCTL_HANDLER_ARGS', '\n}') + '\n}'
        test = OLD['HANDLER'].replace('length<=11161', 'length<=12289')
        # The optional FNS1 suffix adds exactly one more complete length.
        test = test.replace('length==11160;', 'length==11160 || length==11232 || length==11260;')
        self.assertIn('length==11232 || length==11260;', test)
        run_source(test.replace('// HANDLER', body), cpp=True)


if __name__ == '__main__':
    unittest.main()
