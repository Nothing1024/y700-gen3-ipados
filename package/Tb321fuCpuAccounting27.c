// SPDX-License-Identifier: BSD-2-Clause-Patent
// Built using the same processor definitions as the XNU scheduler.
#include <kern/clock.h>
#include <kern/host_statistics.h>
#include <kern/processor.h>
#include <kern/task.h>
#include <machine/machine_routines.h>
#include "Tb321fuLoad27.h"

extern _Atomic uint64_t ml_cpu_up_processors;

// These counters already exist in the board's UFS storage implementation.
// The sampler never initiates storage traffic or changes a UFS setting.
extern volatile uint64_t native_ufs_block_reads, native_ufs_read_ticks;
extern volatile uint64_t native_ufs_store_rd_ops, native_ufs_store_rd_ticks;
extern volatile uint64_t native_ufs_store_wr_ops, native_ufs_store_wr_ticks;
extern volatile uint64_t native_ufs_store_sync_ops, native_ufs_store_sync_ticks;
extern volatile uint64_t native_ufs_irqs, native_ufs_irq_sleeps;

uint64_t tb321fu_ipados27_load_us(uint64_t ticks);
uint64_t tb321fu_ipados27_load_us(uint64_t ticks)
{
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(ticks, &ns);
    return ns / 1000u;
}

static inline uint64_t io_count(const volatile uint64_t *count)
{
    return __atomic_load_n(count, __ATOMIC_RELAXED);
}

void tb321fu_ipados27_startup_counters(uint32_t *row);
void tb321fu_ipados27_startup_counters(uint32_t *row)
{
    // NativeUfs uses generic timer ticks for root block reads, but Mach
    // absolute time for store operations. Both are elapsed, not CPU, time.
    uint64_t hz;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));
    const uint64_t ticks = io_count(&native_ufs_read_ticks);
    if (hz && ticks <= UINT64_MAX / 1000000u) {
        const uint64_t root[] = {io_count(&native_ufs_block_reads), ticks * 1000000u / hz};
        tb_startup_group(row, 1, root, 2);
    }
    const uint64_t store[] = {
        io_count(&native_ufs_store_rd_ops), tb321fu_ipados27_load_us(io_count(&native_ufs_store_rd_ticks)),
        io_count(&native_ufs_store_wr_ops), tb321fu_ipados27_load_us(io_count(&native_ufs_store_wr_ticks)),
        io_count(&native_ufs_store_sync_ops), tb321fu_ipados27_load_us(io_count(&native_ufs_store_sync_ticks)),
    };
    tb_startup_group(row, 2, store, 6);
    const uint64_t irq[] = {io_count(&native_ufs_irqs), io_count(&native_ufs_irq_sleeps)};
    tb_startup_group(row, 3, irq, 2);
    // Same cumulative counters as get_host_vm_stats(). Read once per tick.
    const uint64_t vm[] = {
        counter_load(&vm_statistics_faults), counter_load(&vm_statistics_pageins),
        counter_load(&vm_statistics_pageouts), counter_load(&vm_statistics_cow_faults),
        counter_load(&vm_statistics_zero_fill_count), counter_load(&vm_statistics_compressions),
        counter_load(&vm_statistics_decompressions),
    };
    tb_startup_group(row, 4, vm, 7);
}

void tb321fu_ipados27_cpu_counters(uint32_t *r, unsigned kernel_time);
void tb321fu_ipados27_cpu_counters(uint32_t *r, unsigned kernel_time)
{
    // The lifetime of kernel_task covers the entire capture. Recount does
    // not charge idle threads to it. System calls remain with their callers.
    if (kernel_time) {
        uint64_t us = UINT64_MAX;
        if (kernel_task) {
            const struct recount_times_mach times = recount_task_times(kernel_task);
            if (times.rtm_user <= UINT64_MAX - times.rtm_system)
                us = tb321fu_ipados27_load_us(times.rtm_user + times.rtm_system);
        }
        tb_load_kernel_task(r, us);
    }
    // Match recount_processor_usage's _fix_time_precision in the target
    // build. With no precise split XNU reports all active time as user.
#if PRECISE_USER_KERNEL_TIME
    r[5] = 1;
#endif
    const int last = ml_get_max_cpu_number();
    for (int i = 0; i < TB_LOAD_CORES && i <= last; ++i) {
        const uint64_t bit = 1ULL << i;
        if (!(os_atomic_load(&ml_cpu_up_processors, acquire) & bit)) continue;
        processor_t cpu = cpu_to_processor(i);
        if (!cpu) continue;
        struct recount_usage usage = {};
        uint64_t idle = 0;
        recount_processor_usage(&cpu->pr_recount, &usage, &idle);
        const struct recount_times_mach times = recount_usage_times_mach(&usage);
        const uint64_t entries = os_atomic_load(&cpu->pr_recount.rpr_idle_count, relaxed);
        if (!(os_atomic_load(&ml_cpu_up_processors, acquire) & bit)) continue;
        tb_load_core(r, (unsigned)i, tb321fu_ipados27_load_us(times.rtm_user),
                     tb321fu_ipados27_load_us(times.rtm_system), tb321fu_ipados27_load_us(idle), entries);
    }
}
