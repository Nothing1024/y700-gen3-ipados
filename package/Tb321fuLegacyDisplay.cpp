// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU GopFramebuffer (NativeLegacyDisplay + NativeGOPPresenter) minimal lifecycle & telemetry hooks.
// Publishes the UEFI GOP framebuffer (0xD5100000, 1600x2560 BGRA32) as /arm-io/gop-display for iPadOS 17.7.11.
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOLib.h>
#include <IOKit/IOUserClient.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSerialize.h>
#include <libkern/c++/OSData.h>
#include <kern/task.h>
#include <kern/thread.h>
#include <sys/proc.h>
#include <pexpert/pexpert.h>
#include <mach/kmod.h>
#include "Tb321fuScanAudit.h"
#include "Tb321fuRefreshObservation.h"
extern "C" tb_scan::Audit tb321fu_direct_audit;
#include <machine/machine_routines.h>

extern "C" kmod_info_t g_kernel_kmod_info;
extern "C" void native_legacy_display_static_init(void) __asm__("__GLOBAL__sub_I_NativeLegacyDisplay.cpp");
extern "C" IOService *native_legacy_display_allocate(void);
extern "C" void native_gop_presenter_static_init(void) __asm__("__GLOBAL__sub_I_NativeGOPPresenter.cpp");
extern "C" IOService *native_gop_presenter_create(void);
extern "C" bool native_gop_gpu_offer(IOService *, void *display, IOMemoryDescriptor *, uint64_t stride, uint32_t width, uint32_t height, uint32_t format);
extern "C" void native_gop_presenter_set_source(IOService *presenter, IOService *nub);
extern "C" void native_keystore_probe(void);
extern "C" void tb321fu_bl_display(IOService *);
extern "C" void tb321fu_touch_probe(void);
extern "C" void tb321fu_buttons_probe(void);
extern "C" void native_hid_input_probe(void);
extern "C" kern_return_t OSKextLoadKextWithIdentifier(const char *);

static IOService *pendingLegacyDisplay;
static IOService *activeGOPPresenter, *activeGOPNub;
static IOService *gpuHandoffPresenter;
static IOService *activeLegacyDisplay;
static IORegistryEntry *unitScaleChosen;
static bool unitScaleAdded, unitRotationAdded;

static void finishUnitScalePolicy(bool keep) {
    if (unitScaleChosen && !keep) {
        if (unitScaleAdded) unitScaleChosen->removeProperty("display-scale");
        if (unitRotationAdded) unitScaleChosen->removeProperty("display-rotation");
    }
    OSSafeReleaseNULL(unitScaleChosen);
    unitScaleAdded = false;
    unitRotationAdded = false;
}

static bool publishOrMatchWord(IORegistryEntry *entry, const char *key, uint32_t value, bool &added) {
    OSObject *previous = entry->getProperty(key);
    if (previous) {
        OSData *data = OSDynamicCast(OSData, previous);
        uint32_t word = 0;
        if (!data || data->getLength() != sizeof(word)) return false;
        memcpy(&word, data->getBytesNoCopy(), sizeof(word));
        return word == value;
    }
    OSData *data = OSData::withBytes(&value, sizeof(value));
    bool result = data && entry->setProperty(key, data);
    OSSafeReleaseNULL(data);
    added = result;
    return result;
}

