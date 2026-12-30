#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the generated UART.SK TX path on synthetic batches, with a mock clock."""
import ast
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'package'
STAGED = os.getenv('TB321FU_TEST_BT_STAGED')
SOURCE = Path(STAGED) if STAGED else ROOT / '.cache/QcaBluetooth-work/src/qbt_transport.c'


def part(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i)]


def stage(source, name='stage_bt_commit_timing'):
    path = ROOT / 'scripts/build-tb321fu-ipados27.py'
    fn, = [node for node in ast.parse(path.read_text()).body
           if isinstance(node, ast.FunctionDef) and node.name == name]
    ns = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(path), 'exec'), ns)
    return ns[fn.name](source)


# The C part uses the actual generated FIFO, notification, sync and take
# implementations. No channel exists. Slot contents come from the test below.
C = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#define BT_SK_FIFO 8192u
#define MIN(x,y) ((x)<(y)?(x):(y))
typedef int errno_t, kern_nexus_provider_t, kern_nexus_t, kern_channel_ring_t;
struct slot { const uint8_t *data; uint32_t n; };
typedef struct slot *kern_channel_slot_t, *kern_packet_t, *kern_buflet_t;
static struct slot slots[2];
static unsigned count, advances, reclaims, kicks, bt_sk_kicks_tx;
static int bt_sk_lock;
static struct {
    int connected, closing, boot, txring, rxring, busy;
    uint32_t tx_head, tx_len, spec[1];
    uint8_t tx[BT_SK_FIFO];
} bt_sk;
static void lck_mtx_lock(int *p){ assert(!*p); *p=1; }
static void lck_mtx_unlock(int *p){ assert(*p); *p=0; }
static void wakeup(int *p){ assert(bt_sk_lock && !*p); }
static void bt_kick(void){ assert(!bt_sk_lock); ++kicks; }
static kern_channel_slot_t kern_channel_get_next_slot(int r,kern_channel_slot_t prev,void *v){
    assert(bt_sk_lock && r==bt_sk.txring && !v);
    struct slot *p=prev?prev+1:slots;
    return p<slots+count?p:NULL;
}
static kern_packet_t kern_channel_slot_get_packet(int r,struct slot *p){
    assert(r==bt_sk.txring); return p;
}
static kern_buflet_t kern_packet_get_next_buflet(struct slot *p,void *v){ assert(!v); return p; }
static uint32_t kern_packet_get_data_length(struct slot *p){ return p->n; }
static uint32_t kern_buflet_get_data_offset(struct slot *p){ assert(p); return 0; }
static uint32_t kern_buflet_get_data_limit(struct slot *p){ return p->n; }
static const uint8_t *kern_buflet_get_data_address(struct slot *p){ return p->data; }
static void kern_channel_advance_slot(int r,struct slot *p){
    assert(bt_sk_lock && r==bt_sk.txring && p); ++advances;
}
static uint32_t kern_channel_reclaim(int r){
    assert(bt_sk_lock && r==bt_sk.txring && advances==reclaims+1); ++reclaims; return 0;
}
extern void on_notify(void);
static void kern_channel_notify(int r,int flags){
    assert(!bt_sk_lock && bt_sk.busy && r==bt_sk.txring && !flags); on_notify();
}
// DECL
// EXTRACT
bool locked(void) {
    if (bt_sk_lock) assert(advances==reclaims && reclaims==bt_sk_kicks_tx);
    return bt_sk_lock!=0;
}
void reset_queue(void) {
    assert(!bt_sk_lock && !bt_sk.busy);
    memset(&bt_sk,0,sizeof(bt_sk));
    bt_sk.connected=bt_sk.txring=bt_sk.rxring=1;
    bt_sk.spec[0]=2064;
    bt_sk.tx_head=BT_SK_FIFO-2; // cross wrap on the first batch
    advances=reclaims=kicks=bt_sk_kicks_tx=0;
}
void invalidate(void) {
    lck_mtx_lock(&bt_sk_lock);
    tb321fu_bt_slot_drop(0); bt_sk.tx_head=bt_sk.tx_len=0;
    lck_mtx_unlock(&bt_sk_lock);
}
int submit(int ring,const uint8_t *a,uint32_t n,const uint8_t *b,uint32_t m) {
    slots[0]=(struct slot){a,n}; slots[1]=(struct slot){b,m}; count=b?2:1;
    int err=bt_sk_sync_tx(0,0,ring,0);
    assert(!bt_sk_lock && advances==kicks && kicks==reclaims && kicks==bt_sk_kicks_tx);
    return err;
}
"""

CPP = r"""
#include <cassert>
#include <atomic>
#include <thread>
#include <cerrno>
#include <cstdint>
#include <cstring>
#define TB321FU_IPADOS27 1
// HEADER
#include "PadBluetoothHci.h"
extern "C" {
bool locked(void);
void reset_queue(void), invalidate(void);
int submit(int,const uint8_t*,uint32_t,const uint8_t * = nullptr,uint32_t=0);
uint32_t qbt_transport_tx_pending(void), qbt_transport_tx_take(uint8_t*,uint32_t);
}
// STATS
static uint64_t tick;
static unsigned inLock, outLock, action;
static bool dropAtAccept;
uint64_t Tb321fuBluetoothDiscovery::firstClock() {
    if (locked()) ++inLock;
    else { ++outLock; if (dropAtAccept) { dropAtAccept=false; invalidate(); } }
    return tick;
}
static PadHciCommands nativeCommands;
static PadHciStream nativeTxStream;
// DROP
// HOOKS
// READER
static int controller, txGuard;
static unsigned room, quota;
static bool reject;
static size_t qbt_transmit_capacity(int){return quota ? room : 0;}
static int qbt_transmit(int,const uint8_t *,size_t n){
    assert(!locked() && quota && n<=room); --quota; return reject;
}
static bool tb321fu_bt_txguard_on_fail(int *,uint32_t){return false;}
static void qbt_fail(int,int){assert(false);}
// PUMP
static constexpr uint64_t unknown=UINT64_MAX-1;
static const uint8_t cmd[]={1,0x42,0x20,6,0,0,0,0,0,0};
static const uint8_t other[]={1,1,0x10,0};
static void begin(unsigned mode=3) {
    reset_queue(); discoveryStats={}; nativeCommands={}; nativeTxStream={};
    ipadWorkerGeneration=ipadRxGeneration=0;
    tick=0x100000010ull; inLock=outLock=action=0; reject=dropAtAccept=false;
    tb321fu_ipados27_bt_timing(mode);
}
static uint64_t commit(){return tb321fu_ipados27_bt_commit_tick();}
static uint64_t accept(){return tb321fu_ipados27_bt_accept_tick();}
static void queue(const uint8_t *p=cmd,unsigned n=sizeof(cmd)){assert(!submit(1,p,n));}
static void pump(unsigned cap=2048,unsigned calls=2) {
    room=cap; quota=calls;
    bool more=false, failed=false;
    btPumpHostTx(0,more,failed);
    assert(failed==reject && (failed || !tb321fu_bt_slot_current() || more==(qbt_transport_tx_pending()!=0)));
}
extern "C" void on_notify() {
    unsigned a=action; action=0;
    if (a==1) { ++tick; queue(); }
    if (a==2) { invalidate(); ++tick; queue(); }
}
int main(){
    for (unsigned mode=0; mode<=4; ++mode) {
        if (mode==3) continue;
        begin(mode); queue(); ++tick; pump();
        assert(!commit() && !inLock && outLock==(mode>=2));
        assert(accept()==(mode>=2 ? tick : UINT64_MAX));
        tb321fu_ipados27_bt_timing(3); queue(); pump(); assert(!commit() && !inLock);
    }
    begin(0); queue(); tb321fu_ipados27_bt_timing(3); pump();
    assert(accept()==tick && commit()==unknown && !inLock);
    begin(); uint64_t first=tick;
    assert(submit(2,cmd,sizeof(cmd))==ENOTCONN);
    queue(cmd,0); pump(); assert(!inLock && !commit() && !accept());
    assert(!submit(1,other,sizeof(other),cmd,sizeof(cmd)));
    pump(0); assert(!accept() && !commit() && inLock==1);
    ++tick; pump();
    assert(commit()==first && accept()==tick && nativeCommands.sent==2 && outLock==1);
    ++tick; queue(); pump(); tb321fu_ipados27_bt_timing(0);
    assert(commit()==first && accept()==first+1 && inLock==1 && outLock==1);
    for (unsigned i=1;i<sizeof(cmd);i++) {
        begin(); queue(cmd,i); pump(); assert(!accept() && !commit());
        ++tick; queue(cmd+i,sizeof(cmd)-i); ++tick; pump();
        assert(commit()==first+1 && accept()==tick && inLock==2 && outLock==1);
        begin(); queue(); pump(i,1); assert(!accept() && !commit());
        ++tick; queue(cmd,0); pump();
        assert(commit()==first && accept()==tick && inLock==1);
    }
    begin(); queue(); ++tick; queue(); pump();
    assert(commit()==unknown && inLock==1 && nativeCommands.sent==2);
    ++tick; queue(); pump(); assert(commit()==unknown && inLock==1);
    begin(); queue(); pump(3,1); ++tick; queue(other,sizeof(other)); pump();
    assert(commit()==unknown && nativeCommands.sent==2);
    begin(); queue(); reject=true; pump(); assert(!commit() && !accept());
    reject=false; ++tick; queue(); ++tick; pump(); assert(commit()==first+1);
    begin(); queue(); action=1; pump();
    assert(commit()==first && nativeCommands.sent==2 && inLock==2);
    begin(); queue(); action=2; pump();
    assert(commit()==unknown && accept()==tick && qbt_transport_tx_pending()==sizeof(cmd));
    ipadWorkerGeneration=ipadRxGeneration; pump(); assert(commit()==unknown);
    begin(); queue(); dropAtAccept=true; pump(); assert(commit()==unknown);
    begin(); queue(); invalidate(); ipadWorkerGeneration=ipadRxGeneration;
    ++tick; queue(); pump(); assert(commit()==first+1);
    begin(); queue(); --tick; pump(); assert(commit()==unknown);
    begin(); queue(); tb321fu_ipados27_bt_timing(0); pump(); assert(!commit());
    begin(); assert(submit(1,cmd,sizeof(cmd),other,2065)==EPROTO);
    ++tick; pump(); assert(commit()==first && nativeCommands.sent==1);
    begin(); assert(submit(1,other,2065,nullptr,0)==EPROTO);
    assert(!inLock && !qbt_transport_tx_pending());
    for (int i=0;i<32;i++) {
        begin(); queue(); if (i&1) queue(); ++tick;
        std::atomic<bool> waiting{false};
        std::thread reader([&] {
            waiting=true;
            while (!accept()) {}
            assert(commit()==((i&1) ? unknown : first));
        });
        while (!waiting) {}
        pump(); reader.join();
    }
    begin(); discoveryStats.firstExtCommit=first;
    assert(!accept() && !commit()); // unpublished acceptance
}
"""


class CommitTiming(unittest.TestCase):
    @unittest.skipUnless(STAGED or SOURCE.is_file(), 'QcaBluetooth not staged')
    def test_generated(self):
        src = SOURCE.read_text()
        if not STAGED:
            src = stage(src, 'stage_bt_transport')
        if 'extern void tb321fu_bt_tx_batch(' not in src:
            for anchor in ('    if(prev) ++bt_sk_kicks_tx;', 'bt_sk_notify(bt_sk.txring);'):
                with self.assertRaises(ValueError):
                    stage(src.replace(anchor, ''))
            src = stage(src)
        with self.assertRaises(ValueError):
            stage(src)
        decl = part(src, 'extern bool tb321fu_bt_slot_current', 'extern void tb321fu_bt_slot_drop')
        decl += 'extern void tb321fu_bt_slot_drop(uint32_t);'
        funcs = (part(src, 'static void bt_sk_fifo_put', '/* UART owner side') +
                 part(src, 'uint32_t qbt_transport_tx_pending', 'bool qbt_transport_active') +
                 part(src, 'static errno_t bt_sk_sync_tx', '/* Controller -> host'))
        provider = C.replace('// DECL', decl).replace('// EXTRACT', funcs.replace(' __unused', ' __attribute__((unused))'))
        d = (PKG / 'Tb321fuBluetooth.cpp').read_text()
        body = CPP.replace('// HEADER', part(d, '#define TB321FU_BT_FIRST_TICKS', '#endif'))
        body = body.replace('// STATS', part(d, 'static Tb321fuBluetoothDiscovery discoveryStats;', '#endif'))
        body = body.replace('// DROP', part(d, 'extern "C" void tb321fu_bt_slot_drop', 'extern "C" void tb321fu_bt_slot_progress'))
        body = body.replace('// HOOKS', part(d, 'extern "C" void tb321fu_bt_tx_batch', '// Same physical counter'))
        body = body.replace('// READER', part(d, 'extern "C" void tb321fu_ipados27_bt_timing', 'extern "C" void tb321fu_ipados27_bt_stats'))
        body = body.replace('// PUMP', part(d, 'void btPumpHostTx(', '\n}') + '\n}')
        flags = ['-Wall', '-Wextra', '-Werror', '-O1', '-fsanitize=address,undefined',
                 '-fno-sanitize-recover=all', '-fno-omit-frame-pointer']
        env = {k:v for k,v in os.environ.items() if k!='SDKROOT'}
        with tempfile.TemporaryDirectory() as temp:
            wd = Path(temp)
            (wd/'tx.c').write_text(provider)
            (wd/'driver.cpp').write_text(body)
            for command in (['clang', '-std=c11', *flags, '-c', 'tx.c'],
                            ['clang++', '-std=c++17', *flags, '-I', str(PKG), 'driver.cpp', 'tx.o', '-o', 'check'],
                            ['./check']):
                subprocess.run(command, cwd=wd, env=env, check=True, timeout=40)


if __name__ == '__main__':
    unittest.main()
