// SPDX-License-Identifier: BSD-2-Clause-Patent
// Per-endpoint input state. No touch, side-button or digitizer callbacks.
    unsigned motion=0,generation=0;
    tb_motion::Orientation orientationFilter;
    unsigned motionPoll=0;
#if defined(TB321FU_ORIENTATION_TIME_TEST)
    static unsigned directionProperties(IORegistryEntry *driver) {
        auto *dict=driver->dictionaryWithProperties();
        if(!dict)return 0;
        unsigned flags=0;
        auto *pairs=OSDynamicCast(OSArray,dict->getObject("DeviceUsagePairs"));
        for(unsigned i=0;pairs && i<pairs->getCount() && i<16;++i) {
            auto *pair=OSDynamicCast(OSDictionary,pairs->getObject(i));
            if(!pair)continue;
            auto *p=OSDynamicCast(OSNumber,pair->getObject("DeviceUsagePage"));
            auto *u=OSDynamicCast(OSNumber,pair->getObject("DeviceUsage"));
            if(!p || !u)continue;
            if(p->unsigned32BitValue()==0x20 && u->unsigned32BitValue()==0x8a)flags|=1;
            if(p->unsigned32BitValue()==0xff00 && u->unsigned32BitValue()==0x23)flags|=2;
        }
        auto *child=OSDynamicCast(OSDictionary,dict->getObject("ChildVendorMessage"));
        auto *elements=child?OSDynamicCast(OSArray,child->getObject("Elements")):nullptr;
        if(elements && elements->getCount()==1)flags|=4;
        if(!dict->getObject("PrimaryVendorMessage"))flags|=8;
        if(dict->getObject("Built-In"))flags|=16;
        dict->release();
        return flags;
    }
