// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional, timed 24A446 telemetry. No persistent log, touch coordinates,
// network identifiers or arbitrary process names. Never poll on the watchdog thread.
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/proc_internal.h>
#include <sys/proc_private.h>
#include <kern/clock.h>
#include <kern/recount.h>
#include <kern/task.h>
#include <kern/thread.h>
#include <mach/task_info.h>
#include <mach/mach_time.h>
#include <IOKit/IOLib.h>
#include <pexpert/pexpert.h>
#include "Tb321fuDaily27.h"
#include "Tb321fuLoad27.h"
#include "PadThermal.h"

extern void tb321fu_ramoops_puts(const char *);
extern void tb321fu_ramoops_append(const char *);
extern void tb321fu_ipados27_daily_display(uint32_t out[14]);
extern uint32_t tb321fu_ipados27_repeat_count(void);
extern void tb321fu_ipados27_gpu_events(uint32_t out[9]);
extern bool tb321fu_ipados27_iris_stats(uint32_t out[24]);
extern volatile uint32_t tb321fu_thermal_sequence;
extern volatile uint32_t tb321fu_thermal_runs[TB_RUN_COUNTERS];
extern volatile uint32_t native_touch_irq_stats[4];
extern unsigned int processor_avail_count;
extern void tb321fu_ipados27_power_stats(uint32_t out[12]);
extern void tb321fu_g2_publish(const uint32_t *, const uint32_t *);
extern void tb321fu_ipados27_latch_stats(uint32_t out[4]);
extern volatile uint32_t tb321fu_autoreset_deadline_sec;
extern volatile uint32_t native_data_persist_state, native_data_persist_header;
extern volatile uint64_t native_data_persist_errors, native_data_persist_present;
extern volatile int native_gpu_addon_stage, native_gpu_addon_status, native_gpu_addon_failed;
extern volatile uint32_t native_legacy_stage, native_legacy_frame_count, native_legacy_direct[14];
extern volatile uint32_t native_legacy_scan_return[3];
extern volatile uint32_t tb321fu_usb27_halt;
extern uint32_t tb321fu_ipados27_source_stats(void);
extern volatile uint32_t native_legacy_swap_accepted_count, native_legacy_swap_rejected_count;
extern volatile uint32_t native_legacy_retirement_calls, native_legacy_client_calls, native_legacy_transfer_calls;
extern volatile uint32_t native_legacy_rej_reason, native_ufs_dpu_state, tb321fu_gpu_prereq_mask;
extern volatile int native_legacy_transfer_status, native_legacy_client_status;
extern volatile uint32_t native_touch_stage_done, native_touch_frames;
extern volatile uint32_t native_touch_split_spi;
extern uint32_t tb321fu_ipados27_hid_checkpoint(void);
extern volatile int native_hid_input_results[8];
extern volatile uint32_t tb321fu_usb27_power_ons, tb321fu_usb27_resets;
extern volatile int native_touch_error;
extern volatile uint32_t native_hid_stage, native_hid_input_events[8], native_hid_class_sizes[5];
extern volatile int native_hid_input_meta_status;
extern volatile int32_t tb321fu_bl_stage_live, tb321fu_usb27_stage, native_adsp_stats[16];
extern volatile uint32_t tb321fu_bl_shown_live, tb321fu_bl_writes_live, tb321fu_usb27_irqs, tb321fu_gpu_stage;
extern void native_legacy_dpu_irq_stats(uint32_t out[8]);
extern void tb321fu_ipados27_vsync_stats(uint32_t out[4]);
extern void tb321fu_ipados27_hid_stats(uint32_t out[8]);
extern void tb321fu_ipados27_video_stats(uint32_t out[16]);
extern uint32_t native_adreno_publish_stats(uint32_t *);
extern bool native_adreno_fences(uint32_t *, uint32_t *);
extern bool native_adreno_fences_detail(uint32_t *, uint32_t *, uint32_t *);
extern void tb321fu_ipados27_radio_stats(uint32_t out[12]);
extern void tb321fu_ipados27_bt_stats(uint32_t out[9]);
extern void tb321fu_ipados27_wifi_stats(uint32_t out[16]);
extern void tb321fu_ipados27_beacon_stats(uint32_t out[4]);
extern void tb321fu_ipados27_wifi_filter_stats(uint32_t out[4]);
extern void tb321fu_ipados27_bt_discovery(uint32_t out[20]);
extern void tb321fu_ipados27_bt_receipts(uint32_t out[4]);
extern void tb321fu_ipados27_bt_timing(unsigned armed);
extern void tb321fu_ipados27_bt_first_ticks(uint64_t out[3]);
extern uint64_t tb321fu_ipados27_bt_accept_tick(void);
extern uint64_t tb321fu_ipados27_bt_commit_tick(void);
extern void tb321fu_ipados27_display25_stats(uint32_t out[6]);
extern void tb321fu_ipados27_repeat_stats(uint32_t out[4]);
extern uint32_t tb321fu_ipados27_short_retries(void);
extern void tb321fu_ipados27_audio_stats(uint32_t out[6]);
extern bool tb321fu_ipados27_frame_counter(uint32_t *);
extern int tb321fu_ipados27_links(uint32_t out[3]);
extern int tb321fu_ipados27_scan_once(void);
extern bool tb321fu_display_is_asleep(void);
extern volatile uint32_t native_legacy_formats[10], native_legacy_panel_off, native_legacy_pm_ordinal;
extern volatile uint32_t tb321fu_ipados27_content;
extern volatile uint64_t native_legacy_e1_stats[16];

// Darwin's integrated arm64 assembler treats ';' as the start of a comment.
// Keep MRS on a new line so the output register is actually initialized.
static uint64_t counter_now(void)
{
    uint64_t now;
    __asm__ volatile("isb\n\tmrs %0, cntpct_el0" : "=r"(now) :: "memory");
    return now;
}

