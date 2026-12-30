#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read only the TB321FU 24A446 Root headers and Data overlay metadata from Android.

Checks the 64 GiB sda18 layout with the default 1 GiB log reserve. No APFS page
is read. A match does not establish filesystem health or a successful GUI boot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import zlib

WORKSPACE = Path(__file__).resolve().parents[2]
OUT = (WORKSPACE / "refs/UniXNU/out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27"
       if (WORKSPACE / "refs/UniXNU").is_dir()
       else WORKSPACE / "refs-ipados27/UniXNU/out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27")
BLOCK = 4096
GIB = 1024**3
PARTITIONS = {18: ("ipados", 67_266_304, 84_043_519), 17: ("unixnu", 84_043_520, 123_365_119)}
PAGES = 48 * GIB // BLOCK
BITMAP_BLOCKS = (PAGES + BLOCK * 8 - 1) // (BLOCK * 8)
# NativeUfs::native_ufs_store_open uses partition-relative 4 KiB blocks.
DATA_START = (64 * GIB - GIB) // BLOCK - PAGES - BITMAP_BLOCKS - 1
METADATA_BLOCKS = 1 + BITMAP_BLOCKS


class CheckError(Exception):
    """A diagnostic safe to emit without serial numbers or local paths."""


def require(ok: bool, message: str) -> None:
    if not ok:
        raise CheckError(message)


