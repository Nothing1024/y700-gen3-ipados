# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline contracts for the fixed motion clips. No encoder or decoder needed."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-frame27"
MOTION = runpy.run_path(str(TOOL / "motion.py"))
FILES = ("tb321fu-av27-264-01786fcb48bac490.mp4", "tb321fu-av27-265-9d83781d2f6a0236.mp4")
TOTAL = (123661, 101798)
RAW = (122713, 100867)


class Motion(unittest.TestCase):
    def test_offline_fixtures_and_packets(self):
        with patch.object(subprocess, "Popen", side_effect=AssertionError("external process")):
            files = MOTION["fixtures"]()
            self.assertEqual(tuple(files), FILES)
            self.assertIn("struct Clip clips[]", MOTION["header"]())
            self.assertIn("struct Movie movies[]", MOTION["movie_header"]())
        for i, (name, movie, stream, offsets, row) in enumerate(MOTION["_movies"]()):
            self.assertEqual(files[name], movie)
            self.assertEqual((len(movie), len(stream)), (TOTAL[i], RAW[i]))
            self.assertEqual(len(set(row["nv12"])), 30)
            self.assertEqual(len(set(row["rgba"])), 30)
            self.assertEqual(row["nvPrefix"][-1], (3212802486, 3665006121)[i])
            self.assertEqual(row["rgbPrefix"][-1], (69337728, 2912003173)[i])
            self.assertEqual((offsets[0], offsets[1], offsets[-1]), (0, (14469, 14411)[i], RAW[i]))
            self.assertEqual(len(offsets), 31)
            self.assertEqual(hashlib.sha256(stream).hexdigest(), MOTION["INPUTS"][i][2])
            for j, (a, b) in enumerate(zip(offsets, offsets[1:])):
                self.assertTrue(0 < b - a <= 16384)
                units = stream[a:b].split(b"\0\0\0\1")
                self.assertEqual(units[0], b"")
                kinds = [((u[0] >> 1) & 63) if i else (u[0] & 31) for u in units[1:]]
                self.assertEqual(kinds, [1] if j else ([32, 33, 34, 20] if i else [7, 8, 5]))

    def test_changed_data_or_table_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shutil.copyfile(TOOL / "motion.py", base / "motion.py")
            folder = base / "motion"
            folder.mkdir()
            for name in (*FILES, "checks.json"):
                shutil.copyfile(TOOL / "motion" / name, folder / name)
            probe = runpy.run_path(str(base / "motion.py"))
            for name in (*FILES, "checks.json"):
                target = folder / name
                original = target.read_bytes()
                for bad in (original[:-1], original + b" ", original[:-1] + bytes([original[-1] ^ 1])):
                    target.write_bytes(bad)
                    for entry in ("fixtures", "header", "movie_header"):
                        with self.subTest(name=name, entry=entry), self.assertRaises(ValueError):
                            probe[entry]()
                target.write_bytes(original)

    def test_invalid_nal_lengths_and_offsets(self):
        refs = json.loads((TOOL / "motion/checks.json").read_bytes())
        for i, data in enumerate(MOTION["fixtures"]().values()):
            pos = refs[i]["offsets"]
            for n in (0, 1, 2**32-1):
                bad = bytearray(data)
                bad[pos[3]:pos[3]+4] = n.to_bytes(4, "big")
                with self.assertRaises(ValueError):
                    MOTION["_annex"](i, bad, pos)
            for offsets in (pos[:-1], pos[:1]+pos, pos[:3]+[pos[2]]+pos[4:]):
                with self.assertRaises(ValueError):
                    MOTION["_annex"](i, data, offsets)

    @unittest.skipUnless(shutil.which("cc"), "requires a host C compiler")
    def test_header_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "Fixtures.h").write_text(MOTION["header"]())
            (path / "MovieFixtures.h").write_text(MOTION["movie_header"]())
            source = r"""
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <string.h>
#define TB_AV_LOCAL 1
struct Clip { const uint8_t *data; unsigned length, offsets[31], crc[30], all; };
struct Movie { const uint8_t *bytes, *rgb, *alt; unsigned length, offset[31], crc[30], all; };
#include "Fixtures.h"
#include "MovieFixtures.h"
int main(void) {
    assert(sizeof clips / sizeof *clips == 2 && sizeof movies / sizeof *movies == 2);
    for (unsigned i = 0; i < 2; ++i) {
        const struct Clip *c = &clips[i];
        const struct Movie *m = &movies[i];
        assert(filenames[i][0] && !m->rgb && !m->alt && m->bytes && c->data);
        assert(!memcmp(c->crc, m->crc, sizeof c->crc) && c->all == m->all);
        assert(c->offsets[0] == 0 && c->offsets[30] == c->length && m->offset[30] == m->length);
        for (unsigned j = 1; j <= 30; ++j)
            assert(c->offsets[j] == m->offset[j] - m->offset[0] + i*85);
    }
}
"""
            subprocess.run(["cc", "-std=c17", "-Wall", "-Wextra", "-Werror", "-I", path,
                            "-x", "c", "-", "-o", path / "check"], input=source.encode(),
                           cwd=path, check=True, timeout=30)
            subprocess.run([path / "check"], cwd=path, check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
