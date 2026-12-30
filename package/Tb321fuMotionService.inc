// SPDX-License-Identifier: BSD-2-Clause-Patent
// Only expose a node if its hardware has already returned real samples.
// Creating the HID devices can wait for a service. Never block the watchdog.
extern "C" {
extern volatile uint32_t native_hid_stage,native_ssc_counts[4];
extern volatile uint64_t native_hid_input_object;
void tb321fu_motion_start(void);
void tb321fu_motion_progress(unsigned elapsed,unsigned id);
void tb321fu_motion_report(void);
}
#if defined(TB321FU_MOTION_ORDER)
#if !defined(TB321FU_ORIENTATION_TIME_TEST) || !defined(TB321FU_ORIENTATION_PASSIVE_TEST) || \
    !defined(TB321FU_ORIENTATION_PRIMARY_TEST) || !defined(TB321FU_ORIENTATION_SEQUENCE_TEST) || \
    (TB321FU_MOTION_ORDER!=15 && TB321FU_MOTION_ORDER!=25)
#error "Expected timed primary motion with passive observation"
#endif
extern "C" uint32_t native_adreno_publish_stats(uint32_t *);
struct MotionOrder {
    unsigned ms[2],open[2],close[2],ready;
    void note(unsigned i) {
        ms[i]=motionEvents.elapsed(motionNow());
        open[i]=native_adreno_publish_stats(&close[i]);
        if(i)__atomic_store_n(&ready,1u,__ATOMIC_RELEASE);
    }
};
static MotionOrder motionOrder;
#endif
static int motionState;
#include "Tb321fuMotionObserver.inc"
// Match only the three board sensor endpoints. IOHIDEventDriver in 21H461
// already parses these elements. A generic DriverKit match may wait for a
// user server that is not present on this build.
static bool installMotionMatches() {
#define TB_SENSOR_MATCH(PRODUCT,PAGE,USAGE) \
    "<dict><key>CFBundleIdentifier</key><string>com.apple.iokit.IOHIDFamily</string>" \
    "<key>IOClass</key><string>IOHIDEventDriver</string>" \
    "<key>IOProviderClass</key><string>IOHIDInterface</string>" \
    "<key>IOProbeScore</key><integer>25</integer>" \
    "<key>PrimaryUsagePage</key><integer>" PAGE "</integer><key>PrimaryUsage</key><integer>" USAGE "</integer>" \
    "<key>HIDDefaultBehavior</key><string></string>" \
    "<key>IOParentMatch</key><dict><key>IOProviderClass</key><string>NativeHidInput</string>" \
    "<key>IOPropertyMatch</key><dict><key>Product</key><string>" PRODUCT "</string>" \
    "<key>Transport</key><string>SPI</string><key>Built-In</key><true/></dict></dict></dict>"
    static const char xml[] __attribute__((section("__DATA_CONST,__const"))) =
        "<array>" TB_SENSOR_MATCH("TB321FU LSM6DSO Accelerometer","65292","3")
        TB_SENSOR_MATCH("TB321FU LSM6DSO Gyroscope","65292","3")
#if defined(TB321FU_ORIENTATION_PRIMARY_TEST) || (defined(TB321FU_DISPLAY_CANDIDATE) && !defined(TB321FU_DISPLAY_REFERENCE_USAGE))
        TB_SENSOR_MATCH("TB321FU Device Orientation","32","138")
#else
        TB_SENSOR_MATCH("TB321FU Device Orientation","65292","3")
#endif
        "</array>";
#undef TB_SENSOR_MATCH
    auto *matches=OSDynamicCast(OSArray,OSUnserializeXML(xml));
    bool ok=matches && matches->getCount()==3 && gIOCatalogue && gIOCatalogue->addDrivers(matches,false);
    OSSafeReleaseNULL(matches);
    return ok;
}
static void attachMotion(void *,wait_result_t) {
    IOService *resource=nullptr;
    for(unsigned n=0;n<160;++n) {
        if(native_hid_stage==3 && native_hid_input_object &&
           __atomic_load_n(&native_ssc_counts[1],__ATOMIC_ACQUIRE)>=5 &&
           __atomic_load_n(&native_ssc_counts[2],__ATOMIC_ACQUIRE)>=5) {
            OSDictionary *m=IOService::serviceMatching("IOHIDResource");
            if(m)resource=IOService::waitForMatchingService(m,2000000000ULL);
            OSSafeReleaseNULL(m);
            break;
        }
        IOSleep(200);
    }
#if defined(TB321FU_ORIENTATION_ATTACH)
    if(resource)markOrientation(tb_motion::Startup::MatchBegin);
#endif
    if(resource && !installMotionMatches()) {
        resource->release();resource=nullptr;
        __atomic_store_n(&motionState,-4,__ATOMIC_RELEASE);
        (void)thread_terminate(current_thread());
        return;
    }
#if defined(TB321FU_ORIENTATION_ATTACH)
    if(resource)markOrientation(tb_motion::Startup::MatchEnd);
    else orientationStartup.recordResult(false);
#endif
    int state=resource?2:-2;
    NativeHidInput *direction=nullptr;
    if(resource) {
        for(unsigned k=1;k<=3;++k) {
            auto *d=new NativeHidInput;
            if(d)d->useMotion(k);
            bool ready=d && d->metaCast("IOHIDDevice") && d->init();
#if defined(TB321FU_ORIENTATION_ATTACH)
            if(ready && k==3)markOrientation(tb_motion::Startup::AttachBegin);
#endif
            bool attached=ready && d->attach(resource);
#if defined(TB321FU_ORIENTATION_ATTACH)
            if(k==3) {
                orientationStartup.recordResult(attached);
                if(attached) {
                    markOrientation(tb_motion::Startup::AttachEnd);
                    markOrientation(tb_motion::Startup::StartBegin);
                }
            }
#endif
#if defined(TB321FU_MOTION_ORDER)
            if(attached && k==3)motionOrder.note(0);
#endif
            if(attached && d->start(resource)) {
#if defined(TB321FU_ORIENTATION_ATTACH)
                if(k==3)markOrientation(tb_motion::Startup::StartEnd);
#endif
#if defined(TB321FU_MOTION_ORDER)
                if(k==3)motionOrder.note(1);
#endif
                motionStats[k].started=1;
                motionRoots[k]=d;
                d->retain();
                if(k==3 && __atomic_load_n(&motionEvents.epoch,__ATOMIC_ACQUIRE)){
                    d->retain();
                    direction=d;
                }
            } else {
#if defined(TB321FU_ORIENTATION_ATTACH)
                if(k==3)orientationStartup.recordResult(false);
#endif
                motionStats[k].started=ready?(attached?-3:-2):-1;
                state=-3;
                if(attached)d->detach(resource);
                OSSafeReleaseNULL(d);
            }
        }
        resource->release();
    }
    __atomic_store_n(&motionState,state,__ATOMIC_RELEASE);
    if(direction) {
        if(state==2)monitorDirection(direction);
        direction->release();
    }
    (void)thread_terminate(current_thread());
}
extern "C" void tb321fu_motion_start(void) {
    if(tb321fu_setting("tb-imu",3)!=3 || motionState)return;
#if defined(TB321FU_ORIENTATION_TIME_TEST)
    unsigned seconds=0,sample=0;
    timedOrientation=(tb321fu_desktop_direct() || tb321fu_desktop_scanout()) &&
        PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof seconds) &&
        (seconds==600 || (seconds==180 && tb321fu_desktop_scanout())) &&
        PE_parse_boot_argn("tb321fu-sample",&sample,sizeof sample) && sample && sample<=9999999;
