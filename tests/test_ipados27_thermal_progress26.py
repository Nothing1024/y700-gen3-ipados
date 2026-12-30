# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the real SUM4 and AUX4/5 code without hardware or a real clock."""
from math import comb
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / 'package'


def extract(source, name):
    start, = [m.start() for m in re.finditer(r'^static [^\n]*?\b' + name + r'\(', source, re.M)]
    return source[start:source.index('\n}', start) + 2]


@unittest.skipUnless(shutil.which('clang'), 'clang and zlib required')
class PowerPublication(unittest.TestCase):
    def compile(self, *, sweep=False):
        source = (PACKAGE / 'Tb321fuIpados27Progress.c').read_text()
        code = '\n'.join(extract(source, n) for n in ('power_for_progress', 'publish_aux', 'publish_daily'))
        counter = '__asm__ volatile("mrs %0, cntfrq_el0" : "=r"(hz));'
        self.assertEqual(code.count(counter), 1)
        code = code.replace(counter, 'hz = 1000;')
        fixture = (HERE / 'ipados27-thermal-progress26.c.in').read_text()
        if sweep:
            fixture = fixture.split('// BOARD\n')[0]
            fixture = fixture.replace('static void produce(', 'static void boundary(void);\nstatic void produce(')
            for stmt in ('unsigned n = tb321fu_thermal_samples;', 'if (when == twice ||',
                         'if (when == before_aux)', 'if (when == before_crc)', 'if (when == after_crc ||'):
                self.assertEqual(fixture.count(stmt), 1)
                fixture = fixture.replace(stmt, 'boundary();\n    ' + stmt)
            fixture += (HERE / 'ipados27-thermal-sweep26.c.in').read_text()
        self.assertEqual(fixture.count('// BOARD\n'), 1)
        unit = fixture.replace('// BOARD\n', code + '\n')
        with tempfile.TemporaryDirectory() as tmp:
            env = {k:v for k,v in os.environ.items() if k != 'SDKROOT'}
            exe = Path(tmp) / 'check'
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1', '-I', PACKAGE,
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-fno-omit-frame-pointer', '-x', 'c', '-', '-lz', '-o', exe],
                           input=unit, text=True, check=True, env=env, timeout=60)
            return subprocess.check_output([exe], env=env, text=True, timeout=30)

    def test_interleaving(self):
        emitted, valid, missing, retry, steps, alerts = map(int, self.compile(sweep=True).split())
        self.assertEqual(emitted, valid + missing)
        self.assertEqual(emitted, 2 * comb(28, 4) + comb(44, 4))
        self.assertTrue(valid and missing and retry and steps and alerts)

    def test_thermal_epochs_and_alarms(self):
        rows = self.compile().splitlines()
        self.assertEqual(len(rows), 39)
        found = set()
        for line in rows:
            mode, case, *values = line.split()
            found.add((mode, case))
            reads, mask, cpu, gpu, stage, epoch, over, critical, speed, latest = map(int, values)
            with self.subTest(mode=mode, case=case):
                retried = case in ('inside', 'twice', 'next_alert', 'finish_early', 'held_odd')
                self.assertEqual(reads, 1 + int(retried))
                self.assertEqual(stage, 2)
                self.assertLessEqual(epoch, latest)
                self.assertEqual(epoch, 83 if case == 'twice' else 82 if retried and case != 'held_odd' else 81)
                self.assertEqual(mask, {'twice':0, 'held_odd':0, 'empty':0, 'cpu_only':1, 'gpu_only':2}.get(case, 3))
                self.assertEqual(cpu, 79000 + (epoch-81)*2000 if mask & 1 else 0)
                self.assertEqual(gpu, 61000 + (epoch-81)*1000 if mask & 2 else 0)
                alarm = case in ('inside', 'twice', 'before_crc', 'after_crc', 'before_aux', 'first_alert', 'next_alert')
                self.assertEqual((critical, speed), (int(alarm), 68 if alarm else 100))
                required = {'first_alert':3, 'next_alert':6, 'twice':6}.get(case, 2 if alarm else 0)
                self.assertEqual(over, required)
        self.assertEqual(len(found), len(rows))


if __name__ == '__main__':
    unittest.main()