// Compute physical INTF1 rate over a continuous awake interval. Using the low
// 16 bits also handles counter wrap for the bounded sampling intervals.
static uint32_t panel_rate(bool awake, uint32_t *counter)
{
    static uint64_t previous_tick;
    static uint32_t previous_frames;
    if (!awake || !tb321fu_ipados27_frame_counter(counter)) {
        previous_tick = 0;
        return 0;
    }
    uint64_t now = counter_now(), hz;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    uint64_t ticks = now - previous_tick;
    uint32_t frames = (*counter - previous_frames) & 0xffffu;
    bool valid = previous_tick && hz && ticks >= hz && ticks <= 30 * hz;
    previous_tick = now;
    previous_frames = *counter;
    uint64_t rate = valid ? ((uint64_t)frames * 1000 * hz + ticks / 2) / ticks : 0;
    return rate <= 240000 ? (uint32_t)rate : 0;
}

struct services {
    unsigned count;
    int launchd, backboard, spring, lock, wifi, bt;
    uint32_t extra[6];
};
static struct services observed;

// Assemble SUM2 first, then retain its key fields and add timing and HID in SUM3.
// All records are little endian. See scripts/decode-tb321fu-ipados27.py.
// The sole producer runs on the timed progress thread, outside the reset path.
static uint32_t sample[64];

// This opt-in timed diagnostic reuses the existing 5 s sampler and service
// walk. No task names, IDs, thread identifiers, or addresses in the history.
static unsigned load_enabled, kernel_time_enabled;
static struct tb_load_history load_history __attribute__((section("__DATA,__data"))) = {};
_Static_assert(PAD_TG_CPU_D0 == 0 && PAD_TG_CPU_D1 == 1 && PAD_TG_CPU_D2 == 2 && PAD_TG_CPU_D3 == 3 &&
               PAD_TG_CPUSS == 4 && PAD_TG_GPU == 5 && PAD_TG_MODEM == 6 && PAD_TG_OTHER == 7 &&
               (unsigned)PAD_THERMAL_GROUPS == TB_PEAK_GROUPS, "TMP1 group order");
// Private to the one timed progress thread. Readers only see committed rows.
static struct tb_peak_sample progress_peaks;
static uint32_t service_seen, service_mask, service_us[TB_LOAD_SERVICES];
static task_events_info_data_t startup_events;
static bool startup_events_valid;
extern void tb321fu_ipados27_cpu_counters(uint32_t *r, unsigned kernel_time);
extern void tb321fu_ipados27_startup_counters(uint32_t *r);

extern uint64_t tb321fu_ipados27_load_us(uint64_t ticks);

unsigned tb321fu_ipados27_load_history(uint32_t *out);
unsigned tb321fu_ipados27_load_history(uint32_t *out)
{
    return tb_load_archive_sized(&load_history, out, TB_LOAD_FENCE_ARCHIVE_WORDS);
}

static uint64_t load_microseconds(uint64_t ticks)
{
    return tb321fu_ipados27_load_us(ticks);
}

static __attribute__((noinline)) void observe_cpu_service(proc_t p, unsigned index)
{
    // The process reference is held by proc_iterate, never retain a task.
    const unsigned bit = 1u << index;
    if (service_seen & bit) {
        service_mask &= ~bit;
        service_us[index] = 0;
        return;
    }
    service_seen |= bit;
    task_t task = proc_task(p);
    if (!task) return;
    // Only the system's first process. Counts contain no message, call,
    // process, or file identifiers. The task reference never escapes here.
    if (load_history.startup_enabled && index == 0 && proc_getpid(p) == 1) {
        mach_msg_type_number_t n = TASK_EVENTS_INFO_COUNT;
        startup_events_valid = task_info(task, TASK_EVENTS_INFO, (task_info_t)&startup_events, &n)
            == KERN_SUCCESS && n == TASK_EVENTS_INFO_COUNT;
    }
    const struct recount_times_mach times = recount_task_times(task);
    if (times.rtm_user > UINT64_MAX - times.rtm_system) return;
    const uint64_t us = load_microseconds(times.rtm_user + times.rtm_system);
    if (us > UINT32_MAX) return;
    service_us[index] = (uint32_t)us;
    service_mask |= bit;
}

static __attribute__((noinline)) void publish_load(const uint32_t *primary,
                                                  const struct tb_gov_window *window, uint64_t age_us,
                                                  uint64_t start, uint64_t cut, uint64_t hz)
{
    uint32_t *r = tb_load_begin(&load_history, primary, 0);
    if (!r) return;
    r[6] = service_mask;
    for (unsigned i = 0; i < TB_LOAD_SERVICES; ++i)
        r[40 + i] = (service_mask & (1u << i)) ? service_us[i] : 0;
    tb321fu_ipados27_cpu_counters(r, kernel_time_enabled);
    if (load_history.startup_enabled) {
        uint32_t *s = tb_startup_begin(&load_history, r);
        if (startup_events_valid && (service_mask & 1u)) {
            const uint64_t events[] = {
                (uint32_t)startup_events.faults, (uint32_t)startup_events.pageins,
                (uint32_t)startup_events.cow_faults, (uint32_t)startup_events.messages_sent,
                (uint32_t)startup_events.messages_received, (uint32_t)startup_events.syscalls_mach,
                (uint32_t)startup_events.syscalls_unix, (uint32_t)startup_events.csw,
            };
            tb_startup_group(s, 0, events, 8);
        }
        tb321fu_ipados27_startup_counters(s);
        if (load_history.governor_enabled) tb_governor_record(&load_history, r, window, age_us);
        if (load_history.peaks_enabled) tb_peaks_record(&load_history, r, &progress_peaks);
        if (load_history.bt_enabled) {
            uint64_t ticks[5] = {};
            tb321fu_ipados27_bt_first_ticks(ticks);
            if (load_history.bt_enabled >= 2) ticks[3] = tb321fu_ipados27_bt_accept_tick();
            // The acceptance acquire covers the attribution stored before it.
            if (load_history.bt_enabled == 3 && ticks[3] && ticks[3] != UINT64_MAX && ticks[3] <= cut &&
                !load_history.bt_latched[3] && !(load_history.bt_latched[5] & 8u))
                ticks[4] = tb321fu_ipados27_bt_commit_tick();
            tb_bt_record(&load_history, r, ticks, start, cut, hz);
        }
    }
    if (load_history.fence_enabled)
        load_history.fence_status[r[2] / 5 - 1] = load_history.fence_pending;
    tb_load_commit(&load_history, r);
}

