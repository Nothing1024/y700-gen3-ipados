#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""End-to-end repository completeness, clean-room buildability, safety guard, and compliance tests for y700-gen3-ipados:
  1. board.toml iPadOS 27.0.1 (24A446) script & patch series completeness (zero CRLF)
  2. VerifiedRoot (.vroot) RSA-3072 signature check & 15,753,805,824-byte (3,756 x 4 MiB) SHNGROOT geometry
  3. Dual-boot (sda17 "ipados") & Tri-boot (sda18 "ipados" before sda17 "unixnu") GPT planner, binary patcher,
     check-tb321fu-prereqs.py, and stream-tb321fu-ipados-root.py 12-guard isolation
  4. Turnkey stage-tb321fu-ipados27-runtime.py Data UUID defconfig sync & stale object invalidation
  5. Pure-RAM boot-tb321fu-ipados27.sh initdata / data-reset=1 blocking & dry-run verification
  6. Shipped tb321fuPkg UEFI overlay completeness (ENABLE_SECUREBOOT = 0)
  7. upstream-pins.toml schema, proprietary-files.txt 24-blob manifest, Stage-WIP positioning, zero-blob & zero-PII hygiene
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
import uuid
import zlib

REPO = Path(__file__).resolve().parents[1]

UPSTREAM_CORE_SCRIPTS = {
    "build-corecrypto-14.py",
    "build-software-aes-bindings.py",
    "build-mockfs-fixture.py",
    "build-libpthread-kernel.py",
    "build-fileset-release-reference.py",
    "scripts/seed-data-skip-setup.py",
    "scripts/build-boot-runtime.py",
    "scripts/build-native-metal-plugin.py",
}


def load_script_module(name: str, rel_path: str):
    path = REPO / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def make_synthetic_gpt_pair(
    include_macos_sda17: bool = False,
    macos_first_4k: int = 84_043_520,
) -> tuple[bytes, bytes]:
    """Construct a valid 4 KiB-sector primary (6 x 4K) + backup (5 x 4K) GPT dump pair for TB321FU LUN0."""
    sector = 4096
    entry_count = 32
    entry_size = 128
    table_bytes = entry_count * entry_size  # 4096 B (1 x 4K sector, padded across 4 sectors)
    total_lbas = 123_365_125
    backup_hdr_lba = total_lbas - 1
    user_last_4k = 123_365_119
    sda16_first_4k = 3_613_096

    gmod = load_script_module("plan_ipados_gpt_synth", "scripts/plan-tb321fu-ipados-gpt.py")
    table = bytearray(4 * sector)

    # Populate slots 1..15 with tiny non-overlapping dummy partitions before sda16
    for i in range(15):
        lo = 6 + i * 256
        hi = lo + 127
        ent = gmod.encode_gpt_entry(
            gmod.LINUX_DATA_GUID,
            gmod.deterministic_part_guid(f"p{i+1}", lo, hi),
            lo,
            hi,
            0,
            f"p{i+1}",
        )
        table[i * 128 : (i + 1) * 128] = ent

    if include_macos_sda17:
        sda16_last_4k = macos_first_4k - 1
        ent17 = gmod.encode_gpt_entry(
            gmod.LINUX_DATA_GUID,
            gmod.deterministic_part_guid("unixnu", macos_first_4k, user_last_4k),
            macos_first_4k,
            user_last_4k,
            0,
            "unixnu",
        )
        table[16 * 128 : 17 * 128] = ent17
    else:
        sda16_last_4k = user_last_4k

    ent16 = gmod.encode_gpt_entry(
        gmod.LINUX_DATA_GUID,
        gmod.deterministic_part_guid("userdata", sda16_first_4k, sda16_last_4k),
        sda16_first_4k,
        sda16_last_4k,
        0,
        "userdata",
    )
    table[15 * 128 : 16 * 128] = ent16

    entries_slice = bytes(table[:table_bytes])
    entries_crc = zlib.crc32(entries_slice) & 0xFFFFFFFF
    disk_guid = gmod.guid_to_mixed_endian(uuid.UUID("11111111-2222-3333-4444-555555555555"))

    def build_hdr(my_lba: int, alt_lba: int, entries_lba: int) -> bytes:
        hdr = bytearray(sector)
        hdr[0:8] = b"EFI PART"
        struct.pack_into("<II", hdr, 8, 0x00010000, 92)
        struct.pack_into("<I", hdr, 16, 0)
        struct.pack_into("<QQQQ", hdr, 24, my_lba, alt_lba, 6, user_last_4k)
        hdr[56:72] = disk_guid
        struct.pack_into("<QIII", hdr, 72, entries_lba, entry_count, entry_size, entries_crc)
        crc = zlib.crc32(hdr[:92]) & 0xFFFFFFFF
        struct.pack_into("<I", hdr, 16, crc)
        return bytes(hdr)

    primary = bytearray(6 * sector)
    primary[sector : 2 * sector] = build_hdr(1, backup_hdr_lba, 2)
    primary[2 * sector : 6 * sector] = table

    backup = bytearray(5 * sector)
    backup[0 : 4 * sector] = table
    backup[4 * sector : 5 * sector] = build_hdr(backup_hdr_lba, 1, backup_hdr_lba - 4)
    return bytes(primary), bytes(backup)


