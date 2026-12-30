#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Turnkey builder for TB321FU iPadOS 27.0.1 (24A446) Gate-2 runtime caches, NativeMetal V2, and Data seed UUID sync.

Eliminates all clean-clone `.cache/` gaps before running `pack-tb321fu-ipados27-gate2.py`:
  1. Stages all 4 proprietary firmware directories from `../vendor_blobs/staged/` into:
       - `.cache/tb321fu-wifi-stage/firmware/ath12k/WCN7850/hw2.0/{amss.bin,m3.bin,board.bin,regdb.bin}`
       - `.cache/tb321fu-bt-fw-stage/firmware/qca/{hmtbtfw20.tlv,hmtnv20.bin}`
       - `.cache/tb321fu-iris-fw-stage/firmware/qcom/sm8650/tb321fu/vpu33_4v.mbn`
       - `.cache/tb321fu-lpass-fw-stage/firmware/lpass/{adsp.mbn,adsp_dtb.mbn}`
  2. Stages `.cache/ipados27-runtime/` from the extracted Apple `24A446` IPSW + upstream pinned sources:
       - `apple-trust-24A446.bundle` (StaticTrustCache + Cryptex1 System/App TrustCaches)
       - `wallpaper` & `wallpaper-floating` (PNG overlays)
       - `appsync` (`UniXNUAppSync.dylib` rebuilt with `scripts/appsync/Tb321fuBacklightMode.m`)
       - `apple-auth-compat` (4 KiB-signed `ios27` compat dylib & `unixnu-anisetted`)
       - `wifi` (4 KiB-signed `ios` `/usr/libexec/unixnu-wpa_supplicant` + `org.unixnu.wifi.supplicant.plist`)
       - `bluetooth` (4 KiB-signed `ios27` `BlueTool` / `bluetoothd` / `QcaBTType0.dylib`)
       - `xpc/launchd.plist` + `launchd.plist.sig` (merged & 4 KiB detached-signed launchd cache)
  3. Builds `.cache/nm-ios27/NativeAdrenoMetal.bundle` (`ios27`, 4 KiB page size, auto-bootstrapping Mesa `85fda3b36405`).
  4. Generates `data-ipados27-48g.dbr` (`48 GiB` persistent APFS Data seed) if absent, reads its APFS volume UUID,
     automatically updates `CONFIG_XNU_OWNER_DATA_VOLUME_UUID` in `configs/tb321fu_ipados27_defconfig`, and removes
     any stale `kern_exec.o` / `owner-data-volume.h` so the next `./unixnu build kernel --os ipados-27` embeds the
     exact matching Data UUID.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
REPO = HERE.parents[1]
WORKSPACE = REPO.parent
CORE = WORKSPACE / "refs/UniXNU"
ATH12K_REF = WORKSPACE / "refs/Ath12kWifi"
QBT_REF = WORKSPACE / "refs/QcaBluetooth"
NM_REF = WORKSPACE / "refs/NativeMetal"
BLOBS_STAGED = WORKSPACE / "vendor_blobs/staged"
DEFCONFIG = REPO / "configs/tb321fu_ipados27_defconfig"

RUNTIME_DIR = REPO / ".cache/ipados27-runtime"
NM_OUT = REPO / ".cache/nm-ios27/NativeAdrenoMetal.bundle"
ATH12K_WORK = REPO / ".cache/Ath12kWifi-ios-work"

OS_IMAGE_BYTES = 9_613_344_768  # Exact raw size of 24A446 OS DMG (from signed policy header)