extern "C" {
volatile uint32_t native_legacy_stage = 0;
volatile int native_legacy_meta_status = -1;
volatile uint32_t native_legacy_init_result = 0, native_legacy_start_result = 0, native_legacy_probe_match = 0;
volatile uint32_t native_legacy_parent_match = 0, native_legacy_object_size = 0, native_legacy_released = 0;
volatile uint64_t native_legacy_object = 0, native_legacy_nub = 0, native_legacy_workloop = 0;
volatile uint32_t native_legacy_guard_slot = 0;
volatile uint64_t native_legacy_guard_object = 0, native_legacy_guard_caller = 0;
volatile int native_legacy_surface_status = -1;
volatile uint32_t native_legacy_surface_found = 0;
volatile uint64_t native_legacy_video_base = 0, native_legacy_video_bytes = 0;
volatile uint64_t native_legacy_gop_map = 0, native_legacy_gop_virtual = 0, native_legacy_gop_physical = 0, native_legacy_gop_bytes = 0;
volatile uint32_t native_legacy_gop_width = 0, native_legacy_gop_height = 0;
volatile uint32_t native_legacy_registration_calls = 0, native_legacy_properties_length = 0;
volatile uint32_t native_legacy_dt_attached = 0;
volatile int native_legacy_unit_scale_status = -1;
volatile uint32_t native_legacy_unit_scale_calls = 0, native_legacy_chosen_scale = 0, native_legacy_chosen_rotation = 0;
volatile uint32_t native_legacy_pm_stage = 0, native_legacy_pm_calls = 0, native_legacy_pm_callbacks = 0, native_legacy_pm_ordinal = 0;
volatile int native_legacy_pm_status = -1;
volatile uint32_t native_legacy_swap_validation_calls = 0, native_legacy_swap_validation_result = 0, native_legacy_swap_validation_reason = 0;
volatile uint32_t native_legacy_swap_accepted_count = 0, native_legacy_swap_rejected_count = 0;
volatile uint64_t native_legacy_swap_request = 0, native_legacy_swap_surface = 0;
volatile uint32_t native_legacy_transfer_calls = 0;
volatile int native_legacy_transfer_status = -1;
volatile uint64_t native_legacy_transfer_bytes = 0, native_legacy_transfer_request = 0;
volatile uint32_t native_legacy_retirement_calls = 0, native_legacy_retired_generation = 0, native_legacy_presented_generation = 0, native_legacy_retired_frames = 0;
volatile uint64_t native_legacy_retired_current = 0, native_legacy_retired_pending = 0;
volatile uint32_t native_legacy_client_calls = 0, native_legacy_client_type = 0;
volatile int native_legacy_client_pid = 0, native_legacy_client_status = -1;
volatile uint64_t native_legacy_client_task = 0, native_legacy_client_object = 0;
char native_legacy_client_class[64];
volatile uint32_t native_legacy_gpu_fallbacks = 0, native_legacy_gpu_last_status = 0;
volatile uint32_t native_legacy_frame_count = 0;
volatile uint64_t native_legacy_copy_n = 0, native_legacy_copy_last = 0, native_legacy_copy_max = 0, native_legacy_copy_sum = 0;
volatile uint64_t native_legacy_copy_bytes_last = 0, native_legacy_copy_bytes_sum = 0;
static volatile uint64_t vsyncEvents[9];
static unsigned clientOpen[2], attrFixed, attrLocked;
extern unsigned tb321fu_monitor_panel_methods;
static tb_refresh::DisplayClients displayCalls;
unsigned tb321fu_panel_kind(uint64_t,unsigned,const uint64_t *,unsigned);
void tb321fu_panel_method(unsigned,unsigned);
unsigned tb321fu_panel_kind(uint64_t id,unsigned selector,const uint64_t *inputs,unsigned count) {
    return displayCalls.classify(id,selector,inputs,count);
}
void tb321fu_panel_method(unsigned kind,unsigned result) {
    displayCalls.returned(kind,result);
}
static bool timedPanelChecks() {
    unsigned profile=0,seconds=0,hz=0;
    return PE_parse_boot_argn("tb321fu-desktop",&profile,sizeof(profile)) &&
           PE_parse_boot_argn("tb321fu-capture-sec",&seconds,sizeof(seconds)) &&
           PE_parse_boot_argn("vsync",&hz,sizeof(hz)) &&
           tb_refresh::DisplayClients::enabled(profile,seconds,hz);
}
static uint64_t attrValues[4];
static volatile unsigned vsyncHz = 0;
static uint64_t priorTick;
static uint32_t intervals[6], clientSamples,refreshPublished;
static unsigned fastRun=0,longestFastRun=0;

extern "C" volatile int tb321fu_vc_muted;

bool native_legacy_prepare_scanout(void) {
    tb321fu_vc_muted = 1;
    return true;
}

__attribute__((noinline)) void native_legacy_display_checkpoint(void) {
    __asm__ volatile("" ::: "memory");
    if (native_legacy_stage == 10) {
        IOLog("[TB321FU] GopFramebuffer published: stage=10 pa=0x%llx %ux%u bytes=0x%llx dt=%u scale=%u(rc=%d)\n",
              static_cast<unsigned long long>(native_legacy_gop_physical),
              native_legacy_gop_width, native_legacy_gop_height,
              static_cast<unsigned long long>(native_legacy_gop_bytes),
              native_legacy_dt_attached, native_legacy_chosen_scale, native_legacy_unit_scale_status);
        return;
    }
    IOLog("[TB321FU] GopFramebuffer not published: stage=%u meta=%d init=%u surface=%d/%u probe=%u start=%u dt=%u scale=%d\n",
          native_legacy_stage, native_legacy_meta_status, native_legacy_init_result, native_legacy_surface_status,
          native_legacy_surface_found, native_legacy_probe_match, native_legacy_start_result, native_legacy_dt_attached,
          native_legacy_unit_scale_status);
}

void native_legacy_pm_observed(unsigned stage, IOReturn status, unsigned long ordinal) {
    native_legacy_pm_stage = stage;
    native_legacy_pm_status = status;
    native_legacy_pm_ordinal = static_cast<uint32_t>(ordinal);
    native_legacy_pm_calls = native_legacy_pm_calls + 1;
    if (stage == 3) native_legacy_pm_callbacks = native_legacy_pm_callbacks + 1;
}

void native_legacy_surface_rejected(uint64_t width, uint64_t height, uint32_t format, uint32_t planes,
                                    uint64_t stride, uint64_t allocation, uint64_t bytes) {
    (void)width; (void)height; (void)format; (void)planes; (void)stride; (void)allocation; (void)bytes;
}

void native_legacy_frame_observed(unsigned kind, uint64_t count, uint64_t minx, uint64_t miny, uint64_t maxx, uint64_t maxy) {
    uint32_t n = native_legacy_frame_count;
    native_legacy_frame_count = n + 1;
    if (n < 16) {
        printf("[TB321FU-FB] frame %u kind %u: %llu lit pixels in (%llu,%llu)-(%llu,%llu)\n",
               n, kind, static_cast<unsigned long long>(count),
               static_cast<unsigned long long>(minx), static_cast<unsigned long long>(miny),
               static_cast<unsigned long long>(maxx), static_cast<unsigned long long>(maxy));
    }
}

void native_legacy_frame_colors_observed(const uint32_t *colors, const uint64_t *counts, uint64_t other) {
    (void)colors; (void)counts; (void)other;
}

void native_legacy_swap_stage(unsigned stage) {
    (void)stage;
}

void native_legacy_vsync_observed(unsigned event, unsigned hz) {
    if (event < 9) __atomic_add_fetch(&vsyncEvents[event],1ull,__ATOMIC_RELAXED);
    if (event < 6) __atomic_store_n(&vsyncHz,hz,__ATOMIC_RELAXED);
}

void tb321fu_vsync_range(const uint64_t *words, bool fixed, bool locked) {
    if(fixed)__atomic_add_fetch(&attrFixed,1u,__ATOMIC_RELAXED);
    if(locked)__atomic_add_fetch(&attrLocked,1u,__ATOMIC_RELAXED);
    for(unsigned i=0;i<4;++i)__atomic_store_n(&attrValues[i],words[i],__ATOMIC_RELAXED);
}

extern volatile uint32_t native_legacy_direct[14], native_legacy_surfaces[14];

extern volatile uint32_t native_legacy_scan_return[3];
extern volatile uint64_t native_legacy_swap_timeouts;
void tb321fu_display_stats(void) {
    if(timedPanelChecks()) {
        using D=tb_refresh::DisplayClients;
        auto snapshot=displayCalls.read();
        auto a=snapshot.types[D::Wait], b=snapshot.all;
        printf("[TB321FU-VSYNC-CALLS] tracked=%u repeated=%u missed=%u s6=%u/%u/%x s72=%u/%u/%x\n",
               __atomic_load_n(&displayCalls.tracked,__ATOMIC_RELAXED),
               __atomic_load_n(&displayCalls.repeated,__ATOMIC_RELAXED),
               __atomic_load_n(&displayCalls.missing,__ATOMIC_RELAXED),
               a.ok,a.failed,a.failed?a.lastError:0,b.ok,b.failed,b.failed?b.lastError:0);
        const auto *k=snapshot.types;
#define TB_PANEL_TRIPLE(v) k[D::v].ok,k[D::v].failed,k[D::v].failed?k[D::v].lastError:0
        printf("[TB321FU-VSYNC-KINDS] on5=%u/%u/%x off5=%u/%u/%x on3=%u/%u/%x off3=%u/%u/%x other=%u/%u/%x unknown=%u/%u/%x s73=%u/%u/%x\n",
               TB_PANEL_TRIPLE(VsyncOn),TB_PANEL_TRIPLE(VsyncOff),
               TB_PANEL_TRIPLE(FrameOn),TB_PANEL_TRIPLE(FrameOff),
               TB_PANEL_TRIPLE(Other),TB_PANEL_TRIPLE(Unknown),TB_PANEL_TRIPLE(FrameChange));
#undef TB_PANEL_TRIPLE
    }
    uint64_t total[9],range[4];
    for (unsigned k=0;k<9;++k) total[k]=__atomic_load_n(&vsyncEvents[k],__ATOMIC_RELAXED);
    for (unsigned k=0;k<4;++k) range[k]=__atomic_load_n(&attrValues[k],__ATOMIC_RELAXED);
    printf("[TB321FU-VSYNC] hz=%u timer=%llu attrs=%llu armed=%llu sent=%llu idle=%llu late=%llu surfaces=%u checks=%u size=%u segments=%u\n",
           __atomic_load_n(&vsyncHz,__ATOMIC_RELAXED), total[4],total[5],total[0],total[1],total[2],total[3],
           native_legacy_surfaces[0],native_legacy_surfaces[1],native_legacy_surfaces[2],native_legacy_surfaces[3]);
    printf("[TB321FU-VSYNC-PATH] no_timer=%llu already=%llu empty=%llu opened=%u failed=%u fixed=%u locked=%u min=%llu/%llu max=%llu/%llu\n",
           total[6],total[7],total[8],__atomic_load_n(&clientOpen[0],__ATOMIC_RELAXED),
           __atomic_load_n(&clientOpen[1],__ATOMIC_RELAXED),__atomic_load_n(&attrFixed,__ATOMIC_RELAXED),
           __atomic_load_n(&attrLocked,__ATOMIC_RELAXED),range[0],range[1],range[2],range[3]);
    printf("[TB321FU-CADENCE] published=%u subscribers=%u dt_us_lt6000=%u lt11000=%u lt14500=%u lt19500=%u lt50000=%u rest=%u best_6_11ms=%u\n",
           refreshPublished,clientSamples,intervals[0],intervals[1],intervals[2],intervals[3],
           intervals[4],intervals[5],longestFastRun);
    printf("[TB321FU-SCAN-RET] checked=%u returned=%u overlap=%u timeouts=%llu\n",
           native_legacy_scan_return[0],native_legacy_scan_return[1],
           native_legacy_scan_return[2],native_legacy_swap_timeouts);
    auto v=native_legacy_direct;
    const auto &a=tb321fu_direct_audit;
    if(a.active)printf("[TB321FU-SCAN-AUDIT] starts=%u replaced=%u repeats=%u blanks=%u held=%u errors=%u balanced=%u snapshot=%u bad=%u released=%u\n",
        a.starts,a.replacements,a.repeats,a.blanks,a.lastAddress?1u:0u,a.errors,
        a.balanced(v[0],native_legacy_scan_return[1])?1u:0u,a.snapshotRows,a.snapshotFaults,a.released);
    printf("[TB321FU-DIRECT] flips=%u mapped=%u bad=%u slow=%u max_us=%u copied=%u restore=%u waits=%u long=%u\n",
           v[0],v[1],v[2],v[3],v[4],v[7],v[8],v[9],v[12]);
}

void native_legacy_swap_validation_observed(bool accepted, unsigned reason, const void *request, const void *surface) {
    if (accepted) native_legacy_swap_accepted_count = native_legacy_swap_accepted_count + 1;
    else native_legacy_swap_rejected_count = native_legacy_swap_rejected_count + 1;
    native_legacy_swap_validation_calls = native_legacy_swap_validation_calls + 1;
    native_legacy_swap_validation_result = accepted ? 1U : 0U;
    native_legacy_swap_validation_reason = reason;
    native_legacy_swap_request = reinterpret_cast<uintptr_t>(request);
    native_legacy_swap_surface = reinterpret_cast<uintptr_t>(surface);
}

void native_legacy_copy_timing_observed(uint64_t ticks, uint64_t bytes) {
    native_legacy_copy_bytes_last = bytes;
    native_legacy_copy_bytes_sum = native_legacy_copy_bytes_sum + bytes;
    native_legacy_copy_n = native_legacy_copy_n + 1;
    native_legacy_copy_last = ticks;
    native_legacy_copy_sum = native_legacy_copy_sum + ticks;
    if (ticks > native_legacy_copy_max) native_legacy_copy_max = ticks;
}

void native_legacy_transfer_observed(IOReturn status, const void *request, uint64_t bytes) {
    native_legacy_transfer_calls = native_legacy_transfer_calls + 1;
    native_legacy_transfer_status = status;
    native_legacy_transfer_request = reinterpret_cast<uintptr_t>(request);
    native_legacy_transfer_bytes = bytes;
}

bool native_legacy_gpu_offer(void *display, IOMemoryDescriptor *memory, uint64_t stride,
                             uint32_t width, uint32_t height, uint32_t format) {
    return gpuHandoffPresenter && native_gop_gpu_offer(gpuHandoffPresenter, display, memory, stride, width, height, format);
}

void native_legacy_gpu_fallback_observed(int status) {
    native_legacy_gpu_last_status = static_cast<uint32_t>(status);
    native_legacy_gpu_fallbacks = native_legacy_gpu_fallbacks + 1;
}

void native_legacy_retirement_observed(IOService *display) {
    const unsigned char *bytes = reinterpret_cast<const unsigned char *>(display);
    uint64_t current = 0, pending = 0;
    uint32_t completed = 0, presented = 0, frames = 0;
    memcpy(&current, bytes + 5472, 8);
    memcpy(&pending, bytes + 5480, 8);
    memcpy(&completed, bytes + 5820, 4);
    memcpy(&presented, bytes + 5824, 4);
    memcpy(&frames, bytes + 252, 4);
    // The 21H461 family's original vsync sender loads the queue head at 0x15d8.
    uintptr_t clients=0;
    memcpy(&clients,bytes+0x15d8,sizeof(clients));
    if(clients) ++clientSamples;
    if(frames != native_legacy_retired_frames) {
        uint64_t now=0;
        __asm__ volatile("isb\n\tmrs %0,cntpct_el0":"=r"(now)::"memory");
        if (priorTick && now>priorTick) {
            uint64_t us=(now-priorTick)*10/192;
            unsigned bucket=us<6000?0:us<11000?1:us<14500?2:us<19500?3:us<50000?4:5;
            ++intervals[bucket];
            fastRun=bucket==1?fastRun+1:0;
            if(fastRun>longestFastRun)longestFastRun=fastRun;
        }
        priorTick=now;
    }
    native_legacy_retired_current = current;
    native_legacy_retired_pending = pending;
    native_legacy_retired_generation = completed;
    native_legacy_presented_generation = presented;
    native_legacy_retired_frames = frames;
    native_legacy_retirement_calls = native_legacy_retirement_calls + 1;
}

void native_legacy_registration_observed(IOService *display) {
    if(display && display->getProperty("IOMFBDisplayRefresh"))++refreshPublished;
    native_legacy_registration_calls = native_legacy_registration_calls + 1;
}

void native_legacy_client_enter(task_t task, uint32_t type) {
    native_legacy_client_calls = native_legacy_client_calls + 1;
    native_legacy_client_task = reinterpret_cast<uintptr_t>(task);
    native_legacy_client_type = type;
    native_legacy_client_pid = task ? proc_pid(static_cast<proc_t>(get_bsdtask_info(task))) : 0;
}

void native_legacy_client_observed(IOReturn status, IOUserClient *client) {
    if(status==kIOReturnSuccess && client && timedPanelChecks()) {
        displayCalls.opened(client->getRegistryEntryID());
        __atomic_store_n(&tb321fu_monitor_panel_methods,1u,__ATOMIC_RELEASE);
    }
    __atomic_add_fetch(&clientOpen[status==kIOReturnSuccess && client?0:1],1u,__ATOMIC_RELAXED);
    native_legacy_client_status = status;
    native_legacy_client_object = reinterpret_cast<uintptr_t>(client);
    if (client) strlcpy(native_legacy_client_class, client->getMetaClass()->getClassName(), sizeof(native_legacy_client_class));
}

bool native_legacy_gop_mapping_observed(IOService *object, IOMemoryMap *mapping, uint32_t width, uint32_t height) {
    if (reinterpret_cast<uintptr_t>(object) != native_legacy_object) {
        panic("NativeLegacyDisplay: wrong mapping owner");
    }
    native_legacy_gop_map = reinterpret_cast<uintptr_t>(mapping);
    native_legacy_gop_virtual = mapping->getVirtualAddress();
    native_legacy_gop_physical = mapping->getPhysicalAddress();
    native_legacy_gop_bytes = mapping->getLength();
    native_legacy_gop_width = width;
    native_legacy_gop_height = height;

    unsigned enabled = 0;
    PE_parse_boot_argn("offline-legacy-unit-scale", &enabled, sizeof(enabled));
    if (!enabled) return true;
    native_legacy_unit_scale_calls = native_legacy_unit_scale_calls + 1;
    native_legacy_unit_scale_status = 1;
    unsigned phase = 0;
    PE_parse_boot_argn("offline-legacy-phase", &phase, sizeof(phase));
    PE_Video video = {};
    if (enabled < 1 || enabled > 3 || phase != 4 || unitScaleChosen || PE_current_console(&video) ||
        video.v_width != width || video.v_height != height || video.v_rotate ||
        mapping->getPhysicalAddress() != video.v_baseAddr) {
        return false;
    }
    unitScaleChosen = IORegistryEntry::fromPath("/chosen", gIODTPlane);
    if (!unitScaleChosen || !publishOrMatchWord(unitScaleChosen, "display-scale", enabled, unitScaleAdded) ||
        !publishOrMatchWord(unitScaleChosen, "display-rotation", video.v_rotate, unitRotationAdded)) {
        finishUnitScalePolicy(false);
        return false;
    }
    OSData *scale = OSDynamicCast(OSData, unitScaleChosen->getProperty("display-scale"));
    OSData *rotation = OSDynamicCast(OSData, unitScaleChosen->getProperty("display-rotation"));
    uint32_t actualScale = 0, actualRotation = 0;
    if (!scale || !rotation || scale->getLength() != 4 || rotation->getLength() != 4) {
        finishUnitScalePolicy(false);
        return false;
    }
    memcpy(&actualScale, scale->getBytesNoCopy(), 4);
    memcpy(&actualRotation, rotation->getBytesNoCopy(), 4);
    native_legacy_chosen_scale = actualScale;
    native_legacy_chosen_rotation = actualRotation;
    native_legacy_unit_scale_status = (actualScale == enabled && actualRotation == video.v_rotate) ? 0 : 2;
    if (native_legacy_unit_scale_status) {
        finishUnitScalePolicy(false);
        return false;
    }
    return true;
}

__attribute__((noreturn, noinline)) void native_legacy_backend_guard(unsigned slot, void *object, void *caller) {
    native_legacy_guard_slot = slot;
    native_legacy_guard_object = reinterpret_cast<uintptr_t>(object);
    native_legacy_guard_caller = reinterpret_cast<uintptr_t>(caller);
    panic("NativeLegacyDisplay: leaf=%u caller=%llx stage=%u PM=%u swap=%u/%u copy=%08x bytes=%llu retire=%u",
          slot, static_cast<unsigned long long>(reinterpret_cast<uintptr_t>(caller)),
          native_legacy_stage, native_legacy_pm_stage,
          native_legacy_swap_validation_result, native_legacy_swap_validation_reason,
          static_cast<unsigned>(native_legacy_transfer_status),
          static_cast<unsigned long long>(native_legacy_transfer_bytes),
          native_legacy_retirement_calls);
}

void native_legacy_display_probe(void) {
    if (native_legacy_stage) return;
    native_legacy_stage = 1;
    void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if (!handle) { native_legacy_display_checkpoint(); return; }
    native_legacy_display_static_init();
    native_gop_presenter_static_init();
    native_legacy_meta_status = OSMetaClass::postModLoad(handle);
    if (native_legacy_meta_status) { native_legacy_display_checkpoint(); return; }

    PE_Video video = {};
    native_legacy_stage = 2;
    if (PE_current_console(&video) || !video.v_baseAddr || !video.v_width || !video.v_height ||
        video.v_depth != 32 || video.v_rotate || video.v_width > 16384 || video.v_height > 16384 ||
        video.v_rowBytes < video.v_width * 4 || video.v_rowBytes > UINT64_MAX / video.v_height) {
        native_legacy_display_checkpoint();
        return;
    }

    IOService *display = native_legacy_display_allocate();
    native_legacy_object = reinterpret_cast<uintptr_t>(display);
    if (!display) { native_legacy_display_checkpoint(); return; }
    native_legacy_object_size = display->getMetaClass()->getClassSize();
    native_legacy_parent_match = (display->metaCast("IOMobileFramebufferLegacy") &&
                                  display->metaCast("IOMobileFramebuffer") &&
                                  display->metaCast("IOService")) ? 1U : 0U;
    native_legacy_stage = 3;
    native_legacy_init_result = display->init() ? 1U : 0U;

    unsigned phase = 1;
    PE_parse_boot_argn("offline-legacy-phase", &phase, sizeof(phase));
    if (native_legacy_init_result && (phase == 2 || phase == 3 || phase == 4)) {
        pendingLegacyDisplay = display;
        return;
    }
    native_legacy_stage = 7;
    display->release();
    native_legacy_released = 1;
    native_legacy_stage = 8;
    native_legacy_display_checkpoint();
}

void native_legacy_display_late_probe(void) {
    native_keystore_probe();
    tb321fu_touch_probe();
    tb321fu_buttons_probe();
    native_hid_input_probe();

    IOService *display = pendingLegacyDisplay;
    if (!display) { native_legacy_display_checkpoint(); return; }
    pendingLegacyDisplay = nullptr;

    native_legacy_surface_status = OSKextLoadKextWithIdentifier("com.apple.iokit.IOSurface");
    OSDictionary *matching = OSDictionary::withCapacity(1);
    {
        const OSObject *names[] = { OSString::withCString("IOCoreSurfaceRoot"), OSString::withCString("IOSurfaceRoot") };
        OSArray *list = (names[0] && names[1]) ? OSArray::withObjects(names, 2) : nullptr;
        if (!matching || !list || !matching->setObject(gIONameMatchKey, list)) OSSafeReleaseNULL(matching);
        OSSafeReleaseNULL(list);
        for (const OSObject *name : names) if (name) name->release();
    }
    IOService *surface = matching ? IOService::waitForMatchingService(matching, 5000000000ULL) : nullptr;
    native_legacy_surface_found = (surface != nullptr) ? 1U : 0U;
    OSSafeReleaseNULL(surface);
    OSSafeReleaseNULL(matching);

    PE_Video video = {};
    if (!native_legacy_surface_status && native_legacy_surface_found && !PE_current_console(&video) &&
        video.v_baseAddr && video.v_width && video.v_height && video.v_depth == 32 &&
        !video.v_rotate && video.v_width <= 16384 && video.v_height <= 16384 &&
        video.v_rowBytes >= video.v_width * 4 && video.v_rowBytes <= UINT64_MAX / video.v_height) {
        native_legacy_video_base = video.v_baseAddr;
        native_legacy_video_bytes = video.v_rowBytes * video.v_height;
        native_legacy_stage = 4;

        IOService *nub = new IOService;
        native_legacy_nub = reinterpret_cast<uintptr_t>(nub);
        bool nubAttached = false, nubStarted = false, attached = false, started = false;
        IORegistryEntry *displayTreeParent = nullptr;
        bool dtAttached = false;
        IOService *parent = IOService::getResourceService();
        IODeviceMemory *memory = IODeviceMemory::withRange(video.v_baseAddr, video.v_rowBytes * video.v_height);
        OSArray *ranges = OSArray::withCapacity(1);

        if (nub && memory && ranges && parent && nub->init()) {
            ranges->setObject(memory);
            nub->setDeviceMemory(ranges);
            nub->setName("NativeGOPFramebuffer");
            nubAttached = nub->attach(parent);
            if (nubAttached) nubStarted = nub->start(parent);
            if (nubStarted) {
                unsigned phase = 0;
                PE_parse_boot_argn("offline-legacy-phase", &phase, sizeof(phase));
                if (phase == 4) {
                    displayTreeParent = IORegistryEntry::fromPath("/arm-io", gIODTPlane);
                    const char type[] = "display-subsystem";
                    OSData *data = OSData::withBytes(type, sizeof(type));
                    if (displayTreeParent && data && nub->setProperty("device_type", data)) {
                        nub->setName("gop-display", gIODTPlane);
                        dtAttached = nub->attachToParent(displayTreeParent, gIODTPlane);
                    }
                    OSSafeReleaseNULL(data);
                    native_legacy_dt_attached = dtAttached ? 1U : 0U;
                }
                if (phase == 3) {
                    IOService *presenter = native_gop_presenter_create();
                    bool presenterAttached = false;
                    if (presenter && presenter->init() && (presenterAttached = presenter->attach(nub)) && presenter->start(nub)) {
                        activeGOPPresenter = presenter;
                        activeGOPNub = nub;
                        nub = nullptr;
                        nubAttached = false;
                        nubStarted = false;
                    } else {
                        if (presenterAttached) presenter->detach(nub);
                        OSSafeReleaseNULL(presenter);
                    }
                } else {
                    SInt32 score = 0;
                    native_legacy_probe_match = ((phase != 4 || dtAttached) && display->probe(nub, &score) == display) ? 1U : 0U;
                    if (native_legacy_probe_match) attached = display->attach(nub);
                    if (attached) {
                        native_legacy_stage = 5;
                        started = display->start(nub);
                        native_legacy_start_result = started ? 1U : 0U;
                    }
                    if (started && phase == 4) {
                        activeLegacyDisplay = display;
                        tb321fu_bl_display(display);
                        activeGOPNub = nub;
                        native_legacy_stage = 10;
                        finishUnitScalePolicy(true);
                        OSSafeReleaseNULL(displayTreeParent);
                        native_legacy_display_checkpoint();
                        return;
                    }
                }
            }
        }
        native_legacy_stage = 6;
        finishUnitScalePolicy(false);
        if (started) display->stop(nub);
        if (attached) display->detach(nub);
        if (dtAttached) nub->detachFromParent(displayTreeParent, gIODTPlane);
        if (nubStarted) nub->stop(parent);
        if (nubAttached) nub->detach(parent);
        OSSafeReleaseNULL(ranges);
        OSSafeReleaseNULL(memory);
        OSSafeReleaseNULL(nub);
        OSSafeReleaseNULL(displayTreeParent);
    }
    native_legacy_stage = 7;
    display->release();
    native_legacy_released = 1;
    native_legacy_stage = 8;
    native_legacy_display_checkpoint();
}
}
