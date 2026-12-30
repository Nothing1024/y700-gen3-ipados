// SPDX-License-Identifier: BSD-2-Clause-Patent
// Existing IOService matches only. No service registration or client access.
#if TB321FU_BT_ROUTE!=1 || TB321FU_BT_LOOKUP || TB321FU_BT_PROVIDER || defined(TB321FU_BT) || defined(TB321FU_BT_POWER) || \
    defined(TB321FU_WCN_POWER) || defined(TB321FU_LPASS) || defined(TB321FU_USB) || \
    defined(TB321FU_VIDEO_RESOURCES) || defined(TB321FU_UFS_TAIL) || defined(TB321FU_CPU_SENSOR_MAP) || \
    defined(TB321FU_CORE_QUERY) || defined(TB321FU_CORE_ENTRY) || defined(TB321FU_CPU_START_TIMING) || \
    defined(TB321FU_NOTIFY_TIMING) || defined(TB321FU_CAPTURE_WARM) || defined(TB321FU_FRAME_TIME_TEST) || \
    defined(TB321FU_CA_JOB_TEST) || defined(TB321FU_FENCE_STATUS) || defined(TB321FU_ORIENTATION_TIME_TEST) || \
    TB321FU_WLFW_LATE || \
    TB321FU_BT_CAPS || TB321FU_BT_H4 || TB321FU_BT_PASSIVE || TB321FU_BT_POST || \
    TB321FU_BT_LE || TB321FU_BT_INFO || TB321FU_BT_IBS || TB321FU_BT_LIMITS || TB321FU_BT_FAST
