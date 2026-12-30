// SPDX-License-Identifier: BSD-2-Clause-Patent
// TB321FU kernel-to-userspace live telemetry & control sysctl interface:
//   - kern.tb321fu.telemetry_json (read-only JSON snapshot of all board subsystems)
//   - kern.tb321fu.perf           (read-only human/JSON-embeddable report of CPU DVFS, TSENS, mTPL, RPMh, Iris, WiFi, BT, Audio, Battery)
//   - kern.tb321fu.control        (write string: "autoreset=0", "autoreset=<N>", "ramoops_flush", "warm_reset")
#include <stdint.h>
#include <string.h>
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/sysctl.h>
#include <libkern/libkern.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#if defined(TB321FU_IPADOS27) && TB321FU_IPADOS27
#include <pexpert/pexpert.h>
#include "Tb321fuLoad27.h"
#endif

extern "C" {
extern unsigned int processor_avail_count;
extern volatile uint32_t tb321fu_pac_probe_seen_mask;
extern volatile uint32_t tb321fu_autoreset_deadline_sec;
extern volatile uint32_t tb321fu_autoreset_elapsed_sec;
extern volatile uint32_t tb321fu_wdt_pings;
void tb321fu_set_autoreset_deadline(uint32_t seconds);
void tb321fu_ramoops_flush(void);
void tb321fu_warm_reset(void);

// CPU DVFS, TSENS Thermal, mTPL, RPMh, Iris33, Wi-Fi, BT, ADSP, Audio, Battery
void tb321fu_thermal_start(void);
void tb321fu_cpufreq_start(void);
unsigned tb321fu_cpufreq_report(char *out, size_t size);
unsigned tb321fu_thermal_report(char *out, size_t size);
extern volatile uint32_t tb321fu_lpm_enabled;
extern volatile uint32_t tb321fu_cpu_speed_limit_pct;
extern volatile uint32_t tb321fu_thermal_crit_active;
unsigned opd2404_rpmh_report(char *out, size_t size);
unsigned tb321fu_dpu_power_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_iris33_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_wifi_power_report(char *out, size_t size) __attribute__((weak_import));
unsigned opd2404_wifi_sysctl_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_bluetooth_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_adsp_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_sensors_report(char *out, size_t size) __attribute__((weak_import));
int32_t tb321fu_sensors_get_lux_mlux(void) __attribute__((weak_import));
unsigned tb321fu_audio_report(char *out, size_t size) __attribute__((weak_import));
unsigned tb321fu_battery_perf_report(char *out, size_t size) __attribute__((weak_import));
int tb321fu_battery_set_charge_limit(uint32_t pct) __attribute__((weak_import));
uint32_t tb321fu_battery_get_charge_limit(void) __attribute__((weak_import));
void tb321fu_rtc_init(void) __attribute__((weak_import));
void tb321fu_rtc_set_offset(int64_t offsetSec) __attribute__((weak_import));
int64_t tb321fu_rtc_get_offset(void) __attribute__((weak_import));
uint32_t tb321fu_rtc_get_seconds(void) __attribute__((weak_import));
unsigned tb321fu_rtc_perf_report(char *out, size_t size) __attribute__((weak_import));
void tb321fu_power_idle_init(void) __attribute__((weak_import));
int tb321fu_display_set_sleep(bool asleep) __attribute__((weak_import));
unsigned tb321fu_power_idle_report(char *out, size_t size) __attribute__((weak_import));
void tb321fu_dualc_init(void) __attribute__((weak_import));
int tb321fu_dualc_event(uint32_t port, uint32_t role) __attribute__((weak_import));
unsigned tb321fu_dualc_report(char *out, size_t size) __attribute__((weak_import));
void tb321fu_dp_init(void) __attribute__((weak_import));
unsigned tb321fu_dp_report(char *out, size_t size) __attribute__((weak_import));
void tb321fu_dpu_pcc_init(void) __attribute__((weak_import));
int tb321fu_dpu_pcc_set_warmth(uint32_t pct) __attribute__((weak_import));
uint32_t tb321fu_dpu_pcc_get_warmth(void) __attribute__((weak_import));
unsigned tb321fu_dpu_pcc_report(char *out, size_t size) __attribute__((weak_import));
void tb321fu_cam_probe_init(void) __attribute__((weak_import));
unsigned tb321fu_cam_report(char *out, size_t size) __attribute__((weak_import));
typedef unsigned (*tb321fu_perf_reporter_t)(char *out, size_t size);
void tb321fu_register_perf_reporter(tb321fu_perf_reporter_t fn);

// Display / Framebuffer
extern volatile uint32_t native_legacy_stage __attribute__((weak_import));
extern volatile uint32_t native_legacy_frame_count __attribute__((weak_import));
extern volatile uint32_t native_legacy_swap_accepted_count __attribute__((weak_import));
extern volatile uint32_t native_legacy_swap_rejected_count __attribute__((weak_import));
extern volatile uint32_t native_legacy_rej_reason __attribute__((weak_import));
extern volatile uint32_t native_legacy_rej_state[3] __attribute__((weak_import));
extern volatile uint32_t native_legacy_rej_options[3] __attribute__((weak_import));
extern volatile uint32_t native_legacy_rej_size[2] __attribute__((weak_import));
extern volatile uint32_t native_legacy_rej_rects[2][4] __attribute__((weak_import));
extern volatile uint64_t native_legacy_rej_surface[7] __attribute__((weak_import));
extern volatile uint32_t native_legacy_transfer_calls __attribute__((weak_import));

// Backlight
extern volatile int32_t tb321fu_bl_stage_live __attribute__((weak_import));
extern volatile uint32_t tb321fu_bl_shown_live __attribute__((weak_import));
extern volatile uint32_t tb321fu_bl_writes_live __attribute__((weak_import));

// Touch & Buttons & HID
extern volatile uint32_t native_touch_stage_done __attribute__((weak_import));
extern volatile int native_touch_error __attribute__((weak_import));
extern volatile uint32_t native_touch_frames __attribute__((weak_import));
extern volatile uint32_t native_touch_hid_reports __attribute__((weak_import));
extern volatile uint32_t native_touch_irq_stats[4] __attribute__((weak_import));
extern volatile int32_t native_buttons_stats[10] __attribute__((weak_import));
extern volatile uint32_t native_hid_stage __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_ready __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_downs __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_ups __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_scrolls __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_rclicks __attribute__((weak_import));
extern volatile uint32_t tb321fu_ptr_errors __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_ready __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_uuid_on_svc __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_reports __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_downs __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_ups __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_cancels __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_max_fingers __attribute__((weak_import));
extern volatile uint32_t tb321fu_screen_errors __attribute__((weak_import));
extern volatile uint32_t tb321fu_touch_mode __attribute__((weak_import));
extern volatile uint32_t tb321fu_touch_rot __attribute__((weak_import));
extern void tb321fu_touch_set_mode(uint32_t mode) __attribute__((weak_import));
extern void tb321fu_touch_set_rot(uint32_t deg) __attribute__((weak_import));
extern bool tb321fu_touch_pop_action(uint32_t *seq, uint8_t *action, int16_t *arg) __attribute__((weak_import));
extern unsigned tb321fu_touch_gesture_report(char *out, size_t cap) __attribute__((weak_import));

// Adreno 750v2 GPU & Metal
extern volatile uint32_t tb321fu_gpu_stage __attribute__((weak_import));
extern volatile uint32_t tb321fu_gpu_prereq_mask __attribute__((weak_import));
uint32_t native_adreno_publish_stats(uint32_t *closed) __attribute__((weak_import));
bool native_adreno_fences(uint32_t *submitted, uint32_t *retired) __attribute__((weak_import));

// Addon & Boot Shims
extern volatile int native_gpu_addon_files __attribute__((weak_import));
extern volatile int native_gpu_addon_written __attribute__((weak_import));
extern volatile int native_gpu_addon_same __attribute__((weak_import));
extern volatile int native_gpu_addon_failed __attribute__((weak_import));
extern volatile int native_gpu_addon_stage __attribute__((weak_import));
extern volatile int native_gpu_addon_status __attribute__((weak_import));
extern volatile int native_gpu_bundle_protected __attribute__((weak_import));
extern volatile int native_gpu_bundle_system_view __attribute__((weak_import));
extern volatile int native_owner_boot_shim_stage __attribute__((weak_import));
extern volatile int native_owner_boot_shim_status __attribute__((weak_import));
extern volatile int native_owner_library_apple_stage __attribute__((weak_import));
extern volatile int native_owner_library_apple_status __attribute__((weak_import));

// ShengEthernet & USB
extern volatile int sheng_ethernet_state __attribute__((weak_import));
extern volatile int32_t tb321fu_usb27_stage __attribute__((weak_import));
extern volatile uint32_t tb321fu_usb27_irqs __attribute__((weak_import));
extern volatile uint32_t tb321fu_usb27_power_ons __attribute__((weak_import));
extern volatile uint32_t tb321fu_usb27_resets __attribute__((weak_import));
extern volatile uint32_t tb321fu_usb27_maps __attribute__((weak_import));
extern volatile uint32_t native_ufs_dpu_state __attribute__((weak_import));
extern volatile uint32_t native_legacy_formats[10] __attribute__((weak_import));
extern volatile uint32_t native_legacy_direct[14] __attribute__((weak_import));
extern void native_legacy_dpu_irq_stats(uint32_t out[8]) __attribute__((weak_import));
extern void native_legacy_direct_snapshot(void) __attribute__((weak_import));
}

