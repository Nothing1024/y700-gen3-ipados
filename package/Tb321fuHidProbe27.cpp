// SPDX-License-Identifier: BSD-2-Clause-Patent
// Default-off original HID observation; a separate explicit gate starts an
// owned offline input source. No entitlement or original provider is replaced.
#include <IOKit/IOService.h>
#include <IOKit/IOUserClient.h>
#include <IOKit/IOLib.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <libkern/c++/OSIterator.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSKext.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>
#include <mach/kmod.h>
#include <mach/mach_time.h>
#include <string.h>
extern kmod_info_t g_kernel_kmod_info;
extern "C" void native_hid_static_init(void) __asm__("__GLOBAL__sub_I_NativeHidInput.cpp");
extern "C" void tb321fu_hid_probe27_static_init(void) __asm__("__GLOBAL__sub_I_Tb321fuHidProbe27.cpp");
extern "C" IOService *native_hid_input_allocate(void);
extern "C" IOService *native_hid_touch_allocate(void);
extern "C" IOService *native_hid_buttons_allocate(void);
extern "C" IOService *tb321fu_touch_screen_start(IOService *provider) __attribute__((weak_import));
extern "C" IOService *tb321fu_touch_pointer_start(IOService *provider) __attribute__((weak_import));
extern "C" void tb321fu_als_start(IOService *provider) __attribute__((weak_import));
extern "C" void tb321fu_sensors_hid27_start(IOService *provider) __attribute__((weak_import));
extern "C" int tb321fu_hid27_orientation_last(uint8_t reply[9]) __attribute__((weak_import));
extern "C" void tb321fu_hid27_orientation_replay(void) __attribute__((weak_import));

// Pure-kernel AppleSPULib ('ashd', 0x61736864) user client for CoreMotion CLOrientationNotifier
// above the 0x0020/0x8a Qcom Orientation HID service on iPadOS 27.0.1 (24A446).
class Tb321fuSpuClient final : public IOUserClient {
    OSDeclareDefaultStructors(Tb321fuSpuClient)
public:
    IOReturn clientClose() override {
        if (!isInactive()) terminate();
        return kIOReturnSuccess;
    }
    IOReturn externalMethod(uint32_t selector, IOExternalMethodArguments *args, IOExternalMethodDispatch *,
                            OSObject *, void *) override {
        if (!args) return kIOReturnBadArgument;
        uint32_t word = 0;
        if (args->structureInput && args->structureInputSize > 0) {
            memcpy(&word, args->structureInput, args->structureInputSize < 4 ? args->structureInputSize : 4);
        }
        const uint32_t room = args->structureOutput ? args->structureOutputSize : 0u;
        if (args->structureOutput && args->structureOutputSize) {
            bzero(args->structureOutput, args->structureOutputSize);
        }
        args->scalarOutputCount = 0;
        args->structureOutputSize = 0;
        if (selector < 4u || selector > 6u) return kIOReturnUnsupported;
        if (selector == 6u) {
            uint8_t last[9] = {};
            if (args->structureInputSize == 1u && room >= 10u &&
                &tb321fu_hid27_orientation_last && tb321fu_hid27_orientation_last(last)) {
                uint8_t *out = static_cast<uint8_t *>(args->structureOutput);
                out[0] = static_cast<uint8_t>(word);
                memcpy(out + 1u, last, sizeof(last));
                args->structureOutputSize = 10u;
            }
            if (&tb321fu_hid27_orientation_replay) tb321fu_hid27_orientation_replay();
        }
        return kIOReturnSuccess;
    }
};
OSDefineMetaClassAndStructors(Tb321fuSpuClient, IOUserClient)