static __attribute__((noinline)) void checksum(uint32_t *words)
{
    tb_load_checksum(words, 64);
}

// Keep the saturation and clipping check in one place across both wire formats.
static __attribute__((noinline)) uint32_t pair16(uint32_t lo, uint32_t hi, uint32_t *clipped)
{
    if (lo > 65535U || hi > 65535U) *clipped = 1;
    return (lo > 65535U ? 65535U : lo) | ((hi > 65535U ? 65535U : hi) << 16);
}

// Single producer. The text and protected auxiliary records have distinct
// layouts and checksums. Neither is needed for the primary summary.
static __attribute__((noinline)) void append_daily(const uint32_t words[64], char type)
{
    static char line[544] = "[TB-G2-V4] ";
    static const char digits[] = "0123456789abcdef";
    line[sizeof("[TB-G2-") - 1] = type;
    unsigned pos = sizeof("[TB-G2-V4] ") - 1;
    for (unsigned i = 0; i < 256; ++i) {
        const uint8_t b = ((const uint8_t *)words)[i];
        line[pos++] = digits[b >> 4];
        line[pos++] = digits[b & 15];
    }
    line[pos++] = '\n';
    line[pos] = 0;
    tb321fu_ramoops_append(line);
}

// The sampler is the sole writer. Neither side waits for the other. The
// sysctl handler never performs copyout while holding the snapshot slot.
static unsigned stream_enabled, snapshot_busy;
static uint32_t live_records[192];

// USB can enumerate after the first five samples. Keep only the same three
// records sent by snapshot27. The sampler publishes this entire prefix once
// at the first tick >= 30 s. Missing slots retain their BSS zeroes.
static uint32_t early_records[5 * 192];
static unsigned early_ready;
_Static_assert(sizeof(early_records) == 3840, "early27 wire size");

const uint32_t *tb321fu_ipados27_early(void);
const uint32_t *tb321fu_ipados27_early(void)
{
    return __atomic_load_n(&early_ready, __ATOMIC_ACQUIRE) ? early_records : NULL;
}

static inline void copy_records(uint32_t *out, const uint32_t *primary,
                               const uint32_t *aux, const uint32_t *radio)
{
    memcpy(out, primary, 256);
    memcpy(out + 64, aux, 256);
    memcpy(out + 128, radio, 256);
}

bool tb321fu_ipados27_snapshot(uint32_t out[192]);
bool tb321fu_ipados27_snapshot(uint32_t out[192])
{
    if (!__atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE) ||
        __atomic_exchange_n(&snapshot_busy, 1u, __ATOMIC_ACQUIRE)) return false;
    bool available = live_records[0] != 0;
    if (available) memcpy(out, live_records, sizeof(live_records));
    __atomic_store_n(&snapshot_busy, 0u, __ATOMIC_RELEASE);
    return available;
}

