# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Bind the standalone manual 720p variant to its one silent clip and exact compiler flags."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
import plistlib
import runpy
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
TOOL = runpy.run_path(str(APP / "delivery_build.py"))
PBX = TOOL["PBX"]
NAME = "tb321fu-av27-265-60aebc80a64f2d8b.mp4"
PIN = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"
FLAG = "-DCHECK27_DELIVERY_MAIN720147=1"
POOL = "-DCHECK27_DELIVERY_SHARED120=1"
REFS = b"\0" + NAME.encode() + b"\0" + PIN.encode() + b"\0"


class Main720Guards(unittest.TestCase):
    def test_default_and_pool_never_request_the_fixture(self):
        fail = Mock(side_effect=AssertionError("unexpected 720p dependency"))
        with patch.dict(TOOL["sources"].__globals__, main720_gate=fail):
            for shared in (False, True):
                files = TOOL["sources"](pool_shared=shared)
                self.assertEqual([k for k in files if k.endswith(".mp4")], [TOOL["MOVIE"]])
                self.assertNotIn(FLAG.encode(), files[PBX])
            for bad in (0, 1, None, "false"):
                with self.assertRaises(ValueError):
                    TOOL["sources"](main720=bad)
        fail.assert_not_called()

    def test_wrong_reference_stale_frontend_or_bad_bytes_are_rejected(self):
        gate = TOOL["main720_gate"]()
        self.assertEqual((gate["MAIN720_NAME"], gate["MAIN720_BYTES"], gate["MAIN720_SHA"]),
                         (NAME, 2735, PIN))
        self.assertEqual(gate["av_fixtures"]()[NAME], (2735, PIN))
        files = TOOL["sources"]()
        make = Mock()
        gate["main720_asset"] = make
        load = TOOL["main720_movie"]
        marker = FLAG[2:-2].encode()
        with patch.dict(load.__globals__, main720_gate=lambda: gate):
            for changes in (dict(MAIN720_NAME="../" + NAME), dict(MAIN720_SHA="0"*64),
                            dict(MAIN720_BYTES=2734), dict(MAIN720_BYTES=2735.0),
                            dict(MAIN720_SHA=None), dict(av_fixtures=lambda: {})):
                with patch.dict(gate, changes), self.assertRaises(ValueError):
                    load(files)
            for key in ("HD97.h", "HD97Reader.m", "HD97Pixel.m", "Check27Delivery.m"):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    load(files | {key: files[key].replace(marker, marker + b"_OLD")})
            for token in (NAME, PIN):
                key = "HD97Reader.m"
                with self.assertRaises(ValueError):
                    load(files | {key: files[key].replace(token.encode(), b"wrong")})
            make.assert_not_called()
            for data in (None, bytearray(2735), bytes(2734), bytes(2736), bytes(2735)):
                make.return_value = data
                with self.assertRaisesRegex(ValueError, "Mismatched"):
                    load(files)

    def test_selected_binary_must_reference_only_this_movie(self):
        audit = TOOL["audit_main720"]
        binary = Mock()
        binary.read_bytes.return_value = REFS
        audit(binary)
        # Xcode can place sha720 immediately after a non-string scalar in __const.
        data = b"\x00" + NAME.encode() + b"\x00\x80;D" + PIN.encode() + b"\0"
        offset = data.index(PIN.encode())
        binary.read_bytes.return_value = data
        symbol = "0000000100000014 (__TEXT,__const) non-external _sha720\n"
        section = (f"  sectname __const\n   segname __TEXT\n      addr 0x100000000\n"
                   f"      size 0x55\n    offset {offset - 20}\n")
        def inspect(symbols, sections):
            output = {"nm": symbols, "otool": sections}
            with patch.dict(TOOL["SYSTEM"], run=lambda *args: output[args[1]]):
                audit(binary)
        inspect(symbol, section)
        for syms, parts in (("", section), (symbol * 2, section), (symbol, section * 2),
                            (symbol.replace("_sha720", "_filename"), section),
                            (symbol.replace("14 ", "13 "), section),
                            (symbol, section.replace("__TEXT", "__DATA")),
                            (symbol, section.replace("0x55", "0x54"))):
            with self.assertRaises(ValueError):
                inspect(syms, parts)
        for bad in (b"", REFS[1:], REFS[:-1], REFS*2, REFS.replace(NAME.encode(), b""),
                    REFS.replace(PIN.encode(), b""), REFS + TOOL["MOVIE"].encode() + b"\0",
                    REFS + TOOL["SYSTEM"]["FIXED"][1][3].encode() + b"\0"):
            binary.read_bytes.return_value = bad
            with self.assertRaises(ValueError):
                audit(binary)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Local fixture tools required")