#endif
    static void motionProperties(IORegistryEntry *driver,TbMotionStats &s) {
        auto *dict=driver->dictionaryWithProperties();
        if(!dict)return;
        auto *p=OSDynamicCast(OSNumber,dict->getObject("PrimaryUsagePage"));
        auto *u=OSDynamicCast(OSNumber,dict->getObject("PrimaryUsage"));
        s.page=p?p->unsigned32BitValue():0;
        s.usage=u?u->unsigned32BitValue():0;
        strlcpy(s.driver,driver->getMetaClass()->getClassName(),sizeof s.driver);
        const char *keys[]={"Accel","Gyro","DeviceOrientation","Digitizer","Keyboard",
                            "VendorMessage","Built-In","DeviceUsagePairs","SensorProperties","Orientation"};
        for(unsigned i=0;i<10;++i)if(dict->getObject(keys[i]))s.flags|=1u<<i;
        auto *it=OSCollectionIterator::withCollection(dict);
        if(it) {
            while(auto *key=OSDynamicCast(OSSymbol,it->getNextObject())) {
                if(s.keys[0])strlcat(s.keys,",",sizeof s.keys);
                strlcat(s.keys,key->getCStringNoCopy(),sizeof s.keys);
            }
            it->release();
        }
        dict->release();
    }
    void motionTick(IOTimerEventSource *source) {
        auto &stats=motionStats[motion];
        bool waiting=!stats.parsed;
#if defined(TB321FU_ORIENTATION_TIME_TEST)
        const bool stamp=motion==tb_motion::orientation && timedOrientation;
        if(stamp && __atomic_load_n(&timeProperties,__ATOMIC_ACQUIRE)!=31)waiting=true;
#endif
        if(!stats.registered || (waiting && !(++motionPoll%50))) {
            IORegistryEntry *driver=eventDriver(this,4);
            if(driver) {
                stats.matched=1;
                auto *service=OSDynamicCast(IOService,driver);
                stats.serviceState=service?service->getState():0;
                stats.registered=(stats.serviceState & kIOServiceRegisteredState)?1:0;
#if defined(TB321FU_ORIENTATION_ATTACH)
                if(stamp && stats.registered && !orientationStartup.get(tb_motion::Startup::Registered))
                    markOrientation(tb_motion::Startup::Registered);
#endif
                if(!stats.driver[0])strlcpy(stats.driver,driver->getMetaClass()->getClassName(),sizeof stats.driver);
                const char *key=motion==1?"Accel":motion==2?"Gyro":"DeviceOrientation";
                OSObject *obj=driver->copyProperty(key);
                if(obj)stats.parsed=1;
                OSSafeReleaseNULL(obj);
                if(!stats.keys[0] && stats.registered)motionProperties(driver,stats);
#if defined(TB321FU_ORIENTATION_TIME_TEST)
                if(stamp && stats.registered)
                    __atomic_store_n(&timeProperties,directionProperties(driver),__ATOMIC_RELEASE);
#if !defined(TB321FU_ORIENTATION_PASSIVE_TEST)
                if(stamp && stats.registered) orientationProbe::install(driver);
#endif
#endif
            }
            if(!stats.registered) {
                source->setTimeoutMS(500);
                return;
            }
        }
#if defined(TB321FU_ORIENTATION_TIME_TEST)
        // Never send a time field if the original driver did not advertise
        // exactly one child vendor element on the expected physical device.
        if(stamp && (!stats.parsed || __atomic_load_n(&timeProperties,__ATOMIC_ACQUIRE)!=31)){
            source->setTimeoutMS(20);return;
        }
#endif
#if defined(TB321FU_ORIENTATION_READY) && TB321FU_ORIENTATION_READY == 1
        if(stamp && !stats.posts && !orientationReady.enter(
            orientationStartup.get(tb_motion::Startup::Registered),
            motionEvents.elapsed(motionNow()),generation,stats.lastTime)) {
            source->setTimeoutMS(20);return;
        }
#endif
        uint32_t raw[3]={};
        uint64_t ticks=0;
        if(nt01_sensor_snapshot(motion==2?2:1,&generation,raw,&ticks)) {
            int32_t xyz[3]={};
            uint8_t direction=0;
            ++stats.samples;
            if(!tb_motion::vector(motion,raw,xyz) || ticks<=stats.lastTime) {
                ++stats.rejected;
                source->setTimeoutMS(20);return;
            }
            stats.lastTime=ticks;
            if(motion==3) {
#if defined(TB321FU_ORIENTATION_SEQUENCE_TEST)
                if(!stamp || !tb_motion::scriptedDirection(stats.posts,motionEvents.elapsed(motionNow()),direction)) {
#else
                if(!orientationFilter.sample(xyz,ticks,direction)) {
#endif
                    source->setTimeoutMS(20);return;
                }
                motionDirections.attempt(direction);
            }
            uint32_t length=motion==3?1:sizeof xyz;
            const void *rawReport=motion==3?static_cast<const void *>(&direction):static_cast<const void *>(xyz);
#if defined(TB321FU_ORIENTATION_TIME_TEST)
            uint8_t packed[tb_motion::timedReportBytes]={};
            if(stamp) {
                length=tb_motion::timedReport(packed,sizeof packed,direction,ticks,priorSample);
                if(!length) {
                    ++stats.rejected;
                    source->setTimeoutMS(20);return;
                }
                rawReport=packed;
            }
#endif
            IOBufferMemoryDescriptor *buffer=IOBufferMemoryDescriptor::withBytes(rawReport,length,kIODirectionNone);
#if defined(TB321FU_ORIENTATION_ATTACH)
            const bool firstDirection=stamp && !orientationStartup.get(tb_motion::Startup::ReportBegin);
            if(firstDirection && buffer)markOrientation(tb_motion::Startup::ReportBegin);
#endif
            IOReturn rc=buffer?handleReport(buffer,0,0):kIOReturnNoMemory;
#if defined(TB321FU_ORIENTATION_ATTACH)
            if(firstDirection) {
                if(buffer)markOrientation(tb_motion::Startup::ReportEnd);
                orientationStartup.recordResult(buffer && rc==kIOReturnSuccess);
            }
#endif
            OSSafeReleaseNULL(buffer);
            if(rc==kIOReturnSuccess) {
                if(motion==3) {
#if defined(TB321FU_ORIENTATION_TIME_TEST)
                    if(stamp) {
                        priorSample=ticks;
                        __atomic_add_fetch(&timePosts,1u,__ATOMIC_RELEASE);
                    }
#endif
                    orientationFilter.accepted(direction);
                    motionDirections.accept(direction);
                    if(__atomic_load_n(&motionEvents.epoch,__ATOMIC_ACQUIRE))
                        motionEvents.push(motionNow(),direction);
                    stats.bits=direction;
                    stats.changes=orientationFilter.changes;
                }
                for(unsigned i=0;i<3;++i)stats.xyz[i]=xyz[i];
                ++stats.posts;
            } else {
                ++stats.errors;
                stats.lastError=static_cast<uint32_t>(rc);
            }
        }
        source->setTimeoutMS(20);
    }
