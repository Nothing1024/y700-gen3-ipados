# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the optional SNS2 aggregate counters with synthetic Mach and transport calls."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


wire = runpy.run_path(str(Path(__file__).with_name('test_ipados27_startup_wire26.py')))
TOOL, ENV, build = (wire[key] for key in ('TOOL', 'ENV', 'build'))


class HostVmOptions(unittest.TestCase):
    def test_requires_startup_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            for startup, vm in ((False, True), (True, 1), (True, 0), (True, '0'), (True, None)):
                with self.assertRaises(ValueError):
                    build(tmp, sensors=True, load_stats=True, startup_stats=startup, host_vm=vm)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_opt_in(self):
        calls = []

        def capture(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                calls.append([x for x in args if str(x).startswith('-DTB_')])
                raise InterruptedError
            return subprocess.CompletedProcess(args, 0, stdout='/mock-sdk\n')

        with patch('subprocess.run', side_effect=capture), tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(InterruptedError):
                build(tmp, sensors=True, load_stats=True, startup_stats=True, host_vm=True)
        self.assertEqual(calls, [['-DTB_SENSOR_STATS=1', '-DTB_LOAD_STATS=1',
                                  '-DTB_STARTUP_STATS=1', '-DTB_HOST_VM=1']])


MOCK = r"""
#include <stddef.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
// Model the older SDK's full count as well as the installed SDK's default.
// In both cases the 24A446 kernel supports REV3 at most.
#if SIMULATE_REV3
#undef HOST_VM_INFO64_COUNT
#define HOST_VM_INFO64_COUNT 62
#endif
_Static_assert(HOST_VM_INFO64_REV0_COUNT == 24 && HOST_VM_INFO64_REV1_COUNT == 38,
               "VM revision sizes in 32-bit words");
_Static_assert(offsetof(vm_statistics64_data_t, internal_page_count) == 140 &&
               offsetof(vm_statistics64_data_t, swapped_count) == 152,
               "REV1 includes all requested fields");
static unsigned hosts, returned, pages, vm_reads, expired_reads, bases;
static const char *scenario;
static unsigned group(void) { return (tick + 1) / 2; }
static int fault(const char *name) { return group() == 2 && !strcmp(name, scenario); }
static uint64_t fake_ns(void) {
    return ((1ull << 32) - 11000 + 5000ull * tick) * 1000000 + elapsed;
}

enum { Host = 11, Task = 12 };
static host_t fake_host(void) {
    assert(++hosts == group() && tick % 2);
    elapsed = fault("deadline") ? 12000000000ull : 1234567;
    return fault("no_host") ? MACH_PORT_NULL : Host;
}
static kern_return_t fake_return(mach_port_t task, mach_port_t host) {
    assert(task == Task && host == Host && ++returned == pages);
    return KERN_SUCCESS;
}
static kern_return_t fake_page(host_t host, vm_size_t *size) {
    assert(host == Host && ++pages == returned + 1);
    *size = fault("page_zero") ? 0 : fault("page_large") ? 1ull << 32 :
            fault("page_8k") ? 8192 : fault("page_4k") ? 4096 : 16384;
    return fault("page_error") ? KERN_INVALID_ARGUMENT : KERN_SUCCESS;
}
static uint64_t counter(unsigned i) {
    return ((0xabcdef00ull + i) << 32) | (group() * 100 + i);
}
static kern_return_t fake_vm(host_t host, host_flavor_t flavor, host_info64_t output,
                             mach_msg_type_number_t *count) {
    assert(host == Host && flavor == HOST_VM_INFO64);
    assert(*count == 38 && *count <= HOST_VM_INFO64_COUNT);
    ++vm_reads;
    vm_statistics64_data_t vm = {
        .free_count = 601, .speculative_count = 102, .active_count = 103,
        .inactive_count = 104, .wire_count = 105, .internal_page_count = 106,
        .external_page_count = 107, .compressor_page_count = 108, .purgeable_count = 109,
        .zero_fill_count = counter(0), .faults = counter(1), .reactivations = counter(2),
        .purges = counter(3), .pageins = counter(4), .pageouts = counter(5),
        .compressions = counter(6), .decompressions = counter(7),
    };
    memcpy(output, &vm, *count * sizeof(integer_t));
    if (fault("vm_short")) --*count;
    if (fault("vm_long")) ++*count;
    return fault("vm_denied") ? KERN_PROTECTION_FAILURE : KERN_SUCCESS;
}
static kern_return_t fake_expired(host_t host, host_flavor_t flavor, host_info_t output,
                                  mach_msg_type_number_t *count) {
    assert(host == Host && flavor == HOST_EXPIRED_TASK_INFO && *count == TASK_POWER_INFO_COUNT);
    assert(++expired_reads == pages);
    task_power_info_data_t power = {.total_user = 23, .total_system = 23};
    if (fault("wide") || fault("overflow")) power.total_user = power.total_system = UINT64_MAX;
    memcpy(output, &power, sizeof(power));
    if (fault("expired_short")) --*count;
    if (fault("expired_long")) ++*count;
    return fault("expired_denied") ? KERN_PROTECTION_FAILURE : KERN_SUCCESS;
}
static kern_return_t fake_base(mach_timebase_info_t base) {
    ++bases;
    base->numer = fault("numer_zero") ? 0 : 125;
    base->denom = fault("denom_zero") ? 0 : 3;
    if (fault("wide")) base->numer = base->denom = UINT32_MAX;
    if (fault("overflow")) base->numer = UINT32_MAX;
    return fault("base_error") ? KERN_INVALID_ARGUMENT : KERN_SUCCESS;
}
static void check_vm(const uint32_t *row) {
    const int no_host = fault("no_host");
    const int bad_page = fault("page_zero") || fault("page_large") ||
                         fault("page_error") || fault("page_8k");
    const int bad_expired = fault("expired_short") || fault("expired_long") || fault("expired_denied");
    const unsigned vm_status = fault("page_error") ? KERN_INVALID_ARGUMENT :
        fault("vm_denied") ? KERN_PROTECTION_FAILURE :
        (no_host || bad_page || fault("vm_short") || fault("vm_long")) ? KERN_FAILURE : 0;
    const unsigned expired_status = fault("base_error") ? KERN_INVALID_ARGUMENT :
        fault("expired_denied") ? KERN_PROTECTION_FAILURE :
        (no_host || bad_expired || fault("numer_zero") || fault("denom_zero") ||
         fault("overflow")) ? KERN_FAILURE : 0;
    assert(hosts == group() && pages == returned && pages == expired_reads);
    if (group() == 2) {
        assert(pages == 2u - no_host && vm_reads == pages - bad_page);
        assert(bases == pages - bad_expired);
    }
    for (unsigned i = 6; i <= 16; ++i) assert(!row[i]);
    assert(row[17] == (group() * 2 - 1) * 5000u - 11000u && row[18] == 1234);
    assert(row[19] == (vm_status ? 0 : fault("page_4k") ? 4096 : 16384));
    assert(row[20] == vm_status && row[21] == expired_status);
    for (unsigned i = 0; i < 9; ++i) assert(row[22 + i] == (vm_status ? 0 : i ? 101 + i : 601));
    for (unsigned i = 0; i < 8; ++i) {
        const uint64_t value = vm_status ? 0 : counter(i);
        assert(row[31 + 2*i] == (uint32_t)value && row[32 + 2*i] == value >> 32);
    }
    // (23 + 23) * 125 / 3000 = 1 us. For "wide" the 65-bit sum fits after conversion.
    const uint64_t us = expired_status ? 0 : fault("wide") ? 36893488147419103ull : 1;
    assert(row[47] == (uint32_t)us && row[48] == us >> 32);
    for (unsigned i = 49; i <= 61; ++i) assert(!row[i]);
}
#undef mach_task_self
#define mach_task_self() Task
#define mach_host_self fake_host
#define mach_port_deallocate fake_return
#define host_page_size fake_page
#define host_statistics64 fake_vm
#define host_statistics fake_expired
#define mach_timebase_info fake_base
#define clock_gettime_nsec_np(clock) fake_ns()
"""


def host_vm_harness():
    # Keep the previous sysctl, partial-send and archive checks. Two requests per
    # snapshot straddle a 32-bit clock wrap. The first request at tick 7 loses SNS.
    source = wire['HARNESS']
    for old, new in (
        ('static size_t used;', 'static size_t used; static uint64_t elapsed;'),
        ('assert(tick <= 12);', 'elapsed = 0; assert(tick <= 19);'),
        ('#define clock_gettime_nsec_np(clock) (tick * 10000000000ull)', MOCK),
        ('(tick + 1) * 5', '(group() + 1) * 5'),
        ('row[5] = tick + 1;', 'row[5] = group() + 1;'),
        ('tick == 8', 'tick == 7'),
        ('TBG2SNS1', 'TBG2SNS2'),
        ('row[63] == crc32_record(row));', 'row[63] == crc32_record(row)); check_vm(row);'),
        ('int main(void) {', 'int main(int argc, char **argv) { assert(argc == 2); scenario = argv[1];'),
        ('assert(tick == (FRAME > 1024 ? 10 : 12)', '''
    if (fault("deadline")) {
        assert(tick == 3 && sensors == 3 && returned == 2 && loads == 2 && accepts == 2);
        return 0;
    }
    assert(tick == 19'''),
    ):
        assert old in source
        source = source.replace(old, new)
    return source


@unittest.skipUnless(sys.platform == 'darwin', 'requires Darwin public headers')
class HostVmReplay(unittest.TestCase):
    def test_installed_sdk(self):
        self.replay(0)

    def test_legacy_sdk_count(self):
        self.replay(1)

    def replay(self, legacy):
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'replay'
            subprocess.run(['xcrun', 'clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-I', TOOL,
                            '-DTB_SENSOR_STATS=1', '-DTB_LOAD_STATS=1', '-DTB_STARTUP_STATS=1',
                            f'-DSIMULATE_REV3={legacy}', '-DTB_HOST_VM=1', '-DFRAME=6784', '-x', 'c', '-', '-o', exe],
                           env=ENV, input=host_vm_harness().encode(), check=True)
            imports = set(subprocess.check_output(['nm', '-u', exe], text=True, env=ENV).split())
            self.assertFalse(imports & {'_sysctlbyname', '_bind', '_socket', '_connect', '_send',
                                        '_accept', '_mach_host_self', '_mach_port_deallocate',
                                        '_mach_task_self_', '_mach_timebase_info', '_host_page_size',
                                        '_host_statistics', '_host_statistics64', '_clock_gettime_nsec_np'})
            for mode in ('ok', 'no_host', 'page_zero', 'page_large', 'page_error', 'page_4k',
                         'page_8k', 'vm_short',
                         'vm_long', 'vm_denied', 'expired_short', 'expired_long', 'expired_denied',
                         'numer_zero', 'denom_zero', 'base_error', 'wide', 'overflow', 'deadline'):
                with self.subTest(mode=mode):
                    subprocess.run([exe, mode], check=True, env=ENV, timeout=5)


if __name__ == '__main__':
    unittest.main()
