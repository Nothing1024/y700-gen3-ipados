// SPDX-License-Identifier: BSD-2-Clause-Patent
// Optional timed iPadOS probe. One connection receives one fixed record set.
// No requests, runtime configuration, device identifiers or file access.
#include <sys/types.h>
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <netinet/in.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#if TB_GPU_FENCES && (TB_GPU_FENCES != 1 || TB_BT_COMMIT != 1)
#error "FNS1 status requires TB_BT_COMMIT=1 and TB_GPU_FENCES=1"
#endif
#if TB_BT_COMMIT && (TB_BT_COMMIT != 1 || TB_BT_ACCEPT != 1 || TB_BT_TIMING != 1)
#error "BTT3 history requires TB_BT_TIMING=1, TB_BT_ACCEPT=1 and TB_BT_COMMIT=1"
#endif
#if TB_BT_ACCEPT && (TB_BT_ACCEPT != 1 || TB_BT_TIMING != 1)
#error "BTT2 history requires TB_BT_TIMING=1 and TB_BT_ACCEPT=1"
#endif
#if TB_BT_TIMING && (TB_BT_TIMING != 1 || TB_THERMAL_RUNS != 1)
#error "BTT1 history requires THR1 history and TB_BT_TIMING=1"
#endif
#if TB_THERMAL_RUNS && !TB_IDLE_DETAIL
#error "THR1 history requires IDL1 history"
#endif
#if TB_IDLE_DETAIL && !TB_THERMAL_PEAKS
#error "IDL1 history requires TMP1 history"
#endif
#if TB_THERMAL_PEAKS && !TB_GOVERNOR_STATS
#error "TMP1 history requires GOV1 history"
#endif
#if TB_GOVERNOR_STATS && !TB_HOST_SCHED
#error "GOV1 history requires SNS3 scheduler statistics"
#endif
#if TB_HOST_SCHED && !TB_HOST_VM
#error "SNS3 scheduler statistics require SNS2 host statistics"
#endif
#if TB_HOST_VM
#if !TB_STARTUP_STATS
#error "SNS2 host statistics require SYS1 history"
#endif
#include <stddef.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#if TB_HOST_SCHED
#include <mach/processor_info.h>
#include <mach/processor_set.h>
#endif
#endif
#if TB_STARTUP_STATS && !TB_LOAD_STATS
#error "SYS1 history requires CPU load history"
#endif
#if TB_LOAD_STATS && !TB_SENSOR_STATS
#error "CPU1 history requires SNS1 framing"
#endif

struct snapshot {
    uint32_t words[3][64];
};
_Static_assert(sizeof(struct snapshot) == 768, "snapshot27 ABI");

struct early_history {
    struct snapshot slots[5];
};
_Static_assert(sizeof(struct early_history) == 3840, "early27 ABI");

static uint64_t now_ms(void)
{
    return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1000000;
}