namespace {

#ifndef TB321FU_BUILD_ID
#define TB321FU_BUILD_ID "unknown"
#endif

static char gLastControl[64] = "init";
static const char kTb321fuBuildId[] = TB321FU_BUILD_ID;

__attribute__((noinline))
static uint32_t opt_u32(const volatile uint32_t *p) { return p ? *p : 0u; }
__attribute__((noinline))
static int opt_int(const volatile int *p) { return p ? *p : -999; }

static int
sysctl_tb321fu_telemetry SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	static char buf[2048];
	uint32_t gpuClosed = 0, gpuOpened = &native_adreno_publish_stats ? native_adreno_publish_stats(&gpuClosed) : 0;
	uint32_t fSub = 0, fRet = 0;
	if (&native_adreno_fences) {
		(void)native_adreno_fences(&fSub, &fRet);
	}
	// Finish all volatile and atomic reads before the first snprintf.
	// An out-of-line formatter keeps this local snapshot in 32-bit slots
	// and keeps the variadic calls in a separate stack frame.
	const struct Snapshot {
		uint32_t avail, mask, pings, deadline, elapsed;
		uint32_t displayStage, displayFrames, transfers, accepted, rejected;
		int32_t blStage;
		uint32_t shown, writes;
		int32_t lux;
		uint32_t touchStage;
		int touchError;
		uint32_t touchFrames, touchReports, touchIrqs;
		uint32_t screenReady, screenUUID, screenReports, screenDowns, screenUps, screenCancels, screenMax, screenErrors;
		uint32_t ptrReady, ptrDowns, ptrUps, ptrScrolls, ptrClicks, ptrErrors;
		int32_t buttonStage, buttonIrqs, buttonReports;
		uint32_t hidStage, gpuStage, gpuMask, opened, closed, submitted, retired;
		int files, written, same, failed, addonStage, addonStatus, protectedBundle, systemView;
		int shimStage, shimStatus, libraryStage, libraryStatus, ethernet;
		int32_t usbStage;
		uint32_t usbIrqs, powerOns, resets, maps;
	} s = {
	    processor_avail_count,
	    __atomic_load_n(&tb321fu_pac_probe_seen_mask, __ATOMIC_ACQUIRE),
	    __atomic_load_n(&tb321fu_wdt_pings, __ATOMIC_RELAXED),
	    __atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE),
	    __atomic_load_n(&tb321fu_autoreset_elapsed_sec, __ATOMIC_ACQUIRE),
	    opt_u32(&native_legacy_stage),
	    opt_u32(&native_legacy_frame_count),
	    opt_u32(&native_legacy_transfer_calls),
	    opt_u32(&native_legacy_swap_accepted_count),
	    opt_u32(&native_legacy_swap_rejected_count),
	    opt_int(&tb321fu_bl_stage_live),
	    opt_u32(&tb321fu_bl_shown_live),
	    opt_u32(&tb321fu_bl_writes_live),
	    (&tb321fu_sensors_get_lux_mlux) ? tb321fu_sensors_get_lux_mlux() : -1,
	    opt_u32(&native_touch_stage_done),
	    opt_int(&native_touch_error),
	    opt_u32(&native_touch_frames),
	    opt_u32(&native_touch_hid_reports),
	    &native_touch_irq_stats[0] ? native_touch_irq_stats[1] : 0u,
	    opt_u32(&tb321fu_screen_ready),
	    opt_u32(&tb321fu_screen_uuid_on_svc),
	    opt_u32(&tb321fu_screen_reports),
	    opt_u32(&tb321fu_screen_downs),
	    opt_u32(&tb321fu_screen_ups),
	    opt_u32(&tb321fu_screen_cancels),
	    opt_u32(&tb321fu_screen_max_fingers),
	    opt_u32(&tb321fu_screen_errors),
	    opt_u32(&tb321fu_ptr_ready),
	    opt_u32(&tb321fu_ptr_downs),
	    opt_u32(&tb321fu_ptr_ups),
	    opt_u32(&tb321fu_ptr_scrolls),
	    opt_u32(&tb321fu_ptr_rclicks),
	    opt_u32(&tb321fu_ptr_errors),
	    &native_buttons_stats[0] ? native_buttons_stats[0] : -999,
	    &native_buttons_stats[0] ? native_buttons_stats[1] : 0,
	    &native_buttons_stats[0] ? native_buttons_stats[2] : 0,
	    opt_u32(&native_hid_stage),
	    opt_u32(&tb321fu_gpu_stage),
	    opt_u32(&tb321fu_gpu_prereq_mask),
	    gpuOpened, gpuClosed, fSub, fRet,
	    opt_int(&native_gpu_addon_files),
	    opt_int(&native_gpu_addon_written),
	    opt_int(&native_gpu_addon_same),
	    opt_int(&native_gpu_addon_failed),
	    opt_int(&native_gpu_addon_stage),
	    opt_int(&native_gpu_addon_status),
	    opt_int(&native_gpu_bundle_protected),
	    opt_int(&native_gpu_bundle_system_view),
	    opt_int(&native_owner_boot_shim_stage),
	    opt_int(&native_owner_boot_shim_status),
	    opt_int(&native_owner_library_apple_stage),
	    opt_int(&native_owner_library_apple_status),
	    opt_int(&sheng_ethernet_state),
	    opt_int(&tb321fu_usb27_stage),
	    opt_u32(&tb321fu_usb27_irqs),
	    opt_u32(&tb321fu_usb27_power_ons),
	    opt_u32(&tb321fu_usb27_resets),
	    opt_u32(&tb321fu_usb27_maps),
	};
	const auto format_snapshot = [](decltype(req) req, const Snapshot &s) __attribute__((noinline)) {
		int len = snprintf(buf, sizeof(buf),
		    "{"
		    "\"build_id\":\"%s\","
		    "\"avail_cpus\":%u,"
		    "\"pac_mask\":%u,"
		    "\"wdt_pings\":%u,"
		    "\"autoreset_deadline_sec\":%u,"
		    "\"autoreset_elapsed_sec\":%u,"
		    "\"last_control\":\"%s\","
		    "\"display\":{\"stage\":%u,\"frames\":%u,\"transfers\":%u,\"swaps_accepted\":%u,\"swaps_rejected\":%u},"
		    "\"backlight\":{\"stage\":%d,\"shown\":%u,\"writes\":%u,\"als_mlux\":%d},",
		    kTb321fuBuildId,
		    s.avail, s.mask, s.pings, s.deadline, s.elapsed, gLastControl,
		    s.displayStage, s.displayFrames, s.transfers, s.accepted, s.rejected,
		    s.blStage, s.shown, s.writes, s.lux);
		if (len <= 0) return EINVAL;
		size_t used = static_cast<size_t>(len);
		if (used < sizeof(buf) - 1u) {
			len = snprintf(buf + used, sizeof(buf) - used,
			    "\"touch\":{\"stage\":%u,\"error\":%d,\"frames\":%u,\"hid_reports\":%u,\"irqs\":%u},"
			    "\"touch_screen\":{\"ready\":%u,\"uuid_on_svc\":%u,\"reports\":%u,\"downs\":%u,\"ups\":%u,\"cancels\":%u,\"max_fingers\":%u,\"errors\":%u},",
			    s.touchStage, s.touchError, s.touchFrames, s.touchReports, s.touchIrqs,
			    s.screenReady, s.screenUUID, s.screenReports, s.screenDowns, s.screenUps, s.screenCancels, s.screenMax, s.screenErrors);
			if (len <= 0) return EINVAL;
			used += static_cast<size_t>(len);
		}
		if (used < sizeof(buf) - 1u) {
			len = snprintf(buf + used, sizeof(buf) - used,
			    "\"pointer\":{\"ready\":%u,\"downs\":%u,\"ups\":%u,\"scrolls\":%u,\"rclicks\":%u,\"errors\":%u},"
			    "\"buttons\":{\"stage\":%d,\"irqs\":%d,\"reports\":%d},"
			    "\"hid_stage\":%u,"
			    "\"gpu\":{\"stage\":%u,\"prereq_mask\":%u,\"clients_opened\":%u,\"clients_closed\":%u,\"fence_submitted\":%u,\"fence_retired\":%u},",
			    s.ptrReady, s.ptrDowns, s.ptrUps, s.ptrScrolls, s.ptrClicks, s.ptrErrors,
			    s.buttonStage, s.buttonIrqs, s.buttonReports,
			    s.hidStage, s.gpuStage, s.gpuMask, s.opened, s.closed, s.submitted, s.retired);
			if (len <= 0) return EINVAL;
			used += static_cast<size_t>(len);
		}
		if (used < sizeof(buf) - 1u) {
			len = snprintf(buf + used, sizeof(buf) - used,
			    "\"addon\":{\"files\":%d,\"written\":%d,\"same\":%d,\"failed\":%d,\"stage\":%d,\"status\":%d,\"protected\":%d,\"system_view\":%d,\"boot_shim_stage\":%d,\"boot_shim_status\":%d},"
			    "\"library_apple\":{\"stage\":%d,\"status\":%d},"
			    "\"ethernet_state\":%d,"
			    "\"usb\":{\"stage\":%d,\"irqs\":%u,\"power_ons\":%u,\"resets\":%u,\"dma_maps\":%u}"
			    "}",
			    s.files, s.written, s.same, s.failed, s.addonStage, s.addonStatus, s.protectedBundle, s.systemView, s.shimStage, s.shimStatus,
			    s.libraryStage, s.libraryStatus, s.ethernet,
			    s.usbStage, s.usbIrqs, s.powerOns, s.resets, s.maps);
			if (len <= 0) return EINVAL;
			used += static_cast<size_t>(len);
		}
		const size_t out_len = used >= sizeof(buf) ? sizeof(buf) - 1u : used;
		return SYSCTL_OUT(req, buf, out_len + 1u);
	};
	return format_snapshot(req, s);
}

