// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU HID probe: loads 21H461 IOHIDFamily + IOHIDEventDriver, registers NativeHidInput on IOHIDResource,
// and guards the Digitizer/Touch Screen usage pair (0x0D, 4) + Built-In / DisplayIntegrated flags for backboardd.
#include <IOKit/IOService.h>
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

extern kmod_info_t g_kernel_kmod_info;
extern "C" void native_hid_static_init(void) __asm__("__GLOBAL__sub_I_Tb321fuHidInput.cpp");
extern "C" IOService *native_hid_input_allocate(void);
extern "C" IOService *native_hid_touch_allocate(void);

extern "C" {
extern kern_return_t OSKextLoadKextWithIdentifier(const char *);
extern volatile uint32_t native_legacy_transfer_calls;
extern void tb321fu_ramoops_flush(void);

volatile uint32_t native_hid_stage = 0, native_hid_resource_found = 0;
volatile int native_hid_load_status = -1, native_hid_matching_load_status = -1;
volatile uint32_t native_hid_class_sizes[5];
volatile int native_hid_input_meta_status = -1;
volatile uint64_t native_hid_input_object = 0;
volatile uint32_t native_hid_input_events[8];
volatile int native_hid_input_results[8] = {-1,-1,-1,-1,-1,-1,-1,-1};
volatile uint32_t native_hid_input_command = 0;

bool native_hid_input_requested(void) {
    if (native_legacy_transfer_calls < 2u) return false;
    if (native_hid_input_command != 1u) return false;
    native_hid_input_command = 0;
    return true;
}

static IORegistryEntry *findEventDriver(IORegistryEntry *parent, unsigned depth) {
    if (!depth) return nullptr;
    OSIterator *it = parent->getChildIterator(gIOServicePlane);
    if (!it) return nullptr;
    IORegistryEntry *found = nullptr;
    while (OSObject *child = it->getNextObject()) {
        IORegistryEntry *entry = OSDynamicCast(IORegistryEntry, child);
        if (!entry) continue;
        if (entry->metaCast("IOHIDEventDriver")) { found = entry; break; }
        if ((found = findEventDriver(entry, depth - 1))) break;
    }
    it->release();
    return found;
}

static bool hasDigitizerPair(IORegistryEntry *driver) {
    OSObject *pv = driver->copyProperty("PrimaryUsagePage");
    OSObject *uv = driver->copyProperty("PrimaryUsage");
    OSNumber *page = OSDynamicCast(OSNumber, pv);
    OSNumber *usage = OSDynamicCast(OSNumber, uv);
    bool paired = page && usage && page->unsigned32BitValue() == 0x0du && usage->unsigned32BitValue() == 4u;
    OSSafeReleaseNULL(uv);
    OSSafeReleaseNULL(pv);
    return paired;
}

static void publishDigitizer(IORegistryEntry *driver) {
    driver->setProperty("Built-In", kOSBooleanTrue);
    driver->setProperty("DisplayIntegrated", kOSBooleanTrue);
    driver->setProperty("PrimaryUsagePage", 0x0dULL, 32);
    driver->setProperty("PrimaryUsage", 4ULL, 32);
    if (IORegistryEntry *iface = driver->getParentEntry(gIOServicePlane)) {
        iface->setProperty("Built-In", kOSBooleanTrue);
        iface->setProperty("DisplayIntegrated", kOSBooleanTrue);
        iface->setProperty("PrimaryUsagePage", 0x0dULL, 32);
        iface->setProperty("PrimaryUsage", 4ULL, 32);
    }
}

static void digitizerPairGuard(void *context, wait_result_t) {
    IORegistryEntry *device = static_cast<IORegistryEntry *>(context);
    unsigned stopAt = 180000;
    for (unsigned ms = 0; ms < stopAt; ms += 2) {
        if (IORegistryEntry *driver = findEventDriver(device, 4)) {
            if (device->getProperty("Built-In") && !hasDigitizerPair(driver)) {
                publishDigitizer(driver);
                printf("[TB321FU-HID] digitizer pair (0x0D,4) published on IOHIDEventDriver at +%u ms\n", ms);
            }
            IOService *svc = OSDynamicCast(IOService, driver);
            if (stopAt == 180000 && svc && (svc->getState() & kIOServiceRegisteredState) && ms + 10000 < stopAt) {
                stopAt = ms + 10000;
            }
        }
        IOSleep(2);
    }
    thread_terminate(current_thread());
}

void native_hid_live_checkpoint(IOService *device) {
    static IORegistryEntry *publishedFor = nullptr;
    if (IORegistryEntry *driver = findEventDriver(device, 4)) {
        if (device->getProperty("Built-In") && (publishedFor != driver || !hasDigitizerPair(driver))) {
            publishedFor = driver;
            publishDigitizer(driver);
        }
    }
}

void native_hid_input_observed(unsigned event, int result) {
    if (event < 8u) {
        native_hid_input_events[event] = native_hid_input_events[event] + 1;
        native_hid_input_results[event] = result;
    }
}

void native_hid_input_probe(void) {
    unsigned enabled = 0;
    if (!PE_parse_boot_argn("offline-hid-input", &enabled, sizeof(enabled)) || enabled != 1u) return;
    if (native_hid_stage) return;
    native_hid_stage = 1;

    native_hid_load_status = OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    if (!native_hid_load_status) {
        native_hid_matching_load_status = OSKext::loadKextWithIdentifier(
            "com.apple.iokit.IOHIDEventDriver", true, false, kOSKextExcludeNone, kOSKextExcludeNone, nullptr);
    }
    native_hid_stage = 2;

    const char *names[] = {"IOHIDUserDevice", "IOHIDEventDriver", "IOHIDEventService", "IOHIDResourceDeviceUserClient", "IOHIDDevice"};
    for (unsigned i = 0; i < 5u; ++i) {
        const OSSymbol *sym = OSSymbol::withCString(names[i]);
        const OSMetaClass *meta = sym ? OSMetaClass::getMetaClassWithName(sym) : nullptr;
        if (meta) native_hid_class_sizes[i] = meta->getClassSize();
        OSSafeReleaseNULL(sym);
    }

    if (native_hid_load_status == 0) {
        OSDictionary *match = IOService::serviceMatching("IOHIDResource");
        IOService *resource = match ? IOService::waitForMatchingService(match, 5000000000ULL) : nullptr;
        native_hid_resource_found = (resource != nullptr) ? 1u : 0u;
        unsigned sendHome = 0;
        PE_parse_boot_argn("offline-hid-home", &sendHome, sizeof(sendHome));
        if (resource && sendHome == 1u && native_hid_class_sizes[4] == 208u) {
            void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
            if (handle) {
                native_hid_static_init();
                native_hid_input_meta_status = OSMetaClass::postModLoad(handle);
                if (!native_hid_input_meta_status) {
                    IOService *device = native_hid_input_allocate();
                    native_hid_input_object = reinterpret_cast<uintptr_t>(device);
                    bool valid = device && device->metaCast("IOHIDDevice") && device->init();
                    native_hid_input_observed(0, valid ? 0 : kIOReturnError);
                    bool attached = valid && device->attach(resource);
                    native_hid_input_observed(1, attached ? 0 : kIOReturnError);
                    bool started = attached && device->start(resource);
                    if (!started) {
                        native_hid_input_observed(7, kIOReturnError);
                        if (attached) device->detach(resource);
                        OSSafeReleaseNULL(device);
                        native_hid_input_object = 0;
                    } else {
                        thread_t guard = nullptr;
                        if (kernel_thread_start(digitizerPairGuard, device, &guard) == KERN_SUCCESS) thread_deallocate(guard);
                    }
                    printf("[TB321FU-HID] started=%d meta=%d load=%d/%d res=%u sz=%u\n",
                           started ? 1 : 0, native_hid_input_meta_status,
                           native_hid_load_status, native_hid_matching_load_status,
                           native_hid_resource_found, native_hid_class_sizes[4]);
                }
            }
        } else {
            printf("[TB321FU-HID] skipped: res=%u home=%u sz=%u load=%d/%d\n",
                   native_hid_resource_found, sendHome, native_hid_class_sizes[4],
                   native_hid_load_status, native_hid_matching_load_status);
        }
        OSSafeReleaseNULL(resource);
        OSSafeReleaseNULL(match);
    }
    native_hid_stage = 3;
    tb321fu_ramoops_flush();
}
}
