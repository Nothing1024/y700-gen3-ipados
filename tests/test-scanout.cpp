// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <cassert>
#include <cstdio>
#include <cstring>
#include "Tb321fuDisplayDomains.h"
#include "Tb321fuScanBank.h"
#include "Tb321fuScanAudit.h"
#include "Tb321fuRefreshObservation.h"
#include <thread>
#include "Tb321fuPerformance.h"
#include "NativeScanReturn.h"
using namespace tb_scan;

struct Registers {
    uint32_t a[1024]={};
    uint32_t get(unsigned off) const { assert(off<4096 && !(off&3)); return a[off/4]; }
    uint32_t &at(unsigned off) {return a[off/4];}
};
static constexpr uint64_t base=ramStart+0x200000;
static uint64_t tables[tableBytes/8], pages[slotPages];
uint64_t walk(uint32_t addr) {
    uint64_t *p=tables;
    for(unsigned shift=30;shift>=12;shift-=9) {
        uint64_t v=p[(addr>>shift)&511];
        if(!v)return 0;
        if(shift==12) { assert((v&4095)==readPage);return v&~4095ull; }
        assert((v&4095)==3 && v>base && v<base+tableBytes);
        p=tables+((v&~4095ull)-base)/8;
    }
    assert(false);
}
struct MockBank : Registers {
    unsigned written=0,syncs=0;
    unsigned fixedBits=0;
    bool failRead=false,failSync=false,failEnable=false;
    void set(unsigned offset,unsigned value) {
        assert(offset==0 || offset==8 || offset==0x58 || offset==tcr || offset==tcr2 ||
               offset==ttbrLow || offset==ttbrHigh || offset==mair);
        ++written;
        if (offset==0x58) at(offset)&=~value;
        else if (offset==tcr2) at(offset)=value|fixedBits;
        else if (!(failRead && offset==ttbrLow))at(offset)=value;
        if (failEnable && offset==0 && value==0x21)at(0x58)=0x40000002;
    }
    void barrier() {}
    bool sync(){return ++syncs>1 || !failSync;}
};
static void checkBank() {
    for(unsigned trial=0;trial<11;++trial){
        MockBank b;
        BankState state;
        b.at(0)=0xa9f00e0; b.at(0x30)=0x808035; b.at(0x38)=0xff;
        if(trial==1)b.at(0)|=1;
        if(trial==2)b.at(0x58)=2;
        if(trial==3)b.failRead=true;
        if(trial==4)b.failSync=true;
        if(trial==5)b.failEnable=true;
        if(trial==9||trial==10){b.fixedBits=(trial==9?0x60:0xe0);b.at(tcr2)=b.fixedBits;}
        MockBank before=b;
        int enabled=state.enable(b,trial==6?0:base,0xa9f00e0);
        if(trial==1||trial==2||trial==6)assert(enabled==-20 && !b.written);
        else if(trial==10)assert(enabled==-21 && state.restored);
        else if(trial>=3 && trial<=5)assert(enabled==-(18+int(trial)) && state.restored);
        else {
            assert(enabled==1 && state.changed && b.get(0)==0x21);
            if(trial==7){b.at(0x58)=0x402;b.at(0x60)=boot;assert(!state.ready(b)&&state.faultLo==boot);}
            else assert(state.ready(b));
            assert(state.restore(b) && !state.changed && state.restored);
        }
        assert(b.get(0)==before.get(0));
        assert((b.get(0x58)&faults)==(before.get(0x58)&faults));
        for(unsigned off: offsets) assert(b.get(off)==before.get(off));
    }
}
// Replay the real compositor hand-back logic. Cover repeated memory, blank
// transitions, and the final hand-back after a return to GOP.
static void checkReturns() {
    int a=0,b=0,blank=0;
    native_display::ScanReturn tracker;
    Audit trace;
    const uint32_t addrA=window,addrB=window+slotSize;
    for(unsigned code=0;code<6561;++code) {
        trace.begin();
        tracker.reset();
        uint32_t flips=0,returns=0,index=code;
        for(unsigned i=1;i<=8;++i) {
            unsigned which=index%3;
            index/=3;
            const void *page=which==0?&blank:which==1?&a:&b;
            uint32_t addr=which==0?0:which==1?addrA:addrB;
            tracker.taken(i,page);
            const auto before=tracker.lastShown();
            const auto back=tracker.retired(i);
            trace.event(before,tracker.lastShown(),back,&blank,addr,true);
            flips+=page!=&blank;
            returns+=back && back!=&blank;
            assert(!trace.errors && trace.balanced(flips,returns)==(flips>0));
            assert(!trace.balanced(flips+1,returns) && !trace.balanced(flips,returns+1));
        }
    }
    trace.begin();
    trace.event(nullptr,&a,nullptr,&blank,addrA,true);
    trace.event(&a,&a,nullptr,&blank,addrA,true);
    assert(trace.repeats==1 && trace.balanced(2,0));
    auto clean=trace;
    trace.event(&a,&b,nullptr,&blank,addrB,true);
    assert(!trace.balanced(3,1));
    trace=clean;
    trace.event(&a,&a,nullptr,&blank,addrB,true);
    assert(!trace.balanced(3,0));
    trace=clean;
    trace.event(&a,&b,&a,&blank,addrA,true);
    assert(!trace.balanced(3,1));
    trace=clean;
    trace.event(&a,&a,&a,&blank,addrA,true);
    assert(!trace.balanced(3,0));
    trace=clean;
    trace.event(&a,&b,&a,&blank,addrB,false);
    assert(!trace.balanced(3,1));
    trace=clean;
    trace.event(&b,&a,&b,&blank,addrA,true);
    assert(!trace.balanced(3,1));
    trace=clean;
    trace.event(&a,nullptr,nullptr,&blank,0,true);
    assert(trace.errors);
    trace=clean;
    trace.event(&a,&blank,&a,&blank,0,true);
    assert(trace.balanced(2,1) && !trace.lastAddress && trace.blanks==1);
    puts("PASS 6561 compositor sequences plus missing, aliased and unconfirmed returns");
}