def seed_identity(seed: Path) -> bytes:
    """DBRDISK1 layout from SparseDisk.h and large-disk identity from SeedDisk.h."""
    require(32 <= seed.stat().st_size <= 256 * 1024**2, "DBRDISK1 size invalid")
    blob = seed.read_bytes()
    magic, version, page, size, count = struct.unpack_from("<8sIIQQ", blob)
    require((magic, version, page, size) == (b"DBRDISK1", 1, BLOCK, PAGES * BLOCK),
            "Expected a packed 48 GiB seed")
    cursor = 32 + 16 * count
    require(count <= 65536 and cursor <= len(blob), "DBRDISK1 extent table invalid")
    digest = hashlib.sha256(b"SHNGSEED2" + struct.pack("<Q", size))
    end = 0
    for i in range(count):
        start, length = struct.unpack_from("<QQ", blob, 32 + i * 16)
        require(start >= end and length > 0 and (start | length) % BLOCK == 0 and
                start + length <= size and cursor + length <= len(blob), "DBRDISK1 extent invalid")
        end = start + length
        for offset in range(start, end, BLOCK):
            data = blob[cursor:cursor + BLOCK]
            cursor += BLOCK
            if any(data):
                digest.update(struct.pack("<Q", offset // BLOCK))
                digest.update(data)
    require(cursor == len(blob), "DBRDISK1 trailing data")
    return digest.digest()


def check_root(header: bytes, image_bytes: int) -> None:
    require(len(header) == BLOCK and header[:8] == b"SHNGROOT" and
            hashlib.sha256(header[:-32]).digest() == header[-32:], "Invalid SHNGROOT digest")
    version, entries, size = struct.unpack_from("<IIQ", header, 8)
    require((version, entries, size) == (2, 4, image_bytes) and size % BLOCK == 0 and
            size // BLOCK + 1024 <= DATA_START, "Root size, format or 4 MiB Data guard invalid")
    expected = {b"OS": (512, 1), b"SystemOS": (512, 1),
                b"OS.vroot": (BLOCK, 3), b"SystemOS.vroot": (BLOCK, 3)}
    ranges = []
    for i in range(entries):
        name, start, length, unit, flags = struct.unpack_from("<32sQQII", header, 24 + i * 128)
        require(expected.pop(name.partition(b"\0")[0], None) == (unit, flags),
                "Wrong SHNGROOT windows for 24A446")
        end = start + (length + BLOCK - 1) // BLOCK * BLOCK
        require(BLOCK <= start and start % BLOCK == 0 and length > 0 and end <= size and
                (flags != 1 or length % unit == 0) and
                all(end <= lo or start >= hi for lo, hi in ranges), "SHNGROOT window bounds invalid")
        ranges.append((start, end))


def check_overlay(meta: bytes, identity: bytes) -> dict:
    """Validate PersistOverlay.h header and bitmap. Only the header has a CRC."""
    require(len(meta) == METADATA_BLOCKS * BLOCK, "Incomplete Data metadata")
    magic, version, length, pages, seed, generation, crc = struct.unpack_from("<8sIIQ32sII", meta)
    require(magic == b"SHNGDATA", "No SHNGDATA header at the expected offset")
    require(zlib.crc32(meta[:60]) == crc, "SHNGDATA header CRC mismatch")
    require((version, length, pages) == (1, 64, PAGES), "SHNGDATA layout mismatch")
    require(seed == identity, "SHNGSEED2 identity mismatch")
    bitmap = meta[BLOCK:]
    bits = int.from_bytes(bitmap, "little")
    require(bits.bit_length() <= pages, "Data bitmap exceeds volume")
    return {"generation": generation, "pages": pages, "present_pages": bits.bit_count(),
            "bitmap_sha256": hashlib.sha256(bitmap).hexdigest(), "header_crc32": f"{crc:08x}",
            "seed_identity_sha256": identity.hex(), "first_block_in_sda18": DATA_START}


def read_adb(serial: str, command: str) -> bytes:
    result = subprocess.run(["adb", "-s", serial, "exec-out", f"/debug_ramdisk/su -c '{command}'"],
                            capture_output=True, timeout=30, check=True)
    require(not result.stderr.strip(), "Unexpected ADB diagnostic")
    return result.stdout


def check_device(serial: str) -> None:
    info = read_adb(serial, "getprop ro.serialno; getprop ro.product.model; getprop sys.boot_completed; "
                    "cat /sys/class/block/sda/queue/logical_block_size")
    require(info.splitlines() == [serial.encode(), b"TB321FU", b"1", b"4096"],
            "Wrong device, Android not ready or wrong logical block size")
    for number, (name, first, last) in PARTITIONS.items():
        path = f"/sys/class/block/sda{number}"
        lines = read_adb(serial, f"cat {path}/start {path}/size {path}/uevent").splitlines()
        # sysfs exposes start and size as 512-byte sectors.
        require(lines[:2] == [str(first * 8).encode(), str((last - first + 1) * 8).encode()] and
                f"PARTN={number}".encode() in lines[2:] and f"PARTNAME={name}".encode() in lines[2:] and
                f"DEVNAME=sda{number}".encode() in lines[2:], f"sda{number} geometry or name mismatch")


def check(serial: str, seed: Path, root: Path, macos_header: Path | None) -> dict:
    require(bool(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", serial)), "Invalid device serial")
    if macos_header is None:
        macos_header = (WORKSPACE.parent / "backups" / serial / "triboot_64g_ipados_plan" /
                        "sda17_shngroot_hdr.before")
    identity = seed_identity(seed)
    with root.open("rb") as stream:
        expected = stream.read(BLOCK)
    check_root(expected, root.stat().st_size)
    require(macos_header.stat().st_size == BLOCK, "Expected a 4 KiB sda17 backup")
    macos = macos_header.read_bytes()
    require(macos[:8] == b"SHNGROOT" and hashlib.sha256(macos[:-32]).digest() == macos[-32:],
            "Invalid sda17 backup digest")
    check_device(serial)
    # Fixed read ranges. The remote device never supplies a dd offset or length.
    require(read_adb(serial, "dd if=/dev/block/sda17 bs=4096 count=1 2>/dev/null") == macos,
            "sda17 header differs from backup")
    require(read_adb(serial, "dd if=/dev/block/sda18 bs=4096 count=1 2>/dev/null") == expected,
            "sda18 header differs from local Root")
    meta = read_adb(serial, f"dd if=/dev/block/sda18 bs=4096 skip={DATA_START} "
                            f"count={METADATA_BLOCKS} 2>/dev/null")
    return {"ok": True, "build": "24A446", "sda17_header_matches_backup": True,
            "sda18_header_sha256": hashlib.sha256(expected).hexdigest(),
            "data": check_overlay(meta, identity)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True, help="Explicit USB serial of the Android device")
    parser.add_argument("--seed", type=Path, default=OUT / "data-ipados27-48g.dbr")
    parser.add_argument("--root", type=Path, default=OUT / "userdata/userdata-root.img")
    parser.add_argument("--macos-header", type=Path, help="Saved 4 KiB sda17 SHNGROOT header")
    args = parser.parse_args(argv)
    try:
        report = check(args.serial, args.seed, args.root, args.macos_header)
    except CheckError as exc:
        report = {"ok": False, "error": str(exc)}
    except (OSError, subprocess.SubprocessError, struct.error) as exc:
        # Subprocess exceptions include the target serial and sometimes the raw output.
        report = {"ok": False, "error": f"Input or ADB failure ({type(exc).__name__})"}
    print(json.dumps(report, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
