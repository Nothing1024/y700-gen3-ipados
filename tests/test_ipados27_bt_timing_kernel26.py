# SPDX-License-Identifier: BSD-2-Clause-Patent
"""BTT1 / BTT2. Synthetic notifications, fixed clocks and in-memory kernel readers only."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

PKG = Path(__file__).resolve().parents[1] / 'package'


def section(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def run_source(unit, cpp=False):
    env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
    with tempfile.TemporaryDirectory() as directory:
        exe = Path(directory) / 'unit'
        compiler = ['clang++', '-std=c++20', '-x', 'c++'] if cpp else ['clang', '-std=c11', '-x', 'c']
        subprocess.run(compiler + ['-', '-I', PKG, '-Wall', '-Wextra', '-Werror', '-O1',
                                   '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                                   '-o', exe], text=True, input=unit, env=env, check=True, timeout=60)
        return subprocess.check_output([exe], env=env, timeout=15)


PROGRESS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"
_Static_assert(4*TB_LOAD_ARCHIVE_WORDS==10368 && 4*TB_LOAD_BT_ARCHIVE_WORDS==11088,"archive size");
// These legacy configurations do not include the muted GOV2 prerequisites.
int tb321fu_ipados27_gov2_enabled(void) { return 0; }
static struct tb_load_history load_history;
static struct tb_peak_sample progress_peaks;
static uint32_t service_mask, service_us[6];
static unsigned stream_enabled, load_enabled, kernel_time_enabled, tb321fu_autoreset_deadline_sec;
static unsigned exclude, replacement, armed, reads;
_Static_assert(4*TB_LOAD_BT2_ARCHIVE_WORDS==11160, "BTT2 archive size");
static uint64_t raw[3];
static unsigned mode_override,accept_reads;
static const char *keys[] = {"tb-g2","tb-live","tb-sn","tb-ld","tb-kt","tb-su","tb-go","tb-tp","tb-gi","tb-th","tb-bm"};
static bool PE_parse_boot_argn(const char *name, unsigned *v, size_t size) {
    assert(size==sizeof(*v));
    if (!strcmp(name,"tb-ws")) return false;
    for (unsigned i=0;i<11;++i) if (!strcmp(name,keys[i])) {
        if (exclude==i && replacement==5) return false;
        if (i==10 && mode_override) { *v=mode_override; return true; }
        *v = exclude==i ? replacement : (i ? 1u : 2u);
        return true;
    }
    assert(false);
    return false;
}
''' + section((PKG/'Tb321fuIpados27Progress.c').read_text(), 'static unsigned progress_option(',
              'static void progress_thread(') + r'''static void tb321fu_ipados27_bt_timing(unsigned enable) { armed=enable; }
static void tb321fu_ipados27_bt_first_ticks(uint64_t out[3]) {
    assert(armed);
    ++reads;
    memcpy(out,raw,sizeof(raw));
}
static uint64_t tb321fu_ipados27_bt_accept_tick(void) {
    assert(armed==2);
    ++accept_reads;
    return raw[1]-1920;
}
static uint64_t tb321fu_ipados27_bt_commit_tick(void) {
    assert(armed==3);
    return 0;
}
static void configure(void) {
    unsigned trace=0,scan_test=0;
    armed=reads=accept_reads=0;
    memset(&load_history,0,sizeof(load_history));
    // GATE
}
static bool startup_events_valid;
static struct {
    unsigned faults,pageins,cow_faults,messages_sent,messages_received,syscalls_mach,syscalls_unix,csw;
} startup_events;
static void tb321fu_ipados27_cpu_counters(uint32_t *r,unsigned kernel) {
    if (kernel) tb_load_kernel_task(r,r[2]);
}
static void tb321fu_ipados27_startup_counters(uint32_t *r) { (void)r; }
// PUBLISH
// ARCHIVE
static void gate(void) {
    tb321fu_autoreset_deadline_sec=95;
    for (exclude=0;exclude<11;++exclude) for (replacement=0;replacement<6;++replacement) {
        configure();
        unsigned expected=(exclude==10 && replacement<=3)?replacement:(replacement==(exclude?1u:2u));
        if (exclude==8 && replacement==2) expected=1;
        if (exclude==8) assert(load_history.idle_enabled==
            (replacement==1 || replacement==2 ? replacement : 0));
        assert(armed==load_history.bt_enabled && armed==expected);
    }
    for (mode_override=1;mode_override<=3;++mode_override) {
        tb321fu_autoreset_deadline_sec=95;
        for (exclude=0;exclude<10;++exclude) {
            replacement=5;
            configure();
            assert(!armed && !load_history.bt_enabled);
        }
        exclude=11;
        for (unsigned n=0;n<=180;++n) {
            tb321fu_autoreset_deadline_sec=n;
            configure();
            assert(armed==(n==95?mode_override:0));
        }
    }
    mode_override=0;
    tb321fu_autoreset_deadline_sec=95;
}
static void boundaries(void) {
    struct tb_load_history h={};
    uint32_t cpu[48]={[2]=5,[3]=5000};
    const uint64_t a=0x10000000000ull, hz=2000000u, cut=a+10001998;
    uint64_t v[3]={a-1, UINT64_MAX, 0};
    tb_bt_record(&h,cpu,v,a,cut,hz);
    assert(h.bt[0][7]==3 && !h.bt[0][4] && !h.bt[0][5] && !h.bt[0][6]);
    cpu[2]=10;
    v[0]=v[1]=v[2]=a+1;
    tb_bt_record(&h,cpu,v,a,cut,hz);
    assert(h.bt[1][7]==3 && !h.bt[1][4] && !h.bt[1][5] && h.bt[1][6]==1);
    memset(&h,0,sizeof(h));
    cpu[2]=5;
    v[0]=a; v[1]=cut+1; v[2]=cut;
    tb_bt_record(&h,cpu,v,a,cut,hz);
    assert(h.bt[0][4]==1 && !h.bt[0][5] && h.bt[0][6]==5000999 && !h.bt[0][7]);
    cpu[2]=10;cpu[3]=10000;
    v[0]=0;v[2]=a-1;
    tb_bt_record(&h,cpu,v,a,cut+hz*5,hz);
    assert(h.bt[1][4]==1 && h.bt[1][5]==5000999 && h.bt[1][6]==5000999 && !h.bt[1][7]);
    memset(&h,0,sizeof(h));cpu[2]=5;cpu[3]=5000;
    v[0]=a+1;v[1]=UINT64_MAX-1;v[2]=a+10002000;
    tb_bt_record(&h,cpu,v,a,UINT64_MAX,0);
    assert(!h.bt[0][4] && !h.bt[0][5] && !h.bt[0][6]);
    cpu[2]=10;
    tb_bt_record(&h,cpu,v,a,UINT64_MAX,hz);
    assert(h.bt[1][4]==1 && !h.bt[1][5] && !h.bt[1][6]);
    cpu[2]=15;cpu[3]=UINT32_MAX;v[1]=a+2ull*(UINT32_MAX+1ull);
    tb_bt_record(&h,cpu,v,a,UINT64_MAX,hz);
    assert(!h.bt[2][5]);
}
static void fourth(void) {
    struct tb_load_history h={.bt_enabled=2};
    uint32_t cpu[48]={[2]=5,[3]=5000};
    const uint64_t a=0x10000000000ull,hz=2000000u,cut=a+10001998;
    uint64_t v[4]={a,0,0,cut+1};
    tb_bt_record(&h,cpu,v,a,cut,hz);
    assert(h.bt[0][4]==1 && !h.bt[0][7] && !h.bt[0][8]);
    cpu[2]=10;cpu[3]=10000;
    tb_bt_record(&h,cpu,v,a,cut+5*hz,hz);
    assert(h.bt[1][7]==5000999 && !h.bt[1][8]);
    cpu[2]=15;v[3]=a-1;
    tb_bt_record(&h,cpu,v,a,cut+10*hz,hz);
    assert(h.bt[2][7]==5000999 && !h.bt[2][8]);
    memset(&h,0,sizeof(h));h.bt_enabled=2;
    cpu[2]=5;v[0]=a-1;v[1]=a-1;v[2]=a-1;v[3]=UINT64_MAX;
    tb_bt_record(&h,cpu,v,a,cut,hz);
    assert(!h.bt[0][7] && h.bt[0][8]==15);
    cpu[2]=10;v[3]=a+1;
    tb_bt_record(&h,cpu,v,a,cut+5*hz,hz);
    assert(!h.bt[1][7] && h.bt[1][8]==15);
}
static void emit(unsigned enabled) {
    exclude=10;replacement=enabled;
    configure();
    const uint64_t start=0x10000000000ull,hz=19200000;
    static uint32_t guard[TB_LOAD_BT2_ARCHIVE_WORDS+2],old[TB_LOAD_ARCHIVE_WORDS+1];
    uint32_t *out=guard+1;
    unsigned length=enabled==2 ? 11160u : enabled ? 11088u : 10368u;
    unsigned stride=enabled==2?11u:10u;
    assert(!tb321fu_ipados27_load_history(out));
    raw[0]=start+64*hz+15000;
    raw[1]=start+72*hz+3000;
    raw[2]=start+72*hz+20000;
    for (unsigned t=5;t<=90;t+=5) {
        if (t==15) continue;
        uint32_t p[64]={[2]=t,[3]=t*1000+14,[63]=0x45670000u+t};
        const uint64_t cut=start+t*hz+hz*14/1000;
        memset(guard,0xad,sizeof(guard));
        assert(tb321fu_ipados27_load_history(out)==(t==5?0u:length));
        if (enabled && t>5)
            for (unsigned i=2592+(t/5-1)*stride;i<length/4;++i) assert(!out[i]);
        unsigned before=reads;
        publish_load(p,NULL,0,start,cut,hz);
        publish_load(p,NULL,0,start,cut,hz);
        assert(reads==before+!!enabled);
        if (enabled==2) {
            assert(accept_reads==reads);
            memset(guard,0xad,sizeof(guard));
            assert(tb_load_archive_sized(&load_history,out,TB_LOAD_BT_ARCHIVE_WORDS)==10368);
            assert(out[2592]==0xadadadadu);
        } else assert(!accept_reads);
        assert(tb321fu_ipados27_load_history(out)==length);
        assert(guard[0]==0xadadadadu && out[length/4]==0xadadadadu);
        memset(old,0xad,sizeof(old));
        assert(!tb_load_archive_sized(&load_history,old,TB_LOAD_ARCHIVE_WORDS-1));
        assert(old[0]==0xadadadadu);
        assert(tb_load_archive(&load_history,old)==10368 && old[2592]==0xadadadadu);
        assert(!memcmp(old,out,10368));
    }
    assert(reads==17*!!enabled);
    uint32_t bad[64]={[2]=95,[3]=95021};
    publish_load(bad,NULL,0,start,start+95*hz,hz);
    assert(reads==17*!!enabled);
    assert(fwrite(out,1,length,stdout)==length);
}
int main(void) {
    gate();boundaries();fourth();emit(0);emit(1);emit(2);
}
'''

DRIVER = r'''
#include <cassert>
#include <atomic>
#include <thread>
#define TB321FU_IPADOS27 1
// HEADER
using D=Tb321fuBluetoothDiscovery;
static D discoveryStats;
static std::atomic<unsigned> calls;
static std::atomic<uint64_t> fake;
uint64_t D::firstClock(){++calls;return fake.load();}
// READER
static void advance() {
    const uint8_t type=4; // One synthetic header byte, no event content.
    discoveryStats.slots(&type,1,0,1);
    discoveryStats.discard(0);
}
static void check(uint64_t a,uint64_t b,uint64_t c,unsigned n) {
    uint64_t ts[3]={};
    tb321fu_ipados27_bt_first_ticks(ts);
    assert(ts[0]==a && ts[1]==b && ts[2]==c && calls.load()==n);
}
int main(){
    auto &d=discoveryStats;
    check(0,0,0,0);
    advance();d.add(D::ExtOff);d.addReceipt(D::ExtScanEnableOK);
    check(UINT64_MAX,UINT64_MAX,UINT64_MAX,0);
    tb321fu_ipados27_bt_timing(1);advance();d.add(D::ExtOn);
    check(UINT64_MAX,UINT64_MAX,UINT64_MAX,0);
    d={};tb321fu_ipados27_bt_timing(1);
    const uint8_t type=4;
    d.slots(&type,1,0,0);d.slots(&type,1,1,1);
    d.add(D::LeOn);d.addReceipt(D::LeScanEnableOK);
    d.addReceipt(D::RxSlotsReclaimed);d.add(D::ExtOn,0);
    d.addReceipt(D::ExtScanEnableOK,0);
    check(0,0,0,0);
    fake=0x10000000aull;
    advance();d.addReceipt(D::ExtScanEnableOK);
    d.discard(99);d.tx={};
    fake=0x10000000bull;d.add(D::ExtOff);
    for(unsigned i=0;i<10000;++i){advance();d.add(D::ExtOn);d.addReceipt(D::ExtScanEnableOK);}
    check(0x10000000aull,0x10000000bull,0x10000000aull,3);
    d={};calls=0;tb321fu_ipados27_bt_timing(1);
    std::atomic<bool> go{false};
    std::thread tx([&]{while(!go.load()){} for(unsigned i=0;i<5000;++i)d.add(D::ExtOn);});
    std::thread rx([&]{while(!go.load()){} for(unsigned i=0;i<5000;++i){advance();d.addReceipt(D::ExtScanEnableOK);}});
    go=true;
    for(unsigned i=0;i<10000;++i){
        uint64_t ts[3];
        tb321fu_ipados27_bt_first_ticks(ts);
        for(auto t:ts) assert(!t || t==fake.load());
        assert(!ts[2] || ts[0]);
    }
    tx.join();rx.join();
    check(fake.load(),fake.load(),fake.load(),3);
    d={};tb321fu_ipados27_bt_timing(1);tb321fu_ipados27_bt_timing(0);advance();
    assert(calls==3);
}
'''

ACCEPT = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#define TB321FU_IPADOS27 1
// HEADER
#include "PadBluetoothHci.h"
using D=Tb321fuBluetoothDiscovery;
static D discoveryStats;
static unsigned calls;
static uint64_t now;
uint64_t D::firstClock(){++calls;return now;}
static PadHciStream nativeTxStream;
// ACCEPT
// READER
static PadHciCommands nativeCommands;
static const uint8_t *batch;
static size_t available;
static bool reject;
static int controller,txGuard;
static size_t qbt_transmit_capacity(int){return 2048;}
static bool qbt_transport_tx_pending(){return available!=0;}
static size_t qbt_transport_tx_take(uint8_t *out,uint32_t cap){
    size_t n=available;
    assert(n<=cap);
    if (n) memcpy(out,batch,n);
    available=0;
    return n;
}
static int qbt_transmit(int,const uint8_t *p,size_t n){
    assert(n && !memcmp(p,batch,n));
    return reject?1:0;
}
static bool tb321fu_bt_txguard_on_fail(int *,uint32_t){return false;}
static void qbt_fail(int,int){assert(false);}
// PUMP
static void accept(const uint8_t *bytes,size_t n,bool fail=false){
    batch=bytes;available=n;reject=fail;
    bool more=false,failed=false;
    btPumpHostTx(0,more,failed);
    assert(failed==fail && !more && !available);
}
static void begin(unsigned mode){
    discoveryStats={};nativeTxStream={};nativeCommands={};
    calls=0;now=0x100000001ull;
    tb321fu_ipados27_bt_timing(mode);
}
int main(){
    // Entirely synthetic bytes. The existing TX counter skips parameters.
    uint8_t full[]={1,0x42,0x20,6,0,0,0,0,0,0};
    const uint8_t other[]={1,0x42,0x20,0,1,0x0c,0x20,2,0,0};
    // RX also uses the metadata counter. Only a completed native TX batch
    // can set the acceptance landmark, even with the same synthetic bytes.
    begin(2);
    PadHciStream rx = {};
    padHciCount(rx, nativeCommands, full, sizeof full);
    assert(!calls && !tb321fu_ipados27_bt_accept_tick());
    ++now;
    accept(full, sizeof full);
    assert(calls==1 && tb321fu_ipados27_bt_accept_tick()==now);
    for(unsigned mode=0;mode<=1;++mode){
        begin(mode);
        accept(full,sizeof full);
        assert(!calls && nativeCommands.sent==1);
    }
    begin(0);
    accept(full,sizeof full);
    tb321fu_ipados27_bt_timing(2);
    accept(full,sizeof full);
    assert(!calls && tb321fu_ipados27_bt_accept_tick()==UINT64_MAX);
    begin(2);
    accept(full,sizeof full,true);
    assert(!calls && !nativeCommands.sent && !tb321fu_ipados27_bt_accept_tick());
    accept(other,sizeof other);
    assert(!calls && nativeCommands.sent==2 && !tb321fu_ipados27_bt_accept_tick());
    for(unsigned split=1;split<sizeof full;++split){
        begin(2);
        accept(full,split);
        assert(!calls && !nativeCommands.sent);
        ++now;
        accept(full+split,sizeof full-split);
        assert(calls==1 && tb321fu_ipados27_bt_accept_tick()==now && nativeCommands.sent==1);
    }
    begin(2);
    uint8_t all[sizeof full+2*sizeof other];
    memcpy(all,other,sizeof other);
    memcpy(all+sizeof other,full,sizeof full);
    memcpy(all+sizeof other+sizeof full,other,sizeof other);
    accept(all,sizeof all);
    assert(calls==1 && tb321fu_ipados27_bt_accept_tick()==now);
    assert(nativeCommands.sent==5 && nativeCommands.lastTx==0x200c);
    const auto first=now;
    ++now;nativeTxStream={};nativeCommands={};discoveryStats.discard(0);
    accept(all,sizeof all);
    assert(calls==1 && tb321fu_ipados27_bt_accept_tick()==first);
    // The three existing observations stay independent.
    uint64_t prior[3];
    tb321fu_ipados27_bt_first_ticks(prior);
    assert(!prior[0] && !prior[1] && !prior[2]);
    discoveryStats.addReceipt(D::ExtScanEnableOK);
    discoveryStats.add(D::ExtOff);
    tb321fu_ipados27_bt_first_ticks(prior);
    assert(calls==3 && prior[1]==now && prior[2]==now);
    begin(2);
    tb321fu_ipados27_bt_timing(0);
    accept(all,sizeof all);
    assert(!calls);
}
'''

HANDLER = r'''
#include <cassert>
#include <cerrno>
#include "Tb321fuLoad27.h"
struct Request { void *newptr; unsigned sent; };
static unsigned calls,length;
static unsigned tb321fu_ipados27_load_history(uint32_t *) {++calls;return length;}
#define SYSCTL_HANDLER_ARGS (void *oidp,void *arg1,unsigned arg2,Request *req)
#define SYSCTL_OUT(r,data,n) ((r)->sent=(n),0)
// HANDLER
int main(){
    Request req={&req,0};
    auto read=[&]{return sysctl_tb321fu_load_history(nullptr,nullptr,0,&req);};
    assert(read()==EPERM && !calls && !req.sent);
    req.newptr=nullptr;
    assert(read()==ENOENT && calls==1 && !req.sent);
    for(length=1;length<=11161;++length){
        req.sent=0;
        bool legal=length==3456 || length==5760 || length==6912 || length==7992 ||
            length==9144 || length==10368 || length==11088 || length==11160;
        assert(read()==(legal?0:EIO) && req.sent==(legal?length:0) && calls==1+length);
    }
}
'''


@unittest.skipUnless(shutil.which('clang') and shutil.which('clang++'), 'clang required')
class BluetoothTiming(unittest.TestCase):
    def test_clock_and_notices(self):
        d = (PKG / 'Tb321fuBluetooth.cpp').read_text()
        p = (PKG / 'Tb321fuIpados27Progress.c').read_text()
        for code in (section(p, 'static uint64_t counter_now(', '\n}'),
                     section(d, 'uint64_t Tb321fuBluetoothDiscovery::firstClock()', '\n}')):
            self.assertIn(r'isb\n\tmrs %0, cntpct_el0', code)
        self.assertIn('publish_load(v4, &window, age_us, start, cut, hz)', p)
        self.assertIn('(cut - start) * 1000u / hz', p)
        header = section(d, '#define TB321FU_BT_FIRST_TICKS', '#endif')
        reader = section(d, 'extern "C" void tb321fu_ipados27_bt_timing',
                         'extern "C" void tb321fu_ipados27_bt_stats')
        run_source(DRIVER.replace('// HEADER', header).replace('// READER', reader), cpp=True)

    def test_accepted_batch(self):
        d = (PKG / 'Tb321fuBluetooth.cpp').read_text()
        header = section(d, '#define TB321FU_BT_FIRST_TICKS', '#endif')
        accept = section(d, 'static void tb321fu_bt_ext_accepted(const PadHciStream &stream)', '// Same physical counter')
        reader = section(d, 'extern "C" void tb321fu_ipados27_bt_timing',
                         'extern "C" void tb321fu_ipados27_bt_stats')
        pump = section(d, 'void btPumpHostTx(', '\n}') + '\n}'
        run_source(ACCEPT.replace('// HEADER', header).replace('// ACCEPT', accept)
                   .replace('// READER', reader).replace('// PUMP', pump), cpp=True)

    def test_gate_archive_and_binding(self):
        p = (PKG / 'Tb321fuIpados27Progress.c').read_text()
        gate = section(p, 'PE_parse_boot_argn("tb-g2", &trace', 'const uint64_t start = daily')
        publish = section(p, 'static __attribute__((noinline)) void publish_load(',
                          'static __attribute__((noinline)) void checksum(')
        archive = section(p, 'unsigned tb321fu_ipados27_load_history(', 'static uint64_t load_microseconds(')
        data = run_source(PROGRESS.replace('// GATE', gate).replace('// PUBLISH', publish)
                          .replace('// ARCHIVE', archive))
        self.assertEqual(len(data), 10368 + 11088 + 11160)
        self.assertEqual(data[:10368], data[21456:31824])
        self.assertEqual(data[:10368], data[10368:20736])
        for i, t in enumerate(range(5, 91, 5)):
            row = data[20736+i*40:20736+(i+1)*40]
            ext = data[31824+i*44:31824+(i+1)*44]
            if t == 15:
                self.assertEqual(row, bytes(40))
                self.assertEqual(ext, bytes(44))
                continue
            self.assertEqual(struct.unpack('<8s9I', ext),
                             (b'TBG2BTT2', t, t*1000+14, 64000781 if t >= 65 else 0,
                              72000156 if t >= 75 else 0, 72001041 if t >= 75 else 0,
                              72000056 if t >= 75 else 0, 0, 0x45670000+t, zlib.crc32(ext[:-4])))
            self.assertEqual(struct.unpack('<8s8I', row),
                             (b'TBG2BTT1', t, t*1000+14, 64000781 if t >= 65 else 0,
                              72000156 if t >= 75 else 0, 72001041 if t >= 75 else 0,
                              0, 0x45670000+t, zlib.crc32(row[:-4])))

    def test_fixed_sizes(self):
        text = (PKG / 'Tb321fuDiagSysctl.cpp').read_text()
        code = section(text, 'static int sysctl_tb321fu_load_history SYSCTL_HANDLER_ARGS', '\n}') + '\n}'
        run_source(HANDLER.replace('// HANDLER', code), cpp=True)


if __name__ == '__main__':
    unittest.main()
