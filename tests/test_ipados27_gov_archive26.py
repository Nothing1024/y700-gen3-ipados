# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Use the production cache, producer and receiver together on a host."""
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'package'


class GovernorArchive(unittest.TestCase):
    @unittest.skipUnless(shutil.which('clang++'), 'clang++ is required')
    def test_read_only_handler_all_five_lengths(self):
        source = (PACKAGE / 'Tb321fuDiagSysctl.cpp').read_text()
        begin = source.index('static int sysctl_tb321fu_load_history SYSCTL_HANDLER_ARGS')
        handler = source[begin:source.index('\n}', begin) + 2]
        model = r'''
#include "Tb321fuLoad27.h"
#include <cerrno>
#include <cstdio>
#include <initializer_list>
struct Request { void *newptr; unsigned sent; };
static unsigned length, calls;
static unsigned tb321fu_ipados27_load_history(uint32_t *) { ++calls; return length; }
#define SYSCTL_HANDLER_ARGS (void *oidp, void *arg1, unsigned arg2, Request *req)
#define SYSCTL_OUT(r, data, n) ((r)->sent = (n), 0)
// HANDLER
int main() {
    Request q = {};
    q.newptr = &q;
    const auto read = [&]() { return sysctl_tb321fu_load_history(nullptr, nullptr, 0, &q); };
    if (read() != EPERM || q.sent || calls) return 1;
    q.newptr = nullptr;
    if (read() != ENOENT || q.sent || calls != 1) return 2;
    for (length = 1; length <= 10240; ++length) {
        q.sent = 0;
        const bool legal = length == 3456 || length == 5760 || length == 6912 || length == 7992 || length == 9144;
        const int code = read();
        if (code != (legal ? 0 : EIO) || q.sent != (legal ? length : 0) || calls != length + 1) {
            fprintf(stderr, "Unexpected response to %u bytes, code %d, delivered %u\n", length, code, q.sent);
            return 3;
        }
    }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / 'handler'
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-O2',
                            '-I', str(PACKAGE), '-x', 'c++', '-', '-o', str(exe)],
                           text=True, input=model.replace('// HANDLER', handler), check=True, timeout=30)
            subprocess.run([str(exe)], check=True, timeout=10)

    @unittest.skipUnless(shutil.which('clang++'), 'clang++ is required')
    def test_cache_and_archive(self):
        source = (PACKAGE / 'Tb321fuCpuFreq.cpp').read_text()
        begin = source.index('uint32_t governorUs(')
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'publish.inc').write_text(source[begin:source.index('#endif', begin)])
            exe = folder / 'check'
            subprocess.run(['clang++', '-std=c++20', '-Wall', '-Wextra', '-Werror', '-pthread',
                            '-DTB321FU_IPADOS27=1', '-Wsign-conversion', '-Wdeprecated-volatile',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-O2',
                            '-I', str(PACKAGE), '-I', str(folder), str(PACKAGE / 'Tb321fuDailyPower27.cpp'),
                            str(ROOT / 'tests/test-ipados27-gov-archive26.cpp'), '-o', str(exe)],
                           check=True, timeout=90)
            data = subprocess.check_output([str(exe)], timeout=60)
        self.assertEqual(len(data), 3456 + 5760 + 6912 + 7992 + 9144)
        detail, data = data[-9144:], data[:-9144]
        latest, data = data[-7992:], data[:-7992]
        self.assertEqual(detail[:7992], latest)
        full = latest[:6912]
        self.assertEqual(data[-6912:], full)
        self.assertEqual(data[:3456], full[:3456])
        self.assertEqual(data[3456:-6912], full[:5760])
        with patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]):
            import tb321fu_ipados27_governor_stats as gov
        history = full[5760:]
        self.assertEqual(gov.merge(gov.EMPTY, history, 90), history)
        for i in range(18):
            idle = detail[7992+64*i:8056+64*i]
            self.assertEqual(idle[:8], b'TBG2IDL1')
            self.assertEqual(struct.unpack_from('<II', idle, 8), (5 * (i + 1), 17000 + 5000 * i))
            self.assertEqual(struct.unpack('<II', idle[-8:]), (0xb0010000 + i, zlib.crc32(idle[:-4])))
            self.assertEqual(struct.unpack('<10I', idle[16:56]), (0,) * 10 if i < 3 else (
                i, 8 if i % 3 == 2 else 0, 32 if i % 3 else 0, i+1 if i % 3 else 0,
                i+3 if i % 3 else 0, 7, i+5, i+1, 3, i+1))
            peak = latest[6912+60*i:6972+60*i]
            self.assertEqual(peak[:8], b'TBG2TMP1')
            self.assertEqual(struct.unpack_from('<II', peak, 8), (5 * (i + 1), 17000 + 5000 * i))
            self.assertEqual(struct.unpack('<II', peak[-8:]), (0xb0010000 + i, zlib.crc32(peak[:-4])))
            self.assertEqual(struct.unpack('<I8i', peak[16:52]), (0,) * 9 if i in (0, 9) else
                             (10+i, *((g-1)*15000 + i*100 for g in range(7)), -(1 << 31)))
            for offset, size, magic in [(0, 192, b'CPU2'), (3456, 128, b'SYS1'), (5760, 64, b'GOV1')]:
                pos = offset + size * i
                row = full[pos:pos + size]
                self.assertEqual(row[:8], b'TBG2' + magic)
                self.assertEqual(struct.unpack_from('<II', row, 8), (5 * (i + 1), 17000 + i * 5000))
                self.assertEqual(struct.unpack('<II', row[-8:]), (0xb0010000 + i, zlib.crc32(row[:-4])))
            values = struct.unpack('<10I', row[16:56])
            self.assertEqual(values, (0,) * 10 if i < 3 else (
                i, i * 20, 5000000 + i, 500 + i, i + 4, 40 + i, 1 + i % 11, i, i, i % 3))


if __name__ == '__main__':
    unittest.main()