static tb321fu_perf_reporter_t gExtraReporters[12];
static volatile uint32_t gExtraReporterCount = 0;

static int
sysctl_tb321fu_perf SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	static char buf[16384];
	size_t used = 0;
	buf[0] = '\0';
	// Call each reporter in place, with the original room check and order.
	const auto append_report = [](size_t used, tb321fu_perf_reporter_t fn) __attribute__((noinline)) {
		if (fn && used + 128 < sizeof(buf)) used += fn(buf + used, sizeof(buf) - used);
		return used;
	};
	used = append_report(used, tb321fu_cpufreq_report);
	used = append_report(used, tb321fu_thermal_report);
	used = append_report(used, opd2404_rpmh_report);
	used = append_report(used, tb321fu_iris33_report);
	used = append_report(used, tb321fu_wifi_power_report);
	used = append_report(used, opd2404_wifi_sysctl_report);
	used = append_report(used, tb321fu_bluetooth_report);
	used = append_report(used, tb321fu_adsp_report);
	used = append_report(used, tb321fu_sensors_report);
	used = append_report(used, tb321fu_audio_report);
	used = append_report(used, tb321fu_battery_perf_report);
	used = append_report(used, tb321fu_rtc_perf_report);
	used = append_report(used, tb321fu_power_idle_report);
	used = append_report(used, tb321fu_dualc_report);
	used = append_report(used, tb321fu_dp_report);
	used = append_report(used, tb321fu_dpu_pcc_report);
	used = append_report(used, tb321fu_cam_report);
	used = append_report(used, tb321fu_touch_gesture_report);
	if (used + 256 < sizeof(buf)) {
		uint32_t ds[8] = {};
		if (&native_legacy_dpu_irq_stats) native_legacy_dpu_irq_stats(ds);
		const uint32_t dpuSt = (&native_ufs_dpu_state) ? native_ufs_dpu_state : 0u;
		const uint32_t dFlips = (&native_legacy_direct) ? native_legacy_direct[0] : 0u;
		const uint32_t dMaps = (&native_legacy_direct) ? native_legacy_direct[1] : 0u;
		const uint32_t dFail = (&native_legacy_direct) ? native_legacy_direct[2] : 0u;
		const uint32_t dLate = (&native_legacy_direct) ? native_legacy_direct[3] : 0u;
		const uint32_t dMaxUs = (&native_legacy_direct) ? native_legacy_direct[4] : 0u;
		const uint32_t dCpuFb = (&native_legacy_direct) ? native_legacy_direct[7] : 0u;
		const uint32_t dWait = (&native_legacy_direct) ? native_legacy_direct[9] : 0u;
		const int n = snprintf(buf + used, sizeof(buf) - used,
		    "TB321FU dpu-scanout: state=0x%x flips=%u maps=%u fail=%u late=%u max_latch_us=%u cpu_fb=%u gpu_wait=%u "
		    "vblank_irq=(en=%u cnt=%u emp=%u storm=%u hit=%u)\n",
		    dpuSt, dFlips, dMaps, dFail, dLate, dMaxUs, dCpuFb, dWait,
		    ds[4], ds[0], ds[1], ds[2], ds[3]);
		if (n > 0) used += (static_cast<size_t>(n) < sizeof(buf) - used) ? static_cast<size_t>(n) : (sizeof(buf) - used - 1u);
	}
	used = append_report(used, tb321fu_dpu_power_report);
	if (&native_legacy_swap_rejected_count && native_legacy_swap_rejected_count > 0 && used + 256 < sizeof(buf)) {
		const int n = snprintf(buf + used, sizeof(buf) - used,
		    "TB321FU legacy-rej: cnt=%u reason=%u st=(%#x,%#x,%#x) opt=(%#x,%#x,%#x) dim=%ux%u "
		    "r0=(%u,%u,%u,%u) r1=(%u,%u,%u,%u) surf=%llux%llu fmt=%#llx pl=%llu str=%llu\n",
		    native_legacy_swap_rejected_count,
		    opt_u32(&native_legacy_rej_reason),
		    &native_legacy_rej_state[0] ? native_legacy_rej_state[0] : 0u,
		    &native_legacy_rej_state[0] ? native_legacy_rej_state[1] : 0u,
		    &native_legacy_rej_state[0] ? native_legacy_rej_state[2] : 0u,
		    &native_legacy_rej_options[0] ? native_legacy_rej_options[0] : 0u,
		    &native_legacy_rej_options[0] ? native_legacy_rej_options[1] : 0u,
		    &native_legacy_rej_options[0] ? native_legacy_rej_options[2] : 0u,
		    &native_legacy_rej_size[0] ? native_legacy_rej_size[0] : 0u,
		    &native_legacy_rej_size[0] ? native_legacy_rej_size[1] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[0][0] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[0][1] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[0][2] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[0][3] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[1][0] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[1][1] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[1][2] : 0u,
		    &native_legacy_rej_rects[0][0] ? native_legacy_rej_rects[1][3] : 0u,
		    &native_legacy_rej_surface[0] ? (unsigned long long)native_legacy_rej_surface[0] : 0ULL,
		    &native_legacy_rej_surface[0] ? (unsigned long long)native_legacy_rej_surface[1] : 0ULL,
		    &native_legacy_rej_surface[0] ? (unsigned long long)native_legacy_rej_surface[2] : 0ULL,
		    &native_legacy_rej_surface[0] ? (unsigned long long)native_legacy_rej_surface[3] : 0ULL,
		    &native_legacy_rej_surface[0] ? (unsigned long long)native_legacy_rej_surface[4] : 0ULL);
		if (n > 0) used += (static_cast<size_t>(n) < sizeof(buf) - used) ? static_cast<size_t>(n) : (sizeof(buf) - used - 1u);
	}
	const uint32_t count = __atomic_load_n(&gExtraReporterCount, __ATOMIC_ACQUIRE);
	for (uint32_t i = 0; i < count && i < 12u; ++i) {
		used = append_report(used, gExtraReporters[i]);
	}
	return SYSCTL_OUT(req, buf, used + 1u);
}

