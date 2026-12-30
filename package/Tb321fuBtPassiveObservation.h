// SPDX-License-Identifier: BSD-2-Clause-Patent
// The owner constructs one boot-local snapshot on its
// current thread and hands out values only after record() has returned.
#pragma once
#include "Tb321fuBtPassive.h"
namespace tb_bt_passive {
enum class Presence : unsigned {
    unknown, noClassObserved, noServiceObserved, oneService, severalServices
};
struct History {
    unsigned replies=0,elapsedMs=0,idleMs=0;
    unsigned features=0,commands=0,leFeatures=0;
    unsigned aclBytes=0,aclPackets=0,leBytes=0,lePackets=0;
    bool verified()const{return replies==tb_bt_h4::total;}
};
class Observation {
    History last{};
    Inventory registry{};
    bool attempted=false;
public:
    // No retained model, UART, object, iterator or observer. A successful
    // return refers only to the previous closed local H4 session.
    template<class Source> bool record(const Gate &gate,const tb_bt_h4::Session &s,
                                       const tb_bt_h4::Model &m,Source &source){
        if(attempted)return false;
        attempted=true;
        if(!gate.permits(s) || !m.leAllowed() || m.leReads!=2)return false;
        for(unsigned i=1;i<=tb_bt_version::maxInfo;i++)
            if(!tb_bt_h4::reply(m,i).bytes)return false;
        if(s.channel.initial!=m.leBuffers.rx.id.bytes[3])return false;
        last={s.channel.done,s.elapsed,s.idleMs,m.features.rx.id.bits(),m.supported.rx.id.bits(),
              m.leFeatures.rx.id.bits(),m.mtu(),m.packets(),m.leMtu(),m.lePackets()};
        (void)registry.run(gate,s,source);
        return true;
    }
    History history()const{return last;}
    Inventory inventory()const{return registry;}
    Presence presence(unsigned index)const{
        if(index>=count || !registry.controlSeen())return Presence::unknown;
        const unsigned bit=1u<<index;
        if(registry.unknown&bit)return Presence::unknown;
        if(!(registry.registered&bit))return Presence::noClassObserved;
        if(!(registry.observed&bit))return Presence::noServiceObserved;
        return registry.multiple&bit?Presence::severalServices:Presence::oneService;
    }
};
static_assert(sizeof(History)==10*sizeof(unsigned) && sizeof(Observation)<=80,
              "fixed aggregate history and registry masks only");
}
