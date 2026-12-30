# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Public scheduler gauges and expired wake counters with synthetic Mach and transport calls."""
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

vm = runpy.run_path(str(Path(__file__).with_name('test_ipados27_hostvm_wire26.py')))
TOOL, ENV, build = (vm[key] for key in ('TOOL', 'ENV', 'build'))
FLAGS = ['-DTB_SENSOR_STATS=1', '-DTB_LOAD_STATS=1', '-DTB_STARTUP_STATS=1',
         '-DTB_HOST_VM=1', '-DTB_HOST_SCHED=1']


class HostSchedOptions(unittest.TestCase):
    def test_dependency_and_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            for host, sched in ((False, True), (True, 0), (True, 1), (True, '0'), (True, None)):
                with self.assertRaises(ValueError):
                    build(tmp, sensors=True, load_stats=True, startup_stats=True, host_vm=host, host_sched=sched)
            args = [sys.executable, TOOL/'build.py', '--output', tmp, '--sensors',
                    '--load-stats', '--startup-stats', '--host-sched']
            run = subprocess.run(args, env=ENV, capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn('--host-sched requires --host-vm', run.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_opt_in_only(self):
        calls = []

        def capture(args, **kwargs):
            if args[:2] == ('xcrun', 'clang'):
                calls.append([x for x in args if str(x).startswith('-DTB_')])
                raise InterruptedError
            self.assertEqual(args[:2], ('xcrun', '--sdk'))
            return subprocess.CompletedProcess(args, 0, stdout='/mock/sdk\n')

        with patch('subprocess.run', side_effect=capture), tempfile.TemporaryDirectory() as tmp:
            for opts in ({}, {'host_sched': False}, {'host_sched': True}):
                with self.assertRaises(InterruptedError):
                    build(tmp, sensors=True, load_stats=True, startup_stats=True, host_vm=True, **opts)
            cli = ['build.py', '--output', tmp, '--sensors', '--load-stats', '--startup-stats',
                   '--host-vm', '--host-sched']
            with patch.object(sys, 'argv', cli), self.assertRaises(InterruptedError):
                runpy.run_path(str(TOOL/'build.py'), run_name='__main__')
        self.assertEqual(calls, [FLAGS[:-1], FLAGS[:-1], FLAGS, FLAGS])


SCHED = r"""
#include <mach/processor_set.h>
enum { Name = 13 };
static unsigned defaults, granted, stats, releases;
static kern_return_t fake_default(host_t host, processor_set_name_t *name) {
    assert(host == Host && *name == MACH_PORT_NULL && ++defaults == pages);
    if (fault("default_error")) return KERN_INVALID_ARGUMENT;
    if (fault("null")) return KERN_SUCCESS;
    if (fault("dead")) { *name = MACH_PORT_DEAD; return KERN_SUCCESS; }
    if (fault("late_name")) elapsed = 12000000000ull;
    ++granted;
    *name = Name;
    return KERN_SUCCESS;
}
static kern_return_t fake_stats(processor_set_name_t name, processor_set_flavor_t flavor,
                                processor_set_info_t data, mach_msg_type_number_t *count) {
    assert(name == Name && flavor == PROCESSOR_SET_LOAD_INFO && *count == PROCESSOR_SET_LOAD_INFO_COUNT);
    assert(++stats == granted && granted == releases + 1);
    if (fault("late_stats")) elapsed = 12000000000ull;
    if (fault("slow_stats")) elapsed += 5000000;
    if (fault("short")) --*count;
    if (fault("long")) ++*count;
    processor_set_load_info_data_t sample = {
        .task_count = fault("zero_tasks") ? 0 : fault("wide") ? INT32_MAX : (int)group(),
        .thread_count = fault("bad_threads") ? -1 : 93,
        .load_average = fault("negative_load") ? -1 : fault("wide") ? INT32_MAX : 13245,
        .mach_factor = fault("negative_factor") ? -1 : fault("wide") ? 0 : 125
    };
    memcpy(data, &sample, sizeof(sample));
    return fault("stats_error") ? -303 : KERN_SUCCESS;
}
static kern_return_t fake_drop(mach_port_t task, mach_port_t port) {
    if (port != Name) return fake_return(task, port);
    assert(task == Task && ++releases == granted);
    return fault("drop_error") ? KERN_INVALID_ARGUMENT : KERN_SUCCESS;
}
#define processor_set_default fake_default
#define processor_set_statistics fake_stats
"""

CHECK = r"""
    const int no_name = fault("default_error") || fault("null") || fault("dead");
    const int invalid = no_name || no_host || fault("short") || fault("long") ||
        fault("zero_tasks") || fault("bad_threads") || fault("negative_load") || fault("negative_factor");
    const unsigned status = fault("stats_error") ? (uint32_t)-303 :
        (fault("default_error") || fault("drop_error")) ? KERN_INVALID_ARGUMENT :
        invalid ? KERN_FAILURE : 0;
    assert(defaults == pages && stats == granted && releases == granted);
    if (group() == 2) assert(granted == defaults - no_name);
    assert(row[49] == status);
    assert(row[50] == (status ? 0 : fault("wide") ? INT32_MAX : group()));
    assert(row[51] == (status ? 0 : 93));
    assert(row[52] == (status ? 0 : fault("wide") ? INT32_MAX : 13245));
    assert(row[53] == (status || fault("wide") ? 0 : 125));
    for (unsigned i = 0; i < 4; ++i) {
        const uint64_t v = expired_status ? 0 : i == 0 ? UINT64_MAX :
            i == 1 && fault("wide") ? 0 : counter(5 + i);
        assert(row[54 + 2*i] == (uint32_t)v && row[55 + 2*i] == v >> 32);
    }
"""


def harness():
    # Retain the existing transport, partial sends, two requests per tick,
    # wrapped clock, stale checks, CRC and independent SYS1/CPU2 boundaries.
    source = vm['host_vm_harness']()
    for before, after in (
        ('TBG2SNS2', 'TBG2SNS3'),
        ('row[18] == 1234', 'row[18] == (fault("slow_stats") ? 6234 : 1234)'),
        ('static void check_vm(', SCHED + '\nstatic void check_vm('),
        ('#define mach_port_deallocate fake_return', '#define mach_port_deallocate fake_drop'),
        ('memcpy(output, &power, sizeof(power));', '''
            power.task_interrupt_wakeups = UINT64_MAX;
            power.task_platform_idle_wakeups = fault("wide") ? 0 : counter(6);
            power.task_timer_wakeups_bin_1 = counter(7);
            power.task_timer_wakeups_bin_2 = counter(8);
            memcpy(output, &power, sizeof(power));'''),
        ('for (unsigned i = 49; i <= 61; ++i) assert(!row[i]);', CHECK),
        ('if (fault("deadline")) {', '''
            if (fault("deadline") || fault("late_name") || fault("late_stats")) {
                assert(granted == releases && stats == 1 + (unsigned)fault("late_stats"));
                assert(defaults == 2u - fault("deadline"));'''),
    ):
        assert source.count(before) == 1
        source = source.replace(before, after)
    return source


@unittest.skipUnless(sys.platform == 'darwin', 'requires Apple public SDKs')
class HostSchedReplay(unittest.TestCase):
    def test_sdk(self):
        sdk = subprocess.check_output(['xcrun','--sdk','iphoneos','--show-sdk-path'], env=ENV, text=True).strip()
        cmd = ['xcrun','clang','-target','arm64e-apple-ios27.0','-isysroot',sdk,'-std=c11',
               '-Os','-Wall','-Wextra','-Werror','-fsyntax-only',TOOL/'telemetry.c']
        subprocess.run([*cmd,*FLAGS], env=ENV, check=True)
        bad = subprocess.run([*cmd,FLAGS[-1]], env=ENV, text=True, capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn('SNS3 scheduler statistics require SNS2',bad.stderr)

    def test_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/'replay'
            args = ['-std=c11','-O1','-Wall','-Wextra','-Werror','-I',TOOL,*FLAGS,'-DFRAME=6784',
                    '-DSIMULATE_REV3=0','-x','c','-','-o',output]
            # LLVM bitcode can also run the replay with no native executable.
            lli = shutil.which('lli')
            tools = Path(lli).resolve().parent if lli else None
            if tools and (tools/'clang').is_file() and (tools/'llvm-nm').is_file():
                sdk = subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'], env=ENV, text=True).strip()
                cc = [tools/'clang','-isysroot',sdk,'-emit-llvm','-c','-fsanitize=undefined,local-bounds',
                      '-fsanitize-trap=all']
                reader = tools/'llvm-nm'
                execute = [lli,output]
            else:
                cc = ['xcrun','clang','-fsanitize=address,undefined','-fno-sanitize-recover=all']
                reader = 'nm'
                execute = [output]
            subprocess.run([*cc,*args], env=ENV, input=harness().encode(), check=True)
            imports = {s.lstrip('_') for s in subprocess.check_output([reader,'-u',output],env=ENV,text=True).split()}
            self.assertFalse(imports & {'bind','socket','send','accept','connect','sysctlbyname','mach_host_self',
                'mach_port_deallocate','mach_task_self_','mach_timebase_info','host_page_size','host_statistics',
                'host_statistics64','processor_set_default','processor_set_statistics','clock_gettime_nsec_np'})
            for case in ('ok','wide','slow_stats','no_host','default_error','null','dead','short','long','zero_tasks',
                         'bad_threads','negative_load','negative_factor','stats_error','drop_error','deadline',
                         'late_name','late_stats','vm_denied','expired_denied','expired_short','expired_long',
                         'overflow','base_error','denom_zero'):
                with self.subTest(case=case):
                    subprocess.run([*execute,case],check=True,env=ENV,timeout=5)


if __name__ == '__main__':
    unittest.main()