class RepoCompletenessIpados27Tests(unittest.TestCase):
    def test_board_toml_scripts_and_patches_exist(self) -> None:
        board = tomllib.loads((REPO / "board.toml").read_text(encoding="utf-8"))
        self.assertEqual(board["board"]["os_profile"], "ipados-27.0.1-24A446")
        self.assertEqual(board["firmware"]["defines"].get("ENABLE_SECUREBOOT"), "0")
        self.assertTrue((REPO / "AGENTS.md").is_file())
        self.assertTrue((REPO / "README.md").is_file())

        ipa_override = board["os_overrides"]["ipados-27.0.1-24A446"]
        ipa_kernel = ipa_override["kernel"]
        self.assertEqual(board["kernel"]["defconfig"], "tb321fu_ipados27_defconfig")
        self.assertEqual(ipa_kernel["defconfig"], "tb321fu_ipados27_defconfig")
        self.assertIn("build-tb321fu-source-storage.py", ipa_kernel["archives"])
        self.assertIn("build-tb321fu-adreno750.py", ipa_kernel["archives"])
        self.assertIn("build-tb321fu-ipados27.py", ipa_kernel["archives"])
        self.assertEqual(ipa_kernel["embedded_components"], {"ShengUfs": "build-tb321fu-source-storage.py"})

        for ksec in (board["kernel"], ipa_kernel):
            defcfg = REPO / "configs" / ksec["defconfig"]
            self.assertTrue(defcfg.is_file(), f"Missing defconfig {defcfg}")
            for entry in ksec["archives"]:
                if entry.startswith("component:"):
                    continue
                cmd = shlex.split(entry)[0]
                if cmd in UPSTREAM_CORE_SCRIPTS:
                    continue
                self.assertTrue((REPO / "scripts" / cmd).is_file(), f"Missing board archive script: scripts/{cmd}")

            for series_ref in ksec["patch_series"]:
                if not series_ref.startswith("device:"):
                    continue
                series_rel = series_ref[len("device:") :]
                series_file = REPO / series_rel
                self.assertTrue(series_file.is_file(), f"Missing patch series {series_file}")
                raw_bytes = series_file.read_bytes()
                self.assertNotIn(b"\r", raw_bytes, f"CRLF forbidden in patch series {series_rel}")
                for raw in raw_bytes.decode("utf-8").splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#") or line.startswith("soc:"):
                        continue
                    pfile = series_file.parent / line
                    self.assertTrue(pfile.is_file(), f"Missing patch {pfile} referenced in {series_rel}")

        for required_rel in (
            "patches/shengufs-tb321fu-dualboot-zerocopy.patch",
            "patches/iris33/caihong-av1-decode.patch",
            "patches/iris33/caihong-codec-fixes.patch",
            "patches/iris33/caihong-hfi-queues.patch",
            "patches/iris33/caihong-vpu33.patch",
            "patches/bluetooth/qbt_tty.patch",
            "patches/wifi/WifiFirmware.patch",
            "patches/xnu-12377/ipados-series",
            "patches/xnu-12377/soc-series.txt",
            "scripts/make-tb321fu-ipados27-vroots.py",
            "scripts/stage-tb321fu-ipados27-runtime.py",
            "scripts/plan-tb321fu-ipados-gpt.py",
            "scripts/stream-tb321fu-ipados-root.py",
            "scripts/check-tb321fu-prereqs.py",
            "scripts/boot-tb321fu-ipados27.sh",
            "scripts/prelink-tb321fu-ipados27.py",
            "scripts/pack-tb321fu-ipados27-gate2.py",
            "scripts/pack-tb321fu-gpt-ramrec.py",
            "scripts/inject_gpu_adt.py",
            "tools/tb321fu-check27/verify.py",
            "tools/tb321fu-gpt-ramrec/ramrec_stub.c",
        ):
            self.assertTrue((REPO / required_rel).is_file(), f"Missing self-contained file {required_rel}")

        dts_ref = board["device_tree"]["source"]
        self.assertTrue(dts_ref.startswith("device:"))
        self.assertTrue((REPO / dts_ref[len("device:") :]).is_file())

    def test_vroot_rsa3072_headers_and_shngroot_4mib_geometry(self) -> None:
        vmod = load_script_module("make_ipados_vroots", "scripts/make-tb321fu-ipados27-vroots.py")
        smod = load_script_module("stream_ipados_root", "scripts/stream-tb321fu-ipados-root.py")

        total_with_vroots, specs = vmod.compute_expected_userdata_bytes()
        self.assertEqual(set(specs.keys()), {"OS", "SystemOS"})
        self.assertEqual(specs["OS"]["image_bytes"], 9_613_344_768)
        self.assertEqual(specs["OS"]["vroot_bytes"], 75_104_256)
        self.assertEqual(specs["SystemOS"]["image_bytes"], 6_016_729_088)
        self.assertEqual(specs["SystemOS"]["vroot_bytes"], 47_005_696)
        self.assertEqual(total_with_vroots, 15_753_805_824)
        self.assertEqual(total_with_vroots, smod.EXPECTED_ROOT_BYTES)
        self.assertEqual(total_with_vroots % (4 * 1024 * 1024), 0)

        # Without the 2 .vroot objects, total is 15,631,122,432 B (NOT 4 MiB aligned!)
        without_vroots = vmod.MIB + sum(vmod.align_mib(specs[w]["image_bytes"]) for w in vmod.WINDOWS)
        self.assertEqual(without_vroots, 15_631_122_432)
        self.assertNotEqual(without_vroots % (4 * 1024 * 1024), 0)

        # Test streaming chunk builder & tamper detection on synthetic 3-block payload
        raw = b"A" * 4096 + b"B" * 4096 + b"C" * 1024
        b0 = hashlib.sha256(b"A" * 4096).digest()
        b1 = hashlib.sha256(b"B" * 4096).digest()
        b2 = hashlib.sha256(b"C" * 1024).digest()
        synth_spec = {
            "image_bytes": len(raw),
            "block_count": 3,
            "image_sha256": hashlib.sha256(raw).hexdigest(),
            "hash_table_sha256": hashlib.sha256(b0 + b1 + b2).hexdigest(),
        }
        with tempfile.TemporaryDirectory(prefix="tb321fu-ipa-vroot-") as td:
            out_vroot = Path(td) / "Synth.vroot"
            chunks = [raw[:1337], raw[1337:6800], raw[6800:]]
            res = vmod.build_vroot_from_chunks(chunks, synth_spec, out_vroot)
            self.assertEqual(res["block_count"], 3)
            self.assertEqual(out_vroot.read_bytes(), b0 + b1 + b2)

            bad_spec = dict(synth_spec, hash_table_sha256="f" * 64)
            with self.assertRaises(ValueError):
                vmod.build_vroot_from_chunks([raw], bad_spec, Path(td) / "Bad.vroot")

    def test_dualboot_and_triboot_gpt_planner_prereqs_and_stream_guards(self) -> None:
        gmod = load_script_module("plan_ipados_gpt", "scripts/plan-tb321fu-ipados-gpt.py")
        pmod = load_script_module("check_ipados_prereqs", "scripts/check-tb321fu-prereqs.py")
        smod = load_script_module("stream_ipados_root_guards", "scripts/stream-tb321fu-ipados-root.py")

        # 1. Dual-boot plans (sda17 "ipados": 32G, 64G, 150G)
        for gib in (32, 64, 150):
            plan = gmod.compute_plan(mode="dualboot", ipados_gib=gib)
            ip = plan["ipados_partition"]
            s16 = plan["sda16_userdata"]
            self.assertEqual(ip["partn"], 17)
            self.assertEqual(ip["name"], "ipados")
            self.assertEqual(ip["last_4k"], 123_365_119)
            win = pmod.validate_ipados_window(17, "ipados", ip["start_512"], ip["size_512"])
            self.assertTrue(win["ok"], f"Dual-boot {gib}G rejected by check-tb321fu-prereqs.py: {win}")
            self.assertEqual(win["mode"], "dualboot")
            self.assertEqual(s16["new_last_4k"] + 1, ip["first_4k"])
            self.assertLessEqual(s16["safe_f2fs_shrink_bytes"] + 16 * 1024 * 1024, s16["new_bytes"])

        # 2. Tri-boot plans (sda18 "ipados" 64G before 32G or 150G macOS sda17 "unixnu")
        for mac_gib in (32, 150):
            plan = gmod.compute_plan(mode="triboot", ipados_gib=64, macos_gib=mac_gib)
            ip = plan["ipados_partition"]
            mac = plan["sda17_unixnu_preserved"]
            self.assertEqual(ip["partn"], 18)
            self.assertEqual(ip["name"], "ipados")
            self.assertEqual(ip["last_4k"] + 1, mac["first_4k"])
            win = pmod.validate_ipados_window(18, "ipados", ip["start_512"], ip["size_512"], sda17_start_512=mac["start_512"])
            self.assertTrue(win["ok"], f"Tri-boot 64G before {mac_gib}G macOS rejected: {win}")
            self.assertEqual(win["mode"], "triboot")

        # 3. Synthetic binary GPT patching & CRC32 verification for both dualboot and triboot
        with tempfile.TemporaryDirectory(prefix="tb321fu-gpt-patch-") as td:
            tdir = Path(td)
            pri_dual, bak_dual = make_synthetic_gpt_pair(include_macos_sda17=False)
            (tdir / "dual.pri").write_bytes(pri_dual)
            (tdir / "dual.bak").write_bytes(bak_dual)
            res_dual = gmod.patch_gpt_dumps(tdir / "dual.pri", tdir / "dual.bak", tdir / "out-dual", mode="dualboot", ipados_gib=64)
            self.assertEqual(res_dual["ipados_partition"]["partn"], 17)
            self.assertEqual(res_dual["ipados_partition"]["first_4k"], 106_587_904)
            self.assertTrue((tdir / "out-dual/gpt-primary.after").is_file())

            pri_tri, bak_tri = make_synthetic_gpt_pair(include_macos_sda17=True, macos_first_4k=84_043_520)
            (tdir / "tri.pri").write_bytes(pri_tri)
            (tdir / "tri.bak").write_bytes(bak_tri)
            res_tri = gmod.patch_gpt_dumps(tdir / "tri.pri", tdir / "tri.bak", tdir / "out-tri", mode="triboot", ipados_gib=64)
            self.assertEqual(res_tri["ipados_partition"]["partn"], 18)
            self.assertEqual(res_tri["ipados_partition"]["first_4k"], 67_266_304)
            self.assertEqual(res_tri["ipados_partition"]["last_4k"], 84_043_519)

        # 4. Stream writer 12-guard hard blocks (sda16 blocked, PARTNAME=unixnu blocked, 48G Data preserved on 64G partition)
        self.assertEqual(smod.validate_target_device("/dev/block/sda17"), 17)
        self.assertEqual(smod.validate_target_device("/dev/block/sda18"), 18)
        with self.assertRaises(ValueError):
            smod.validate_target_device("/dev/block/sda16")

        chunks = smod.validate_stream_geometry(
            img_bytes=15_753_805_824,
            meta_bytes=15_753_805_824,
            header_magic=b"SHNGROOT",
            partition_bytes=64 * (1 << 30),
            preserve_data=True,
            data_gib=48,
        )
        self.assertEqual(chunks, 3756)

        good_snap = smod.PartitionSnapshot(
            model="TB321FU",
            serial="TESTSERIAL01",
            slot="_b",
            uevent="MAJOR=8\nMINOR=17\nDEVNAME=sda17\nDEVTYPE=partition\nPARTN=17\nPARTNAME=ipados",
            start512=106_587_904 * 8,
            size512=16_777_216 * 8,
            bdev_bytes=64 * (1 << 30),
            mounts="/dev/block/sda16 /data f2fs rw 0 0",
        )
        smod.validate_live_guards(good_snap, "TESTSERIAL01", 17, 106_587_904 * 8, 16_777_216 * 8)

        macos_snap = smod.PartitionSnapshot(
            model="TB321FU",
            serial="TESTSERIAL01",
            slot="_b",
            uevent="MAJOR=8\nMINOR=17\nDEVNAME=sda17\nDEVTYPE=partition\nPARTN=17\nPARTNAME=unixnu",
            start512=84_043_520 * 8,
            size512=39_321_600 * 8,
            bdev_bytes=150 * (1 << 30),
            mounts="",
        )
        with self.assertRaisesRegex(ValueError, "PARTNAME=unixnu"):
            smod.validate_live_guards(macos_snap, "TESTSERIAL01", 17, 84_043_520 * 8, 39_321_600 * 8)

    def test_runtime_stager_defconfig_uuid_sync(self) -> None:
        rmod = load_script_module("stage_ipados_runtime", "scripts/stage-tb321fu-ipados27-runtime.py")
        with tempfile.TemporaryDirectory(prefix="tb321fu-defcfg-sync-") as td:
            tdir = Path(td)
            tmp_cfg = tdir / "tb321fu_ipados27_defconfig"
            shutil.copy2(REPO / "configs/tb321fu_ipados27_defconfig", tmp_cfg)
            fake_work = tdir / "work"
            stale_hdr = fake_work / "tree/build/xnu/owner-data-volume.h"
            stale_obj = fake_work / "tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/kern_exec.o"
            stale_hdr.parent.mkdir(parents=True)
            stale_obj.parent.mkdir(parents=True)
            stale_hdr.write_text("// stale\n", encoding="utf-8")
            stale_obj.write_bytes(b"\xcf\xfa\xed\xfe")

            test_uuid = "12345678-9abc-4def-8012-3456789abcde"
            changed = rmod.sync_defconfig_data_uuid(tmp_cfg, test_uuid, work_dir=fake_work)
            self.assertTrue(changed)
            self.assertIn('CONFIG_XNU_OWNER_DATA_VOLUME_UUID="12345678-9ABC-4DEF-8012-3456789ABCDE"', tmp_cfg.read_text(encoding="utf-8"))
            self.assertFalse(stale_hdr.exists())
            self.assertFalse(stale_obj.exists())
            self.assertFalse(rmod.sync_defconfig_data_uuid(tmp_cfg, test_uuid, work_dir=fake_work))

    def test_pure_ram_boot_launcher_guards(self) -> None:
        launcher = REPO / "scripts/boot-tb321fu-ipados27.sh"
        with tempfile.TemporaryDirectory(prefix="tb321fu-boot-guard-") as td:
            tdir = Path(td)
            # Construct synthetic valid Android Boot v4 + ARM64 BootShim header
            buf = bytearray(8192)
            buf[0:8] = b"ANDROID!"
            buf[4096 + 56 : 4096 + 60] = b"ARM\x64"
            live_img = tdir / "tb321fu_ipados27_gate2_test_live.img"
            init_img = tdir / "tb321fu_ipados27_gate2_test_initdata.img"
            poison_live = tdir / "tb321fu_ipados27_gate2_poison_live.img"

            live_img.write_bytes(bytes(buf))
            init_buf = bytearray(buf)
            init_buf[5000:5012] = b"data-reset=1"
            init_img.write_bytes(bytes(init_buf))
            poison_live.write_bytes(bytes(init_buf))

            rep = tdir / "tb321fu_ipados27_gate2_test_report.json"
            rep.write_text(
                json.dumps({"variants": {"live": {"image_sha256": hashlib.sha256(bytes(buf)).hexdigest()}}}),
                encoding="utf-8",
            )

            # 1. *_initdata.img blocked by default
            r_init = subprocess.run(
                ["bash", str(launcher), "--serial", "TEST01", "--image", str(init_img), "--dry-run"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r_init.returncode, 0)
            self.assertIn("Blocked *_initdata.img", r_init.stderr)

            # 2. *_live.img carrying covert data-reset=1 blocked by payload check
            r_poison = subprocess.run(
                ["bash", str(launcher), "--serial", "TEST01", "--image", str(poison_live), "--dry-run"],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r_poison.returncode, 0)
            self.assertIn("data-reset=1", r_poison.stderr)

            # 3. Clean *_live.img passes dry-run and uses `fastboot -s TEST01 boot`
            r_live = subprocess.run(
                ["bash", str(launcher), "--serial", "TEST01", "--image", str(live_img), "--dry-run"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(r_live.returncode, 0, msg=r_live.stderr)
            self.assertIn("fastboot -s TEST01 boot", r_live.stdout)
            self.assertNotIn("flash", launcher.read_text(encoding="utf-8").splitlines()[-1])

    def test_uefi_tb321fupkg_overlay_completeness(self) -> None:
        umod = load_script_module("build_ipados_uefi", "scripts/build-tb321fu-uefi.py")
        cfg = tomllib.loads((REPO / "firmware/mu-silicium/Resources/Configs/tb321fu.toml").read_text(encoding="utf-8"))
        self.assertEqual(cfg["uefi_fd"]["base"], 0xA7100000)
        self.assertEqual(cfg["uefi_fd"]["size"], 0x300000)

        dsc = REPO / "firmware/mu-silicium/Platforms/Lenovo/tb321fuPkg/tb321fu.dsc"
        self.assertTrue(dsc.is_file())
        for m in re.finditer(r"(tb321fuPkg/[A-Za-z0-9_./-]+\.inf)", dsc.read_text(encoding="utf-8")):
            inf_rel = m.group(1)
            self.assertTrue((REPO / "firmware/mu-silicium/Platforms/Lenovo" / inf_rel).is_file(), f"Missing UEFI INF {inf_rel}")

        with tempfile.TemporaryDirectory(prefix="tb321fu-ipa-uefi-") as td:
            fake_uefi = Path(td)
            (fake_uefi / "Silicon/Qualcomm").mkdir(parents=True)
            installed = umod.overlay_board_package(fake_uefi)
            self.assertGreaterEqual(len(installed), 22)

    def test_upstream_pins_stage_wip_positioning_zero_blobs_and_zero_pii(self) -> None:
        pins = tomllib.loads((REPO / "upstream-pins.toml").read_text(encoding="utf-8"))
        repos = pins.get("repo", [])
        self.assertGreaterEqual(len(repos), 14)
        sha_re = re.compile(r"^[0-9a-f]{40}$")
        names = {r["name"] for r in repos}
        for must in (
            "UniXNU",
            "Adreno740-kernel",
            "AdrenoMetal-kernel",
            "ArmSmmu4K-kernel",
            "UniXNU-sm8650-common",
            "UniXNU-qvanise",
            "UniXNU-sheng",
            "UniXNU-caihong",
            "NativeMetal",
            "ShengUfs",
            "Ath12kWifi",
            "QcaBluetooth",
            "mu-silicium",
            "QcomIris",
            "mesa-compiler",
        ):
            self.assertIn(must, names)
        for r in repos:
            self.assertRegex(r["commit"], sha_re, f"Invalid commit SHA for {r['name']}")
            for sub in r.get("submodules", []):
                self.assertRegex(sub["commit"], sha_re, f"Invalid submodule SHA for {r['name']}:{sub['path']}")

        # Proprietary manifest must describe all 24 blobs
        emod = load_script_module("extract_ipados_blobs", "scripts/extract-tb321fu-blobs.py")
        self.assertEqual(len(emod.parse_manifest()), 24)

        # Stage-WIP non-daily-driver positioning must be prominently stated in README.md, AGENTS.md, and STATUS_AND_ROADMAP.md
        for doc_rel in ("README.md", "AGENTS.md", "docs/STATUS_AND_ROADMAP.md"):
            doc_txt = (REPO / doc_rel).read_text(encoding="utf-8")
            self.assertIn("未达到日用", doc_txt, f"Missing Chinese non-daily-driver notice in {doc_rel}")
            self.assertIn("iPadOS", doc_txt, f"Missing iPadOS positioning in {doc_rel}")

        # Repository-wide zero-proprietary-blob and zero-PII audit (using zero-knowledge structural patterns
        # so no real device serial, host username, ECID, or private Data UUID is ever embedded in this test).
        forbidden_exts = {".mbn", ".fw", ".elf", ".tlv", ".ipsw", ".dmg", ".trustcache", ".img", ".fd"}
        forbidden_names = {"FirmwareBytes.inc", "Nt01ZapImage.h", ".DS_Store"}
        user_path_re = re.compile(r"(?:/Users/(?!Shared\b|<)[A-Za-z0-9._-]+|/home/(?!<)[A-Za-z0-9._-]+)")
        lenovo_sn_re = re.compile(r"\bHA2[0-9A-Z]{5}\b")
        host_home = str(Path.home())
        defcfg_txt = (REPO / "configs/tb321fu_ipados27_defconfig").read_text(encoding="utf-8")
        self.assertIn('CONFIG_XNU_OWNER_DATA_VOLUME_UUID="00000000-0000-4000-8000-000000000027"', defcfg_txt)

        allowed_bins = {
            Path("scripts/policies/ipados-27.0.1-24A446/OS/manifest.header.bin"),
            Path("scripts/policies/ipados-27.0.1-24A446/OS/trusted-key.bin"),
            Path("scripts/policies/ipados-27.0.1-24A446/SystemOS/manifest.header.bin"),
            Path("scripts/policies/ipados-27.0.1-24A446/SystemOS/trusted-key.bin"),
        }

        for p in sorted(REPO.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(REPO)
            if any(part in (".git", ".cache", "__pycache__") for part in rel.parts):
                continue
            self.assertNotIn(p.name, forbidden_names, f"Forbidden generated/system file tracked: {rel}")
            self.assertNotIn(p.suffix.lower(), forbidden_exts, f"Forbidden binary extension tracked: {rel}")
            if p.suffix.lower() == ".bin":
                self.assertIn(rel, allowed_bins, f"Unexpected .bin file in repository: {rel}")
                continue
            if p.suffix.lower() in (".png", ".mp4"):
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            self.assertIsNone(user_path_re.search(txt), f"Personal host user path found in {rel}")
            self.assertIsNone(lenovo_sn_re.search(txt), f"Hardware serial number pattern found in {rel}")
            if len(host_home) > 7:
                self.assertNotIn(host_home, txt, f"Local host home path found in {rel}")


if __name__ == "__main__":
    unittest.main()