FIRMWARE_MAP = {
    REPO / ".cache/tb321fu-wifi-stage/firmware/ath12k/WCN7850/hw2.0/amss.bin": BLOBS_STAGED / "wcn7850/amss20.bin",
    REPO / ".cache/tb321fu-wifi-stage/firmware/ath12k/WCN7850/hw2.0/m3.bin": BLOBS_STAGED / "wcn7850/phy_ucode20.elf",
    REPO / ".cache/tb321fu-wifi-stage/firmware/ath12k/WCN7850/hw2.0/board.bin": BLOBS_STAGED / "wcn7850/bdwlan_prc_kirby.elf",
    REPO / ".cache/tb321fu-wifi-stage/firmware/ath12k/WCN7850/hw2.0/regdb.bin": BLOBS_STAGED / "wcn7850/regdb.bin",
    REPO / ".cache/tb321fu-bt-fw-stage/firmware/qca/hmtbtfw20.tlv": BLOBS_STAGED / "bluetooth/hmtbtfw20.tlv",
    REPO / ".cache/tb321fu-bt-fw-stage/firmware/qca/hmtnv20.bin": BLOBS_STAGED / "bluetooth/hmtnv20_Kirby_prc.bin",
    REPO / ".cache/tb321fu-iris-fw-stage/firmware/qcom/sm8650/tb321fu/vpu33_4v.mbn": BLOBS_STAGED / "vpu/vpu33_4v.mbn",
    REPO / ".cache/tb321fu-lpass-fw-stage/firmware/lpass/adsp.mbn": BLOBS_STAGED / "lpass/adsp.mbn",
    REPO / ".cache/tb321fu-lpass-fw-stage/firmware/lpass/adsp_dtb.mbn": BLOBS_STAGED / "lpass/adsp_dtb.mbn",
}


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k != "SDKROOT"}


def sha256_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sync_defconfig_data_uuid(defconfig_path: Path, new_uuid: str, work_dir: Path | None = None) -> bool:
    """Update CONFIG_XNU_OWNER_DATA_VOLUME_UUID in defconfig; return True if modified."""
    norm = new_uuid.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}", norm):
        raise ValueError(f"Invalid APFS Data volume UUID: {new_uuid!r}")
    txt = defconfig_path.read_text(encoding="utf-8")
    pattern = r'^CONFIG_XNU_OWNER_DATA_VOLUME_UUID="([^"]*)"$'
    m = re.search(pattern, txt, re.M)
    if not m:
        raise ValueError(f"Missing CONFIG_XNU_OWNER_DATA_VOLUME_UUID in {defconfig_path}")
    if m.group(1).upper() == norm:
        return False
    updated = re.sub(pattern, f'CONFIG_XNU_OWNER_DATA_VOLUME_UUID="{norm}"', txt, count=1, flags=re.M)
    defconfig_path.write_text(updated, encoding="utf-8")

    # Remove stale compiled kern_exec.o & owner-data-volume.h if an earlier kernel build exists
    if work_dir and work_dir.is_dir():
        for stale in (
            work_dir / "tree/build/xnu/owner-data-volume.h",
            work_dir / "tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/kern_exec.o",
        ):
            stale.unlink(missing_ok=True)
    return True


def stage_firmware_caches() -> dict[str, str]:
    staged: dict[str, str] = {}
    for dst, src in FIRMWARE_MAP.items():
        if not src.is_file():
            raise SystemExit(
                f"Missing extracted proprietary firmware blob: {src}\n"
                f"Run `python3 scripts/extract-tb321fu-blobs.py --serial <DEVICE_SERIAL>` "
                f"(or `--stock-image-dir <9008_Tool/image>`) first."
            )
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        staged[str(dst.relative_to(REPO))] = sha256_file(dst)
    print(f"[OK] Staged {len(staged)} runtime firmware blobs under .cache/tb321fu-*-stage/")
    return staged