static void checkRecovery() {
    Recovery r;
    constexpr uint64_t step=3*19200000ull;
    // Both 32-bit hardware frame counters cross zero in this sample.
    const uint32_t start=0xffffff80u;
    assert(r.add(100,start,start));
    for(unsigned i=1;i<Recovery::samples;++i) {
        const auto t=100+i*step;
        uint32_t frame=start+i*360;
        assert(!r.add(t,frame,frame-2));
        assert(!r.add(t,frame-360,frame-360));
        assert(!r.add(t,frame-20,frame-20));
        assert(!r.add(t,frame+20,frame+20));
        assert(!r.add(t-2*step,frame,frame));
        assert(!r.add(t+step,frame,frame));
        assert(r.add(t,frame,frame));
    }
    assert(r.frames[0]==3240 && r.frames[1]==3240 && r.latest-r.first==9*step);
    assert(!r.add(r.latest+step,4000,4000));
    puts("PASS post-rollback counters, including wrap, stall, skew, timing and rate errors");
}
static void checkActivity() {
    using tb_perf::Activity;
    using tb_perf::Point;
    for(unsigned start=0;start<=101;++start) {
        Activity record{};
        Point p{};
        p.tick=1;
        p.touch=UINT32_MAX-1;
        for(unsigned i=0;i<=100;++i) {
            if(i && i-1>=start && i-1<start+6)p.touch+=3;
            p.tick+=96000000ull;
            p.flips+=1;
            record.observe(45+5*i,p);
        }
        assert(record.valid() && record.idle.start);
        assert(record.idle.start==(start<6?45+5*(start+6):45));
        assert(record.idle.end.touch==record.idle.begin.touch);
        assert(record.active.start==(start<=94?45+5*start:0));
        if(record.active.start) {
            assert(record.active.end.touch-record.active.begin.touch==18);
            assert(record.active.end.flips-record.active.begin.flips==6);
        }
        for(unsigned i=0;i<100;++i)
            assert(((record.mask[i/32]>>(i%32))&1u)==(i>=start && i<start+6));
    }
    Activity a{};
    Point p{};
    for(unsigned i=0;i<=100;++i) {
        p.tick+=96000000;
        if(i%2)++p.touch;
        a.observe(45+5*i,p);
    }
    assert(a.valid() && !a.idle.start && !a.active.start);
    a.observe(545,p);
    assert(!a.valid());
    for(unsigned mode=0;mode<5;++mode) {
        Activity bad{};
        p={};
        for(unsigned i=0;i<=100;++i) {
            if((mode==0 && i==50) || (mode==1 && i==100))continue;
            if(mode!=2 || i)p.tick+=96000000ull;
            if(mode==3 && i==10)p.tick-=96000000ull;
            bad.observe(45+5*i+(mode==4 && i==99),p);
        }
        assert(!bad.valid());
    }
    puts("PASS first six quiet or active 5s intervals, all offsets, rollover, gaps and missing intervals");
}
static void checkPerformance() {
    tb_perf::Windows w{};
    unsigned calls=0;
    int ids[8]{};
    auto lookup=[&](int i) -> int * {
        assert(i>=0 && i<8);
        ++calls;
        ids[i]=i;
        return i==4?nullptr:&ids[i];
    };
    unsigned tick=0;
    auto read=[&](int *index,uint32_t *out) {
        for(int j=0;j<4;++j)assert(!out[j]);
        if(*index==5)return;
        out[0]+=(*index==2?UINT32_MAX-10u:100u)+(*index==1?0:tick);
        out[1]+=*index==1?0:tick;
        out[2]+=*index==3?0:tick*2;
    };
    uint32_t direct[14]={};
    for(unsigned i=0;i<=600;i+=5) {
        if(i!=60 && i!=90 && i!=120)w.sample(i,1,0,nullptr,7,lookup,read);
    }
    w.sample(60,1,0,direct,6,lookup,read);
    assert(!calls);
    w.sample(60,100,0,direct,7,lookup,read);
    tick=50;
    direct[0]=10; direct[9]=3; direct[10]=12000; direct[13]=1;
    w.sample(90,200,25,direct,7,lookup,read);
    const auto &a=w.p[0], &b=w.p[1];
    assert(calls==16 && b.touch==25 && b.flips==10 && b.waits==3 && b.waitUs==12000 && b.ge8ms==1);
    assert(b.busyPermille(a,0)==500 && b.busyPermille(a,1)==0);
    assert(b.busyPermille(a,2)==500 && b.busyPermille(a,3)==1000);
    assert(b.busyPermille(a,4)==-1 && b.busyPermille(a,5)==-1);
    assert(b.busyPermille(a,8)==-1 && a.busyPermille(b,0)==-1);
    w.sample(120,300,25,direct,7,lookup,read);
    assert(w.p[2].busyPermille(b,0)==-1 && calls==24);
    puts("PASS timed desktop CPU ticks, counter wrap, missing CPUs, GPU wait counters");
}
static void checkRefreshCalls() {
    using tb_refresh::DisplayClients;
    DisplayClients c;
    for(unsigned p=0;p<6;p++)
        for(unsigned s:{0u,95u,599u,600u,601u})
            for(unsigned hz:{0u,60u,120u})
                assert(c.enabled(p,s,hz)==(p==4 && s==600 && hz==120));
    const uint64_t id=0x12345678ffffffffULL;
    using D=DisplayClients;
    const uint64_t enabled[]={7,9,5,0},disabled[]={0,0,5,0};
    auto call=[&c](uint64_t owner,unsigned selector,unsigned rc,const uint64_t *args=nullptr,unsigned count=0){
        c.returned(c.classify(owner,selector,args,count),rc);
    };
    c.opened(0);
    c.opened(id);
    c.opened(id);
    call(0,72,0,enabled,4);
    call(unsigned(id),72,0,enabled,4);
    call(id+128,6,1);
    call(id,73,0);
    assert(c.tracked==1 && c.repeated==1 && c.missing==1 && !c.read().all.ok && !c.read().types[D::Wait].failed);
    assert(c.read().types[D::FrameChange].ok==1);
    assert(c.classify(id,72,enabled,4)==D::VsyncOn && c.classify(id,72,disabled,4)==D::VsyncOff);
    assert(c.classify(id,72,nullptr,4)==D::Unknown);
    for(unsigned n: {0u,1u,2u,3u,5u,6u,0xffffffffu})
        assert(c.classify(id,72,enabled,n)==D::Unknown);
    for(unsigned type=0;type<256;type++) {
        uint64_t args[]={7,8,type,0};
        assert(c.classify(id,72,args,4)==(type==5?D::VsyncOn:type==3?D::FrameOn:D::Other));
        args[0]=0;
        assert(c.classify(id,72,args,4)==D::Unknown);
        args[1]=0;
        assert(c.classify(id,72,args,4)==(type==5?D::VsyncOff:type==3?D::FrameOff:D::Other));
        args[3]=1;
        assert(c.classify(id,72,args,4)==D::Unknown);
        assert(c.classify(id+1,72,args,4)==D::Ignore);
    }
    const uint64_t wide[]={7,8,0x100000005ULL,0};
    assert(c.classify(id,72,wide,4)==D::Other);
    for(unsigned n=1;n<=c.probes;n++)c.opened(id+n*c.slots);
    assert(c.tracked==c.probes && c.missing==2);
    call(id+c.probes*c.slots,72,0);
    call(id+(c.probes-1)*c.slots,6,0xe00002c0);
    auto exercise=[&](){
        c.opened(id-32);
        for(unsigned n=0;n<10000;++n){
            call(id-32,72,0,enabled,4);
            call(id,72,0xe00002bd,disabled,4);
            call(id,6,0);
        }
    };
    std::thread t(exercise);
    exercise();
    t.join();
    const auto all=c.read();
    auto wait=all.types[D::Wait],reg=all.all;
    assert(c.tracked==c.probes+1 && c.repeated==2 && c.missing==2);
    assert(wait.ok==20000 && wait.failed==1 && wait.lastError==0xe00002c0);
    assert(reg.ok==20000 && reg.failed==20000 && reg.lastError==0xe00002bd);
    assert(all.types[D::VsyncOn].ok==20000 && all.types[D::VsyncOff].failed==20000);
    assert(!all.types[D::FrameOn].ok && !all.types[D::Other].ok && !all.types[D::Unknown].ok);
    puts("PASS client ID collisions, 256 notification types, 40000 concurrent request classifications");
}