static int
sysctl_tb321fu_control SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	char cmd[64];
	strlcpy(cmd, gLastControl, sizeof(cmd));
	int err = sysctl_handle_string(oidp, cmd, sizeof(cmd), req);
	if (err || !req->newptr) {
		return err;
	}
	if (!strncmp(cmd, "autoreset=", 10)) {
		uint32_t sec = 0;
		const char *p = cmd + 10;
		if (!*p) return EINVAL;
		for (; *p; ++p) {
			if (*p < '0' || *p > '9') return EINVAL;
			sec = sec * 10u + static_cast<uint32_t>(*p - '0');
			if (sec > 86400u) return EINVAL;
		}
		strlcpy(gLastControl, cmd, sizeof(gLastControl));
		tb321fu_set_autoreset_deadline(sec);
		return 0;
	}
	if (!strcmp(cmd, "ramoops_flush")) {
		strlcpy(gLastControl, cmd, sizeof(gLastControl));
		tb321fu_ramoops_flush();
		return 0;
	}
	if (!strcmp(cmd, "display_sleep=1") || !strcmp(cmd, "display_sleep=0")) {
		strlcpy(gLastControl, cmd, sizeof(gLastControl));
		if (&tb321fu_display_set_sleep) {
			return tb321fu_display_set_sleep(cmd[14] == '1') == 0 ? 0 : EIO;
		}
		return ENODEV;
	}
	if (!strncmp(cmd, "dualc=", 6) && (cmd[6] == 'a' || cmd[6] == 'b') && cmd[7] == ':') {
		uint32_t port = (cmd[6] == 'b') ? 1u : 0u;
		uint32_t role = 99u;
		const char *rs = cmd + 8;
		if (!strcmp(rs, "none")) role = 0u;
		else if (!strcmp(rs, "pd")) role = 1u;
		else if (!strcmp(rs, "device")) role = 2u;
		else if (!strcmp(rs, "host")) role = 3u;
		else if (!strcmp(rs, "dp")) role = 4u;
		else if (!strcmp(rs, "dp+usb")) role = 5u;
		if (role > 5u) return EINVAL;
		strlcpy(gLastControl, cmd, sizeof(gLastControl));
		if (&tb321fu_dualc_event) return tb321fu_dualc_event(port, role) == 0 ? 0 : EIO;
		return ENODEV;
	}
	if (!strcmp(cmd, "warm_reset")) {
		strlcpy(gLastControl, cmd, sizeof(gLastControl));
		printf("[TB321FU-CTRL] warm_reset requested via sysctl\n");
		tb321fu_ramoops_flush();
		tb321fu_warm_reset();
		return 0;
	}
	return EINVAL;
}

