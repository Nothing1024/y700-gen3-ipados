// SPDX-License-Identifier: BSD-2-Clause-Patent
// Existing IOService matches only. No service registration or client access.
#if TB321FU_BT_PROVIDER!=1 || defined(TB321FU_BT) || defined(TB321FU_BT_POWER) || \
    defined(TB321FU_WCN_POWER) || defined(TB321FU_LPASS) || defined(TB321FU_USB) || \
    defined(TB321FU_VIDEO_RESOURCES) || defined(TB321FU_UFS_TAIL) || defined(TB321FU_CPU_SENSOR_MAP) || \
    TB321FU_BT_CAPS || TB321FU_BT_H4 || TB321FU_BT_PASSIVE || TB321FU_BT_POST || \
    TB321FU_BT_LE || TB321FU_BT_INFO || TB321FU_BT_IBS || TB321FU_BT_LIMITS || TB321FU_BT_FAST
#error Isolated service inventory requires the ordinary 120 second board only
#endif
namespace tb_bt_provider {
enum Finding : unsigned { Unknown,Empty,One,Several,NoClass };
enum Outcome : unsigned { Observed,NoWorker,Expired,NoControl,Incomplete };
enum Query : unsigned { HidClass,ResourcesName,ProviderName,ResetClass };
struct Result {
    Outcome state=Expired;
    Finding hid=Unknown,resources=Unknown,provider=Unknown,reset=Unknown;
};
struct Request {
    uint64_t start=0;
    unsigned sample=0;
    bool fresh()const{
        return sample && hardwareTicks()-start<tb_timing::hz;
    }
};
static Finding inspect(Query query){
    // Only the two controls and the stock 21H461 Bluetooth reset match.
    // A missing iterator is inconclusive. No service property is read.
    const char *label=nullptr;
    bool byClass=false;
    switch(query){
    case HidClass:label="IOHIDResource";byClass=true;break;
    case ResourcesName:label="IOResources";break;
    case ProviderName:label="bluetooth";break;
    case ResetClass:label="BTReset";byClass=true;break;
    default:return Unknown;
    }
    if(byClass){
        const OSSymbol *symbol=OSSymbol::existingSymbolForCString(label);
        if(!symbol)return NoClass;
        const bool known=OSMetaClass::getMetaClassWithName(symbol)!=nullptr;
        symbol->release();
        if(!known)return NoClass;
    }
    OSDictionary *match=byClass?IOService::serviceMatching(label):IOService::nameMatching(label);
    if(!match)return Unknown;
    OSIterator *it=IOService::getMatchingServices(match);
    match->release();
    if(!it)return Unknown;
    Finding result=Empty;
    for(unsigned n=0;n<2;n++){
        if(!it->isValid()){result=Unknown;break;}
        OSObject *object=it->getNextObject();
        if(!object)break;
        IOService *service=OSDynamicCast(IOService,object);
        if(!service || service->isInactive() || (byClass && !service->metaCast(label))){
            result=Unknown;break;
        }
        result=n?Several:One;
    }
    if(!it->isValid())result=Unknown;
    it->release();
    return result;
}
static Result collect(const Request &request){
    Result r{};
    if(!request.fresh())return {};
    r.hid=inspect(HidClass);
    if(!request.fresh())return {};
    r.resources=inspect(ResourcesName);
    if(!request.fresh())return {};
    if(r.hid!=One || r.resources!=One){r.state=NoControl;return r;}
    r.provider=inspect(ProviderName);
    if(!request.fresh())return {};
    r.reset=inspect(ResetClass);
    if(!request.fresh())return {};
    r.state=(!r.provider || !r.reset)?Incomplete:Observed;
    return r;
}
static void emit(unsigned sample,const Result &r){
    printf("[TB321FU-BTPROVIDER] id=%u t=100 state=%u ctrl=%u/%u name=%u reset=%u\n",
           sample,unsigned(r.state),unsigned(r.hid),unsigned(r.resources),unsigned(r.provider),unsigned(r.reset));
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
static_assert(sizeof(Result)==20 && sizeof(Request)==16,"fixed aggregate status only");
}
