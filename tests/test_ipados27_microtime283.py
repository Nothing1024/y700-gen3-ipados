# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the iPadOS clock patch without a kernel checkout or SDK headers."""
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / 'patches/xnu-12377/ipados-series'
PATCH = SERIES.parent / 'ipados/tb321fu-ipados27-microtime.patch'

# The patch consumes the remainder after whole seconds have been removed.
# Keep the old divisor in scope so a regression runs and fails numerically.
DRIVER = r'''
typedef unsigned int uint32_t;
typedef unsigned long long uint64_t;
#define USEC_PER_SEC 1000000ULL
extern int scanf(const char *, ...);
extern int printf(const char *, ...);

int main(void) {
    uint64_t ticks;
    uint32_t rtclock_sec_divisor;
    while (scanf("%llu%u", &ticks, &rtclock_sec_divisor) == 2) {
        uint64_t abstime = ticks % rtclock_sec_divisor;
        uint32_t rtclock_usec_divisor = rtclock_sec_divisor / USEC_PER_SEC;
        (void)rtclock_usec_divisor;
        uint32_t slot, *microsecs = &slot;
        PATCH_BODY
        printf("%u\n", slot);
    }
    return 0;
}
'''


class Microtime283(unittest.TestCase):
    def test_ipados_only(self):
        config = tomllib.loads((ROOT / 'board.toml').read_text())
        uses = []
        for profile, settings in {'default': config, **config['os_overrides']}.items():
            for entry in settings.get('kernel', {}).get('patch_series', []):
                owner, _, path = entry.partition(':')
                if owner != 'device':
                    continue
                series = ROOT / path
                for line in series.read_text().splitlines():
                    name = line.partition('#')[0].strip()
                    if name and (series.parent / name).resolve() == PATCH.resolve():
                        uses.append((profile, series))
        expected = [('ipados-27.0.1-24A446', SERIES)]
        if config.get('board', {}).get('os_profile') == 'ipados-27.0.1-24A446':
            expected = [('default', SERIES), ('ipados-27.0.1-24A446', SERIES)]
        self.assertEqual(uses, expected)

    def test_microsecond_slot(self):
        self.assertTrue(PATCH.is_file(), PATCH.name)
        diff = PATCH.read_text().splitlines()
        self.assertEqual(sum(s.startswith('@@ ') for s in diff), 1)
        self.assertEqual([s for s in diff if s.startswith('+++ ')], ['+++ b/osfmk/arm/rtclock.c'])
        body = '\n'.join(s[1:] for s in diff if s.startswith('+') and not s.startswith('+++ '))
        self.assertIn('*microsecs', body)
        for mode in ('DEVELOPMENT', 'DEBUG', 'RELEASE'):
            with self.subTest(mode=mode):
                self.check_mode(body, mode)

    def check_mode(self, body, mode):
        env = os.environ.copy()
        env.pop('SDKROOT', None)
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'microtime'
            subprocess.run(['clang', '-std=c11', '-D' + mode + '=1', '-nostdinc', '-fno-modules', '-Wall', '-Werror',
                            '-x', 'c', '-', '-o', exe], env=env, text=True, check=True,
                           input=DRIVER.replace('PATCH_BODY', body), timeout=30)
            if mode == 'RELEASE':
                data = '18 19200000\n19 19200000\n19000000 19200000\n19200000 19200000\n'
                values = subprocess.check_output([exe], env=env, input=data, text=True, timeout=10)
                # Keep the comparison build identical, including its old rounding artifact.
                self.assertEqual(values.splitlines(), ['0', '1', '1000000', '0'])
                return
            for hz in (19_200_000, 24_000_000, 1_000_000, 2**32 - 1, 32_768, 1):
                ticks = [hz - 1, hz, hz + 1, 0, 1, 18, 19, 20, 2 * hz - 1, 65 * hz, 2**64 - 1]
                if hz == 19_200_000:
                    ticks.extend([18_999_999, 19_000_000, 19_000_001])
                data = ''.join(f'{t} {hz}\n' for t in ticks)
                values = subprocess.check_output([exe], env=env, input=data, text=True, timeout=10)
                slots = [int(x) for x in values.splitlines()]
                self.assertEqual(len(slots), len(ticks))
                # Python can convert the full tick count without a 64-bit intermediate overflow.
                for t, slot in zip(ticks, slots):
                    self.assertIn(slot, range(1_000_000), (hz, t))
                    self.assertEqual(t // hz * 1_000_000 + slot, t * 1_000_000 // hz, (hz, t))
                    if hz == 24_000_000:
                        self.assertEqual(slot, (t % hz) // 24, t)


if __name__ == '__main__':
    unittest.main()