static uint32_t crc32_record(const uint32_t words[64])
{
    const uint8_t *bytes = (const uint8_t *)words;
    uint32_t crc = ~0u;
    for (unsigned i = 0; i < 252; ++i) {
        crc ^= bytes[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

static int coherent(const struct snapshot *out)
{
    static const char *const tags[] = {"TBG2SUM4", "TBG2AUX5", "TBG2RAD1"};
    const uint32_t *primary = out->words[0];
    // Match decode_live's sample cadence, count and AUX5 presence semantics.
    if (!primary[2] || primary[2] > 180 || !primary[3] ||
        primary[2] != (primary[5] & 0xffffu) * 5 || out->words[1][14] > 1) return 0;
    for (unsigned i = 0; i < 3; ++i) {
        const uint32_t *row = out->words[i];
        if (memcmp(row, tags[i], 8) || crc32_record(row) != row[63] ||
            row[2] != primary[2] || row[3] != primary[3] ||
            (i && row[62] != primary[63])) return 0;
    }
    return 1;
}

// 1 = coherent, 0 = not published, -1 = invalid or unavailable.
static int read_snapshot(struct snapshot *out)
{
    size_t size = sizeof(*out);
    if (sysctlbyname("kern.tb321fu.snapshot27", out, &size, NULL, 0) != 0)
        return (errno == EAGAIN || errno == ENOENT || errno == EINTR) ? 0 : -1;
    return size == sizeof(*out) && coherent(out) ? 1 : -1;
}

static int read_early(struct early_history *out, uint32_t live_ms)
{
    size_t size = sizeof(*out);
    if (sysctlbyname("kern.tb321fu.early27", out, &size, NULL, 0) != 0)
        return (errno == EAGAIN || errno == ENOENT || errno == EINTR) ? 0 : -1;
    if (size != sizeof(*out)) return -1;
    static const struct snapshot empty;
    uint32_t previous_ms = 0;
    for (unsigned i = 0; i < 5; ++i) {
        const struct snapshot *s = &out->slots[i];
        if (!memcmp(s, &empty, sizeof(*s))) continue; // whole missing slot only
        const uint32_t *primary = s->words[0];
        if (!coherent(s) || primary[2] != 5u * (i + 1) ||
            primary[3] <= previous_ms || primary[3] >= live_ms) return -1;
        previous_ms = primary[3];
    }
    return previous_ms != 0;
}

static int open_listener(uint16_t port)
{
    const struct sockaddr_in address = {
        .sin_len = sizeof(address), .sin_family = AF_INET,
        .sin_addr.s_addr = htonl(INADDR_LOOPBACK), .sin_port = htons(port)
    };
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    if (fcntl(fd, F_SETFL, O_NONBLOCK) < 0 ||
        bind(fd, (const struct sockaddr *)&address, sizeof(address)) || listen(fd, 2)) {
        close(fd);
        return -1;
    }
    return fd;
}

static int send_once(int listener, const void *sample, size_t size)
{
    struct sockaddr_in peer = {0};
    socklen_t len = sizeof(peer);
    int fd = accept(listener, (struct sockaddr *)&peer, &len);
    if (fd < 0) return 0;
    const int yes = 1;
    size_t sent = 0;
    if (sample && len == sizeof(peer) && peer.sin_family == AF_INET &&
        peer.sin_addr.s_addr == htonl(INADDR_LOOPBACK) &&
        !setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes))) {
        const uint8_t *bytes = (const uint8_t *)sample;
        while (sent < size) {
            ssize_t n = send(fd, bytes + sent, size - sent, MSG_DONTWAIT);
            if (n <= 0) break; // Never wait on a peer. Host rejects incomplete frames.
            sent += (size_t)n;
        }
    }
    close(fd);
    return sent == size;
}

#if TB_HOST_VM
// All wire fields are little endian. 64-bit counters start on odd word
// boundaries, so store two words without an unaligned uint64_t access.
static void store_counter(uint32_t *out, uint64_t value)
{
    out[0] = (uint32_t)value;
    out[1] = (uint32_t)(value >> 32);
}

static kern_return_t collect_vm(host_t host, uint32_t *row, uint64_t limit)
{
    vm_size_t page = 0;
    kern_return_t kr = host_page_size(host, &page);
    if (kr != KERN_SUCCESS) return kr;
    if (page != 4096 && page != 16384) return KERN_FAILURE;
    if (limit && now_ms() >= limit) return KERN_FAILURE;
    vm_statistics64_data_t vm = {0};
    // REV1 includes all required counters. Newer SDKs have a larger full
    // structure than the kernel, which returns the highest revision it knows.
    mach_msg_type_number_t count = HOST_VM_INFO64_REV1_COUNT;
    kr = host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&vm, &count);
    if (kr != KERN_SUCCESS) return kr;
    if (count != HOST_VM_INFO64_REV1_COUNT) return KERN_FAILURE;

    row[19] = (uint32_t)page;
    row[22] = vm.free_count; // Includes speculative_count.
    row[23] = vm.speculative_count;
    row[24] = vm.active_count;
    row[25] = vm.inactive_count;
    row[26] = vm.wire_count;
    row[27] = vm.internal_page_count;
    row[28] = vm.external_page_count;
    row[29] = vm.compressor_page_count;
    row[30] = vm.purgeable_count;
    store_counter(row + 31, vm.zero_fill_count);
    store_counter(row + 33, vm.faults);
    store_counter(row + 35, vm.reactivations);
    store_counter(row + 37, vm.purges);
    store_counter(row + 39, vm.pageins);
    store_counter(row + 41, vm.pageouts);
    store_counter(row + 43, vm.compressions);
    store_counter(row + 45, vm.decompressions);
    return KERN_SUCCESS;
}