static IOMemoryMap *gFbPreviewMap = nullptr;
static const volatile uint8_t *gFbPreviewBase = nullptr;

static int
sysctl_tb321fu_fb_preview SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	constexpr uint32_t kSrcH = 2560u, kSrcStride = 6400u;
	constexpr uint32_t kOutW = 800u, kOutH = 1280u;
	constexpr size_t kHdrBytes = 16u;
	constexpr size_t kRowBytes = kOutW * 3u;
	constexpr size_t kTotalBytes = kHdrBytes + static_cast<size_t>(kOutH) * kRowBytes;

	if (!req->oldptr) {
		req->oldidx = kTotalBytes;
		return 0;
	}
	// When zero-copy DPU direct scanout is active, refresh boot GOP memory from the live on-screen surface.
	if (&native_legacy_direct_snapshot) {
		native_legacy_direct_snapshot();
	}
	if (!gFbPreviewBase) {
		IODeviceMemory *mem = IODeviceMemory::withRange(0xD5100000ULL, static_cast<uint64_t>(kSrcH) * kSrcStride);
		if (!mem) return ENOMEM;
		IOMemoryMap *m = mem->map(kIOMapAnywhere | kIOMapWriteCombineCache);
		mem->release();
		if (!m) return ENOMEM;
		gFbPreviewMap = m;
		gFbPreviewBase = reinterpret_cast<const volatile uint8_t *>(m->getVirtualAddress());
	}
	const uint32_t hdr[4] = { 0x42464254u /* 'TBFB' */, kOutW, kOutH, 1u /* RGB24 */ };
	int err = SYSCTL_OUT(req, hdr, sizeof(hdr));
	if (err) return err;

	static uint8_t row[kRowBytes];
	for (uint32_t y = 0; y < kOutH; ++y) {
		const volatile uint32_t *src = reinterpret_cast<const volatile uint32_t *>(
		    gFbPreviewBase + static_cast<size_t>(y * 2u) * kSrcStride);
		for (uint32_t x = 0; x < kOutW; ++x) {
			const uint32_t px = src[x * 2u];
			// Framebuffer is BGRA8888 (0xAARRGGBB in little-endian u32)
			row[x * 3u + 0u] = static_cast<uint8_t>((px >> 16) & 0xffu);
			row[x * 3u + 1u] = static_cast<uint8_t>((px >> 8) & 0xffu);
			row[x * 3u + 2u] = static_cast<uint8_t>(px & 0xffu);
		}
		err = SYSCTL_OUT(req, row, kRowBytes);
		if (err) return err;
	}
	return 0;
}

static int
sysctl_tb321fu_lpm SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int val = static_cast<int>(__atomic_load_n(&tb321fu_lpm_enabled, __ATOMIC_ACQUIRE));
	int err = sysctl_handle_int(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val != 0 && val != 1) return EINVAL;
	__atomic_store_n(&tb321fu_lpm_enabled, static_cast<uint32_t>(val), __ATOMIC_RELEASE);
	printf("[TB321FU-THERMAL] Low Power Mode -> %d\n", val);
	return 0;
}

static int
sysctl_tb321fu_build_id SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	return SYSCTL_OUT(req, kTb321fuBuildId, sizeof(kTb321fuBuildId));
}

static int
sysctl_tb321fu_touch_mode SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int val = (&tb321fu_touch_mode) ? static_cast<int>(__atomic_load_n(&tb321fu_touch_mode, __ATOMIC_ACQUIRE)) : 0;
	int err = sysctl_handle_int(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val != 0 && val != 1) return EINVAL;
	if (&tb321fu_touch_set_mode) tb321fu_touch_set_mode(static_cast<uint32_t>(val));
	return 0;
}

static int
sysctl_tb321fu_touch_rot SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int val = (&tb321fu_touch_rot) ? static_cast<int>(__atomic_load_n(&tb321fu_touch_rot, __ATOMIC_ACQUIRE)) : 0;
	int err = sysctl_handle_int(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val != 0 && val != 90 && val != 180 && val != 270) return EINVAL;
	if (&tb321fu_touch_set_rot) tb321fu_touch_set_rot(static_cast<uint32_t>(val));
	return 0;
}

static int
sysctl_tb321fu_touch_action SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (!req->oldptr) {
		// Size query: never pop/discard queued events.
		req->oldidx = 48u;
		return 0;
	}
	uint32_t seq = 0;
	uint8_t act = 0;
	int16_t arg = 0;
	if (&tb321fu_touch_pop_action && tb321fu_touch_pop_action(&seq, &act, &arg)) {
		char line[48];
		const int n = snprintf(line, sizeof(line), "%u %u %d", seq, static_cast<unsigned>(act), static_cast<int>(arg));
		return SYSCTL_OUT(req, line, (n > 0 && static_cast<size_t>(n) < sizeof(line)) ? static_cast<size_t>(n) + 1u : 1u);
	}
	static const char kEmpty[] = "0 0 0";
	return SYSCTL_OUT(req, kEmpty, sizeof(kEmpty));
}

static int
sysctl_tb321fu_touch_gestures SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	char line[256];
	line[0] = '\0';
	unsigned len = 0;
	if (&tb321fu_touch_gesture_report) {
		len = tb321fu_touch_gesture_report(line, sizeof(line));
	}
	return SYSCTL_OUT(req, line, len + 1u);
}

