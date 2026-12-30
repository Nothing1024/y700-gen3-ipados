# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline integrity checks with a synthetic FAT and no upstream build."""
import fcntl
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
PACK = runpy.run_path(str(SCRIPTS / "pack-tb321fu-ipados27-gate2.py"))
GLOBALS = PACK["build_variant"].__globals__
METAL = "addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


class PackIntegrity(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.work = Path(td.name)

    def test_lock_covers_other_tags_and_releases_on_error(self):
        with self.assertRaisesRegex(ValueError, "abort"):
            with PACK["pack_lock"](self.work):
                lock, = self.work.iterdir()
                with lock.open("a") as other, self.assertRaises(BlockingIOError):
                    fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                raise ValueError("abort")
        with lock.open("a") as other:
            fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_addon_report_hashes_are_measured_on_verified_bytes(self):
        path = self.work / "addon"
        expected = digest(b"selected")
        verify = PACK["verify_and_collect_cdhashes"]
        PACK["write_ngpuadd2"](path, [(METAL, 0o755, b"selected")])
        addon = path.read_bytes()
        info = verify(path, {}, expected)
        self.assertEqual(info, dict(addon_files=[METAL], addon_cdhashes=[], addon_bytes=len(addon),
                                    addon_sha256=digest(addon), metal_executable_sha256=expected))
        for entries in ([], [(METAL, 0o755, b"selected"), (METAL, 0o755, b"other")]):
            PACK["write_ngpuadd2"](path, entries)
            with self.assertRaisesRegex(SystemExit, "NativeAdrenoMetal"):
                verify(path, {}, expected)
        payload = addon[24:] * 2
        path.write_bytes(b"NGPUADD2" + struct.pack("<IIQ", 2, 0, len(payload) + 24) + payload)
        with self.assertRaisesRegex(SystemExit, "Duplicate NativeAdrenoMetal"):
            verify(path, {}, expected)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ("mformat", "mmd", "mcopy", "mdel")),
                         "mtools required for synthetic FAT")
    def test_actual_fat_files_and_boot_entry_must_match(self):
        disk = self.work / "synthetic.img"
        env = dict(os.environ, MTOOLS_SKIP_CHECK="1", TZ="UTC")

        def run(tool, *args):
            subprocess.run([tool, "-i", str(disk), *args], check=True, env=env)

        def put(path, data):
            source = self.work / "source"
            source.write_bytes(data)
            run("mcopy", "-o", str(source), "::/EFI/UniXNU/" + path)

        run("mformat", "-C", "-T", "16384", "::")
        run("mmd", "::/EFI", "::/EFI/UniXNU", "::/EFI/UniXNU/Payloads")
        expected = {}
        for name in ("kernel.macho", "kernel.macho.gpuaddon", "kernel.macho.trustcache",
                     "kernel.macho.vroot", "scratch-data.img"):
            put("Payloads/" + name, name.encode())
            expected[name] = digest(name.encode())
        put("Payloads/kernel.macho.adt", b"adt")
        config = (b'[boot]\ndefault = "xnu"\n[[entry]]\nid = "xnu"\ntype = "xnu"\n'
                  b'path = "Payloads/kernel.macho"\ninitrd = "Payloads/scratch-data.img"\n'
                  b'args = "autoreset=95"\n[[entry]]\nid = "reset"\ntype = "action"\n')
        put("unixnu.toml", config)
        nodes = [([("name", f"nt01-{i}".encode())], []) for i in range(16)]
        keys = ("PackedRAMDisk", "TrustCache", "GpuAddon", "RootPolicies")
        memory = [("name", b"memory-map")] + [(name, b"") for name in keys]
        chosen = [("name", b"chosen"), ("chip-id", struct.pack("<I", 0x8142))]
        tree = ([("model", b"iPad17,3")], [([("name", b"arm-io")], nodes), (chosen, [(memory, [])])])
        verify = PACK["patch_fat_adt_and_verify"]
        with mock.patch.dict(GLOBALS, patch_adt_bytes=lambda _: b"patched",
                             parse_adt=lambda data: (tree, len(data))):
            self.assertEqual(verify(disk, expected)["kernel_args"], "autoreset=95")
            for name in expected:
                with self.subTest(file=name), self.assertRaisesRegex(SystemExit, name):
                    verify(disk, {**expected, name: digest(b"other build")})
            for invalid in (config.replace(b'scratch-data.img', b'other.img'),
                            config.replace(b'default = "xnu"', b'default = "reset"'),
                            config + b'[[entry]]\nid = "other"\ntype = "xnu"\n'):
                put("unixnu.toml", invalid)
                with self.assertRaisesRegex(SystemExit, "boot entry"):
                    verify(disk, expected)

    def variant(self, variant, mismatch=None):
        gate = PACK["gate"]
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True)
        extra = (["autoreset=90", "data-reset=1"] if variant == "initdata" else
                 ["autoreset=95", "tb-fb=3", "tb-g2=2", "tb-live=1"])
        extra += features
        defaults = [f"{k}={v}" for k, v in gate.REQUIRED.items()]
        context = SimpleNamespace(board={"payload": {"runtime": {}, "kernel_args": ["autoreset=0", *defaults]}})
        line = " ".join(extra + defaults)
        if mismatch == "timer":
            line = line.replace("autoreset=95", "autoreset=80")
        manifest = {"kernel.macho": digest(b"kernel")}
        upstream = self.work / "payload.img"
        upstream.write_bytes(b"expected")
        payload = mock.Mock(check_args=PACK["payload"].check_args)
        payload.build.return_value = upstream
        payload.finish_build.side_effect = lambda ctx: upstream.unlink()

        def codec(src, dst, _):
            if mismatch == "encode" and src.suffix == ".img":
                src.write_bytes(b"changed")
            shutil.copyfile(src, dst)
            if mismatch == "decode" and src.suffix == ".unxnfat1":
                src.write_bytes(b"changed")

        verify = mock.Mock(return_value={"kernel_args": line})
        pack = mock.Mock(return_value={})
        ramdisk = mock.Mock(encode=codec, decode=codec)
        with mock.patch.dict(GLOBALS, CORE=self.work, cli=mock.Mock(), Context=lambda _: context,
                             payload=payload, ramdisk=ramdisk, pack_boot_image=pack,
                             patch_fat_adt_and_verify=verify):
            info = PACK["build_variant"](variant, extra, self.work / "addon", self.work / "trust",
                                         b"shim", b"fd", self.work / "out", self.work, features, manifest)
        verify.assert_called_once_with(self.work / f"payload-{variant}.img", manifest)
        pack.assert_called_once_with(b"shim", b"fd", b"expected", self.work / "out")
        self.assertEqual(info["kernel_args"], line)

    def test_init_and_live_with_overridden_board_timer(self):
        for variant in ("initdata", "live"):
            with self.subTest(variant=variant):
                self.variant(variant)

    def test_other_valid_timer_and_swapped_images_fail_before_pack(self):
        for change, reason in (("timer", "kernel arguments"), ("encode", "round-trip"),
                               ("decode", "changed during verification")):
            with self.subTest(change=change), self.assertRaisesRegex(SystemExit, reason):
                self.variant("live", change)


if __name__ == "__main__":
    unittest.main()
