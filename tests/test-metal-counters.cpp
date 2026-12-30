// SPDX-License-Identifier: BSD-2-Clause-Patent
#include "Tb321fuMetalCounters.h"
#include <cassert>
#include <cstring>
#include <cstdio>
#include <thread>
using namespace tb_metal;
void log(Notes &notes,unsigned pid,const char *line) {
    notes.add(line,unsigned(strlen(line)),pid);
}
int main(int argc,char **argv) {
    const char *open="M2A_OPEN prog=backboardd port=32175 pk=167 cache=/";
    const char *hit="M2A_PERF pid=55 comp=0 hits=12 pack=10 disk=2";
    const char *nv="M2A_NV12 3416x3416 source=19267584 pitch=13824 bytes=50331648";
    Notes notes={};
    log(notes,55,open);
    assert(!notes.allocated);
    notes.enabled=1;
    for(auto p:{open,hit,nv})for(unsigned n=0;n<=strlen(p);++n){
        char *test=new char[n];
        memcpy(test,p,n);
        Event e={};
        (void)parse(test,n,55,e);
        delete[] test;
    }
    log(notes,55,open);log(notes,55,hit);log(notes,55,hit);
    log(notes,27,"M2A_OPEN prog=SpringBoard port=22 pk=167 cache=/");
    log(notes,27,"M2A_PERF pid=27 comp=0 hits=60 pack=57 disk=3");
    log(notes,55,nv);
    const Summary good=notes.read();
    {
        Notes t=notes;
        const char *start="M2A_CMW i=0 ok=0 err=0 state=2 dir=0";
        const char *turn="M2A_CMW i=1 ok=1 err=0 state=2 dir=3";
        t.add(start,unsigned(strlen(start)),55,1000000);
        t.add(turn,unsigned(strlen(turn)),55,20200000);
        assert(t.watch.count==2 && !t.watch.invalid && t.watch.owner==55);
        assert(t.watch.rows[0].ticks==1000000 && t.watch.rows[1].ticks==20200000);
        assert(t.watch.rows[1].success==1 && t.watch.rows[1].direction==3);
        const char *metadata="M2A_CMW i=2 ok=1 err=0 state=2 dir=3 hid=1023";
        Notes withHid=t;
        withHid.add(metadata,unsigned(strlen(metadata)),55,39400000);
        assert(!withHid.watch.invalid && withHid.watch.rows[2].service==1023);
        for(auto bad:{"M2A_CMW i=2 ok=1 err=0 state=2 dir=3 hid=0",
                      "M2A_CMW i=2 ok=1 err=0 state=2 dir=3 hid=2048",
                      "M2A_CMW i=2 ok=1 err=0 state=2 dir=3 hid=1 hid=1",
                      "M2A_CMW i=2 ok=0 err=0 state=2 dir=0",
                      "M2A_CMW i=2 ok=1 err=0 state=2 dir=7",
                      "M2A_CMW i=2 ok=1 err=0 state=2 dir=3x",start,turn}){
            auto x=t;
            x.add(bad,unsigned(strlen(bad)),55,39400000);
            assert(x.watch.invalid && x.watch.count==2);
        }
        for(unsigned pid:{0u,27u,56u}){
            Notes x=notes;
            x.add(start,unsigned(strlen(start)),pid,1000000);
            assert(x.watch.invalid && !x.watch.count);
        }
    }
    const char *requested="M2A_TBTIMER state=1";
    for(unsigned code=1;code<=5;++code) {
        Notes t=notes;
        char line[120]={};
        snprintf(line,sizeof line,"M2A_TBTIMER state=%u",code);
        t.add(line,sizeof line,55);
        assert(!t.timer.invalid && t.timer.state==code && t.timer.owner==55);
        log(t,55,requested);
        assert(t.timer.invalid);
    }
    for(unsigned pid:{0u,27u,56u}) {
        Notes t=notes;
        log(t,pid,requested);
        assert(t.timer.invalid && !t.timer.state);
    }
    for(auto bad:{"M2A_TBTIMER","M2A_TBTIMER state=6","M2A_TBTIMER state=01",
                  "M2A_TBTIMER state=1x","M2A_TBTIMER state=0","M2A_TBTIMER state="}) {
        Notes t=notes;
        log(t,55,bad);
        assert(t.timer.invalid && !t.timer.state);
    }
    for(auto bad:{"M2A_OPEN prog=backboardd port=1 pk=166 cache=/",
                  "M2A_OPEN prog=SpringBoard port=1 pk=167 cache=/",""}) {
        Notes t={};t.enabled=1;
        log(t,55,bad);
        log(t,55,requested);
        assert(t.timer.invalid && !t.timer.state);
    }
    const char *real="M2A_TBCOST i=0 first=1 us=1204/40 cpu=3414/39";
    const char *pair="M2A_TBCOST i=1 first=1 us=932/298 cpu=974/2309";
    const char *thirds="M2A_TBROWS i=0 first=1 us=1204/40 cpu=3414/39";
    const char *thirdPair="M2A_TBROWS i=1 first=1 us=540/298 cpu=1560/2309";
    for(bool first:{false,true})for(bool second:{false,true}){
        Notes t={};t.enabled=1;
        for(auto p:{open,nv,first?thirds:real,second?thirdPair:pair})log(t,55,p);
        assert(t.costSource()==(first==second));
        assert(t.costs.rows[0].bands==(first?3u:0u));
        if(first==second)assert(t.costs.rows[1].bands==t.costs.rows[0].bands);
    }
    for(unsigned n=10;n<strlen(real)-1;++n){
        Costs c={};
        char *shortNote=new char[n];
        memcpy(shortNote,real,n);
        c.add(shortNote,n,55);
        delete[] shortNote;
        assert(c.invalid && !c.owner);
    }
    Notes measured=notes;
    log(measured,55,real);log(measured,55,pair);
    assert(measured.costSource() && measured.costs.rows[1].us[1]==298);
    log(measured,55,pair);
    assert(!measured.costSource() && measured.costs.invalid);
    for(auto bad:{pair,"M2A_TBCOST i=7 first=1 us=1/2 cpu=3/4",
        "M2A_TBCOST i=0 first=0 us=1/2 cpu=3/4","M2A_TBCOST i=0 first=1 us=0/2 cpu=3/4",
        "M2A_TBCOST i=0 first=1 us=1/2 cpu=3/4294967296","M2A_TBCOST i=0 first=1 us=1/2 cpu=3/4x"}){
        Notes t=notes;
        log(t,55,bad);
        assert(!t.costSource() && t.costs.invalid);
    }
    Notes source=notes;
    log(source,27,real);
    assert(!source.costSource());
    log(source,55,pair);
    assert(source.costs.invalid);
    assert(good.opens==2 && good.pack==167 && good.board==1 && good.pixels==1 && good.hits==67 &&
           good.width==3416 && good.bytes==50331648 && !good.errors && !good.incomplete);
    log(notes,29,hit);
    log(notes,55,"M2A_PERF pid=55 comp=0 hits=2 pack=4294967296 disk=0");
    log(notes,55,"M2A_OPEN prog=second port=123 pk=166 cache=/");
    log(notes,55,"M2A_NV12 3416x3416 source=19267584 pitch=13824 bytes=100");
    log(notes,55,"M2A_FAIL NV12");
    log(notes,55,"M2A_CERR_CACHED");
    log(notes,55,"M2A_MISS");
    log(notes,55,"M2A_OOM");
    assert(notes.read().errors==8);
    notes=Notes{};notes.enabled=1;
    auto worker=[&]{for(unsigned i=0;i<64;++i)log(notes,55,hit);};
    std::thread a(worker),b(worker),c(worker),d(worker);
    a.join();b.join();c.join();d.join();
    assert(notes.allocated==256 && !notes.read().incomplete && notes.read().hits==10);
    log(notes,55,open);
    assert(notes.read().incomplete==1);
    {
        Notes t={};t.enabled=1;
        log(t,55,"M2A_OSTATE a=1 b=2 c=3 d=4");
        assert(t.ostate.samples==1 && t.ostate.changes==1 && t.ostate.rows[0].a==1 && t.ostate.rows[0].d==4);
        log(t,55,"M2A_OSTATE a=1 b=2 c=3 d=4");
        assert(t.ostate.samples==2 && t.ostate.changes==1);
        log(t,55,"M2A_OSTATE a=7 b=2 c=3 d=4");
        assert(t.ostate.samples==3 && t.ostate.changes==2 && t.ostate.rows[1].a==7);
        log(t,55,"M2A_OSTATE a=7 b=2 c=3 d=4x");
        assert(t.ostate.samples==3 && t.ostate.changes==2);
        log(t,55,"M2A_OSTATE a=7 b=2 c=3");
        assert(t.ostate.samples==3 && t.ostate.changes==2);
    }
    for(int i=1;i<argc;++i) {
        FILE *f=fopen(argv[i],"r");assert(f);
        notes=Notes{};notes.enabled=1;
        char line[2048];
        while(fgets(line,sizeof line,f)) {
            unsigned pid=0;int index=0;
            if(sscanf(line,"NT01_TU_PROF[%u]: %n",&pid,&index)!=1 || !index)continue;
            log(notes,pid,line+index);
        }
        fclose(f);
        auto s=notes.read();
        printf("snapshot %d opens=%u bb=%u pack=%u hits=%llu nv=%u errors=%u dropped=%u\n",
               i,s.opens,s.board,s.pack,(unsigned long long)s.hits,s.pixels,s.errors,s.incomplete);
        assert(!s.incomplete && !s.errors && s.opens>=3 && s.board && s.pack==167 && s.hits>0 && s.pixels);
    }
    puts("PASS bounded Metal counters, truncation, overflow, 4 concurrent writers, captures");
}