static kern_return_t collect_expired(host_t host, uint32_t *row)
{
    task_power_info_data_t power = {0};
    mach_msg_type_number_t count = TASK_POWER_INFO_COUNT;
    kern_return_t kr = host_statistics(host, HOST_EXPIRED_TASK_INFO, (host_info_t)&power, &count);
    if (kr != KERN_SUCCESS) return kr;
    if (count != TASK_POWER_INFO_COUNT) return KERN_FAILURE;
    mach_timebase_info_data_t base = {0};
    kr = mach_timebase_info(&base);
    if (kr != KERN_SUCCESS) return kr;
    if (!base.numer || !base.denom) return KERN_FAILURE;
    // A 65-bit sum times the 32-bit numerator fits before division.
    const __uint128_t ticks = (__uint128_t)power.total_user + power.total_system;
    const __uint128_t us = ticks * base.numer / ((uint64_t)base.denom * 1000);
    if (us > UINT64_MAX) return KERN_FAILURE;
    store_counter(row + 47, (uint64_t)us);
#if TB_HOST_SCHED
    // Lifetime counters booked on exit. Keep the same validity as words 47..48.
    store_counter(row + 54, power.task_interrupt_wakeups);
    store_counter(row + 56, power.task_platform_idle_wakeups);
    store_counter(row + 58, power.task_timer_wakeups_bin_1);
    store_counter(row + 60, power.task_timer_wakeups_bin_2);
#endif
    return KERN_SUCCESS;
}

#if TB_HOST_SCHED
static kern_return_t collect_sched(host_t host, uint32_t *row, uint64_t until)
{
    if (now_ms() >= until) return KERN_FAILURE;
    processor_set_name_t name = MACH_PORT_NULL;
    kern_return_t kr = processor_set_default(host, &name);
    if (kr != KERN_SUCCESS) return kr;
    if (!MACH_PORT_VALID(name)) return KERN_FAILURE;

    processor_set_load_info_data_t gauges = {0};
    mach_msg_type_number_t count = PROCESSOR_SET_LOAD_INFO_COUNT;
    kr = now_ms() >= until ? KERN_FAILURE :
        processor_set_statistics(name, PROCESSOR_SET_LOAD_INFO, (processor_set_info_t)&gauges, &count);
    kern_return_t drop = mach_port_deallocate(mach_task_self(), name);
    if (kr != KERN_SUCCESS) return kr;
    if (drop != KERN_SUCCESS) return drop;
    if (count != PROCESSOR_SET_LOAD_INFO_COUNT || gauges.task_count <= 0 ||
        gauges.thread_count <= 0 || gauges.load_average < 0 || gauges.mach_factor < 0)
        return KERN_FAILURE;

    // Gauges may decrease. Preserve the SDK's raw fixed-point scale.
    _Static_assert(LOAD_SCALE == 1000, "SNS3 load scale");
    row[50] = (uint32_t)gauges.task_count;
    row[51] = (uint32_t)gauges.thread_count;
    row[52] = (uint32_t)gauges.load_average;
    row[53] = (uint32_t)gauges.mach_factor;
    return KERN_SUCCESS;
}
#endif