static __attribute__((noinline)) void publish_radio(const uint32_t *primary, const uint32_t *aux)
{
    static uint32_t radio[64];
    radio[0] = primary[0];
    radio[1] = 0x31444152U; // RAD1
    radio[2] = primary[2];
    radio[3] = aux ? primary[3] : 0; // elapsedMs only exists in SUM4
    for (unsigned i = 0; i < 6; ++i) {
        radio[4 + i] = sample[4 + i];
        radio[10 + i] = observed.extra[i];
    }
    tb321fu_ipados27_wifi_stats(radio + 16);
    tb321fu_ipados27_bt_discovery(radio + 32);
    tb321fu_ipados27_display25_stats(radio + 52);
    // IOC 390 uses an independent iterator. Preserve the 256-byte record
    // and keep the original scan results in the low halves. Word 31 marks
    // this layout explicitly, even on boots with no cache requests.
    uint32_t beacon[4], clipped = 0;
    tb321fu_ipados27_beacon_stats(beacon);
    radio[20] = pair16(radio[20], beacon[0], &clipped);
    radio[24] = pair16(radio[24], beacon[1], &clipped);
    radio[27] = pair16(radio[27], beacon[2], &clipped);
    radio[29] = pair16(radio[29], beacon[3], &clipped);
    if (radio[31] > 65535U) clipped = 1;
    radio[31] = 0x39100000U | (clipped << 16) | (radio[31] > 65535U ? 65535U : radio[31]);
    // Include only counts over delivered records. The legacy request counts
    // occupy the lower halves. Saturation is separate from IOC 390 errors.
    clipped = 0;
    tb321fu_ipados27_wifi_filter_stats(beacon);
    for (unsigned i = 0; i < 4; ++i)
        radio[16 + i] = pair16(radio[16 + i], beacon[i], &clipped);
    radio[31] |= clipped << 17;
    if (aux && stream_enabled) {
        // Keep coarseOvershoots and the accumulated wait time full width.
        // The diagnostic counters themselves saturate at UINT16_MAX.
        radio[31] = (radio[31] & 0x0003ffffu) | 0x39300000u;
        clipped = 0;
        // Read this dependent count before its upper bound (IRQ waits).
        uint32_t retries = tb321fu_ipados27_short_retries();
        if (retries == 65535U) clipped = 1;
        radio[32] = pair16(radio[32], retries, &clipped);
        tb321fu_ipados27_repeat_stats(beacon);
        for (unsigned i = 0; i < 4; ++i) {
            if (beacon[i] == 65535U) clipped = 1;
            radio[52 + i] = pair16(radio[52 + i], beacon[i], &clipped);
        }
        radio[31] |= clipped << 18;
        // AUX5 uses AUX4's IRQ slots for latch callbacks. Retain read-only
        // touch service and controller state in live RAD1, without any I/O
        // from the sampler. Never read touch reports or coordinates here.
        uint32_t stage = native_touch_stage_done, irq = native_touch_irq_stats[0];
        uint32_t hid = tb321fu_ipados27_hid_checkpoint();
        clipped = stage > 7u || irq > 15u || hid > 127u;
        uint32_t status = (hid & 127u) | ((stage & 7u) << 8) |
                          (native_touch_split_spi ? 0x800u : 0) | ((irq & 15u) << 12);
        radio[21] = pair16(radio[21], native_touch_irq_stats[1], &clipped);
        radio[25] = pair16(radio[25], native_touch_irq_stats[2], &clipped);
        radio[26] = pair16(radio[26], status, &clipped);
        radio[31] |= clipped << 19;
        // Keep scan commands separate from their successful completions
        // and from receiver ring progress. Bit 23 of word 26 is reserved
        // for saturation of these four pairs, independent of HID status.
        clipped = 0;
        tb321fu_ipados27_bt_receipts(beacon);
        for (unsigned i = 0; i < 4; ++i)
            radio[36 + i] = pair16(radio[36 + i], beacon[i], &clipped);
        radio[26] |= clipped << 23;
    }
    uint32_t audio[6];
    clipped = 0;
    tb321fu_ipados27_audio_stats(audio);
    radio[58] = pair16(sample[54], sample[55], &clipped);
    radio[59] = (audio[0] & 65535u) | (audio[1] << 16);
    radio[60] = pair16(audio[2], audio[3], &clipped);
    radio[61] = pair16(audio[4], audio[5], &clipped);
    radio[62] = primary[63];
    checksum(radio);
    append_daily(radio, 'R');
    if (!aux || !stream_enabled) return;
    // Independent of the live slot: a concurrent snapshot reader cannot
    // cause a gap in the prefix or stall publication.
    if (!__atomic_load_n(&early_ready, __ATOMIC_RELAXED)) {
        const uint32_t sec = primary[2];
        if (sec >= 30) {
            __atomic_store_n(&early_ready, 1u, __ATOMIC_RELEASE);
        } else if (sec && sec % 5 == 0) {
            uint32_t *slot = early_records + (sec / 5 - 1) * 192;
            if (!slot[0]) copy_records(slot, primary, aux, radio);
        }
    }
    if (__atomic_exchange_n(&snapshot_busy, 1u, __ATOMIC_ACQUIRE)) return;
    copy_records(live_records, primary, aux, radio);
    __atomic_store_n(&snapshot_busy, 0u, __ATOMIC_RELEASE);
}

// Bind the SUM4 temperatures and AUX5 sample number to one TSENS
// publication. Never delay a writer. Keep every alarm observed on either
// attempt, even when the temperature pair itself has to be omitted.
static void power_for_progress(uint32_t out[12], struct tb_gov_window *window, uint32_t thermal[4])
{
    thermal[2] = thermal[3] = 0;
    progress_peaks.samples = 0;
    for (unsigned attempt = 0; attempt < 2; ++attempt) {
        const uint32_t before = __atomic_load_n(&tb321fu_thermal_sequence, __ATOMIC_ACQUIRE);
        if (window) tb321fu_ipados27_power_stats_timed(out, window);
        else tb321fu_ipados27_power_stats(out);
        thermal[0] = __atomic_load_n(&tb321fu_thermal_stage, __ATOMIC_ACQUIRE);
        thermal[1] = __atomic_load_n(&tb321fu_thermal_samples, __ATOMIC_ACQUIRE);
        thermal[2] |= __atomic_load_n(&tb321fu_thermal_over_crit, __ATOMIC_ACQUIRE);
        thermal[3] |= __atomic_load_n(&tb321fu_thermal_crit_active, __ATOMIC_ACQUIRE);
        const bool peaks = load_history.peaks_enabled && thermal[0] == 2u && thermal[1] && !(before & 1u);
        if (peaks) {
            for (unsigned g = 0; g < TB_PEAK_GROUPS; ++g)
                progress_peaks.mc[g] = __atomic_load_n(&tb321fu_thermal_peak[g], __ATOMIC_ACQUIRE);
            if (load_history.runs_enabled) {
                for (unsigned i = 0; i < TB_RUN_COUNTERS; ++i)
                    progress_peaks.runs[i] = __atomic_load_n(&tb321fu_thermal_runs[i], __ATOMIC_ACQUIRE);
            }
        }
        const uint32_t after = __atomic_load_n(&tb321fu_thermal_sequence, __ATOMIC_ACQUIRE);
        if (!(before & 1u) && before == after) {
            if (peaks) progress_peaks.samples = thermal[1];
            return;
        }
    }
    // Leave battery, domain and governor measurements from the same read.
    out[0] &= ~3u;
    out[1] = out[2] = 0;
}

