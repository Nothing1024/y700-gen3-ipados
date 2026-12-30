#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Safe 12-guard streaming writer of iPadOS 27.0.1 (24A446) userdata-root.img strictly to TB321FU's `ipados` partition.

Supports both supported TB321FU `ipados` partition slots while enforcing hard isolation:
  - Dual-boot (`Android + iPadOS`): `/dev/block/sda17` (`PARTN=17`, `PARTNAME=ipados`)
  - Tri-boot  (`Android + macOS + iPadOS`): `/dev/block/sda18` (`PARTN=18`, `PARTNAME=ipados`)

Non-negotiable redlines enforced before a single byte is written:
  - Always passes explicit `-s <serial>` to `adb`.
  - Hard-blocks `/dev/block/sda16` (Android `userdata`) and any partition with `PARTNAME=unixnu` (macOS).
  - Verifies live `model=TB321FU`, matching serial, `slot=_b`, matching `PARTN` (17 or 18),
    exact `PARTNAME=ipados`, matching 512B start & size LBAs, `blockdev --getsize64`, and unmounted status.
  - Lossless `--preserve-data` mode (DEFAULT): enforces that the 4 MiB-aligned `SHNGROOT` image
    (`15,753,805,824` B = `3,756 x 4 MiB`) fits strictly below the APFS Data / PersistOverlay window
    with >= 4 MiB guard headroom and NEVER touches existing Data blocks.
  - Streams over `adb -s <serial> exec-in` and verifies full on-device SHA-256 readback against
    `userdata-root.json`.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess
import time

ALLOWED_TARGETS = {
    "/dev/block/sda17": 17,  # Dual-boot: Android sda16 + iPadOS sda17 ("ipados")
    "/dev/block/sda18": 18,  # Tri-boot : Android sda16 + macOS sda17 ("unixnu") + iPadOS sda18 ("ipados")
}
CHUNK = 4 * 1024 * 1024  # 4 MiB
LBA_4K = 4096
GIB = 1 << 30
EXPECTED_ROOT_BYTES = 15_753_805_824  # 3,756 * 4 MiB


@dataclass(frozen=True)
class PartitionSnapshot:
    model: str
    serial: str
    slot: str
    uevent: str
    start512: int
    size512: int
    bdev_bytes: int
    mounts: str


def validate_target_device(target_dev: str) -> int:
    if target_dev not in ALLOWED_TARGETS or "sda16" in target_dev:
        raise ValueError(
            f"FATAL GUARD: target must be one of {sorted(ALLOWED_TARGETS)} (PARTNAME=ipados), got {target_dev!r}"
        )
    return ALLOWED_TARGETS[target_dev]


def compute_data_window_start_bytes(partition_bytes: int, data_gib: int = 48) -> int:
    """Compute partition-relative byte offset where PersistOverlay + APFS Data begins."""
    if partition_bytes < 32 * GIB or partition_bytes % LBA_4K != 0:
        raise ValueError(f"Invalid ipados partition size {partition_bytes} B (must be >= 32 GiB and 4K aligned)")
    pages = (data_gib * GIB) // LBA_4K
    bitmap_blocks = (pages + LBA_4K * 8 - 1) // (LBA_4K * 8)
    data_start_4k = (partition_bytes - GIB) // LBA_4K - pages - bitmap_blocks - 1
    if data_start_4k <= 0:
        raise ValueError(f"data_gib={data_gib} does not fit inside {partition_bytes // GIB} GiB ipados partition")
    return data_start_4k * LBA_4K


def validate_stream_geometry(
    img_bytes: int,
    meta_bytes: int,
    header_magic: bytes,
    partition_bytes: int,
    preserve_data: bool,
    data_gib: int = 48,
) -> int:
    if header_magic[:8] != b"SHNGROOT":
        raise ValueError("userdata-root.img missing SHNGROOT magic")
    if img_bytes <= 0 or img_bytes != meta_bytes:
        raise ValueError(f"Image size mismatch: file={img_bytes} meta={meta_bytes}")
    if img_bytes % CHUNK != 0:
        raise ValueError(f"Image size {img_bytes} is not a multiple of {CHUNK} B (run make-tb321fu-ipados27-vroots.py)")
    if img_bytes >= partition_bytes:
        raise ValueError(f"Image size {img_bytes} exceeds partition capacity {partition_bytes}")
    if preserve_data:
        data_window_start = compute_data_window_start_bytes(partition_bytes, data_gib=data_gib)
        if img_bytes + CHUNK > data_window_start:
            raise ValueError(
                f"LOSSY OVERLAP BLOCKED: --preserve-data requires image ({img_bytes} B) + 4 MiB guard "
                f"<= data window start ({data_window_start} B)"
            )
    return img_bytes // CHUNK