#endif
#if defined(TB321FU_DISPLAY_CANDIDATE)
    if(!tb321fu_desktop_direct() || !tb321fu_desktop())return;
    if(!PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof seconds)){
        if(PE_parse_boot_argn("tb321fu-sample",&sample,sizeof sample))return;
        timedOrientation=true;
    }else if(!timedOrientation || seconds!=600)return;
#elif defined(TB321FU_ORIENTATION_PRIMARY_TEST)
    if(!timedOrientation || seconds!=180 || !tb321fu_desktop_scanout())return;
#endif
#if defined(TB321FU_MOTION_ORDER)
    if(!timedOrientation || !__atomic_load_n(&motionEvents.epoch,__ATOMIC_ACQUIRE))return;
#endif
    motionState=1;
    thread_t thread=nullptr;
    if(kernel_thread_start(attachMotion,nullptr,&thread)==KERN_SUCCESS)thread_deallocate(thread);
    else __atomic_store_n(&motionState,-1,__ATOMIC_RELEASE);
}
extern "C" void tb321fu_motion_progress(unsigned elapsed,unsigned id) {
    int state=__atomic_load_n(&motionState,__ATOMIC_ACQUIRE);
    if(!state)return;
    for(unsigned i=1;i<=3;++i) {
        const auto &s=motionStats[i];
        printf("[TB321FU-SENSOR-START] tb321fu-sample=%u t=%u stream=%u state=%d start=%d desc=%u reg=%u flags=%x reports=%u err=%u match=%u parsed=%u bits=%x\n",
               id,elapsed,i,state,s.started,s.descriptor,s.registered,s.flags,s.posts,s.errors,s.matched,s.parsed,s.bits);
        if(elapsed==35 && !s.parsed)
            printf("[TB321FU-SENSOR-KEYS] stream=%u driver=%.47s service=%x pair=%x/%x keys=%.319s\n",i,s.driver,s.serviceState,s.page,s.usage,s.keys);
    }
}
extern "C" void tb321fu_motion_report(void) {
#if defined(TB321FU_TOUCH_RETRY) && TB321FU_TOUCH_RETRY == 1
    touchRetry::report();
#endif
    int status=__atomic_load_n(&motionState,__ATOMIC_ACQUIRE);
    const auto trace=motionDirections.snapshot();
#if defined(TB321FU_ORIENTATION_SEQUENCE_TEST)
    if(timedOrientation)
        printf("[TB321FU-ORIENT-SYNTHETIC] steps=5 start=45000 interval=10000 window=2000\n");
#endif
#if defined(TB321FU_MOTION_ORDER)
    if(__atomic_load_n(&motionOrder.ready,__ATOMIC_ACQUIRE)) {
        const auto &o=motionOrder;
#if TB321FU_MOTION_ORDER==15
        printf("[TB321FU-MOTION-ORDER] start=15 "
#else
        printf("[TB321FU-MOTION-ORDER] start=25 "
#endif
               "before_ms=%u after_ms=%u opens=%u/%u closes=%u/%u\n",
               o.ms[0],o.ms[1],o.open[0],o.open[1],o.close[0],o.close[1]);
    }
#endif
#if defined(TB321FU_ORIENTATION_ATTACH)
    {
        using S=tb_motion::Startup;
        const auto &r=orientationStartup;
        printf("[TB321FU-ORIENT-ATTACH] match=%u/%u attach=%u/%u start=%u/%u registered=%u report=%u/%u failed=%u\n",
               r.get(S::MatchBegin),r.get(S::MatchEnd),r.get(S::AttachBegin),r.get(S::AttachEnd),
               r.get(S::StartBegin),r.get(S::StartEnd),r.get(S::Registered),r.get(S::ReportBegin),
               r.get(S::ReportEnd),r.errors());
    }
#endif
    reportDirectionEvents();
    reportMotionClients();
#if defined(TB321FU_ORIENTATION_PRIMARY_TEST)
    if(timedOrientation)
        printf("[TB321FU-ORIENT-PRIMARY] page=%x usage=%x\n",motionStats[3].page,motionStats[3].usage);
#endif
#if defined(TB321FU_DISPLAY_CANDIDATE)
    if(timedOrientation)
#if defined(TB321FU_DISPLAY_REFERENCE_USAGE)
        printf("[TB321FU-DISPLAY-CANDIDATE] physical=1 reference=1 page=%x usage=%x flags=%x bytes=%u stamped=%u\n",
#else
        printf("[TB321FU-DISPLAY-CANDIDATE] physical=1 page=%x usage=%x flags=%x bytes=%u stamped=%u\n",
#endif
               motionStats[3].page,motionStats[3].usage,
               __atomic_load_n(&timeProperties,__ATOMIC_ACQUIRE),tb_motion::timedReportBytes,
               __atomic_load_n(&timePosts,__ATOMIC_ACQUIRE));
#elif defined(TB321FU_ORIENTATION_TIME_TEST)
    if(timedOrientation)
        printf("[TB321FU-ORIENT-TIME] flags=%x bytes=%u stamped=%u\n",
               __atomic_load_n(&timeProperties,__ATOMIC_ACQUIRE),tb_motion::timedReportBytes,
               __atomic_load_n(&timePosts,__ATOMIC_ACQUIRE));
#if !defined(TB321FU_ORIENTATION_PASSIVE_TEST)
    orientationProbe::report();
#endif
#endif
    printf("[TB321FU-SENSOR-DIRECTIONS] attempted=%x accepted=%x recent=%08x\n",
           unsigned(trace.attempted),unsigned(trace.accepted),trace.recent);
    for(unsigned i=1;i<=3;++i) {
        auto &s=motionStats[i];
        printf("[TB321FU-HID-SENSOR] stream=%u desc=%u reg=%u driver=%.47s service=%x pair=%x/%x flags=%x keys=%.319s\n",
            i,s.descriptor,s.registered,s.driver,s.serviceState,s.page,s.usage,s.flags,s.keys);
        printf("[TB321FU-MOTION] stream=%u state=%d start=%d match=%u parsed=%u samples=%u reports=%u rejected=%u errors=%u last=%x xyz=%d/%d/%d bits=%x changes=%u\n",
            i,status,s.started,s.matched,s.parsed,s.samples,s.posts,s.rejected,s.errors,s.lastError,
            s.xyz[0],s.xyz[1],s.xyz[2],s.bits,s.changes);
    }
}