static __attribute__((noinline)) void publish_aux(const uint32_t v4[64], const uint32_t v3[64],
                                                  const uint32_t thermal[4])
{
    static uint32_t aux[64];
    aux[0] = v4[0];
    aux[1] = 0x34585541u; // AUX4
    aux[2] = v4[2];
    aux[3] = v4[3];
    aux[4] = tb321fu_ipados27_repeat_count();
    tb321fu_ipados27_gpu_events(aux + 5);
    aux[14] = tb321fu_ipados27_iris_stats(aux + 15);
    for (unsigned i = 0; i < 8; ++i) aux[39 + i] = v3[38 + i];
    aux[47] = processor_avail_count;
    aux[48] = thermal[0];
    aux[49] = thermal[1];
    aux[50] = thermal[2] | __atomic_load_n(&tb321fu_thermal_over_crit, __ATOMIC_ACQUIRE);
    aux[51] = thermal[3] | __atomic_load_n(&tb321fu_thermal_crit_active, __ATOMIC_ACQUIRE);
    aux[52] = tb321fu_cpu_speed_limit_pct;
    for (unsigned i = 0; i < 4; ++i) aux[53 + i] = native_touch_irq_stats[i];
    aux[57] = v3[19];
    aux[58] = v3[20];
    aux[59] = v3[33];
    aux[60] = sample[61];
    aux[61] = sample[62];
    aux[62] = v4[63]; // associate only with the matching CRC-verified primary
    if (v4[2] % 15 == 0 || v4[2] + 5 >= tb321fu_autoreset_deadline_sec) {
        checksum(aux);
        append_daily(aux, 'A');
    }
    // The durable companion uses these four words to distinguish timer
    // arms, coalesced deadlines and actual callbacks. Retain touch in AUX4.
    aux[1] = 0x35585541u; // AUX5
    tb321fu_ipados27_latch_stats(aux + 53);
    checksum(aux);
    tb321fu_g2_publish(v4, aux);
    publish_radio(v4, aux);
}

static __attribute__((noinline)) void publish_daily(const uint32_t *v3, uint64_t start)
{
    static struct tb_daily_services services;
    static struct tb_daily_windows windows;
    static uint32_t v4[64];
    uint64_t hz;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    const uint64_t cut = hz ? counter_now() : 0;
    uint32_t ms = hz ? (uint32_t)((cut - start) * 1000u / hz) : 0;
    tb_daily_pack(v4, v3, sample + 4, &services, ms);
    tb321fu_ipados27_daily_display(v4 + 20);
    static struct tb_gov_window window;
    uint32_t thermal[4];
    power_for_progress(v4 + 34, load_history.governor_enabled ? &window : NULL, thermal);
    uint64_t age_us = UINT64_MAX;
    if (load_history.governor_enabled) {
        const uint64_t now = mach_absolute_time();
        if (window.seq && now >= window.end_ticks)
            age_us = load_microseconds(now - window.end_ticks);
    }
    tb_daily_windows_update(&windows, v4, tb321fu_ipados27_repeat_count());
    checksum(v4);
    if (load_enabled) publish_load(v4, &window, age_us, start, cut, hz);
    append_daily(v4, 'V');
    publish_aux(v4, v3, thermal);
}

static __attribute__((noinline)) void publish_summary(uint32_t storm, bool daily, uint64_t start)
{
    static uint32_t v3[64];
    uint32_t clipped = 0;
    v3[0] = sample[0];
    v3[1] = 0x334d5553U; // SUM3
    v3[2] = sample[2];
    v3[3] = pair16(sample[3], sample[4], &clipped); // proc, launchd
    v3[4] = pair16(sample[5], sample[6], &clipped); // backboardd, SpringBoard
    v3[5] = pair16(sample[7], sample[8], &clipped); // lockdownd, wifid
    v3[6] = pair16(sample[9], (sample[10] & 255U) | ((sample[16] & 255U) << 8), &clipped);
    v3[7] = sample[12]; // dataErrors
    v3[8] = pair16(sample[17], sample[18], &clipped); // opened, closed
    v3[9] = sample[19]; // submitted
    v3[10] = sample[20]; // retired
    v3[11] = sample[21]; // display, format, content, PM
    v3[12] = sample[22]; // accepted
    v3[13] = sample[23]; // rejected
    v3[14] = sample[42]; // retire
    v3[15] = sample[45]; // transfer
    v3[16] = sample[46]; // transferStatus
    v3[17] = sample[24]; // direct
    v3[18] = sample[25]; // mapFailure
    v3[19] = sample[26]; // irq
    v3[20] = sample[27]; // hits
    v3[21] = storm;
    v3[22] = __atomic_load_n(&native_legacy_scan_return[2], __ATOMIC_RELAXED);
    v3[23] = sample[60]; // vsyncHz, INTF1
    v3[24] = sample[51]; // Wi-Fi, scan_rc, linkStatus and linkMask
    v3[25] = sample[56]; // BT, INTF2
    v3[26] = pair16(sample[52], (sample[28] & 255U) | ((sample[32] & 255U) << 8), &clipped);
    v3[27] = sample[53]; // wifiError
    v3[28] = pair16(sample[54], sample[55], &clipped); // scans, bss
    v3[29] = sample[57]; // btError
    v3[30] = sample[58]; // btTx
    v3[31] = sample[59]; // btRx
    v3[32] = (sample[39] & 255U) | ((sample[36] & 255U) << 8) |
        ((sample[41] & 255U) << 16) | ((sample[31] != 0) << 24);
    v3[32] |= (__atomic_load_n(&tb321fu_usb27_halt, __ATOMIC_ACQUIRE) & 127u) << 25;
    v3[33] = sample[40]; // usbIrqs
    v3[34] = pair16(sample[37], sample[38], &clipped); // brightness, blWrites
    v3[35] = sample[34]; // touchFrames
    v3[36] = sample[50]; // touch_rc
    v3[37] = sample[33]; // touchError
    tb321fu_ipados27_hid_stats(&v3[38]); // 38..45
    tb321fu_ipados27_video_stats(&v3[46]); // 46..61
    v3[62] = sample[35]; // touchSent
    v3[11] |= clipped << 26;
    v3[11] |= (tb321fu_ipados27_source_stats() & 31u) << 27;
    if (daily) {
        publish_daily(v3, start);
        return;
    }
    checksum(v3);
    tb321fu_g2_publish(v3, NULL);
    publish_radio(v3, NULL);
}

