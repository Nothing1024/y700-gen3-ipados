# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the iPadOS 27 ramoops patch with ordinary memory as both zones."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "patches/xnu-12377/ipados/tb321fu-ipados27-ramoops.patch"


def host_source():
    # Take the real ring and frame writer. Exclude all firmware calls, count
    # each publication at its store barrier and omit cache maintenance.
    text = PATCH.read_text().split("+#define TB321FU_PRAM_SIG", 1)[1]
    text = "+#define TB321FU_PRAM_SIG" + text.split("+static uint64_t\n+tb321fu_smc3", 1)[0]
    lines = text.splitlines()
    if not all(line.startswith("+") for line in lines):
        raise ValueError("expected one contiguous patch insertion")
    source = "\n".join(line[1:] for line in lines)
    source = source.replace('__asm__ volatile ("dsb st" ::: "memory");', "++stamps;")
    return "\n".join(line for line in source.splitlines() if "__asm__" not in line)


HEAD = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
static unsigned stamps;
"""

TEST = r"""
static uint32_t zones[2][TB321FU_ECC_TOTAL / 4 + 3];

static void check_zones(const char *data, uint32_t length)
{
    assert(!memcmp(zones[0], zones[1], sizeof(zones[0])));
    assert(zones[0][0] == TB321FU_PRAM_SIG && zones[0][1] == 0);
    assert(zones[0][2] == TB321FU_ECC_TOTAL);
    for (unsigned i = 0; i < TB321FU_ECC_COPIES; i++) {
        const uint32_t *frame = zones[0] + 3 + i * TB321FU_FRAME_SIZE / 4;
        assert(!memcmp(frame, "T3BLOG01", 8));
        assert(frame[2] == length && frame[3] == ~length);
        assert(!memcmp(frame + 4, data, length));
    }
}

int main(void)
{
    tb321fu_ramoops_con_hdr = zones[0];
    tb321fu_ramoops_pmsg_hdr = zones[1];
    tb321fu_ramoops_con_buf = (uint8_t *)(zones[0] + 3);
    tb321fu_ramoops_pmsg_buf = (uint8_t *)(zones[1] + 3);
    tb321fu_ramoops_putc('a');
    tb321fu_ramoops_putc('\n');
    assert(stamps == 2);
    check_zones("a\n", 2);

    tb321fu_ramoops_append(NULL);
    tb321fu_ramoops_append("");
    tb321fu_ramoops_append("ready\r\n");
    tb321fu_ramoops_append("alive\n");
    assert(stamps == 2);
    check_zones("a\n", 2);
    tb321fu_ramoops_flush();
    tb321fu_ramoops_flush();
    assert(stamps == 4);
    check_zones("a\nready \nalive\n", 15);

    /* Legacy immediate writers can persist an unfinished batch at any time. */
    tb321fu_ramoops_append("sample\n");
    tb321fu_ramoops_puts("panic\n");
    assert(stamps == 6);
    check_zones("a\nready \nalive\nsample\npanic\n", 28);

    /* Cross 1 KiB boundaries and wrap the ring with newline-terminated rows. */
    static char rows[64 * 525];
    char line[526];
    for (unsigned i = 0; i < 64; ++i) {
        memset(line, '0' + i % 10, 524);
        line[524] = '\n';
        line[525] = '\0';
        memcpy(rows + 525 * i, line, 525);
        tb321fu_ramoops_append(line);
    }
    assert(stamps == 6);
    tb321fu_ramoops_flushing = 1;
    tb321fu_ramoops_flush();
    assert(stamps == 6);
    tb321fu_ramoops_flushing = 0;
    tb321fu_ramoops_flush();
    assert(stamps == 8);
    check_zones(rows + sizeof(rows) - TB321FU_LOG_CAP, TB321FU_LOG_CAP);

    tb321fu_ramoops_frozen = 1;
    tb321fu_ramoops_append("late\n");
    tb321fu_ramoops_puts("late\n");
    tb321fu_ramoops_flush();
    assert(stamps == 8);
    assert(tb321fu_ramoops_pos == 28 + sizeof(rows));
    return 0;
}
"""


class RamoopsAppendTests(unittest.TestCase):
    def test_batched_and_immediate_writers(self):
        env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "ramoops"
            subprocess.run(["clang", "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c", "-", "-o", exe], env=env, check=True,
                           input=HEAD + host_source() + TEST, text=True)
            subprocess.run([exe], env=env, check=True)


if __name__ == "__main__":
    unittest.main()
