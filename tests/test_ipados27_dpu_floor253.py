# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Display bandwidth publication, first request, standby and wake in memory."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def between(text, start, stop):
    i = text.index(start)
    return text[i:text.index(stop, i)]


def function(text, start):
    return between(text, start, '\n}') + '\n}'


def source(pkg):
    power, cpu, vote, display = (
        (pkg / f).read_text() for f in (
            'Tb321fuDpuPower.cpp', 'Tb321fuCpuFreq.cpp',
            'PadRpmhVote.cpp', 'Tb321fuDisplayPerf27.h'))
    init = power[power.index('    gActiveDdrKbps = targetDdrKbps;'):]
    init = init[init.index('    gErr = 0;\n') + len('    gErr = 0;\n'):]
    parts = [
        between(power, 'struct MdpOpp {', 'struct MmioWin {'),
        function(vote, 'extern "C" uint32_t opd2404_rpmh_encode_bcm('),
        function(power, 'static bool voteDisplayDdrFloor('),
        function(power, 'extern "C" void tb321fu_dpu_power_apply_ddr_floor('),
        function(power, 'extern "C" void tb321fu_dpu_power_set_standby('),
        'static auto *floor_fn=tb321fu_dpu_power_apply_ddr_floor;',
        '#define tb321fu_dpu_power_apply_ddr_floor (*floor_fn)',
        '#define KERNEL 1',
        function(display, 'static inline void ensureDdrFloor()'),
        '#undef KERNEL',
        between(cpu, 'constexpr unsigned kDdrLevels =', 'inline uint32_t rd32('),
        'static void tick(unsigned wantDdr){',
        'constexpr bool crit=false,kImmediateCeilings=true; constexpr unsigned maxDdr=9;',
        between(cpu, 'if (gDdrEnable && gDdr.ready) {', 'if (winNs >= 5000000000ull)'),
        '}',
        'static void finishInit(unsigned reqHz){ constexpr unsigned afterKhz=514000,overrideOpp=0;',
        init[:init.index('IOLog("TB321FU_DPU_PWR ok boot_khz=')],
        '#endif',
        '}',
    ]
    harness = Path(__file__).with_name('ipados27_dpu_floor253.cpp').read_text()
    return harness.replace('// BOARD', '\n'.join(parts))


class DpuFloor253(unittest.TestCase):
    def test_first_floor_and_wake(self):
        pkg = Path(__file__).resolve().parents[1] / 'package'
        env = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'floor'
            subprocess.run([env.get('CXX', 'clang++'), '-std=c++17', '-O1', '-pthread',
                            '-DTB321FU_IPADOS27=1', '-Wall', '-Wextra', '-Werror',
                            '-fno-modules', '-fsanitize=address,undefined',
                            '-fno-sanitize-recover=all', '-I', str(pkg),
                            '-x', 'c++', '-', '-o', str(exe)],
                           input=source(pkg), text=True, check=True, env=env,
                           cwd=tmp, timeout=30)
            for mode in ('init', 'directions', 'failures', 'lateWake', 'retryBudget', 'concurrent'):
                with self.subTest(mode=mode):
                    subprocess.run([str(exe), mode], check=True, cwd=tmp, timeout=10, env=env)


if __name__ == '__main__':
    unittest.main()