// One optional copy in the normal text ring. Losing the text cannot invalidate
// SUM3. Keep the same checksum as a standalone SUM2 record for older counters.
static __attribute__((noinline)) void log_summary_v2(void)
{
    static char line[544] = "[TB-G2-V2] ";
    static const char digits[] = "0123456789abcdef";
    unsigned pos = sizeof("[TB-G2-V2] ") - 1;
    checksum(sample);
    for (unsigned i = 0; i < sizeof(sample); ++i) {
        const uint8_t b = ((const uint8_t *)sample)[i];
        line[pos++] = digits[b >> 4];
        line[pos++] = digits[b & 15];
    }
    line[pos++] = '\n';
    line[pos] = 0;
    tb321fu_ramoops_puts(line);
}

// The original wrapper calls this very same publisher with a null detail.
// Never poll a second time or publish its per-ring values.
static __attribute__((noinline)) uint8_t progress_fences(uint32_t opened, uint32_t *submitted, uint32_t *retired)
{
    if (!opened) return TB_FN_UNOPENED;
    uint32_t detail[3] = {0, 0, 4};
    if (native_adreno_fences_detail(submitted, retired, detail)) {
        if (detail[2] != 2) return TB_FN_INVALID;
        return *retired > *submitted ? TB_FN_REVERSED : TB_FN_VALID;
    }
    switch (detail[2]) {
        case 0: return TB_FN_UNPUBLISHED;
        case 1: return TB_FN_BUSY;
        case 3: return TB_FN_UNKNOWN;
        default: return TB_FN_INVALID;
    }
}

static int observe_service(proc_t p, void *arg)
{
    struct services *s = arg;
    ++s->count;
    unsigned index = TB_LOAD_SERVICES;
    // A child may still have its parent's name before exec. Count it as a
    // process, but never let it replace init or invalidate init's CPU sample.
    if (!strcmp(p->p_name, "launchd") && proc_getpid(p) == 1) { s->launchd = 1; index = 0; }
    else if (!strcmp(p->p_name, "backboardd")) { s->backboard = proc_getpid(p); index = 1; }
    else if (!strcmp(p->p_name, "SpringBoard")) { s->spring = proc_getpid(p); index = 2; }
    else if (!strcmp(p->p_name, "lockdownd")) { s->lock = proc_getpid(p); index = 3; }
    else if (!strcmp(p->p_name, "wifid")) { s->wifi = proc_getpid(p); index = 4; }
    else if (!strcmp(p->p_name, "bluetoothd")) { s->bt = proc_getpid(p); index = 5; }
    if (load_enabled && index < TB_LOAD_SERVICES) observe_cpu_service(p, index);
    static const char *const extra[] = {
        "Preferences", "audiomxd", "mediaserverd", "thermalmonitord", "runningboardd", "ReportCrash"
    };
    for (unsigned i = 0; i < sizeof(extra) / sizeof(extra[0]); ++i)
        if (!strcmp(p->p_name, extra[i])) s->extra[i] = (uint32_t)proc_getpid(p);
    return PROC_RETURNED;
}

// The live telemetry switches all use unsigned values. A missing
// argument has the same disabled value as an explicit zero.
static unsigned progress_option(const char *name)
{
    unsigned value = 0;
    return PE_parse_boot_argn(name, &value, sizeof(value)) ? value : 0;
}

