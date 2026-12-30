#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Plan and offline-patch TB321FU LUN0 GPT backup dumps to carve out the `"ipados"` partition.

Supports BOTH deployment topologies compatible with the dynamic ShengUfs `"ipados"` hard-lock:
  1. `--mode dualboot` (Android `sda16` + iPadOS `sda17 "ipados"`):
     Carves `sda17` (`"ipados"`, default `64 GiB`, range `32..150 GiB`) at the end of LUN0
     (`last_4k = 123,365,119`), for users running Android + iPadOS without macOS.
  2. `--mode triboot` (Android `sda16` + macOS `sda17 "unixnu"` + iPadOS `sda18 "ipados"`):
     Preserves an existing macOS `sda17` (`"unixnu"`, `32 GiB` or `150 GiB`) untouched at the end
     of LUN0 and carves `sda18` (`"ipados"`, default `64 GiB`, range `32..150 GiB`) immediately
     before `sda17` (`last_4k = sda17_first - 1`), shrinking Android `sda16` cleanly.

Prints the exact safe `f2fs-shrink` byte ceiling (>= 16 MiB safety margin below the new `sda16` end)
and writes CRC32-verified `gpt-primary.after` / `gpt-backup.after` for `pack-tb321fu-gpt-ramrec.py`.
Operates strictly on local GPT backup files and NEVER writes directly to a connected device.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import uuid
import zlib

HERE = Path(__file__).resolve()
REPO = HERE.parents[1]
DEFAULT_UNIXNU = REPO.parent / "refs/UniXNU"

SECTOR_BYTES = 4096
GIB_BYTES = 1 << 30
BLOCKS_PER_GIB_4K = GIB_BYTES // SECTOR_BYTES  # 262,144
TB321FU_USER_AREA_LAST_4K = 123_365_119
TB321FU_IPADOS_MIN_FIRST_4K = 52_428_800
MACOS_PRESET_FIRST_4K = {
    32: 114_976_512,
    150: 84_043_520,
}
LINUX_DATA_GUID = uuid.UUID("0FC63DAF-8483-4772-8E79-3D69D8477DE4")
SAFETY_MARGIN_BYTES = 16 * 1024 * 1024  # 16 MiB headroom below new sda16 end for f2fs-shrink


def guid_to_mixed_endian(u: uuid.UUID) -> bytes:
    d1, d2, d3 = struct.unpack(">IHH", u.bytes[:8])
    return struct.pack("<IHH", d1, d2, d3) + u.bytes[8:]


