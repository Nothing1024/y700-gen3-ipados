# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the fixed, silent preview inputs without external tools."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


BOARD = Path(__file__).resolve().parents[1]
AV = BOARD / "tools/tb321fu-av27"
FRAME = BOARD / "tools/tb321fu-frame27/build.py"
PREVIEW = BOARD / "tools/tb321fu-check27/preview_build.py"
MAKE = BOARD / "scripts/make-tb321fu-video-mp4.py"


class FixedMovies(unittest.TestCase):
    def setUp(self):
        self.fixed = runpy.run_path(str(AV / "fixed_movies.py"))
        self.frame = runpy.run_path(str(FRAME))
        self.preview = runpy.run_path(str(PREVIEW))
        self.inputs = [bytes([n]) * 31 for n in (1, 2)]
        self.expected = [(len(b), sha256(b).hexdigest()) for b in self.inputs]
        self.names = [f"tb321fu-av27-{n}-{h[:16]}.mp4" for n, (_, h) in enumerate(self.expected, 264)]
        self.calls = []
        self.packets = [dict(pos=str(i+1), size="1", pts=i*1000, dts=i*1000) for i in range(30)]
        self.bank = dict(runpy.run_path(str(MAKE)), make=self.make, EXPECTED=self.expected)

    def make(self, entry, expected):
        n = entry["codec"] - 264
        self.assertEqual(expected, self.expected[n])
        self.calls.append(n)
        return self.inputs[n]

    def load(self, path):
        # No AV command-line builder is needed for either consumer.
        return {AV / "fixed_movies.py": self.fixed, MAKE: self.bank}[Path(path)]

    def probe(self, args, *, input, timeout):
        self.assertEqual(args[0], "ffprobe")
        self.assertIn(input, self.inputs)
        return json.dumps({"packets": self.packets}).encode()

    def test_frame_and_preview_revalidate_per_request(self):
        with patch.object(runpy, "run_path", self.load), patch.object(subprocess, "check_output", self.probe):
            media = self.frame["fixtures"]()
            reference = self.fixed["header"](sequence=True)
            self.assertEqual(media, dict(zip(self.names, self.inputs)))
            for _ in range(2):
                self.calls.clear()
                with TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    self.assertEqual(self.preview["local_movies"](root, root), self.names)
                    self.assertEqual((root / "MovieFixtures.h").read_text(), reference)
                    for name, contents in media.items():
                        self.assertEqual((root / name).read_bytes(), contents)
                self.assertEqual(self.calls, [0, 1])

    def test_invalid_timestamps_never_publish(self):
        self.packets[29]["dts"] = 0
        with patch.object(runpy, "run_path", self.load), patch.object(subprocess, "check_output", self.probe):
            with TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, "Unexpected movie timestamps or samples"):
                    self.preview["local_movies"](Path(tmp), Path(tmp))
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_pair_must_match_header_names_and_digests(self):
        header = "\n".join(json.dumps(n) for n in self.names)
        media = dict(zip(self.names, self.inputs))
        for pair in ((media, header + header), ({}, header), (dict(media, **{self.names[0]: b"?" * 31}), header)):
            with self.subTest(names=list(pair[0]), header_length=len(pair[1])):
                with patch.object(runpy, "run_path", self.load), patch.dict(self.fixed, sequence_inputs=lambda: pair):
                    with TemporaryDirectory() as tmp:
                        with self.assertRaisesRegex(ValueError, "Unexpected local preview fixtures"):
                            self.preview["local_movies"](Path(tmp), Path(tmp))
                        self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_changed_clip_bank_rejected_on_every_entry(self):
        av = runpy.run_path(str(AV / "build.py"))
        with patch.object(Path, "read_bytes", return_value=b"[]"):
            for fn in (av["fixtures"], av["header"], self.fixed["sequence_inputs"], self.frame["fixtures"]):
                with self.subTest(fn=fn.__name__), self.assertRaisesRegex(ValueError, "Review changed fixture inputs"):
                    fn()

    def test_preview_never_overwrites_existing_header(self):
        with patch.object(runpy, "run_path", self.load), patch.object(subprocess, "check_output", self.probe):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / "MovieFixtures.h"
                path.write_text("existing")
                with self.assertRaises(FileExistsError):
                    self.preview["local_movies"](root, root)
                self.assertEqual(path.read_text(), "existing")
                self.assertEqual(list(root.iterdir()), [path])