static void add_host_vm(uint32_t row[64], uint64_t until, int advance)
{
    // The event loop accepts strictly increasing nonzero primary ticks.
    // Cache even denied or short replies. Never retry to defeat rate limits.
#if TB_HOST_SCHED
    static uint32_t cached_t, cached[62 - 17];
#else
    (void)until;
    static uint32_t cached_t, cached[32];
#endif
    if (cached_t != row[2]) {
        const uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        if (advance && start / 1000000 >= until) return;
        row[17] = (uint32_t)(start / 1000000);
        const host_t host = mach_host_self();
        if (MACH_PORT_VALID(host)) {
            // During advance sampling, stop starting queries once a previous
            // synchronous call has crossed the current deadline.
            row[20] = advance && now_ms() >= until ? KERN_FAILURE :
                (uint32_t)collect_vm(host, row, advance ? until : 0);
            row[21] = advance && now_ms() >= until ? KERN_FAILURE :
                (uint32_t)collect_expired(host, row);
#if TB_HOST_SCHED
            row[49] = (uint32_t)collect_sched(host, row, until);
#endif
            (void)mach_port_deallocate(mach_task_self(), host);
        } else {
            row[20] = row[21] = KERN_FAILURE;
#if TB_HOST_SCHED
            row[49] = KERN_FAILURE;
#endif
        }
        const uint64_t stop = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        const uint64_t us = stop >= start ? (stop - start) / 1000 : 0;
        row[18] = us <= UINT32_MAX ? (uint32_t)us : UINT32_MAX;
        memcpy(cached, row + 17, sizeof(cached));
        cached_t = row[2];
    } else {
        memcpy(row + 17, cached, sizeof(cached));
    }
    row[63] = crc32_record(row);
}
#endif

#if TB_SENSOR_STATS
struct sensor_packet {
    struct snapshot sample;
    uint32_t stats[64];
};
_Static_assert(sizeof(struct sensor_packet) == 1024, "SNS1 framing");

static void add_sensor_counts(struct sensor_packet *packet, const struct snapshot *sample)
{
    packet->sample = *sample;
    uint32_t *row = packet->stats;
    const uint32_t *primary = sample->words[0];
    memset(row, 0, sizeof(packet->stats));
#if TB_HOST_SCHED
    memcpy(row, "TBG2SNS3", 8);
#elif TB_HOST_VM
    memcpy(row, "TBG2SNS2", 8);
#else
    memcpy(row, "TBG2SNS1", 8);
#endif
    row[2] = primary[2];
    row[3] = primary[3];
    row[62] = primary[63];
    uint32_t data[15] = {0};
    size_t size = sizeof(data);
    errno = 0;
    if (sysctlbyname("kern.tb321fu.sensorcounts27", data, &size, NULL, 0) != 0)
        row[4] = errno ? (uint32_t)errno : EIO;
    else if (size != sizeof(data))
        row[4] = EMSGSIZE;
    else if (data[0] != row[2] || data[1] != row[3] || data[2] != row[62])
        row[4] = EINTR; // The next five-second interval arrived in between reads.
    else
        memcpy(row + 5, data + 3, 12 * sizeof(uint32_t));
#if !TB_HOST_VM
    row[63] = crc32_record(row);
#endif
}
#endif