def validate_live_guards(
    snap: PartitionSnapshot,
    expected_serial: str,
    expected_partn: int,
    expected_start_512: int,
    expected_size_512: int,
    expected_slot: str = "_b",
) -> None:
    devname = f"sda{expected_partn}"
    if not expected_serial or not expected_serial.strip():
        raise ValueError("Guard 0 failed: explicit device serial is required")
    if snap.model != "TB321FU":
        raise ValueError(f"Guard 1 failed: model={snap.model!r} != 'TB321FU'")
    if snap.serial != expected_serial:
        raise ValueError(f"Guard 2 failed: serial={snap.serial!r} != {expected_serial!r}")
    if snap.slot != expected_slot:
        raise ValueError(f"Guard 3 failed: slot={snap.slot!r} != {expected_slot!r}")
    if f"PARTN={expected_partn}" not in snap.uevent.splitlines():
        raise ValueError(f"Guard 4 failed: PARTN={expected_partn} missing from uevent")
    if "PARTNAME=unixnu" in snap.uevent.splitlines():
        raise ValueError("Guard 5 failed: target has PARTNAME=unixnu (macOS partition — REFUSING to overwrite!)")
    if "PARTNAME=ipados" not in snap.uevent.splitlines():
        raise ValueError("Guard 5 failed: PARTNAME=ipados missing from uevent")
    if f"DEVNAME={devname}" not in snap.uevent.splitlines():
        raise ValueError(f"Guard 6 failed: DEVNAME={devname} missing from uevent")
    if snap.start512 != expected_start_512:
        raise ValueError(f"Guard 7 failed: start512={snap.start512} != {expected_start_512}")
    if snap.size512 != expected_size_512:
        raise ValueError(f"Guard 8 failed: size512={snap.size512} != {expected_size_512}")
    expected_bytes = expected_size_512 * 512
    if snap.bdev_bytes != expected_bytes:
        raise ValueError(f"Guard 9 failed: blockdev size={snap.bdev_bytes} != {expected_bytes}")
    if devname in snap.mounts or "ipados" in snap.mounts:
        raise ValueError(f"Guard 10 failed: {devname}/ipados appears mounted in /proc/mounts")