int main() {
    checkRefreshCalls();
    checkPerformance();
    checkActivity();
    checkReturns();
    checkRecovery();
    checkBank();
    for(unsigned i=0;i<32;++i) {
        assert(tb321fu_apps_cr0(0x2f0406u^(1u<<i))==(i==18));
        assert(tb321fu_apps_cr0(0x2b0406u^(1u<<i))==(i==18));
    }
    assert(!tb321fu_apps_cr0(0x2e0406));
    Registers sm,attr,cb;
    sm.at(0x20)=0x4c017e6b;sm.at(0x24)=0x60000047;sm.at(0x28)=0x5111;sm.at(0)=0x2f0406;
    sm.at(0x800)=0x80000060;sm.at(0xc00)=0;
    sm.at(0x80c)=0x80021c00;sm.at(0xc0c)=3;
    attr.at(12)=0x1f000;attr.at(0x80c)=1;cb.at(0)=0xa9f00e0;
    auto exclusive=[&](){
        Tb321fuDomain left,right;
        return tb321fu_domain(sm,attr,cb,3,0x1c00,left) && left.exclusive(3,0x80021c00) &&
               tb321fu_domain(sm,attr,cb,3,0x1c02,right) && right.exclusive(3,0x80021c00);
    };
    assert(exclusive());
    sm.at(0x810)=0x80001c02;sm.at(0xc10)=4;assert(!exclusive());
    sm.at(0x810)=0x80000040;sm.at(0xc10)=3;assert(!exclusive());
    sm.at(0xc10)=4;assert(exclusive());
    cb.at(0x58)=2;assert(!exclusive());cb.at(0x58)=0;
    cb.at(0)|=1;assert(!exclusive());cb.at(0)&=~1u;
    sm.at(0xc0c)=0;assert(!exclusive());sm.at(0xc0c)=3;assert(exclusive());
    assert(!makeTables(tables,base,tableBytes-1));
    assert(!makeTables(tables,ramEnd-tableBytes+pageSize,tableBytes));
    assert(!makeTables(tables,base+1,tableBytes));
    assert(makeTables(tables,base,tableBytes));
    for(uint64_t va=0;va<0x100000000ull;va+=pageSize)
        assert(walk(va)==((va>=boot && va<boot+frameBytes)?va:0));
    for(unsigned i=0;i<slotPages;++i)pages[i]=ramEnd-(1ull+i)*pageSize;
    for(unsigned k=0;k<slots;++k) {
        uint32_t start=window+k*slotSize;
        assert(fillSlot(tables,base,k,pages,slotPages)==start);
        for(unsigned i=0;i<slotPages;++i)assert(walk(start+i*pageSize)==pages[i]);
        assert(fillSlot(tables,base,k,pages,4000)==start);
        for(unsigned i=0;i<slotPages;++i)assert(walk(start+i*pageSize)==(i<4000 ? pages[i] : 0));
    }
    const uint64_t invalid[]={0,boot,base,ramEnd,ramStart-4096,ramStart+1,~0ull};
    for(uint64_t bad: invalid) {
        pages[3999]=bad;
        assert(!fillSlot(tables,base,0,pages,4000));
        assert(walk(window+3999*pageSize)==ramEnd-4000ull*pageSize);
    }
    assert(!fillSlot(tables,base,4,pages,4000));
    assert(!fillSlot(tables,base,0,pages,3999));assert(!fillSlot(tables,base,0,pages,8193));
    assert(validFrame(1600,2560,6400,frameBytes));
    assert(!validFrame(1600,2560,6401,frameBytes));assert(!validFrame(1600,2560,6528,frameBytes));
    assert(!validFrame(1600,2560,~0ull,frameBytes));assert(!validFrame(2560,1600,6400,frameBytes));
    struct Pipe { unsigned secure,addr,again,pitch,size,src,dest,xy,format,op; };
    Pipe a={0,boot,boot,pitch,0xa000320,0,0xa000320,0,0x237ff,0x80000000};
    assert(bootPipe(a,0) && !bootPipe(a,1));a.src=a.xy=800;assert(bootPipe(a,1));
    a.secure=1;assert(!bootPipe(a,1));a.secure=0;a.again=0;assert(!bootPipe(a,1));
    puts("PASS two display streams, both pipes, 1048576 translations, 4000 GOP pages, four bounded read-only slots");
}