@contextlib.contextmanager
def mount_os_dmg_readonly(os_dmg: Path):
    info = plistlib.loads(subprocess.check_output(["hdiutil", "info", "-plist"]))
    for entry in info.get("images", []):
        if Path(entry.get("image-path", "")).resolve() == os_dmg.resolve():
            if entry.get("writeable", True):
                raise SystemExit(f"{os_dmg} is attached writable; detach it first")
            mounts = [
                Path(it["mount-point"])
                for it in entry.get("system-entities", [])
                if it.get("mount-point") and (Path(it["mount-point"]) / "sbin/launchd").is_file()
            ]
            if len(mounts) == 1:
                yield mounts[0]
                return
    with tempfile.TemporaryDirectory(prefix="tb321fu-24a446-os-") as td:
        mnt = Path(td) / "mnt"
        mnt.mkdir()
        attached = plistlib.loads(
            subprocess.check_output(
                ["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mnt), "-plist", str(os_dmg)]
            )
        )
        dev = attached["system-entities"][0]["dev-entry"]
        try:
            yield mnt
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", dev], check=False)


def locate_os_dmg(ipsw_dir: Path) -> Path:
    for cand in sorted(ipsw_dir.glob("*.dmg*")):
        if not cand.is_file() or cand.name.endswith(".trustcache"):
            continue
        try:
            out = subprocess.check_output(["hdiutil", "imageinfo", "-plist", str(cand)])
            if int(plistlib.loads(out)["Size Information"]["Total Bytes"]) == OS_IMAGE_BYTES:
                return cand
        except Exception:
            continue
    raise SystemExit(f"Could not find 24A446 OS DMG ({OS_IMAGE_BYTES} raw bytes) in {ipsw_dir}")


def build_ios_wifi_supplicant(out_dir: Path) -> dict:
    """Build 4 KiB-signed ios `/usr/libexec/unixnu-wpa_supplicant` and launchd job."""
    env = clean_env()
    if not (ATH12K_WORK / ".git").exists():
        ATH12K_WORK.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", str(ATH12K_REF), str(ATH12K_WORK)], env=env, check=True)
    if not (ATH12K_WORK / "out/source-identity.json").is_file():
        subprocess.run([sys.executable, str(ATH12K_WORK / "tools/fetch-sources.py")], env=env, check=True)

    subprocess.run([sys.executable, str(ATH12K_WORK / "tools/build-supplicant.py"), "--target", "ios"], env=env, check=True)
    built_bin = ATH12K_WORK / "out/wpa-ios/bin/wpa_supplicant"
    if not built_bin.is_file():
        raise SystemExit(f"Expected ios wpa_supplicant at {built_bin}")

    wifi_bin = out_dir / "wifi-bin"
    etc_wifi = out_dir / "etc/wifi"
    daemons = out_dir / "daemons"
    for d in (wifi_bin, etc_wifi, daemons):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    dst_bin = wifi_bin / "unixnu-wpa_supplicant"
    shutil.copy2(built_bin, dst_bin)
    dst_bin.chmod(0o755)
    ent = out_dir / "entitlements.plist"
    ent.write_bytes(plistlib.dumps({}, fmt=plistlib.FMT_XML))
    subprocess.run(
        [
            "codesign", "--force", "--sign", "-",
            "--pagesize", "4096",
            "--identifier", "org.unixnu.wifi.supplicant",
            "--entitlements", str(ent),
            str(dst_bin),
        ],
        env=env,
        check=True,
    )
    subprocess.run(["codesign", "--verify", "--strict", str(dst_bin)], env=env, check=True)
    (etc_wifi / "wpa_supplicant.conf").write_text("# Managed via native Wi-Fi control channel\nap_scan=1\n", encoding="utf-8")
    job = {
        "Label": "org.unixnu.wifi.supplicant",
        "ProgramArguments": [
            "/usr/libexec/unixnu-wpa_supplicant",
            "-Dsheng",
            "-ien0",
            "-c/private/var/ngpu/etc/wifi/wpa_supplicant.conf",
            "-q",
            "-s",
        ],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 3,
        "UserName": "root",
        "Umask": 0o77,
        "ProcessType": "Interactive",
    }
    (daemons / "org.unixnu.wifi.supplicant.plist").write_bytes(plistlib.dumps(job, fmt=plistlib.FMT_XML))
    rep = {"binary": str(dst_bin), "sha256": sha256_file(dst_bin)}
    (out_dir / "report.json").write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    return rep


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ipsw-dir", type=Path, default=CORE / "out/ipsw/24A446")
    ap.add_argument("--os-dmg", type=Path, default=None)
    ap.add_argument("--data-gib", type=int, default=48, help="Persistent APFS Data volume size in GiB (default: 48)")
    ap.add_argument("--firmware-only", action="store_true", help="Only stage .cache/tb321fu-*-stage firmware directories")
    ap.add_argument("--skip-native-metal", action="store_true", help="Skip rebuilding .cache/nm-ios27/NativeAdrenoMetal.bundle if present")
    ap.add_argument("--regen-data-seed", action="store_true", help="Force regeneration of data-ipados27-<gib>g.dbr")
    args = ap.parse_args()

    stage_firmware_caches()
    if args.firmware_only:
        return

    env = clean_env()
    ipsw_dir = args.ipsw_dir.resolve()
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Bundle 24A446 Apple base TrustCaches
    trust_files = sorted(ipsw_dir.glob("*.trustcache"))
    if len(trust_files) < 3:
        raise SystemExit(
            f"Expected >=3 extracted 24A446 .trustcache files in {ipsw_dir}, found {len(trust_files)}.\n"
            f"Run `./unixnu defconfig tb321fu_ipados27_defconfig -D {REPO} --os ipados-27` inside {CORE} first."
        )
    apple_trust = RUNTIME_DIR / "apple-trust-24A446.bundle"
    subprocess.run(
        [sys.executable, str(CORE / "scripts/bundle-ipsw-trust.py"), str(apple_trust), *(str(p) for p in trust_files)],
        env=env,
        check=True,
    )
    print(f"[OK] Built {apple_trust.name} from {len(trust_files)} IPSW trustcaches")

    # 2. Mount 24A446 OS DMG read-only and build runtime components + Data seed
    os_dmg = args.os_dmg.resolve() if args.os_dmg else locate_os_dmg(ipsw_dir)
    work_out = CORE / "out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27"
    work_out.mkdir(parents=True, exist_ok=True)
    seed_path = work_out / f"data-ipados27-{args.data_gib}g.dbr"

    sys.path.insert(0, str(CORE / "scripts"))
    import importlib.util
    bbr_spec = importlib.util.spec_from_file_location("bbr", CORE / "scripts/build-boot-runtime.py")
    assert bbr_spec and bbr_spec.loader
    bbr = importlib.util.module_from_spec(bbr_spec)
    bbr_spec.loader.exec_module(bbr)

    with mount_os_dmg_readonly(os_dmg) as mount:
        # Wallpapers
        for prof, sub in (("ipados27", "wallpaper"), ("ipados27-floating", "wallpaper-floating")):
            w_dst = RUNTIME_DIR / sub
            shutil.rmtree(w_dst, ignore_errors=True)
            subprocess.run(
                [sys.executable, str(CORE / "scripts/make-wallpaper-overlay.py"), str(mount), str(w_dst), prof],
                env=env,
                check=True,
            )
        print("[OK] Built PNG wallpaper overlays")

        # AppSync + TB321FU KTZ8866 BacklightMode.m
        appsync_dir = RUNTIME_DIR / "appsync"
        shutil.rmtree(appsync_dir, ignore_errors=True)
        subprocess.run(
            [sys.executable, str(CORE / "scripts/appsync/build.py"), "--os-root", str(mount), "--output", str(appsync_dir), "--pagesize", "4096"],
            env=env,
            check=True,
        )
        subprocess.run(
            [sys.executable, str(REPO / "scripts/build-tb321fu-ipados27-appsync.py"), "--output", str(appsync_dir), "--pagesize", "4096"],
            env=env,
            check=True,
        )
        print("[OK] Built AppSync + Tb321fuBacklightMode.m (4 KiB signed)")

        # AppleAuthStore compat
        auth_dir = RUNTIME_DIR / "apple-auth-compat"
        shutil.rmtree(auth_dir, ignore_errors=True)
        subprocess.run(
            [sys.executable, str(CORE / "scripts/apple-auth-compat/build.py"), str(auth_dir), "ios27", "--pagesize", "4096"],
            env=env,
            check=True,
        )
        print("[OK] Built AppleAuthStore ios27 compat (4 KiB signed)")

        # Wi-Fi ios supplicant
        wifi_dir = RUNTIME_DIR / "wifi"
        build_ios_wifi_supplicant(wifi_dir)
        print("[OK] Built Wi-Fi 7 ios unixnu-wpa_supplicant (4 KiB signed)")

        # Bluetooth ios27 userland
        bt_dir = RUNTIME_DIR / "bluetooth"
        shutil.rmtree(bt_dir, ignore_errors=True)
        subprocess.run(
            [
                sys.executable,
                str(QBT_REF / "tools/build-userland.py"),
                str(bt_dir),
                "--bluetoothd",
                str(mount / "usr/sbin/bluetoothd"),
                "--os",
                "ios27",
            ],
            cwd=QBT_REF / "tools",
            env=env,
            check=True,
        )
        bt_rep = json.loads((bt_dir / "report.json").read_text(encoding="utf-8"))
        print("[OK] Built Bluetooth ios27 userland (4 KiB signed)")

        # Merged & 4 KiB detached-signed launchd.plist
        merged_daemons = RUNTIME_DIR / "merged-daemons"
        shutil.rmtree(merged_daemons, ignore_errors=True)
        merged_daemons.mkdir(parents=True, exist_ok=True)
        for src_d in (wifi_dir / "daemons", auth_dir / "daemons"):
            for pf in sorted(src_d.glob("*.plist")):
                shutil.copy2(pf, merged_daemons / pf.name)
        xpc_plist = RUNTIME_DIR / "xpc/launchd.plist"
        shutil.rmtree(xpc_plist.parent, ignore_errors=True)
        cache_rep = bbr.merge_launchd_cache(
            mount / "System/Library/xpc/launchd.plist",
            merged_daemons,
            xpc_plist,
            {"com.apple.iconservices.iconservicesagent": {"FORCE_SOFTWARE_RENDERER": "0", "CI_ENABLE_METAL_GPU": "0"}},
            bt_rep.get("launchd_job_overrides"),
        )
        cache_rep.update(bbr.sign_launchd_cache(xpc_plist, pagesize=4096))
        (xpc_plist.parent / "report.json").write_text(json.dumps(cache_rep, indent=2) + "\n", encoding="utf-8")
        print(f"[OK] Merged & signed xpc/launchd.plist (CDHash={cache_rep['cdhash']})")

        # Persistent APFS Data seed + automatic defconfig UUID synchronization
        if args.regen_data_seed or not seed_path.is_file():
            seed_path.unlink(missing_ok=True)
            subprocess.run(
                [
                    sys.executable,
                    str(CORE / "scripts/make-data-seed.py"),
                    str(mount),
                    str(seed_path),
                    "--gib",
                    str(args.data_gib),
                    "--build",
                    "24A446",
                    "--skip-setup",
                ],
                env=env,
                check=True,
            )
            print(f"[OK] Generated {args.data_gib} GiB APFS Data seed: {seed_path}")

    from unixnu import runtime as ux_runtime  # type: ignore
    seed_uuid = ux_runtime.seed_uuid(work_out / "tree", seed_path)
    changed = sync_defconfig_data_uuid(DEFCONFIG, seed_uuid, work_dir=work_out)
    if changed:
        print(f"[!!] Updated CONFIG_XNU_OWNER_DATA_VOLUME_UUID={seed_uuid} in {DEFCONFIG.relative_to(REPO)}")
        print("     -> Re-run `./unixnu defconfig ... && env -u SDKROOT ./unixnu build kernel --os ipados-27` before packing Gate-2!")
    else:
        print(f"[OK] {DEFCONFIG.name} already matches Data seed UUID {seed_uuid}")

    # 3. NativeMetal V2 (ios27, 4 KiB page size)
    if not (args.skip_native_metal and (NM_OUT / "NativeAdrenoMetal").is_file()):
        NM_OUT.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                sys.executable,
                str(CORE / "scripts/build-native-metal-plugin.py"),
                "--source",
                str(NM_REF),
                "--target",
                "ios27",
                "--no-seed-cache",
                "--pagesize",
                "4096",
                "--out",
                str(NM_OUT),
            ],
            env=env,
            check=True,
        )
        print(f"[OK] Built NativeMetal V2 ios27 4 KiB bundle at {NM_OUT}")


if __name__ == "__main__":
    main()
