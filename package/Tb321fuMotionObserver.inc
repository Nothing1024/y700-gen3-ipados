// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only look down the board's direction endpoint. No open, matching change,
// event injection, user-client call, touch interception or queue drain.
extern "C" void tb321fu_motion_epoch(uint64_t first);
extern "C" void tb321fu_motion_epoch(uint64_t first) {
    __atomic_store_n(&motionEvents.epoch,first,__ATOMIC_RELEASE);
}
namespace {
using DirectionSample=tb_motion::EventSample;
static OSDictionary *directionDebug(IORegistryEntry *entry) {
    OSObject *debug=entry->copyProperty("DebugState");
    if(!debug)return nullptr;
    OSSerialize *output=OSSerialize::withCapacity(512);
    OSObject *obj=nullptr;
    if(output && debug->serialize(output) && output->getLength() && output->getLength()<8192)
        obj=OSUnserializeXML(output->text());
    OSSafeReleaseNULL(output);
    debug->release();
    OSDictionary *properties=OSDynamicCast(OSDictionary,obj);
    if(!properties)OSSafeReleaseNULL(obj);
    return properties;
}
static int directionNumber(OSDictionary *props,const char *name,unsigned scale=1) {
    auto *v=OSDynamicCast(OSNumber,props->getObject(name));
    if(!v)return -1;
    const uint64_t value=v->unsigned64BitValue()/scale;
    return value<=0x7fffffffull?int(value):-1;
}
static void clientLabel(char *dst,size_t cap,const char *src) {
    size_t j=0;
    for(size_t i=0;src && src[i] && j+1<cap;++i){
        const char c=src[i];
        dst[j++]=(c>' ' && c<127 && c!=',' && c!='"' && c!='\\')?c:'_';
    }
    dst[j]=0;
}
static void observeDirection(IORegistryEntry *parent,unsigned depth,DirectionSample &s) {
    if(!depth || !parent)return;
    OSIterator *it=parent->getChildIterator(gIOServicePlane);
    if(!it)return;
    for(unsigned count=0;count<12;++count) {
        OSObject *child=it->getNextObject();
        if(!child)break;
        IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,child);
        if(!entry)continue;
        const bool driver=entry->metaCast("IOHIDEventDriver")!=nullptr;
        const bool client=entry->metaCast("IOHIDEventServiceUserClient")!=nullptr;
        if(driver || client) {
            if(driver)++s.drivers;
            if(client)++s.clients;
            auto *debug=directionDebug(entry);
            if(debug) {
                if(driver)s.age=directionNumber(debug,"LastReportTime",1000000);
                if(client){
                    if(debug->getObject("EventQueue"))++s.queues;
                    if(s.clients==1) {
                        s.clientReg=entry->getRegistryEntryID();
                        if(auto *creator=OSDynamicCast(OSString,entry->copyProperty("IOUserClientCreator"))){
                            clientLabel(s.creator,sizeof s.creator,creator->getCStringNoCopy());
                            creator->release();
                        }
                        s.enqueued=directionNumber(debug,"EnqueueEventCount");
                        s.dropped=directionNumber(debug,"DroppedEventCount");
                        s.type=directionNumber(debug,"LastEventType");
                        s.eventAge=directionNumber(debug,"LastEventTime",1000000);
                        auto *q=OSDynamicCast(OSDictionary,debug->getObject("EventQueue"));
                        if(q)s.queue(directionNumber(q,"head"),directionNumber(q,"tail"),
                                     directionNumber(q,"NotificationCount"));
                    } else s.enqueued=s.dropped=s.type=-1;
                }
                debug->release();
            }
        }
        if(!client)observeDirection(entry,depth-1,s);
    }
    it->release();
}
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
// The event service creates its queue before the client's open completes.
// Check only its active, already open children on this direction device.
static bool directionReceiver(IORegistryEntry *parent,unsigned depth,unsigned &budget) {
    if(!depth || !budget || !parent)return false;
    const bool service=parent->metaCast("IOHIDEventDriver")!=nullptr;
    IOService *driver=service?OSDynamicCast(IOService,parent):nullptr;
    if(service && (!driver || (driver->getState() & (kIOServiceRegisteredState|kIOServiceInactiveState))
        !=kIOServiceRegisteredState))return false;
    OSIterator *it=parent->getChildIterator(gIOServicePlane);
    if(!it)return false;
    bool found=false;
    for(unsigned i=0;i<12 && budget && !found;++i) {
        OSObject *obj=it->getNextObject();
        if(!obj)break;
        --budget;
        IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,obj);
        if(!entry)continue;
        const bool client=entry->metaCast("IOHIDEventServiceUserClient")!=nullptr;
        if(driver && client) {
            auto *receiver=OSDynamicCast(IOService,entry);
            if(!receiver || (receiver->getState()&kIOServiceInactiveState) || !driver->isOpen(receiver))continue;
            OSDictionary *debug=directionDebug(entry);
            if(debug) {
                found=OSDynamicCast(OSDictionary,debug->getObject("EventQueue"))!=nullptr;
                debug->release();
            }
        } else if(!driver && !client)found=directionReceiver(entry,depth-1,budget);
    }
    it->release();
    return found;
}
static void checkDirectionReady(IORegistryEntry *root,unsigned ms) {
    const unsigned registered=orientationStartup.get(tb_motion::Startup::Registered);
    if(!orientationReady.probe(registered,ms))return;
    unsigned budget=32;
    if(!directionReceiver(root,4,budget))return;
    // Read the published SSC values only. A later generation with a greater
    // device timestamp must pass the normal five-sample filter.
    uint32_t unused[3]={};
    unsigned generation=0;
    uint64_t ticks=0;
    if(nt01_sensor_snapshot(1,&generation,unused,&ticks))
        orientationReady.publish(registered,motionEvents.elapsed(motionNow()),generation,ticks);
}
static void reportDirectionReady() {
    const unsigned verdict=orientationReady.decision();
    const unsigned state=verdict==tb_motion::OrientationReady::timeout?2u:
        verdict==tb_motion::OrientationReady::noClock?3u:unsigned(verdict!=0);
    printf("[TB321FU-ORIENT-READY] state=%u checks=%u ready_ms=%u begin_ms=%u\n",
           state,orientationReady.checks(),state==1?verdict:0,orientationReady.beginMs());
}
#endif
static void monitorDirection(IORegistryEntry *root) {
    unsigned last=0, seconds=0;
    PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof seconds);
    const unsigned limitMs = seconds==180 ? 145000 : 565000;
    // Reuse the setup thread after registration. Never call a serializer
    // from inside a HID callback, or while the keepalive path is reporting.
    for(unsigned i=0;i<6000 && last<tb_motion::Observation::limit;++i) {
        IOSleep(100);
        const unsigned ms=motionEvents.elapsed(motionNow());
        if(ms>=limitMs)break;
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
        checkDirectionReady(root,ms);
#endif
        DirectionSample s{};
        if(!motionEvents.pending(last,ms,s))continue;
        observeDirection(root,4,s);
        s.finish();
        if(motionEvents.save(last,s))last=s.sequence;
    }
}
static void reportDirectionEvents(){
    if(!__atomic_load_n(&motionEvents.epoch,__ATOMIC_ACQUIRE))return;
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
    reportDirectionReady();
#endif
    const unsigned count=motionEvents.count();
    printf("[TB321FU-ORIENT] sent=%u checks=%u skipped=%u extra=%u\n",
           motionEvents.size(),count,__atomic_load_n(&motionEvents.missed,__ATOMIC_RELAXED),
           __atomic_load_n(&motionEvents.extra,__ATOMIC_RELAXED));
    for(unsigned n=0;n<count;++n) {
        const auto &s=motionEvents.observed[n];
        printf("[TB321FU-ORIENT-EVENT] n=%u ms=%u bits=%x checked=%u driver=%u age_ms=%d clients=%u queues=%u enqueued=%d dropped=%d type=%d\n",
               s.sequence,s.when,s.bits,s.checked,s.drivers,s.age,s.clients,s.queues,s.enqueued,s.dropped,s.type);
        printf("[TB321FU-ORIENT-QUEUE] n=%u event_age_ms=%d notifications=%d empty=%d\n",
               s.sequence,s.eventAge,s.notifications,s.empty);
        if(s.clients==1)
            printf("[TB321FU-ORIENT-CLIENT] n=%u reg=%llx creator=%s\n",
                   s.sequence,(unsigned long long)s.clientReg,s.creator[0]?s.creator:"unknown");
    }
}
struct ClientSummary {
    unsigned drivers=0, clients=0;
    uint64_t reg[2]{};
    char creator[2][64]{};
};
static void collectMotionClients(IORegistryEntry *parent,unsigned depth,ClientSummary &s){
    if(!depth || !parent)return;
    OSIterator *it=parent->getChildIterator(gIOServicePlane);
    if(!it)return;
    for(unsigned i=0;i<12;++i){
        OSObject *obj=it->getNextObject();
        if(!obj)break;
        IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,obj);
        if(!entry)continue;
        const bool driver=entry->metaCast("IOHIDEventDriver")!=nullptr;
        const bool client=entry->metaCast("IOHIDEventServiceUserClient")!=nullptr;
        if(driver)++s.drivers;
        if(client){
            if(s.clients<2){
                s.reg[s.clients]=entry->getRegistryEntryID();
                if(auto *creator=OSDynamicCast(OSString,entry->copyProperty("IOUserClientCreator"))){
                    clientLabel(s.creator[s.clients],sizeof s.creator[s.clients],creator->getCStringNoCopy());
                    creator->release();
                }
            }
            ++s.clients;
        }
        if(!client)collectMotionClients(entry,depth-1,s);
    }
    it->release();
}
static void reportMotionClients(){
    for(unsigned k=1;k<=3;++k){
        IORegistryEntry *root=motionRoots[k];
        if(!root)continue;
        ClientSummary s{};
        collectMotionClients(root,4,s);
        printf("[TB321FU-HID-CLIENTS] stream=%u drivers=%u clients=%u reg0=%llx creator0=%s reg1=%llx creator1=%s\n",
               k,s.drivers,s.clients,(unsigned long long)s.reg[0],s.creator[0][0]?s.creator[0]:"none",
               (unsigned long long)s.reg[1],s.creator[1][0]?s.creator[1]:"none");
    }
}
} // namespace