#if TB_LOAD_STATS
struct load_packet {
    struct sensor_packet prefix;
#if TB_GPU_FENCES
    // One opaque FNS1 block after the entire BTT3 archive, in the same read.
    uint8_t history[18 * (192 + 128 + 64 + 60 + 64 + 68 + 48) + 28];
#elif TB_BT_COMMIT
    // The same read now ends in 18 opaque BTT3 slots instead of BTT2.
    uint8_t history[18 * (192 + 128 + 64 + 60 + 64 + 68 + 48)];
#elif TB_BT_ACCEPT
    // Replace the BTT1 tail with 18 opaque BTT2 slots. No additional read.
    uint8_t history[18 * (192 + 128 + 64 + 60 + 64 + 68 + 44)];
#elif TB_BT_TIMING
    // Same read and prefix, followed by all 18 BTT1 slots.
    uint8_t history[18 * (192 + 128 + 64 + 60 + 64 + 68 + 40)];
#elif TB_THERMAL_RUNS
    // A single loadhistory27 read. Preserve even malformed THR1 slots for host validation.
    uint8_t history[18 * (192 + 128 + 64 + 60 + 64 + 68)];
#elif TB_IDLE_DETAIL
    // One loadhistory27 read, in CPU2, SYS1, GOV1, TMP1, IDL1 order.
    uint8_t history[18 * 192 + 18 * 128 + 18 * 64 + 18 * 60 + 18 * 64];
#elif TB_THERMAL_PEAKS
    // One loadhistory27 read, in CPU2, SYS1, GOV1, TMP1 order.
    uint8_t history[18 * 192 + 18 * 128 + 18 * 64 + 18 * 60];
#elif TB_GOVERNOR_STATS
    uint8_t history[18 * 192 + 18 * 128 + 18 * 64];
#elif TB_STARTUP_STATS
    // One sysctl result contains all CPU2 slots followed by all SYS1 slots.
    uint8_t history[18 * 192 + 18 * 128];
#else
    uint8_t history[18][192];
#endif
};
_Static_assert(sizeof(struct load_packet) <= 12 * 1024, "load packet exceeds 12 KiB");
#if TB_GPU_FENCES
_Static_assert(sizeof(struct load_packet) == 12284, "BTT3 and FNS1 framing");
#elif TB_BT_COMMIT
_Static_assert(sizeof(struct load_packet) == 12256, "THR1 and BTT3 framing");
#elif TB_BT_ACCEPT
_Static_assert(sizeof(struct load_packet) == 12184, "THR1 and BTT2 framing");
#elif TB_BT_TIMING
_Static_assert(sizeof(struct load_packet) == 12112, "THR1 and BTT1 framing");
#elif TB_THERMAL_RUNS
_Static_assert(sizeof(struct load_packet) == 11392, "CPU2, SYS1, GOV1, TMP1, IDL1 and THR1 framing");
#elif TB_IDLE_DETAIL
_Static_assert(sizeof(struct load_packet) == 10168, "CPU2, SYS1, GOV1, TMP1 and IDL1 framing");
#elif TB_THERMAL_PEAKS
_Static_assert(sizeof(struct load_packet) == 9016, "CPU2, SYS1, GOV1 and TMP1 framing");
#elif TB_GOVERNOR_STATS
_Static_assert(sizeof(struct load_packet) == 7936, "CPU2, SYS1 and GOV1 framing");
#elif TB_STARTUP_STATS
_Static_assert(sizeof(struct load_packet) == 6784, "CPU2 and SYS1 framing");
#else
_Static_assert(sizeof(struct load_packet) == 4480, "CPU1 framing");
#endif

static void add_load_history(struct load_packet *packet)
{
    // Forward the fixed archive verbatim. The kernel owns slot order and CRCs.
    // Clear before reuse and discard even the written part of a failed read.
    size_t size = sizeof(packet->history);
    memset(packet->history, 0, sizeof(packet->history));
    if (sysctlbyname("kern.tb321fu.loadhistory27", packet->history, &size, NULL, 0) != 0 ||
        size != sizeof(packet->history))
        memset(packet->history, 0, sizeof(packet->history));
}
#endif

