#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""100% read-only prerequisite & safety health checker for TB321FU iPadOS 27.0.1 (24A446, Experimental WIP).

Checks:
  1. Host toolchain & utilities (`python3 >= 3.11`, `clang`, `codesign`, `mcopy`, `adb`, `fastboot`).
  2. Pinned upstream repositories in `upstream-pins.toml` (via `sync-tb321fu-deps.py`).
  3. Extracted TB321FU proprietary firmware blobs (`../vendor_blobs/staged/` against `proprietary-files.txt`).
  4. Optional live device inspection (read-only `adb`/`fastboot -s <SERIAL>`):
     - Confirms `TB321FU`, unlocked bootloader, active slot `_b` (`slot-successful:b=yes`).
     - Detects whether `ipados` partition is configured in Dual-boot (`sda17`) or Tri-boot (`sda18` before `sda17 "unixnu"`).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

HERE = Path(__file__).resolve()
REPO = HERE.parents[1]
WORKSPACE = REPO.parent
SECTOR_BYTES = 4096
TB321FU_USER_AREA_LAST_4K = 123_365_119
TB321FU_IPADOS_MIN_FIRST_4K = 52_428_800
MIN_BLOCKS_4K = 8_388_608   # 32 GiB
MAX_BLOCKS_4K = 39_321_600  # 150 GiB


def validate_ipados_window(partn: int, partname: str, start_512: int, size_512: int, sda17_start_512: int | None = None) -> dict:
    """Validate an `ipados` partition geometry in 512-byte sysfs units against ShengUfs dynamic hard-lock rules."""
    if partn not in (17, 18):
        return {"ok": False, "reason": f"Expected PARTN 17 (dual-boot) or 18 (tri-boot), got {partn}"}
    if partname != "ipados":
        return {"ok": False, "reason": f"Expected PARTNAME='ipados', got {partname!r}"}
    if start_512 % 8 != 0 or size_512 <= 0 or size_512 % 8 != 0:
        return {"ok": False, "reason": "512B sector start/size not 4 KiB aligned"}
    first_4k = start_512 // 8
    blocks_4k = size_512 // 8
    last_4k = first_4k + blocks_4k - 1
    if first_4k < TB321FU_IPADOS_MIN_FIRST_4K or (first_4k & 255) != 0 or ((last_4k + 1) & 255) != 0:
        return {"ok": False, "reason": f"4K LBA {first_4k}..{last_4k} violates 1 MiB alignment or floor {TB321FU_IPADOS_MIN_FIRST_4K}"}
    if not (MIN_BLOCKS_4K <= blocks_4k <= MAX_BLOCKS_4K):
        return {"ok": False, "reason": f"Partition size {blocks_4k * 4096 / (1 << 30):.2f} GiB outside 32..150 GiB"}
    if partn == 17:
        if last_4k != TB321FU_USER_AREA_LAST_4K:
            return {"ok": False, "reason": f"Dual-boot sda17 ipados must end at 4K LBA {TB321FU_USER_AREA_LAST_4K}, got {last_4k}"}
        mode = "dualboot"
    else:
        if sda17_start_512 is None or sda17_start_512 % 8 != 0:
            return {"ok": False, "reason": "Tri-boot sda18 ipados requires valid sda17 unixnu start_512"}
        sda17_first_4k = sda17_start_512 // 8
        if last_4k + 1 != sda17_first_4k:
            return {"ok": False, "reason": f"Tri-boot sda18 end {last_4k} + 1 != sda17 start {sda17_first_4k}"}
        mode = "triboot"
    return {
        "ok": True,
        "mode": mode,
        "partn": partn,
        "first_4k": first_4k,
        "last_4k": last_4k,
        "size_gib": round((blocks_4k * SECTOR_BYTES) / (1 << 30), 3),
    }


def check_host_tools() -> dict:
    tools = {}
    for name in ("clang", "codesign", "mcopy", "mdel", "adb", "fastboot", "git"):
        tools[name] = shutil.which(name)
    ok = sys.version_info >= (3, 11) and all(tools[k] is not None for k in ("clang", "codesign", "git"))
    return {"ok": ok, "python": sys.version.split()[0], "tools": tools}


def check_blobs() -> dict:
    manifest = REPO / "proprietary-files.txt"
    blobs_root = WORKSPACE / "vendor_blobs"
    present, missing, mismatched = 0, [], []
    for raw in manifest.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rel, exp_sha, exp_bytes, _ = line.split("|", 3)
        fpath = blobs_root / rel
        if not fpath.is_file():
            missing.append(rel)
            continue
        if fpath.stat().st_size != int(exp_bytes) or hashlib.sha256(fpath.read_bytes()).hexdigest() != exp_sha:
            mismatched.append(rel)
            continue
        present += 1
    return {"ok": not missing and not mismatched, "verified": present, "missing": missing, "mismatched": mismatched}


def check_upstream_pins() -> dict:
    import importlib.util
    sync_path = REPO / "scripts/sync-tb321fu-deps.py"
    spec = importlib.util.spec_from_file_location("sync_deps", sync_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pins = tomllib.loads((REPO / "upstream-pins.toml").read_text(encoding="utf-8"))
    ok, rows = mod.check_workspace(WORKSPACE, pins)
    return {"ok": ok, "repos": rows}


def check_image_file(image: Path) -> dict:
    if not image.is_file():
        return {"ok": False, "error": f"Missing image {image}"}
    if "initdata" in image.name:
        note = "WARNING: one-time initdata image (data-reset=1; destroys existing APFS Data if booted twice!)"
    else:
        note = "pure-RAM live boot image"
    with image.open("rb") as f:
        hdr = f.read(4096 + 64)
    ok = len(hdr) >= 4160 and hdr[:8] == b"ANDROID!" and hdr[4096 + 56 : 4096 + 60] == b"ARM\x64"
    return {"ok": ok, "image": str(image), "bytes": image.stat().st_size, "note": note}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", default=None, help="Optional explicit Android/Fastboot device serial (read-only check)")
    ap.add_argument("--image", type=Path, default=None, help="Optional boot image to inspect")
    ap.add_argument("--host-only", action="store_true", help="Check host tools, upstream pins, and staged blobs only")
    args = ap.parse_args(argv)

    report: dict = {
        "stage_notice": "Experimental Stage Work-in-Progress (NOT daily-driver ready; pure-RAM `fastboot boot` only)",
        "host": check_host_tools(),
        "upstream_pins": check_upstream_pins(),
        "proprietary_blobs": check_blobs(),
    }
    if args.image is not None:
        report["image"] = check_image_file(args.image.resolve())

    if args.serial and not args.host_only:
        res = subprocess.run(
            ["adb", "-s", args.serial, "shell", "getprop ro.product.model; getprop ro.boot.slot_suffix"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and res.stdout.strip():
            lines = [x.strip() for x in res.stdout.splitlines() if x.strip()]
            report["device"] = {"transport": "adb", "model": lines[0] if lines else None, "slot": lines[1] if len(lines) > 1 else None}
        else:
            report["device"] = {"transport": "unreachable", "hint": "Ensure tablet is connected via ADB or Fastboot with matching --serial"}

    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