static int
sysctl_tb321fu_charge_limit SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int val = (&tb321fu_battery_get_charge_limit) ? static_cast<int>(tb321fu_battery_get_charge_limit()) : 0;
	int err = sysctl_handle_int(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val != 0 && (val < 55 || val > 100)) return EINVAL;
	if (&tb321fu_battery_set_charge_limit) {
		return tb321fu_battery_set_charge_limit(static_cast<uint32_t>(val)) == 0 ? 0 : EINVAL;
	}
	return 0;
}

static int
sysctl_tb321fu_rtc_offset SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int64_t val = (&tb321fu_rtc_get_offset) ? tb321fu_rtc_get_offset() : 0;
	int err = sysctl_handle_quad(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val < -2600000000LL || val > 2600000000LL) return EINVAL;
	if (&tb321fu_rtc_set_offset) tb321fu_rtc_set_offset(val);
	return 0;
}

static int
sysctl_tb321fu_rtc_seconds SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	uint32_t sec = (&tb321fu_rtc_get_seconds) ? tb321fu_rtc_get_seconds() : 0u;
	return sysctl_handle_int(oidp, &sec, 0, req);
}

static int
sysctl_tb321fu_nightshift SYSCTL_HANDLER_ARGS
{
	(void)arg1;
	(void)arg2;
	int val = (&tb321fu_dpu_pcc_get_warmth) ? static_cast<int>(tb321fu_dpu_pcc_get_warmth()) : 0;
	int err = sysctl_handle_int(oidp, &val, 0, req);
	if (err || !req->newptr) return err;
	if (val < 0 || val > 100) return EINVAL;
	if (&tb321fu_dpu_pcc_set_warmth) {
		return tb321fu_dpu_pcc_set_warmth(static_cast<uint32_t>(val)) == 0 ? 0 : EIO;
	}
	return ENODEV;
}

// Explicit dynamic CTLFLAG_OID2 nodes (no CTLFLAG_PERMANENT, as required by XNU 12377 sysctl_register_oid).
static struct sysctl_oid_list tb321fu_children;
static struct sysctl_oid tb321fu_node_oid;
static struct sysctl_oid tb321fu_telemetry_oid;
static struct sysctl_oid tb321fu_perf_oid;
static struct sysctl_oid tb321fu_control_oid;
static struct sysctl_oid tb321fu_fb_preview_oid;
static struct sysctl_oid tb321fu_lpm_oid;
static struct sysctl_oid tb321fu_build_id_oid;
static struct sysctl_oid tb321fu_touch_mode_oid;
static struct sysctl_oid tb321fu_touch_rot_oid;
static struct sysctl_oid tb321fu_touch_action_oid;
static struct sysctl_oid tb321fu_touch_gestures_oid;
static struct sysctl_oid tb321fu_charge_limit_oid;
static struct sysctl_oid tb321fu_rtc_offset_oid;
static struct sysctl_oid tb321fu_rtc_seconds_oid;
static struct sysctl_oid tb321fu_nightshift_oid;
#if defined(TB321FU_IPADOS27)
extern "C" bool tb321fu_ipados27_snapshot(uint32_t out[192]);
extern "C" int tb321fu_sensors_checkpoint27(uint32_t out[12]);
extern "C" unsigned tb321fu_ipados27_load_history(uint32_t *out);
extern "C" const uint32_t *tb321fu_ipados27_early(void);
extern "C" void tb321fu_vt_delivery(uint32_t out[24]);
#if defined(TB321FU_VT_FIXTURE)
extern "C" bool tb321fu_vt_fixture_armed(void);
#if defined(TB321FU_VT_SEQUENCE)
extern "C" void tb321fu_vt_sequence(uint32_t out[8]);
#else
extern "C" void tb321fu_vt_fixture(uint32_t out[8]);
#endif
static struct sysctl_oid tb321fu_vtfixture_oid;
static int sysctl_tb321fu_vtfixture SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	static uint32_t gate[192];
	if (!tb321fu_vt_fixture_armed() || !tb321fu_ipados27_snapshot(gate)) return ENOENT;
	uint32_t counts[8] = {};
#if defined(TB321FU_VT_SEQUENCE)
	tb321fu_vt_sequence(counts);
#else
	tb321fu_vt_fixture(counts);