static int serve(uint16_t port, uint16_t early_port, unsigned lifetime_ms, unsigned startup_ms, unsigned stale_ms)
{
    const uint64_t start = now_ms(), deadline = start + lifetime_ms;
    uint64_t fresh_until = start + startup_ms;
    uint32_t last_t = 0, last_elapsed = 0;
#if TB_HOST_SCHED
    int live_delivered = 0;
#endif
    struct pollfd listeners[2] = {{.fd = -1, .events = POLLIN}, {.fd = -1, .events = POLLIN}};
    struct pollfd *live = &listeners[0], *early = &listeners[1];
    unsigned lookups = 3, transfers = 3;
    struct early_history history;
    int status = 0;
    for (;;) {
        struct snapshot sample = {0};
        int valid = read_snapshot(&sample);
        uint64_t now = now_ms();
        if (now >= deadline || now >= fresh_until) break;
        if (valid < 0) {
            status = 1;
            break;
        }
        int advanced = 0;
        if (valid) {
            uint32_t t = sample.words[0][2], elapsed = sample.words[0][3];
            if (t != last_t || elapsed != last_elapsed) {
                if (t <= last_t || elapsed <= last_elapsed) {
                    status = 1;
                    break;
                }
                fresh_until = now + stale_ms;
                advanced = 1;
                last_t = t;
                last_elapsed = elapsed;
            }
            if (live->fd < 0) {
                live->fd = open_listener(port);
                if (live->fd < 0) return 1;
            }
        }
        const uint64_t until = fresh_until < deadline ? fresh_until : deadline;
#if TB_HOST_SCHED
        // Only a complete live reply activates advance sampling. With a pending
        // request, the normal path below already samples in this same iteration.
        if (live_delivered && advanced && last_t <= 95 && !(live->revents & POLLIN)) {
            if (now_ms() >= until) break;
            // Warm only the Mach cache. A request still reads a fresh primary,
            // sensor counts and archive, and binds them to the current checksum.
            uint32_t scratch[64] = {[2] = last_t};
            add_host_vm(scratch, until, 1);
            if (now_ms() >= until) break;
        }
#endif
        // Re-sample on each accepted connection. Never reuse an older frame
        // during a transient sysctl error, or after progress has stopped.
#if TB_SENSOR_STATS
        if (live->revents & POLLIN) {
#if TB_LOAD_STATS
            static struct load_packet packet;
            if (valid) {
                add_sensor_counts(&packet.prefix, &sample);
                if (now_ms() >= until) break;
#if TB_HOST_VM
                add_host_vm(packet.prefix.stats, until, 0);
                if (now_ms() >= until) break;
#endif
                add_load_history(&packet);
                if (now_ms() >= until) break;
            }
#else
            struct sensor_packet packet;
            if (valid) add_sensor_counts(&packet, &sample);
#endif
#if TB_HOST_SCHED
            if (send_once(live->fd, valid ? &packet : NULL, sizeof(packet))) live_delivered = 1;
#else
            send_once(live->fd, valid ? &packet : NULL, sizeof(packet));
#endif
        }
#else
        if (live->revents & POLLIN) send_once(live->fd, valid ? &sample : NULL, sizeof(sample));
#endif
        live->revents = 0;
        // The optional early archive must never stall or shorten the live stream.
        // At most one lookup per new tick. Older kernels have no early27 OID.
        if (last_t > 55 || (early->revents & (POLLERR | POLLHUP | POLLNVAL))) transfers = 0;
        if (transfers && last_t >= 30 && advanced && lookups) {
            --lookups;
            int available = read_early(&history, last_elapsed);
            if (available < 0) lookups = 0;
            if (available > 0 && now_ms() < until) {
                early->fd = open_listener(early_port);
                lookups = 0;
            }
        }
        if (transfers && (early->revents & POLLIN)) {
            --transfers;
            int available = valid ? read_early(&history, last_elapsed) : 0;
            if (now_ms() >= until) break;
            if (send_once(early->fd, available > 0 ? &history : NULL, sizeof(history)) ||
                available < 0) transfers = 0;
        }
        if (!transfers && early->fd >= 0) {
            close(early->fd);
            early->fd = -1;
        }
        early->revents = 0;
        now = now_ms();
        if (now >= until) break;
        int delay = (int)(until - now > 500 ? 500 : until - now);
        int rc = poll(listeners, early->fd >= 0 ? 2 : live->fd >= 0 ? 1 : 0, delay);
        if ((rc < 0 && errno != EINTR) || (live->revents & (POLLERR | POLLHUP | POLLNVAL))) {
            status = 1;
            break;
        }
    }
    if (early->fd >= 0) close(early->fd);
    if (live->fd >= 0) close(live->fd);
    return status;
}

int main(void)
{
#if TB_LOAD_STATS
    return serve(43271, 43279, 95000, 25000, 12000);
#else
    return serve(43271, 43279, 120000, 25000, 12000);
#endif
}