#error Isolated service inventory requires the ordinary 120 second board only
#endif
#if defined(KERNEL)
#include <sys/kern_control.h>
#endif
namespace tb_bt_route {
enum Outcome : unsigned { Stable,NoWorker,Expired,NoControl,Invalid,Changed };
enum Hit : unsigned { Missing,Present,Bad };
struct Result {
    Outcome state=Expired;
    unsigned before=0,after=0,first=0,last=0,classes=0,services=0;
};
struct Request {
    uint64_t start=0;
    unsigned sample=0;
    bool fresh()const{return sample && hardwareTicks()-start<tb_timing::hz;}
};
// Names come only from the pinned 21H461 driver matching dictionaries.
// Observations are separate. No parent/child relation is inferred.
static constexpr const char *targets[]={
    "BTReset","AppleSamsungSerial","AppleOnboardSerialSync","AppleOnboardSerialBSDClient",
    "IOSerialStreamSync","IOSerialBSDClient","IOSkywalkInterface","IOSkywalkKernelPipeBSDClient"
};
static bool registered(const char *label){
    const OSSymbol *symbol=OSSymbol::existingSymbolForCString(label);
    if(!symbol)return false;
    const bool seen=OSMetaClass::getMetaClassWithName(symbol)!=nullptr;
    symbol->release();
    return seen;
}
static bool eq(OSDictionary *table,const char *key,const char *label){
    auto *value=OSDynamicCast(OSString,table->getObject(key));
    return value && value->isEqualTo(label);
}
// Only inspect locally created dictionaries. Never read device properties.
static Hit query(const char *provider,const char *label=nullptr,bool resource=false){
    OSDictionary *m=resource?IOService::resourceMatching(label):IOService::serviceMatching(provider);
    if(!m)return Bad;
    const char *key=resource?"IOResourceMatch":"IONameMatch";
    const auto valid=[&](){
        return m->getCount()==(label?2u:1u) && eq(m,"IOProviderClass",provider) &&
               (!label || eq(m,key,label));
    };
    Hit result=Bad;
    if((resource || !label || IOService::nameMatching(label,m)==m) && valid()){
        IOService *s=IOService::copyMatchingService(m);
        if(s){
            if(!s->isInactive() && s->metaCast(provider))result=Present;
            s->release();
        }else result=Missing;
        if(!valid())result=Bad;
    }
    m->release();
    return result;
}
struct Observe {
    const Request &r;
    bool bad=false;
    bool ok()const{return !bad && r.fresh();}
    unsigned hit(unsigned bit,const char *provider,const char *label=nullptr,bool resource=false){
        if(!ok())return 0;
        Hit s=query(provider,label,resource);
        if(s==Bad)bad=true;
        return s==Present?bit:0;
    }
    unsigned controls(){
        // Cross-check class lookup and the two-key name matcher, so a
        // broken path cannot silently present as an empty observation.
        unsigned result=(ok() && registered("IOHIDResource"))?hit(1,"IOHIDResource"):0;
        result|=hit(2,"IOResources","IOResources");
        // Existence only. Never connect to a control or expose its number.
        if(ok() && ctl_id_by_name("com.apple.netsrc")!=0)result|=4;
        return result;
    }
    unsigned names(){
        unsigned result=hit(1,"IOService","bluetooth");
        result|=hit(2,"AppleARMIODevice","uart3");
        result|=hit(4,"AppleARMIODevice","uart-1,samsung");
        result|=hit(8,"IOResources","IOBSD",true);
        // This is the 24A446 reference label. No assumption that the
        // 21H461 client uses it, or that a registered control is usable.
        if(ok() && ctl_id_by_name("com.apple.uart.sk.bluetooth")!=0)result|=16;
        return result;
    }
};
static Result collect(const Request &request){
    Observe probe{request};
    Result out{};
    out.before=probe.controls();
    if(!probe.ok())return {probe.bad?Invalid:Expired};
    if(out.before!=7){out.state=NoControl;return out;}
    out.first=probe.names();
    for(unsigned i=0;i<8 && probe.ok();++i){
        const auto *name=targets[i];
        if(!registered(name))continue;
        out.classes|=1u<<i;
        out.services|=probe.hit(1u<<i,name);
    }
    out.last=probe.names();
    out.after=probe.controls();
    if(!probe.ok())return {probe.bad?Invalid:Expired};
    out.state=out.after!=7?NoControl:out.first!=out.last?Changed:Stable;
    return out;
}
static void emit(unsigned sample,const Result &r){
    printf("[TB321FU-BTROUTE] id=%u t=100 state=%u ctrl=%x/%x names=%02x/%02x classes=%02x matched=%02x\n",
           sample,unsigned(r.state),r.before,r.after,r.first,r.last,r.classes,r.services);
}
static void worker(void *arg,wait_result_t){
    const auto request=*static_cast<const Request *>(arg);
    emit(request.sample,collect(request));
    thread_terminate(current_thread());
}
static bool allowedProfile(){
    unsigned v=0;
    if(!PE_parse_boot_argn("vsync",&v,sizeof(v)) || v!=60 ||
       !PE_parse_boot_argn("tb321fu-bl",&v,sizeof(v)) || v!=3)return false;
    const char *other[]={"tb-bt","tb-wcn","tb-dsp","tb-bat","tb-spf","tb-usb","tb-dpu","tb-imu",
                         "tb321fu-vm-diag","tb321fu-exc-diag","tb321fu-desktop"};
    for(const char *name:other)if(PE_parse_boot_argn(name,&v,sizeof(v)))return false;
    return true;
}
static void begin(unsigned sample,unsigned seconds,unsigned elapsed,bool allowed){
    // Single caller on the existing five-second timer. A failed attempt is
    // terminal. The original timer never waits on the registry iterator.
    static Request request{};
    if(request.sample || !allowed || !sample || sample>99999999 || seconds!=120 || elapsed!=100 ||
       !allowedProfile())return;
    request={hardwareTicks(),sample};
    thread_t thread=nullptr;
    if(kernel_thread_start(worker,&request,&thread)==KERN_SUCCESS)thread_deallocate(thread);
    else emit(sample,{NoWorker});
}
static_assert(sizeof(Result)==28 && sizeof(Request)==16,"fixed aggregate status only");
}