class Main720Export(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Generate once with the real gate and all 30 reference frames. Mock only repeat generation.
        cls.gate = TOOL["main720_gate"]()
        cls.movie = cls.gate["main720_asset"]()
        cls.gate["main720_asset"] = Mock(return_value=cls.movie)

    def setUp(self):
        self.assertEqual((len(self.movie), sha256(self.movie).hexdigest()), (2735, PIN))
        fixture = patch.dict(TOOL["sources"].__globals__, main720_gate=lambda: self.gate)
        fixture.start()
        self.addCleanup(fixture.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_project_only_never_links_and_rejects_a_user_movie(self):
        dest = self.root / "manual"
        argv = ["delivery_build.py", "--project", str(dest)]
        prevent_link = Mock(side_effect=AssertionError("unexpected link"))
        with patch.dict(TOOL["main"].__globals__, build=prevent_link):
            for option in ("--main72", "--main720=custom.mp4"):
                with (patch.object(sys, "argv", argv + [option]), redirect_stderr(StringIO()),
                      self.assertRaises(SystemExit) as code):
                    TOOL["main"]()
                self.assertEqual(code.exception.code, 2)
                self.assertFalse(dest.exists())
            with patch.object(sys, "argv", argv + ["--main720"]), redirect_stdout(StringIO()):
                TOOL["main"]()
            TOOL["verify"](dest, main720=True)
        prevent_link.assert_not_called()

    def test_both_xcode_configs_only_change_the_movie_and_selected_define(self):
        for shared in (False, True):
            original = TOOL["sources"](pool_shared=shared)
            files = TOOL["sources"](main720=True, pool_shared=shared)
            self.assertEqual(files.pop(NAME), self.movie)
            original.pop(TOOL["MOVIE"])
            tree = plistlib.loads(files.pop(PBX))
            expected = plistlib.loads(original.pop(PBX))
            self.assertEqual(files, original)
            objects = tree["objects"]
            target, = (objects[k] for k in objects[tree["rootObject"]]["targets"])
            phase, = (objects[k] for k in target["buildPhases"] if objects[k]["isa"] == "PBXResourcesBuildPhase")
            refs = [objects[objects[k]["fileRef"]] for k in phase["files"]]
            self.assertEqual([ref["path"] for ref in refs], ["PrivacyInfo.xcprivacy", NAME])
            refs[1]["path"] = TOOL["MOVIE"]
            configs = [objects[k] for k in objects[target["buildConfigurationList"]]["buildConfigurations"]]
            self.assertCountEqual([item["name"] for item in configs], ["Debug", "Release"])
            for item in configs:
                flags = item["buildSettings"]["OTHER_CFLAGS"]
                self.assertEqual(flags.pop(), FLAG)
            self.assertEqual(tree, expected)

    def test_link_and_project_use_the_same_selected_variant(self):
        for shared in (False, True):
            dest = self.root / ("pool" if shared else "solo")
            argv = ["delivery_build.py", "--link", "--project", str(dest), "--main720"]
            if shared:
                argv.append("--pool-shared")
            link = Mock(side_effect=lambda *args: args[-1].write_bytes(REFS))
            imports = Mock()
            with (patch.object(sys, "argv", argv), redirect_stdout(StringIO()),
                  patch.dict(TOOL["SYSTEM"], run=link), patch.dict(TOOL["main"].__globals__, audit=imports)):
                TOOL["main"]()
            link.assert_called_once()
            command = link.call_args.args
            self.assertEqual([arg for arg in command if str(arg).startswith("-D")],
                             [POOL, FLAG] if shared else [FLAG])
            self.assertIn("-Wl,-no_adhoc_codesign", command)
            imports.assert_called_once_with(command[-1], pool_shared=shared)
            self.assertEqual((dest / NAME).read_bytes(), self.movie)
            TOOL["verify"](dest, main720=True, pool_shared=shared)
            with self.assertRaises(ValueError):
                TOOL["verify"](dest, pool_shared=shared)
            with self.assertRaises(ValueError):
                TOOL["verify"](dest, main720=True, pool_shared=not shared)

    def test_tampered_resource_project_or_layout_fails_before_link(self):
        dest = self.root / "app"
        TOOL["export"](dest, main720=True)
        pbx = (dest / PBX).read_bytes()
        link = Mock(side_effect=AssertionError("unexpected link"))
        with patch.dict(TOOL["SYSTEM"], run=link):
            for key, replacement in ((NAME, self.movie[:-1] + bytes([self.movie[-1] ^ 1])),
                                     (PBX, pbx.replace(FLAG.encode(), b"-DTB_AV_MAIN720145=1", 1)),
                                     (PBX, pbx.replace(NAME.encode(), TOOL["MOVIE"].encode()))):
                path = dest / key
                original = path.read_bytes()
                path.write_bytes(replacement)
                with self.assertRaises(ValueError):
                    TOOL["build"](dest, self.root, main720=True)
                path.write_bytes(original)
            (dest / TOOL["MOVIE"]).write_bytes(b"")
            with self.assertRaises(ValueError):
                TOOL["build"](dest, self.root, main720=True)
        link.assert_not_called()


if __name__ == "__main__":
    unittest.main()