#endif
	return SYSCTL_OUT(req, counts, sizeof(counts));
}
#endif
static struct sysctl_oid tb321fu_early_oid;
static int sysctl_tb321fu_early SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	const uint32_t limit = __atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE);
	const uint32_t elapsed = __atomic_load_n(&tb321fu_autoreset_elapsed_sec, __ATOMIC_ACQUIRE);
	if (limit < 75 || limit > 95 || elapsed < 30 || elapsed >= limit) return ENOENT;
	// Only a timed tb-live sampler publishes these immutable records.
	// Copy out directly from static storage, without taking the live slot.
	const uint32_t *records = tb321fu_ipados27_early();
	if (!records) return ENOENT;
	return SYSCTL_OUT(req, records, 5 * 192 * sizeof(*records));
}
// The original 24-word delivery ABI is unchanged.
extern "C" void tb321fu_vt_raster(uint32_t out[8]);
static struct sysctl_oid tb321fu_vtraster_oid;
static int sysctl_tb321fu_vtraster SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	static uint32_t gate[192];
	if (!tb321fu_ipados27_snapshot(gate)) return ENOENT;
	uint32_t counts[8] = {};
	tb321fu_vt_raster(counts);
	return SYSCTL_OUT(req, counts, sizeof(counts));
}
static struct sysctl_oid tb321fu_vtdelivery_oid;
static int sysctl_tb321fu_vtdelivery SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	// A snapshot exists only on timed live boots. Use its read gate before
	// sampling the delivery counters at clip end, between 5 s updates.
	static uint32_t gate[192];
	if (!tb321fu_ipados27_snapshot(gate)) return ENOENT;
	uint32_t delivery[24] = {};
	tb321fu_vt_delivery(delivery);
	return SYSCTL_OUT(req, delivery, sizeof(delivery));
}
// A separate read-only query on the timed sensor build. No motion values,
// light readings, identities, physical orientation or input events.
static struct sysctl_oid tb321fu_sensor_counts_oid;
static int sysctl_tb321fu_sensor_counts SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	uint32_t enabled = 0;
	if (!PE_parse_boot_argn("tb-sn", &enabled, sizeof(enabled)) || enabled != 1) return ENOENT;
	static uint32_t gate[192]; // Serialized by XNU, same as the live snapshot.
	if (!tb321fu_ipados27_snapshot(gate)) return ENOENT;
	uint32_t counts[15] = {gate[2], gate[3], gate[63]};
	if (!tb321fu_sensors_checkpoint27(counts + 3)) return ENOENT;
	return SYSCTL_OUT(req, counts, sizeof(counts));
}
static struct sysctl_oid tb321fu_load_history_oid;
static int sysctl_tb321fu_load_history SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	if (req->newptr) return EPERM;
	// This non-CTLFLAG_LOCKED handler is serialized by XNU. The producer
	// publishes immutable rows only in the 95 s opt-in live mode.
	static uint32_t rows[TB_LOAD_FENCE_ARCHIVE_WORDS] __attribute__((section("__DATA,__data"))) = {};
	const unsigned bytes = tb321fu_ipados27_load_history(rows);
	if (!bytes) return ENOENT;
	// Each optional tail extends the previous wire format. Accept only
	// whole prefixes ending at CPU, SYS1, GOV1, TMP1, IDL1, THR1, BTT1, BTT2, BTT3 or FNS1.
	constexpr unsigned cpu = sizeof(tb_load_history::rows);
	constexpr unsigned startup = cpu + sizeof(tb_load_history::startup);
	constexpr unsigned governor = startup + sizeof(tb_load_history::governor);
	constexpr unsigned peaks = governor + sizeof(tb_load_history::peaks);
	constexpr unsigned idle = peaks + sizeof(tb_load_history::idle);
	constexpr unsigned runs = idle + sizeof(tb_load_history::runs);
	static_assert(runs == TB_LOAD_ARCHIVE_WORDS * sizeof(uint32_t));
	constexpr unsigned btt1 = TB_LOAD_BT_ARCHIVE_WORDS * sizeof(uint32_t);
	constexpr unsigned btt2 = TB_LOAD_BT2_ARCHIVE_WORDS * sizeof(uint32_t);
	constexpr unsigned btt3 = TB_LOAD_BT3_ARCHIVE_WORDS * sizeof(uint32_t);
	static_assert(runs + sizeof(tb_load_history::bt) == btt3);
	static_assert(btt3 + TB_FENCE_WORDS * sizeof(uint32_t) == sizeof(rows));
	if (bytes != cpu && bytes != startup && bytes != governor && bytes != peaks &&
	    bytes != idle && bytes != runs && bytes != btt1 && bytes != btt2 &&
	    bytes != btt3 && bytes != sizeof(rows)) return EIO;
	return SYSCTL_OUT(req, rows, bytes);
}
static struct sysctl_oid tb321fu_snapshot_oid;
static int sysctl_tb321fu_snapshot SYSCTL_HANDLER_ARGS
{
	(void)oidp;
	(void)arg1;
	(void)arg2;
	// XNU serializes this handler (no CTLFLAG_LOCKED). Copy the in-memory
	// sample first so a slow reader can never stall the progress producer.
	static uint32_t snapshot[192];
	if (req->newptr) return EPERM;
	// userland_sysctl loops in-kernel on EAGAIN, including before the first sample.
	if (!tb321fu_ipados27_snapshot(snapshot)) return ENOENT;
	return SYSCTL_OUT(req, snapshot, sizeof(snapshot));
}
#endif

// Pack only string literals together. Keep each static OID, its flags
// and handler as ordinary arguments. Register in the original order.
#define TB_LEAF_TEXT(name, fmt, descr) name "\0" fmt "\0" descr
static __attribute__((noinline)) void
register_leaf(struct sysctl_oid *oid, int kind, int (*handler) SYSCTL_HANDLER_ARGS,
              const char *name)
{
	oid->oid_parent = &tb321fu_children;
	oid->oid_number = OID_AUTO;
	oid->oid_kind = kind;
	oid->oid_name = name;
	oid->oid_handler = handler;
	const auto next = [](const char *p) {
		while (*p++) {}
		return p;
	};
	const char *fmt = next(name);
	oid->oid_fmt = fmt;
	oid->oid_descr = next(fmt);
	oid->oid_version = SYSCTL_OID_VERSION;
	sysctl_register_oid(oid);
}

}  // namespace

// The two Iris translation units call tb_sync271::note at file scope.
#if defined(TB321FU_IPADOS27) && defined(TB321FU_VT_SYNC271)
#include "iris33/Tb321fuVtSync271.inc"
#endif

extern "C" void
tb321fu_register_perf_reporter(tb321fu_perf_reporter_t fn)
{
	if (!fn) return;
	const uint32_t slot = __atomic_fetch_add(&gExtraReporterCount, 1u, __ATOMIC_ACQ_REL);
	if (slot < 12u) {
		gExtraReporters[slot] = fn;
	}
}

extern "C" void
tb321fu_diag_sysctl_init(void)
{
	static volatile int registered = 0;
	if (__atomic_exchange_n(&registered, 1, __ATOMIC_ACQ_REL)) {
		return;
	}
	SLIST_INIT(&tb321fu_children);

	tb321fu_node_oid.oid_parent = &sysctl__kern_children;
	tb321fu_node_oid.oid_number = OID_AUTO;
	tb321fu_node_oid.oid_kind = int(CTLTYPE_NODE | CTLFLAG_RW | CTLFLAG_LOCKED | CTLFLAG_OID2);
	tb321fu_node_oid.oid_arg1 = &tb321fu_children;
	tb321fu_node_oid.oid_name = "tb321fu";
	tb321fu_node_oid.oid_fmt = "N";
	tb321fu_node_oid.oid_descr = "TB321FU live telemetry and control";
	tb321fu_node_oid.oid_version = SYSCTL_OID_VERSION;
	sysctl_register_oid(&tb321fu_node_oid);
#if defined(TB321FU_IPADOS27)
	register_leaf(&tb321fu_snapshot_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_snapshot, TB_LEAF_TEXT("snapshot27", "S,tb321fu_snapshot27",
	        "Timed iPadOS 27 SUM4, AUX5 and RAD1 records"));
	register_leaf(&tb321fu_sensor_counts_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_sensor_counts, TB_LEAF_TEXT("sensorcounts27", "S,tb321fu_sensorcounts27",
	        "Timed iPadOS 27 sensor counts"));
	register_leaf(&tb321fu_load_history_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_load_history, TB_LEAF_TEXT("loadhistory27", "S,tb321fu_loadhistory27",
	        "Timed iPadOS 27 CPU counters"));
	tb321fu_early_oid.oid_parent = &tb321fu_children;
	tb321fu_early_oid.oid_number = OID_AUTO;
	tb321fu_early_oid.oid_kind = int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_LOCKED | CTLFLAG_OID2);
	tb321fu_early_oid.oid_name = "early27";
	tb321fu_early_oid.oid_handler = sysctl_tb321fu_early;
	tb321fu_early_oid.oid_fmt = "S,tb321fu_early27";
	tb321fu_early_oid.oid_descr = "Timed iPadOS 27 SUM4, AUX5 and RAD1 at 5, 10, 15, 20 and 25 s";
	tb321fu_early_oid.oid_version = SYSCTL_OID_VERSION;
	sysctl_register_oid(&tb321fu_early_oid);
	register_leaf(&tb321fu_vtdelivery_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_vtdelivery, TB_LEAF_TEXT("vtdelivery27", "S,tb321fu_vtdelivery27",
	        "Timed iPadOS 27 VideoToolbox delivery counters"));