extern "C" IOReturn tb321fu_spu_client_open(IOService *provider, task_t task, void *security,
                                            UInt32 type, OSDictionary *properties, IOUserClient **handler) {
    if (!provider || !handler) return kIOReturnBadArgument;
    *handler = nullptr;
    Tb321fuSpuClient *client = OSTypeAlloc(Tb321fuSpuClient);
    if (!client) return kIOReturnNoMemory;
    if (!client->initWithTask(task, security, type, properties) || !client->attach(provider)) {
        client->release();
        return kIOReturnError;
    }
    if (!client->start(provider)) {
        client->detach(provider);
        client->release();
        return kIOReturnError;
    }
    *handler = client;
    return kIOReturnSuccess;
}
extern "C" {
extern kern_return_t OSKextLoadKextWithIdentifier(const char *);
volatile uint32_t native_hid_stage,native_hid_resource_found;
volatile int native_hid_load_status=-1;
volatile int native_hid_matching_load_status=-1;
volatile uint32_t native_hid_class_sizes[5];
volatile int native_hid_input_meta_status=-1;
volatile uint64_t native_hid_input_object;
volatile uint32_t native_hid_input_events[8];
volatile int native_hid_input_results[8]={-1,-1,-1,-1,-1,-1,-1,-1};
volatile uint32_t native_hid_input_command;
char native_hid_input_registry[2048];
char native_hid_input_props[1024];
extern volatile uint32_t native_legacy_transfer_calls;
// Optional unattended Home presses for hardware, which has no external harness writing the mailbox:
// offline-hid-auto-home=<seconds after the second presented frame>, offline-hid-auto-home-count (default 1)
// and offline-hid-auto-home-interval (default 20 s). Disabled unless the first argument is set.
static unsigned autoConfigured,autoFirst,autoCount,autoInterval,autoSent;
static uint64_t autoNext,autoFrequency;
static uint64_t counterNow(void){uint64_t v;__asm__ volatile("isb\n\tmrs %0, cntpct_el0":"=r"(v));return v;}
bool native_hid_input_requested(void) {
    if(native_legacy_transfer_calls<2)return false;
    if(!autoConfigured) {
        autoConfigured=1;autoFirst=0;autoCount=1;autoInterval=20;
        PE_parse_boot_argn("offline-hid-auto-home",&autoFirst,sizeof(autoFirst));
        PE_parse_boot_argn("offline-hid-auto-home-count",&autoCount,sizeof(autoCount));
        PE_parse_boot_argn("offline-hid-auto-home-interval",&autoInterval,sizeof(autoInterval));
        if(autoCount>8)autoCount=8;if(autoInterval<5)autoInterval=5;
        __asm__ volatile("mrs %0, cntfrq_el0":"=r"(autoFrequency));
        if(autoFirst && autoFrequency)autoNext=counterNow()+(uint64_t)autoFirst*autoFrequency;
    }
    if(autoFirst && autoFrequency && autoSent<autoCount && counterNow()>=autoNext) {
        ++autoSent;autoNext+=(uint64_t)autoInterval*autoFrequency;return true;
    }
    if(native_hid_input_command!=1)return false;
    native_hid_input_command=0;return true;
}
static void describeInput(IORegistryEntry *entry,unsigned depth,size_t &used) {
    if(depth>4 || used>=sizeof(native_hid_input_registry)-128)return;
    int count=snprintf(native_hid_input_registry+used,sizeof(native_hid_input_registry)-used,
        "%u %s [%s]\n",depth,entry->getName(),entry->getMetaClass()->getClassName());
    if(count<=0 || (size_t)count>=sizeof(native_hid_input_registry)-used)return;
    used+=count;OSIterator *it=entry->getChildIterator(gIOServicePlane);
    if(!it)return;
    while(OSObject *child=it->getNextObject()) {
        IORegistryEntry *next=OSDynamicCast(IORegistryEntry,child);
        if(next)describeInput(next,depth+1,used);
    }
    it->release();
}
// On iPadOS the caller owns one reference across all post-iteration readbacks.
static IORegistryEntry *findEventDriver(IORegistryEntry *parent,unsigned depth) {
    if(!depth)return nullptr;
    OSIterator *it=parent->getChildIterator(gIOServicePlane);if(!it)return nullptr;
    IORegistryEntry *found=nullptr;
    while(OSObject *child=it->getNextObject()) {
        IORegistryEntry *entry=OSDynamicCast(IORegistryEntry,child);
        if(!entry)continue;
        if(entry->metaCast("IOHIDEventDriver")){
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            entry->retain();
#endif
            found=entry;break;
        }
        if((found=findEventDriver(entry,depth-1)))break;
    }
    it->release();return found;
}
// Compact one property of the first IOHIDEventDriver below entry: XML tags dropped, key end -> '=', value end -> ' '.
static void appendProperty(IORegistryEntry *driver,const char *key,const char *label,size_t &length) {
    OSObject *value=driver->copyProperty(key);
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    size_t used=length;
    for(;*label && used<sizeof(native_hid_input_props)-1;++label)
        native_hid_input_props[used++]=*label;
    if(used<sizeof(native_hid_input_props)-1)native_hid_input_props[used++]=':';
    native_hid_input_props[used]=0;

    // Keep the exported text current without allocating XML for ordinary
    // scalar values. Hex text never contains '<', so the parser won't
    // overwrite its input when the tag buffer holds the number.
    OSSerialize *text=nullptr;
    const char *in=nullptr;
    char name[16];
    if(value) {
        if(value==kOSBooleanTrue)in="<true/>";
        else if(value->getMetaClass()==OSTypeID(OSNumber) &&
                static_cast<OSNumber *>(value)->numberOfBits()==32) {
            int len=snprintf(name,sizeof(name),"0x%x ",
                             static_cast<OSNumber *>(value)->unsigned32BitValue());
            if(len>0 && (size_t)len<sizeof(name))in=name;
        }
        if(!in) {
            text=OSSerialize::withCapacity(4096);
            if(text && value->serialize(text))in=text->text();
        }
    } else if(used<sizeof(native_hid_input_props)-6)in="none ";
    if(in) {
        bool tag=false;unsigned nameLen=0;
#else
    size_t &used=length;
    int n=snprintf(native_hid_input_props+used,sizeof(native_hid_input_props)-used,"%s:",label);
    if(n>0)used+=n;
    if(value) {
        OSSerialize *text=OSSerialize::withCapacity(4096);
        if(text && value->serialize(text)) {
            const char *in=text->text();bool tag=false;char name[16];unsigned nameLen=0;
#endif
            for(unsigned i=0;in && in[i] && used<sizeof(native_hid_input_props)-2;++i) {
                char c=in[i];
                if(c=='<'){tag=true;nameLen=0;continue;}
                if(tag) {
                    if(c=='>') {
                        tag=false;name[nameLen]=0;
                        if(!strcmp(name,"/key"))native_hid_input_props[used++]='=';
                        else if(name[0]=='/')native_hid_input_props[used++]=' ';
                        else if(!strcmp(name,"true/")||!strcmp(name,"false/")){
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
                            native_hid_input_props[used++]=name[0]=='t'?'T':'F';
                            native_hid_input_props[used++]=' ';
#else
                            used+=snprintf(native_hid_input_props+used,sizeof(native_hid_input_props)-used,"%s ",name[0]=='t'?"T":"F");
#endif
                        }
                    } else if(nameLen<sizeof(name)-1)name[nameLen++]=c;
                    continue;
                }
                if(c=='\n'||c=='\t')continue;
                native_hid_input_props[used++]=c;
            }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    }
    OSSafeReleaseNULL(text);OSSafeReleaseNULL(value);
    length=used;
#else
        }
        OSSafeReleaseNULL(text);OSSafeReleaseNULL(value);
    } else if(used<sizeof(native_hid_input_props)-6) {memcpy(native_hid_input_props+used,"none ",5);used+=5;}
#endif
    native_hid_input_props[used]=0;
}
static bool hasDigitizerPair(IORegistryEntry *driver) {
    // The event driver can replace either property while this thread reads it.
    OSObject *pageValue=driver->copyProperty("PrimaryUsagePage");
    OSObject *usageValue=driver->copyProperty("PrimaryUsage");
    OSNumber *page=OSDynamicCast(OSNumber,pageValue);
    OSNumber *usage=OSDynamicCast(OSNumber,usageValue);
    bool paired=page && usage && page->unsigned32BitValue()==0x0d && usage->unsigned32BitValue()==4;
    OSSafeReleaseNULL(usageValue);
    OSSafeReleaseNULL(pageValue);
    return paired;
}
static void publishDigitizer(IORegistryEntry *driver) {
    driver->setProperty("Built-In",kOSBooleanTrue);driver->setProperty("DisplayIntegrated",kOSBooleanTrue);
    // backboardd (-[BKHIDDirectTouchEventProcessor processEvent:sender:dispatcher:], decoded from the target) drops a
    // digitizer event unless the sending service has PrimaryUsagePage 0x0D and PrimaryUsage 1, 4 or 0x20
    // ("ignoring digitizer event ... from unsupported service"). The combined device lists its keyboard collection
    // first, so the services would publish (1,6); publish Digitizer/Touch Screen on the services after they have
    // matched (setting it on the device would change driver matching, which is observed to depend on the layout).
    driver->setProperty("PrimaryUsagePage",(unsigned long long)0x0d,32);driver->setProperty("PrimaryUsage",(unsigned long long)4,32);
    // backboardd's digitizer filter is {DeviceUsagePage, DeviceUsage, Built-In}; make the flag visible on the
    // interface (the event service's provider) as well, not only on the device two levels down.
    if(IORegistryEntry *interface=driver->getParentEntry(gIOServicePlane)) {
        interface->setProperty("Built-In",kOSBooleanTrue);interface->setProperty("DisplayIntegrated",kOSBooleanTrue);
        interface->setProperty("PrimaryUsagePage",(unsigned long long)0x0d,32);interface->setProperty("PrimaryUsage",(unsigned long long)4,32);
    }
}
// backboardd caches the pair when it first sees the service, about 110 ms after the DriverKit driver writes (1,6) and registers it. When
// backboardd is already matching at that moment, the once-per-second check is too late and every touch is dropped for the whole boot. This
// thread closes that window: it checks every 2 ms until the service has been registered for 10 s, at most 180 s.
static void digitizerPairGuard(void *context,wait_result_t) {
    IORegistryEntry *device=static_cast<IORegistryEntry *>(context);
    unsigned stopAt=180000;
    for(unsigned ms=0;ms<stopAt;ms+=2) {
        if(IORegistryEntry *driver=findEventDriver(device,4)) {
            if(device->getProperty("Built-In") && !hasDigitizerPair(driver)) {
                publishDigitizer(driver);
                IOLog("[hid] digitizer usage pair published at +%u ms\n",ms);
            }
            IOService *service=OSDynamicCast(IOService,driver);
            if(stopAt==180000 && service && (service->getState()&kIOServiceRegisteredState) && ms+10000<stopAt)stopAt=ms+10000;
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
            driver->release();
#endif
        }
        IOSleep(2);
    }
}
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
// The existing 1 Hz digitizer timer is the only writer on split HID boots.
// A missing driver clears its bits. No pointer or contact data leaves this loop.
static uint32_t hidCheckpoint;
uint32_t tb321fu_ipados27_hid_checkpoint(void) {
    return __atomic_load_n(&hidCheckpoint, __ATOMIC_ACQUIRE);
}
static bool hidFlag(IORegistryEntry *entry, const char *key) {
    OSObject *value = entry->copyProperty(key);
    const bool enabled = value == kOSBooleanTrue;
    OSSafeReleaseNULL(value);
    return enabled;
}
static void recordHidCheckpoint(IOService *device, IORegistryEntry *driver) {
    uint32_t flags = 1u; // checkpoint reached, bit 7 reserved
    if (hidFlag(device, "Built-In")) flags |= 1u << 6;
    if (driver) {
        flags |= 1u << 1;
        IOService *service = OSDynamicCast(IOService, driver);
        if (service && (service->getState() & kIOServiceRegisteredState)) flags |= 1u << 2;
        if (hasDigitizerPair(driver)) flags |= 1u << 3;
        if (hidFlag(driver, "Built-In")) flags |= 1u << 4;
        if (hidFlag(driver, "DisplayIntegrated")) flags |= 1u << 5;
    }
    __atomic_store_n(&hidCheckpoint, flags, __ATOMIC_RELEASE);
}
#endif
__attribute__((noinline)) void native_hid_live_checkpoint(IOService *device) {
    size_t used=0;native_hid_input_registry[0]=0;describeInput(device,0,used);
    IORegistryEntry *driver=findEventDriver(device,4);
    if(driver) {
        size_t props=0;native_hid_input_props[0]=0;
        // backboardd's digitizer service classification reads Built-In/DisplayIntegrated from the event service it
        // opened, not from the HID device below it; publish them on the service itself (idempotent, once per second).
        // Set once only: every setProperty on a service with attached user clients is a registry property-change
        // notification, and repeating it each second keeps backboardd/hidd busy re-evaluating the service.
        // iPadOS 27: the event service is the kernel side of a DriverKit driver, which publishes its own usage pair (1,6) after it
        // starts, later than the first check here; a pair read back as anything but (0x0d,4) is therefore published again.
        static IORegistryEntry *publishedFor;
        if(device->getProperty("Built-In") && (publishedFor!=driver || !hasDigitizerPair(driver))) {
            publishedFor=driver;
            publishDigitizer(driver);
        }
        // The Digitizer/DebugState dumps (appendProperty) are not read on hardware runs without a photograph and walk
        // driver-internal state from a foreign thread; only the cheap Built-In readback stays.
        appendProperty(driver,"Built-In","BI",props);
        appendProperty(driver,"PrimaryUsagePage","PP",props);appendProperty(driver,"PrimaryUsage","PU",props);
    }
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
    recordHidCheckpoint(device, driver);
    OSSafeReleaseNULL(driver);
#endif
    __asm__ volatile("" ::: "memory");
}
// The time (mach units) of every touch report handed to the HID event driver (event 6), the newest 65536: the touch windows the
// latency analysis is limited to. Allocated by BootDiagExport.c once the home screen draws (a static array of this size does not fit
// the kernel's data segment).
volatile uint64_t *native_touch_report_ring;
volatile uint32_t native_touch_report_count;
void native_hid_input_observed(unsigned event,int result) {
    if(event<8){native_hid_input_events[event]=native_hid_input_events[event]+1;native_hid_input_results[event]=result;}
    if(event==6 && native_touch_report_ring) {
        const uint32_t n=native_touch_report_count;
        native_touch_report_ring[n&65535]=mach_absolute_time();
        native_touch_report_count=n+1;
    }
}
__attribute__((noinline)) void native_hid_checkpoint(void) { __asm__ volatile("" ::: "memory"); }
void native_hid_input_probe(void) {
    unsigned enabled=0;
    if(!PE_parse_boot_argn("offline-hid-input",&enabled,sizeof(enabled)) || enabled!=1)return;
    if(native_hid_stage)return;
    native_hid_stage=1;
    native_hid_load_status=OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    if(!native_hid_load_status) {
        native_hid_matching_load_status=OSKext::loadKextWithIdentifier("com.apple.iokit.IOHIDEventDriver",
            true,false,kOSKextExcludeNone,kOSKextExcludeNone,nullptr);
        (void)OSKext::loadKextWithIdentifier("com.apple.driver.AppleHIDALSService",
            true,false,kOSKextExcludeNone,kOSKextExcludeNone,nullptr);
    }
    native_hid_stage=2;
    const char *names[]={"IOHIDUserDevice","IOHIDEventDriver","IOHIDEventService","IOHIDResourceDeviceUserClient","IOHIDDevice"};
    for(unsigned i=0;i<5;++i) {
        const OSSymbol *name=OSSymbol::withCString(names[i]);
        const OSMetaClass *meta=name?OSMetaClass::getMetaClassWithName(name):nullptr;
        if(meta)native_hid_class_sizes[i]=meta->getClassSize();
        OSSafeReleaseNULL(name);
    }
    if(native_hid_load_status==0) {
        OSDictionary *match=IOService::serviceMatching("IOHIDResource");
        IOService *resource=match?IOService::waitForMatchingService(match,5000000000ULL):nullptr;
        native_hid_resource_found=resource!=nullptr;
        unsigned sendHome=0;PE_parse_boot_argn("offline-hid-home",&sendHome,sizeof(sendHome));
        if(resource && sendHome==1 && native_hid_class_sizes[4]==208) {
            void *handle=OSMetaClass::preModLoad(g_kernel_kmod_info.name);
            if(handle) {
                native_hid_static_init();
                tb321fu_hid_probe27_static_init();
                native_hid_input_meta_status=OSMetaClass::postModLoad(handle);
                if(!native_hid_input_meta_status) {
                    unsigned split=0;
                    PE_parse_boot_argn("touch-split",&split,sizeof(split));
#if defined(TB321FU_IPADOS27)
                    // The macOS screen entry point is a link stub on 24A446.
                    // Publish exactly one digitizer, independent of the buttons.
                    const bool useNativeScreen = false;
                    const bool buttonsOnly = split == 1;
#else
                    unsigned touchNative = 1;
                    PE_parse_boot_argn("touch-native", &touchNative, sizeof(touchNative));
                    const bool useNativeScreen = (touchNative != 0) && (&tb321fu_touch_screen_start != nullptr);
                    const bool buttonsOnly = useNativeScreen;
#endif
                    // When native direct multi-touch (Tb321fuTouchScreenHID) is active, publish NativeHidInput
                    // as buttons-only Consumer Control (Built-In) so it never competes as a fake Keyboard or Digitizer.
                    IOService *device = buttonsOnly ? native_hid_buttons_allocate() : native_hid_input_allocate();
                    native_hid_input_object=(uintptr_t)device;
                    bool valid=device && device->metaCast("IOHIDDevice") && device->init();
                    native_hid_input_observed(0,valid?0:kIOReturnError);
                    bool attached=valid && device->attach(resource);
                    native_hid_input_observed(1,attached?0:kIOReturnError);
                    bool started=attached && device->start(resource);
                    if(!started) {
                        native_hid_input_observed(7,kIOReturnError);
                        if(attached)device->detach(resource);
                        OSSafeReleaseNULL(device);native_hid_input_object=0;
                    }
                    if(started) {
                        if (&tb321fu_als_start) tb321fu_als_start(resource);
                        if (&tb321fu_sensors_hid27_start) tb321fu_sensors_hid27_start(resource);
                        if (useNativeScreen) {
                            (void)tb321fu_touch_screen_start(resource);
                        } else if (!buttonsOnly) {
                            thread_t guard=nullptr;
                            if(kernel_thread_start(digitizerPairGuard,device,&guard)==KERN_SUCCESS)thread_deallocate(guard);
                            if(&tb321fu_touch_pointer_start) (void)tb321fu_touch_pointer_start(resource);
                        }
                    }
                    unsigned touchHid=0;
                    if(started && split==1 && PE_parse_boot_argn("touch-hid",&touchHid,sizeof(touchHid)) && touchHid==1) {
                        // Separate digitizer service (primary usage Digitizer/Touch Screen, Built-In).
                        IOService *touch=native_hid_touch_allocate();
                        bool touchStarted=touch && touch->metaCast("IOHIDDevice") && touch->init() && touch->attach(resource) && touch->start(resource);
                        if(!touchStarted && touch){touch->detach(resource);OSSafeReleaseNULL(touch);}
                    }
                    // The offline devices live for this bounded boot. Its
                    // service attachment and timer remain genuine live objects.
                }
            }
        }
        OSSafeReleaseNULL(resource);OSSafeReleaseNULL(match);
    }
    native_hid_stage=3;native_hid_checkpoint();
}
}

