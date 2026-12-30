// SPDX-License-Identifier: BSD-2-Clause-Patent
// One read-only inventory after a clean 120 s H4 profile.
// No observer is created by including this header.
#pragma once
#include "Tb321fuBtH4.h"
namespace tb_bt_passive {
constexpr const char *names[]={
    "IOHIDResource", "BTReset", "AppleOnboardSerialSync", "AppleOnboardSerialBSDClient",
    "IOSerialStreamSync", "IOSerialBSDClient", "AppleSerialShim", "AppleSamsungSerial"
};
constexpr unsigned count=sizeof(names)/sizeof(names[0]),all=(1u<<count)-1;
static_assert(count==8,"fixed Apple 21H461 inventory");
enum class Finding : unsigned { noSymbol, noClass, noIterator, empty, one, many, invalid };
struct Gate {
    unsigned seconds=0,elapsed=0;
    int worker=0;
    bool serialIdle=false,pinsRestored=false,uartRestored=false,clockRestored=false,supplyRestored=false;
    bool permits(const tb_bt_h4::Session &s)const{
        using namespace tb_bt_h4;
        // The worker releases a successful result only after restoring the
        // serial pins. The caller must acquire it before reading any state.
        if(seconds!=120 || elapsed!=100 || worker!=1 || !serialIdle || !pinsRestored ||
           !uartRestored || !clockRestored || !supplyRestored)return false;
        const auto &c=s.channel;
        const auto peak=s.peak;
        return s.result==0 && s.starts==1 && s.atIdle==midpoint && s.idleMs>=quiet &&
               s.elapsed>=s.idleMs && s.elapsed<limit && s.flow==2 && !s.engine.abort &&
               !s.engine.discard && s.closed && s.naps && s.naps<=maxIdle &&
               peak && peak<=maxPolls && s.polls>=total+peak &&
               s.polls<=(total+1)*peak+(peak<maxPolls?peak:maxPolls-1) &&
               c.initial && c.initial<=255 && c.available<=255 &&
               c.minimum<=c.initial && c.minimum<=c.available &&
               c.cc<=maxGrants && c.cs<=maxGrants && (c.minimum || c.cc || c.cs) &&
               c.complete();
    }
};
struct Inventory {
    unsigned checked=0,symbols=0,registered=0,observed=0,multiple=0,unknown=0;
    bool started=false;
    bool consistent()const{
        return started && checked==all && !(symbols&~checked) && !(registered&~symbols) &&
               !(observed&~registered) && !(multiple&~observed) && !(unknown&~registered) &&
               !(unknown&observed);
    }
    bool controlSeen()const{return consistent() && (observed&1u)!=0;}
    template<class Source> bool run(const Gate &g,const tb_bt_h4::Session &s,Source &source){
        if(started || !g.permits(s))return false;
        started=true;
        for(unsigned i=0;i<count;++i){
            const unsigned bit=1u<<i;
            const auto seen=source.inspect(i);
            if(static_cast<unsigned>(seen)>static_cast<unsigned>(Finding::invalid))return false;
            checked|=bit;
            if(seen==Finding::noSymbol)continue;
            symbols|=bit;
            if(seen==Finding::noClass)continue;
            registered|=bit;
            if(seen==Finding::invalid || seen==Finding::noIterator)unknown|=bit;
            if(seen==Finding::one || seen==Finding::many)observed|=bit;
            if(seen==Finding::many)multiple|=bit;
        }
        return consistent();
    }
};
}