#if defined(TB321FU_VT_SYNC271)
#if defined(TB321FU_VT_FORMAT305)
#define TB_FORMAT305_SUFFIX " TB321FU_VT_FORMAT305"
#else
#define TB_FORMAT305_SUFFIX
#endif
	if (tb_sync271::arm())
		register_leaf(&tb321fu_vtsync_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
		    sysctl_tb321fu_vtsync, TB_LEAF_TEXT("vtsync27", "S,tb321fu_vtsync27",
		        "Timed iPadOS 27 decoder synchronization results" TB_FORMAT305_SUFFIX));
#undef TB_FORMAT305_SUFFIX
#endif
#if defined(TB321FU_VT_FIXTURE)
	register_leaf(&tb321fu_vtfixture_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_vtfixture,
#if defined(TB321FU_VT_SEQUENCE)
	    TB_LEAF_TEXT("vtsequence27", "S,tb321fu_vtsequence27",
	        "Timed synthetic video fixture counters"));
#else
	    TB_LEAF_TEXT("vtfixture27", "S,tb321fu_vtfixture27",
	        "Timed synthetic video fixture counters"));
#endif
#endif
#endif

	/* Omit CTLFLAG_LOCKED so XNU serializes access to the static formatting buffer. */
	register_leaf(&tb321fu_telemetry_oid, int(CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_telemetry, TB_LEAF_TEXT("telemetry_json", "A",
	        "TB321FU subsystem telemetry JSON"));

	/* Omit CTLFLAG_LOCKED so XNU serializes access to the static 16 KiB perf buffer. */
	register_leaf(&tb321fu_perf_oid, int(CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_perf, TB_LEAF_TEXT("perf", "A",
	        "TB321FU subsystem detailed performance and peripheral report"));

	register_leaf(&tb321fu_control_oid, int(CTLTYPE_STRING | CTLFLAG_RW | CTLFLAG_OID2),
	    sysctl_tb321fu_control, TB_LEAF_TEXT("control", "A",
	        "TB321FU dynamic runtime control"));

	/* Omit CTLFLAG_LOCKED so XNU serializes static row buffer and lazy gFbPreviewMap init. */
	register_leaf(&tb321fu_fb_preview_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_fb_preview, TB_LEAF_TEXT("fb_preview", "S",
	        "TB321FU 800x1280 RGB24 hardware scanout framebuffer preview"));

	register_leaf(&tb321fu_lpm_oid, int(CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_ANYBODY | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_lpm, TB_LEAF_TEXT("lpm", "I",
	        "TB321FU Low Power Mode ceiling toggle (0/1)"));

	register_leaf(&tb321fu_build_id_oid, int(CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_build_id, TB_LEAF_TEXT("build_id", "A",
	        "TB321FU embedded Git build identifier"));

	register_leaf(&tb321fu_touch_mode_oid, int(CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_ANYBODY | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_touch_mode, TB_LEAF_TEXT("touch_mode", "I",
	        "TB321FU touch mode (0=Direct Touch, 1=Trackpad)"));

	register_leaf(&tb321fu_touch_rot_oid, int(CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_ANYBODY | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_touch_rot, TB_LEAF_TEXT("touch_rot", "I",
	        "TB321FU touch gesture display rotation (0/90/180/270)"));

	register_leaf(&tb321fu_touch_action_oid, int(CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_touch_action, TB_LEAF_TEXT("touch_action", "A",
	        "TB321FU queued multi-finger gesture action pop"));

	register_leaf(&tb321fu_touch_gestures_oid, int(CTLTYPE_STRING | CTLFLAG_RD | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_touch_gestures, TB_LEAF_TEXT("touch_gestures", "A",
	        "TB321FU multi-finger touch gesture telemetry"));

	register_leaf(&tb321fu_charge_limit_oid, int(CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_ANYBODY | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_charge_limit, TB_LEAF_TEXT("charge_limit", "I",
	        "TB321FU battery charge limit % (0=off, 60..100)"));

	register_leaf(&tb321fu_rtc_offset_oid, int(CTLTYPE_QUAD | CTLFLAG_RW | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_rtc_offset, TB_LEAF_TEXT("rtc_offset", "Q",
	        "TB321FU PMK8550 read-only RTC wall-clock offset (seconds)"));

	register_leaf(&tb321fu_rtc_seconds_oid, int(CTLTYPE_INT | CTLFLAG_RD | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_rtc_seconds, TB_LEAF_TEXT("rtc_seconds", "IU",
	        "TB321FU PMK8550 raw hardware RTC seconds (read-only)"));

	register_leaf(&tb321fu_nightshift_oid, int(CTLTYPE_INT | CTLFLAG_RW | CTLFLAG_ANYBODY | CTLFLAG_LOCKED | CTLFLAG_OID2),
	    sysctl_tb321fu_nightshift, TB_LEAF_TEXT("nightshift", "I",
	        "TB321FU hardware DPU PCC Night Shift warmth % (0..100)"));

#if defined(TB321FU_IPADOS27)
	register_leaf(&tb321fu_vtraster_oid, int(CTLTYPE_OPAQUE | CTLFLAG_RD | CTLFLAG_OID2),
	    sysctl_tb321fu_vtraster, TB_LEAF_TEXT("vtraster27", "S,tb321fu_vtraster27",
	        "Timed iPadOS 27 VideoToolbox copy coverage"));
#endif
#undef TB_LEAF_TEXT
	printf("[TB321FU-DIAG] registered kern.tb321fu.{telemetry_json,perf,control,fb_preview,lpm,build_id,touch_*,charge_limit,rtc_*,nightshift} (build=%s)\n",
	       kTb321fuBuildId);
	if (&tb321fu_rtc_init) tb321fu_rtc_init();
	if (&tb321fu_power_idle_init) tb321fu_power_idle_init();
	if (&tb321fu_dualc_init) tb321fu_dualc_init();
	if (&tb321fu_dp_init) tb321fu_dp_init();
	if (&tb321fu_dpu_pcc_init) tb321fu_dpu_pcc_init();
	if (&tb321fu_cam_probe_init) tb321fu_cam_probe_init();
	tb321fu_thermal_start();
	tb321fu_cpufreq_start();
}