def compute_plan(
    mode: str = "dualboot",
    ipados_gib: int = 64,
    macos_gib: int = 150,
    current_sda16_first_4k: int = 3_613_096,
    macos_first_4k_override: int | None = None,
) -> dict:
    if mode not in ("dualboot", "triboot"):
        raise ValueError(f"Unsupported mode {mode!r} (choose 'dualboot' or 'triboot')")
    if not (32 <= ipados_gib <= 150):
        raise ValueError(f"ipados_gib must be between 32 and 150 GiB, got {ipados_gib}")

    ipados_blocks = ipados_gib * BLOCKS_PER_GIB_4K
    if mode == "dualboot":
        ipados_partn = 17
        ipados_last = TB321FU_USER_AREA_LAST_4K
        ipados_first = ipados_last - ipados_blocks + 1
        macos_info = None
    else:
        ipados_partn = 18
        if macos_first_4k_override is not None:
            macos_first = macos_first_4k_override
        else:
            if macos_gib not in MACOS_PRESET_FIRST_4K:
                raise ValueError(f"Unsupported macos_gib {macos_gib} (choose 32 or 150)")
            macos_first = MACOS_PRESET_FIRST_4K[macos_gib]
        if (macos_first & 255) != 0 or not (84_043_520 <= macos_first <= 114_976_512):
            raise ValueError(f"Invalid existing macOS sda17 first_4k {macos_first}")
        ipados_last = macos_first - 1
        ipados_first = ipados_last - ipados_blocks + 1
        macos_bytes = (TB321FU_USER_AREA_LAST_4K - macos_first + 1) * SECTOR_BYTES
        macos_info = {
            "partn": 17,
            "dev": "/dev/block/sda17",
            "name": "unixnu",
            "first_4k": macos_first,
            "last_4k": TB321FU_USER_AREA_LAST_4K,
            "start_512": macos_first * 8,
            "size_512": (TB321FU_USER_AREA_LAST_4K - macos_first + 1) * 8,
            "bytes": macos_bytes,
            "gib": round(macos_bytes / GIB_BYTES, 3),
        }

    if ipados_first < TB321FU_IPADOS_MIN_FIRST_4K or (ipados_first & 255) != 0:
        raise ValueError(
            f"Requested ipados partition start {ipados_first} violates TB321FU safety floor {TB321FU_IPADOS_MIN_FIRST_4K}"
        )

    new_sda16_last = ipados_first - 1
    if new_sda16_last <= current_sda16_first_4k + 1_048_576:
        raise ValueError("Insufficient space left for Android sda16 userdata")

    new_sda16_bytes = (new_sda16_last - current_sda16_first_4k + 1) * SECTOR_BYTES
    f2fs_target_bytes = ((new_sda16_bytes - SAFETY_MARGIN_BYTES) // SECTOR_BYTES) * SECTOR_BYTES
    ipados_bytes = (ipados_last - ipados_first + 1) * SECTOR_BYTES
    recommended_data_gib = max(12, ipados_gib - 16)

    plan = {
        "mode": mode,
        "ipados_gib": ipados_gib,
        "sector_bytes": SECTOR_BYTES,
        "sda16_userdata": {
            "first_4k": current_sda16_first_4k,
            "new_last_4k": new_sda16_last,
            "new_bytes": new_sda16_bytes,
            "new_gib": round(new_sda16_bytes / GIB_BYTES, 3),
            "safe_f2fs_shrink_bytes": f2fs_target_bytes,
            "safe_f2fs_shrink_4k_blocks": f2fs_target_bytes // SECTOR_BYTES,
            "safety_margin_mib": SAFETY_MARGIN_BYTES // (1024 * 1024),
        },
        "ipados_partition": {
            "partn": ipados_partn,
            "dev": f"/dev/block/sda{ipados_partn}",
            "name": "ipados",
            "first_4k": ipados_first,
            "last_4k": ipados_last,
            "start_512": ipados_first * 8,
            "size_512": (ipados_last - ipados_first + 1) * 8,
            "bytes": ipados_bytes,
            "gib": round(ipados_bytes / GIB_BYTES, 3),
            "recommended_data_seed_gib": recommended_data_gib,
        },
    }
    if macos_info is not None:
        plan["sda17_unixnu_preserved"] = macos_info
    return plan


def deterministic_part_guid(tag: str, first_4k: int, last_4k: int) -> bytes:
    u = uuid.uuid5(LINUX_DATA_GUID, f"tb321fu:{tag}:{first_4k}:{last_4k}")
    return guid_to_mixed_endian(u)


def encode_gpt_entry(type_guid: uuid.UUID, unique_guid_bytes: bytes, first_lba: int, last_lba: int, attrs: int, name: str) -> bytes:
    entry = bytearray(128)
    entry[0:16] = guid_to_mixed_endian(type_guid)
    entry[16:32] = unique_guid_bytes
    struct.pack_into("<QQQ", entry, 32, first_lba, last_lba, attrs)
    name_utf16 = name.encode("utf-16le")
    if len(name_utf16) > 72:
        raise ValueError(f"Partition name too long: {name!r}")
    entry[56 : 56 + len(name_utf16)] = name_utf16
    return bytes(entry)


def patch_gpt_dumps(
    primary_in: Path,
    backup_in: Path,
    out_dir: Path,
    mode: str = "dualboot",
    ipados_gib: int = 64,
    macos_gib: int = 150,
) -> dict:
    pri_raw = primary_in.read_bytes()
    bak_raw = backup_in.read_bytes()
    if len(pri_raw) < 6 * SECTOR_BYTES or len(bak_raw) < 5 * SECTOR_BYTES:
        raise ValueError("Expected >=24 KiB primary GPT (6 x 4K) and >=20 KiB backup GPT (5 x 4K)")

    hdr = pri_raw[SECTOR_BYTES : 2 * SECTOR_BYTES]
    if hdr[:8] != b"EFI PART":
        raise ValueError("Primary GPT missing 'EFI PART' signature at LBA 1")
    entries_lba, entry_count, entry_size = struct.unpack_from("<QII", hdr, 72)
    if entries_lba != 2 or entry_size != 128 or entry_count < 18:
        raise ValueError(f"Unexpected GPT geometry: entries_lba={entries_lba}, count={entry_count}, size={entry_size}")

    table_bytes = entry_count * entry_size
    table = bytearray(pri_raw[2 * SECTOR_BYTES : 2 * SECTOR_BYTES + table_bytes])
    if (zlib.crc32(table) & 0xFFFFFFFF) != struct.unpack_from("<I", hdr, 88)[0]:
        raise ValueError("Input primary GPT entries CRC32 mismatch")

    def parse_entry(idx0: int) -> dict | None:
        raw = table[idx0 * 128 : (idx0 + 1) * 128]
        if all(b == 0 for b in raw[:16]):
            return None
        first_lba, last_lba, attrs = struct.unpack_from("<QQQ", raw, 32)
        name = raw[56:128].decode("utf-16le").split("\x00", 1)[0]
        return {"index": idx0 + 1, "first": first_lba, "last": last_lba, "attrs": attrs, "name": name, "raw": bytes(raw)}

    e16 = parse_entry(15)
    if not e16 or e16["name"] != "userdata":
        raise ValueError(f"Expected GPT slot 16 to be Android 'userdata', got {e16}")
    e17 = parse_entry(16)
    e18 = parse_entry(17)

    if mode == "dualboot":
        if e17 is not None or e18 is not None:
            raise ValueError("Dual-boot split expects GPT slots 17 and 18 to be empty (use --mode triboot if macOS sda17 exists)")
        plan = compute_plan("dualboot", ipados_gib=ipados_gib, current_sda16_first_4k=e16["first"])
        ip_idx0 = 16
    else:
        if e17 is None or e17["name"] != "unixnu" or e17["last"] != TB321FU_USER_AREA_LAST_4K:
            raise ValueError(f"Tri-boot split requires existing macOS 'unixnu' in GPT slot 17 ending at {TB321FU_USER_AREA_LAST_4K}, got {e17}")
        if e18 is not None:
            raise ValueError(f"GPT slot 18 is already occupied by {e18}")
        plan = compute_plan(
            "triboot",
            ipados_gib=ipados_gib,
            current_sda16_first_4k=e16["first"],
            macos_first_4k_override=e17["first"],
        )
        ip_idx0 = 17

    if e16["last"] < plan["ipados_partition"]["last_4k"]:
        raise ValueError(f"Current sda16 end {e16['last']} does not cover requested ipados window {plan['ipados_partition']}")

    # Shrink sda16 end LBA and write new "ipados" entry in slot 17 (dualboot) or 18 (triboot)
    struct.pack_into("<Q", table, 15 * 128 + 40, plan["sda16_userdata"]["new_last_4k"])
    ip_spec = plan["ipados_partition"]
    ip_entry = encode_gpt_entry(
        LINUX_DATA_GUID,
        deterministic_part_guid("ipados", ip_spec["first_4k"], ip_spec["last_4k"]),
        ip_spec["first_4k"],
        ip_spec["last_4k"],
        e16["attrs"],
        "ipados",
    )
    table[ip_idx0 * 128 : (ip_idx0 + 1) * 128] = ip_entry

    pri_mut = bytearray(pri_raw)
    bak_mut = bytearray(bak_raw)
    pri_mut[2 * SECTOR_BYTES : 2 * SECTOR_BYTES + table_bytes] = table
    bak_mut[:table_bytes] = table

    entries_crc = zlib.crc32(table) & 0xFFFFFFFF
    for region, hdr_off in ((pri_mut, SECTOR_BYTES), (bak_mut, len(bak_mut) - SECTOR_BYTES)):
        hdr_size = struct.unpack_from("<I", region, hdr_off + 12)[0]
        struct.pack_into("<I", region, hdr_off + 88, entries_crc)
        struct.pack_into("<I", region, hdr_off + 16, 0)
        hdr_crc = zlib.crc32(region[hdr_off : hdr_off + hdr_size]) & 0xFFFFFFFF
        struct.pack_into("<I", region, hdr_off + 16, hdr_crc)

    # Verify non-overlap across all populated entries
    used_ranges = []
    for idx0 in range(entry_count):
        raw = table[idx0 * 128 : (idx0 + 1) * 128]
        if all(b == 0 for b in raw[:16]):
            continue
        lo, hi = struct.unpack_from("<QQ", raw, 32)
        if lo > hi or hi > TB321FU_USER_AREA_LAST_4K:
            raise ValueError(f"Patched GPT entry {idx0 + 1} out of bounds: {lo}..{hi}")
        for o_lo, o_hi in used_ranges:
            if lo <= o_hi and o_lo <= hi:
                raise ValueError(f"Patched GPT overlap between {lo}..{hi} and {o_lo}..{o_hi}")
        used_ranges.append((lo, hi))

    out_dir.mkdir(parents=True, exist_ok=True)
    pri_before = out_dir / "gpt-primary.before"
    bak_before = out_dir / "gpt-backup.before"
    pri_after = out_dir / "gpt-primary.after"
    bak_after = out_dir / "gpt-backup.after"
    pri_before.write_bytes(pri_raw)
    bak_before.write_bytes(bak_raw)
    pri_after.write_bytes(bytes(pri_mut))
    bak_after.write_bytes(bytes(bak_mut))

    backup_lba = struct.unpack_from("<Q", pri_raw, SECTOR_BYTES + 32)[0]
    total_lbas = backup_lba + 1
    backup_blocks = len(bak_raw) // SECTOR_BYTES
    plan["outputs"] = {
        "total_disk_4k_lbas": total_lbas,
        "total_disk_bytes": total_lbas * SECTOR_BYTES,
        "primary_blocks": len(pri_raw) // SECTOR_BYTES,
        "backup_blocks": backup_blocks,
        "backup_start_4k_lba": total_lbas - backup_blocks,
        "gpt_primary_before": str(pri_before),
        "gpt_primary_before_sha256": hashlib.sha256(pri_raw).hexdigest(),
        "gpt_backup_before": str(bak_before),
        "gpt_backup_before_sha256": hashlib.sha256(bak_raw).hexdigest(),
        "gpt_primary_after": str(pri_after),
        "gpt_primary_after_sha256": hashlib.sha256(pri_mut).hexdigest(),
        "gpt_backup_after": str(bak_after),
        "gpt_backup_after_sha256": hashlib.sha256(bak_mut).hexdigest(),
    }
    (out_dir / "ipados-gpt-plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=("dualboot", "triboot"), default="dualboot", help="dualboot (sda17 ipados) or triboot (sda18 ipados before macOS sda17)")
    ap.add_argument("--gib", type=int, default=64, help="Target 'ipados' partition size in GiB (32..150, default: 64)")
    ap.add_argument("--macos-gib", type=int, choices=(32, 150), default=150, help="Existing macOS sda17 size in GiB for --mode triboot planning (32 or 150)")
    ap.add_argument("--primary-in", type=Path, default=None, help="Backed-up sda-gpt-primary.bin (24 KiB = 6 x 4K sectors)")
    ap.add_argument("--backup-in", type=Path, default=None, help="Backed-up sda-gpt-backup.bin (20 KiB = 5 x 4K sectors)")
    ap.add_argument("--out-dir", type=Path, default=None, help="Directory to write patched gpt-primary.after & gpt-backup.after")
    args = ap.parse_args()

    if args.primary_in and args.backup_in:
        out_dir = (args.out_dir or args.primary_in.parent / f"ipados-{args.mode}-{args.gib}g-plan").resolve()
        res = patch_gpt_dumps(
            args.primary_in.resolve(),
            args.backup_in.resolve(),
            out_dir,
            mode=args.mode,
            ipados_gib=args.gib,
            macos_gib=args.macos_gib,
        )
    else:
        res = compute_plan(mode=args.mode, ipados_gib=args.gib, macos_gib=args.macos_gib)

    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