def adb_su(serial: str, cmd: str, timeout: int = 30) -> str:
    if not serial:
        raise SystemExit("FATAL GUARD: adb serial must be explicitly provided")
    if "sda16" in cmd:
        raise SystemExit("FATAL GUARD: sda16 mentioned in command")
    res = subprocess.run(
        ["adb", "-s", serial, "shell", f"su -c '{cmd}'"],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if res.returncode != 0:
        raise SystemExit(f"adb su command failed ({cmd}): rc={res.returncode} stderr={res.stderr}")
    return res.stdout.strip()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--serial", required=True, help="Explicit adb device serial (always passed via -s)")
    ap.add_argument("--image", required=True, type=Path, help="Path to 24A446 userdata-root.img")
    ap.add_argument("--meta", type=Path, default=None, help="Path to userdata-root.json (defaults beside --image)")
    ap.add_argument("--target", required=True, choices=sorted(ALLOWED_TARGETS), help="/dev/block/sda17 (dual-boot) or /dev/block/sda18 (tri-boot)")
    ap.add_argument("--expected-start-512", required=True, type=int, help="Exact start_512 from plan-tb321fu-ipados-gpt.py")
    ap.add_argument("--expected-size-512", required=True, type=int, help="Exact size_512 from plan-tb321fu-ipados-gpt.py")
    ap.add_argument("--data-gib", type=int, default=48, help="APFS Data seed size in GiB (default: 48)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--preserve-data", action="store_true", default=True, help="Lossless System-only write (DEFAULT)")
    mode.add_argument("--wipe-data", action="store_true", default=False, help="Fresh provision: also clear PersistOverlay header")
    ap.add_argument("--dry-run", action="store_true", help="Run all 12 pre-write guards without writing any blocks")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    preserve_data = not args.wipe_data
    partn = validate_target_device(args.target)
    devname = f"sda{partn}"
    meta_path = args.meta if args.meta is not None else args.image.with_suffix(".json")

    if not args.image.is_file() or not meta_path.is_file():
        raise SystemExit(f"Missing {args.image} or {meta_path}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    img_bytes = args.image.stat().st_size
    exp_sha = meta["image_sha256"]
    with args.image.open("rb") as f:
        hdr = f.read(16)

    expected_part_bytes = args.expected_size_512 * 512
    chunks_total = validate_stream_geometry(
        img_bytes=img_bytes,
        meta_bytes=int(meta["image_bytes"]),
        header_magic=hdr,
        partition_bytes=expected_part_bytes,
        preserve_data=preserve_data,
        data_gib=args.data_gib,
    )

    print(f"=== [1/4] Running 12 live hardware & GPT partition guards on {args.target} (preserve_data={preserve_data}) ===", flush=True)
    snap = PartitionSnapshot(
        model=adb_su(args.serial, "getprop ro.product.model"),
        serial=adb_su(args.serial, "getprop ro.serialno"),
        slot=adb_su(args.serial, "getprop ro.boot.slot_suffix"),
        uevent=adb_su(args.serial, f"cat /sys/class/block/{devname}/uevent"),
        start512=int(adb_su(args.serial, f"cat /sys/class/block/{devname}/start")),
        size512=int(adb_su(args.serial, f"cat /sys/class/block/{devname}/size")),
        bdev_bytes=int(adb_su(args.serial, f"blockdev --getsize64 {args.target}")),
        mounts=adb_su(args.serial, "cat /proc/mounts"),
    )
    validate_live_guards(
        snap=snap,
        expected_serial=args.serial,
        expected_partn=partn,
        expected_start_512=args.expected_start_512,
        expected_size_512=args.expected_size_512,
    )
    print(f"[OK] All 12 guards passed: {args.target} PARTNAME=ipados ({expected_part_bytes // GIB} GiB)")

    if args.dry_run:
        print("[DRY-RUN] Zero blocks written.")
        return

    print(f"=== [2/4] Streaming {img_bytes} bytes ({chunks_total} x 4 MiB) to {args.target} ===", flush=True)
    t0 = time.monotonic()
    proc = subprocess.Popen(
        ["adb", "-s", args.serial, "exec-in", f"su -c 'dd of={args.target} bs={CHUNK} conv=fsync'"],
        stdin=subprocess.PIPE,
    )
    assert proc.stdin is not None
    sent = 0
    with args.image.open("rb") as f:
        while True:
            buf = f.read(CHUNK)
            if not buf:
                break
            proc.stdin.write(buf)
            sent += len(buf)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0 or sent != img_bytes:
        raise SystemExit(f"Streaming failed: rc={rc}, sent={sent}/{img_bytes}")
    dt = max(0.001, time.monotonic() - t0)
    print(f"[OK] Streamed {sent} bytes in {dt:.1f}s ({sent / (1024 * 1024) / dt:.1f} MiB/s)")

    if args.wipe_data:
        data_start_4k = compute_data_window_start_bytes(expected_part_bytes, data_gib=args.data_gib) // LBA_4K
        print(f"=== [3/4] Clearing PersistOverlay header at 4K offset {data_start_4k} (--wipe-data) ===", flush=True)
        adb_su(args.serial, f"dd if=/dev/zero of={args.target} bs=4096 seek={data_start_4k} count=16 conv=fsync", timeout=30)
    else:
        print("=== [3/4] Skipping Data window (--preserve-data active) ===", flush=True)

    print(f"=== [4/4] Verifying full on-device SHA-256 readback ({chunks_total} x 4 MiB) ===", flush=True)
    rb = adb_su(args.serial, f"dd if={args.target} bs={CHUNK} count={chunks_total} 2>/dev/null | sha256sum", timeout=600)
    got_sha = rb.split()[0].strip().lower()
    if got_sha != exp_sha.lower():
        raise SystemExit(f"SHA-256 READBACK MISMATCH: device={got_sha} != expected={exp_sha}")
    print(f"[OK] On-device SHA-256 verified: {got_sha}")


if __name__ == "__main__":
    main()