static void progress_thread(void *unused, wait_result_t wait)
{
    (void)unused;
    (void)wait;
    // Gate1 starts exactly one producer. Keep buffers off the kernel stack,
    // including space for the radio snapshot when the controller is absent.
    static char line[640];
    static uint32_t irq[8], wifi[12], bt[9], vsync[4];
    unsigned scan_test = 0, trace = 0;
    PE_parse_boot_argn("tb-g2", &trace, sizeof(trace));
    bool daily = trace == 2;
    stream_enabled = daily && progress_option("tb-live") == 1 &&
        tb321fu_autoreset_deadline_sec >= 75 && tb321fu_autoreset_deadline_sec <= 95;
    load_enabled = stream_enabled && tb321fu_autoreset_deadline_sec == 95 &&
        progress_option("tb-sn") == 1 &&
        progress_option("tb-ld") == 1;
    kernel_time_enabled = load_enabled &&
        progress_option("tb-kt") == 1;
    load_history.startup_enabled = kernel_time_enabled &&
        progress_option("tb-su") == 1;
    unsigned governor = 0;
    load_history.governor_enabled = (load_history.startup_enabled &&
        PE_parse_boot_argn("tb-go", &governor, sizeof(governor)) &&
        (governor == 1 || (governor == 2 && tb321fu_ipados27_gov2_enabled()))) ? governor : 0;
    load_history.peaks_enabled = load_history.governor_enabled &&
        progress_option("tb-tp") == 1;
    unsigned detail = 0;
    load_history.idle_enabled = (load_history.peaks_enabled &&
        PE_parse_boot_argn("tb-gi", &detail, sizeof(detail)) &&
        (detail == 1 || detail == 2)) ? detail : 0;
    load_history.runs_enabled = load_history.idle_enabled &&
        progress_option("tb-th") == 1;
    if (!daily) PE_parse_boot_argn("tb-ws", &scan_test, sizeof(scan_test));
    unsigned bt_marks = 0;
    if (load_history.runs_enabled && PE_parse_boot_argn("tb-bm", &bt_marks, sizeof(bt_marks)) &&
        (bt_marks == 1 || bt_marks == 2 || bt_marks == 3)) {
        load_history.bt_enabled = bt_marks;
        tb321fu_ipados27_bt_timing(bt_marks);
    }
    const uint64_t start = daily ? counter_now() : 0;
    load_history.fence_enabled = load_history.bt_enabled == 3 &&
        progress_option("tb-fn") == 1;
    int scan_result = 127, link_status = 0;
    uint32_t links[3] = {};
    thread_set_thread_name(current_thread(), "tb321fu_ipad_progress");
    unsigned sleep_ms = 5000;
    for (unsigned sec = 5; sec <= 180; sec += 5) {
        IOSleep(sleep_ms);
        sleep_ms = 5000;
        if (!__atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE)) break;
        if (!daily && sec > 15 && sec % 15 != 0 && sec + 5 < tb321fu_autoreset_deadline_sec) continue;
        bzero(&observed, sizeof(observed));
        bzero(irq, sizeof(irq));
        bzero(wifi, sizeof(wifi));
        bzero(bt, sizeof(bt));
        bzero(vsync, sizeof(vsync));
        uint32_t closed = 0, submitted = 0, retired = 0;
        service_seen = service_mask = 0;
        startup_events_valid = false;
        proc_iterate(PROC_ALLPROCLIST | PROC_NOWAITTRANS, observe_service, &observed, NULL, NULL);
        native_legacy_dpu_irq_stats(irq);
        tb321fu_ipados27_vsync_stats(vsync);
        tb321fu_ipados27_radio_stats(wifi);
        tb321fu_ipados27_bt_stats(bt);
        uint32_t opened = native_adreno_publish_stats(&closed);
        if (load_history.fence_enabled && sec <= 5 * TB_LOAD_ROWS)
            load_history.fence_pending = progress_fences(opened, &submitted, &retired);
        else if (opened) (void)native_adreno_fences(&submitted, &retired);
        uint32_t fc = 0, formatMask = 0;
        bool asleep = tb321fu_display_is_asleep();
        bool off = native_legacy_panel_off != 0;
        uint32_t milliHz = panel_rate(!off && !asleep, &fc);
        const bool measure_links = sec >= 60 && !off && !asleep &&
            native_legacy_swap_accepted_count && !link_status;
        if (measure_links && !stream_enabled)
            link_status = tb321fu_ipados27_links(links);
        if (sec >= 60 && scan_test == 1 && scan_result == 127 && !wifi[3] && wifi[5] && wifi[7])
            scan_result = tb321fu_ipados27_scan_once();
        for (unsigned i = 0; i < 10; ++i)
            if (native_legacy_formats[i]) formatMask |= 1u << i;
        sample[0] = 0x32474254U;
        sample[1] = 0x324d5553U;
        sample[2] = sec;
        sample[3] = observed.count;  // proc
        sample[4] = (uint32_t)observed.launchd;
        sample[5] = (uint32_t)observed.backboard;
        sample[6] = (uint32_t)observed.spring;
        sample[7] = (uint32_t)observed.lock;
        sample[8] = (uint32_t)observed.wifi;
        sample[9] = (uint32_t)observed.bt;
        sample[10] = native_data_persist_state;  // dataState
        sample[11] = (uint32_t)native_data_persist_present;  // dataPresent
        sample[12] = (uint32_t)native_data_persist_errors;  // dataErrors
        sample[13] = native_gpu_addon_stage;  // addonStage
        sample[14] = native_gpu_addon_status;  // addonStatus
        sample[15] = native_gpu_addon_failed;  // addonFailed
        sample[16] = tb321fu_gpu_stage;  // gpuStage
        sample[17] = opened;  // opened
        sample[18] = closed;  // closed
        sample[19] = submitted;  // submitted
        sample[20] = retired;  // retired
        sample[21] = (native_legacy_stage & 255) | (off << 8) | ((irq[4] != 0) << 9)
            | ((native_legacy_e1_stats[0] != 0) << 10) | (formatMask << 11)
            | ((tb321fu_ipados27_content & 15) << 21) | (asleep << 25);
        sample[22] = native_legacy_swap_accepted_count;  // accepted
        sample[23] = native_legacy_swap_rejected_count;  // rejected
        sample[24] = native_legacy_direct[0];  // direct
        sample[25] = native_legacy_direct[2];  // mapFailure
        sample[26] = irq[0];  // irq
        sample[27] = irq[3];  // hits
        sample[28] = native_hid_stage;  // hid
        sample[29] = native_hid_class_sizes[4];  // classSize
        sample[30] = native_hid_input_meta_status;  // hidStatus
        sample[31] = native_hid_input_events[2];  // hidReady
        sample[32] = native_touch_stage_done;  // touch
        sample[33] = native_touch_error;  // touchError
        sample[34] = native_touch_frames;  // touchFrames
        sample[35] = native_hid_input_events[6];  // touchSent
        sample[36] = tb321fu_bl_stage_live;  // bl
        sample[37] = tb321fu_bl_shown_live;  // brightness
        sample[38] = tb321fu_bl_writes_live;  // blWrites
        sample[39] = tb321fu_usb27_stage;  // usb
        sample[40] = tb321fu_usb27_irqs;  // usbIrqs
        sample[41] = native_adsp_stats[0];  // adsp
        sample[42] = native_legacy_retirement_calls;  // retire
        sample[43] = native_legacy_client_calls;  // client
        sample[44] = native_legacy_client_status;  // clientStatus
        sample[45] = native_legacy_transfer_calls;  // transfer
        sample[46] = native_legacy_transfer_status;  // transferStatus
        sample[47] = native_legacy_rej_reason;  // reject
        sample[48] = native_ufs_dpu_state;  // dpu
        sample[49] = tb321fu_gpu_prereq_mask;  // prereq
        sample[50] = native_hid_input_results[6];  // touch_rc
        sample[51] = (wifi[0] & 255) | (wifi[5] << 8) | ((wifi[6] != 0) << 9)
            | (wifi[7] << 10) | ((wifi[9] != 0) << 11);
        sample[52] = wifi[1];  // wifiDriver
        sample[53] = wifi[2];  // wifiError
        sample[54] = wifi[3];  // scans
        sample[55] = wifi[4];  // bss
        sample[56] = (bt[0] & 255) | ((bt[6] != 0) << 8) | ((bt[7] != 0) << 9) | (bt[8] << 10);
        sample[57] = bt[1];  // btError
        sample[58] = bt[2];  // btTx
        sample[59] = bt[3];  // btRx
        sample[60] = vsync[0] & 4095;  // vsyncHz
        sample[61] = vsync[1];  // vsyncSent
        sample[62] = milliHz;
        // Extended SUM2 record. The low bits retain the original field layout.
        sample[51] |= ((uint32_t)scan_result & 255) << 12 |
            ((uint32_t)link_status & 255) << 20 | (links[0] & 3) << 28;
        sample[56] |= (1u << 11) | ((links[2] & 0xfffffu) << 12);
        sample[60] |= (links[1] & 0xfffffu) << 12;
        publish_summary(irq[2], daily, start);
        if (load_history.bt_enabled && sec == 5 * TB_LOAD_ROWS) tb321fu_ipados27_bt_timing(0);
        // Keep service, CPU, GPU and thermal samples together. On live
        // boots the next record carries the one-time link observation.
        if (stream_enabled && measure_links &&
            sec + 5 < __atomic_load_n(&tb321fu_autoreset_deadline_sec, __ATOMIC_ACQUIRE) &&
            !native_legacy_panel_off && !tb321fu_display_is_asleep()) {
            uint64_t hz;
            __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
            const uint64_t before = counter_now();
            link_status = tb321fu_ipados27_links(links);
            sleep_ms = tb_daily_next_sleep(before, counter_now(), hz);
        }
        if (daily) continue;
        if (sec + 5 >= tb321fu_autoreset_deadline_sec && sec < tb321fu_autoreset_deadline_sec)
            log_summary_v2();
        snprintf(line, sizeof(line), "\n[TB-G2] t=%u links=%d/%u/%u/%u scan_rc=%d\n",
            sec, link_status, links[0], links[1], links[2], scan_result);
        tb321fu_ramoops_puts(line);
        snprintf(line, sizeof(line), "\n[TB-G2] t=%u fc=%u panel_mHz=%u pm=%u/%u/%u path=%u/%u/%u/%u "
            "formats=%u/%u/%u/%u/%u/%u/%u/%u net=%u/%u/%u/%u/%u/%u/%d sk=%u/%u/%u/%u/%u\n",
            sec, fc, milliHz, (unsigned)asleep, (unsigned)off, native_legacy_pm_ordinal,
            irq[4], (unsigned)native_legacy_e1_stats[0], native_legacy_direct[1], tb321fu_ipados27_content,
            native_legacy_formats[0], native_legacy_formats[1], native_legacy_formats[2],
            native_legacy_formats[5], native_legacy_formats[6], native_legacy_formats[7],
            native_legacy_formats[8], native_legacy_formats[9],
            wifi[5], wifi[6], wifi[7], wifi[8], wifi[9], wifi[10], (int)wifi[11],
            bt[4], bt[5], bt[6], bt[7], bt[8]);
        tb321fu_ramoops_puts(line);
        snprintf(line, sizeof(line),
            "\n[TB-G2] t=%u proc=%u launchd=%d backboardd=%d SpringBoard=%d lockdownd=%d wifid=%d bluetoothd=%d "
            "data=%u/%u/%llu/%llu addon=%d/%d/%d gpu=%u/%u/%u/%u/%u\n",
            sec, observed.count, observed.launchd, observed.backboard, observed.spring, observed.lock,
            observed.wifi, observed.bt,
            native_data_persist_state, native_data_persist_header, native_data_persist_present, native_data_persist_errors,
            native_gpu_addon_stage, native_gpu_addon_status, native_gpu_addon_failed,
            tb321fu_gpu_stage, opened, closed, submitted, retired);
        tb321fu_ramoops_puts(line);
        snprintf(line, sizeof(line),
            "[TB-G2] t=%u display=%u/%u/%u/%u direct=%u/%u irq=%u/%u/%u "
            "hid=%u/%u/%d/%u touch=%u/%d/%u/%u bl=%d/%u/%u usb=%d/%u adsp=%d\n",
            sec, native_legacy_stage, native_legacy_frame_count, native_legacy_swap_accepted_count,
            native_legacy_swap_rejected_count, native_legacy_direct[0], native_legacy_direct[2], irq[0], irq[2], irq[3],
            native_hid_stage, native_hid_class_sizes[4], native_hid_input_meta_status, native_hid_input_events[2],
            native_touch_stage_done, native_touch_error, native_touch_frames, native_hid_input_events[6],
            tb321fu_bl_stage_live, tb321fu_bl_shown_live, tb321fu_bl_writes_live, tb321fu_usb27_stage,
            tb321fu_usb27_irqs, native_adsp_stats[0]);
        tb321fu_ramoops_puts(line);
        snprintf(line, sizeof(line),
            "[TB-G2] t=%u retire=%u client=%u/%d transfer=%u/%d reject=%u dpu=%u prereq=%x "
            "touch_rc=%d usb_pm=%u/%u\n",
            sec, native_legacy_retirement_calls, native_legacy_client_calls, native_legacy_client_status,
            native_legacy_transfer_calls, native_legacy_transfer_status, native_legacy_rej_reason,
            native_ufs_dpu_state, tb321fu_gpu_prereq_mask, native_hid_input_results[6],
            tb321fu_usb27_power_ons, tb321fu_usb27_resets);
        tb321fu_ramoops_puts(line);
        snprintf(line, sizeof(line), "[TB-G2] t=%u wifi=%u/%u/%d/%u/%u bt=%u/%d/%u/%u vsync=%u/%u/%u/%u\n",
            sec, wifi[0], wifi[1], (int)wifi[2], wifi[3], wifi[4], bt[0], (int)bt[1], bt[2], bt[3],
            vsync[0], vsync[1], vsync[2], vsync[3]);
        tb321fu_ramoops_puts(line);
    }
    if (load_history.bt_enabled) tb321fu_ipados27_bt_timing(0);
    thread_terminate(current_thread());
}

void tb321fu_ipados27_progress_start(void);
void tb321fu_ipados27_progress_start(void)
{
    thread_t thread = THREAD_NULL;
    if (kernel_thread_start(progress_thread, NULL, &thread) == KERN_SUCCESS) thread_deallocate(thread);
    else tb321fu_ramoops_puts("[TB-G2] progress thread start failed\n");
}
