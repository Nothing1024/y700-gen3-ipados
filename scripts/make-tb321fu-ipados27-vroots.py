#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Generate and cryptographically verify the two VerifiedRoot (.vroot) block-hash tables for iPadOS 27.0.1 (24A446).

Why this script is required for clean-room `0 -> 1` builds:
  `./unixnu build userdata --os ipados-27` requires `--object OS.vroot=... --object SystemOS.vroot=...`
  so that SHNGROOT v2 carries both 4 KiB block-level SHA-256 hash tables and totals exactly
  `15,753,805,824` bytes (`3,756 x 4 MiB`), matching `stream-tb321fu-ipados-root.py` alignment guards.

This script:
  1. Verifies the RSA-3072 PKCS#1 v1.5 SHA-256 signatures on the repository's shipped
     `scripts/policies/ipados-27.0.1-24A446/{OS,SystemOS}/manifest.header.bin` against `trusted-key.bin`
     (no private key required).
  2. Streams 4 KiB blocks from the two extracted Apple 24A446 disk images (`OS` and `SystemOS` under
     `../refs/UniXNU/out/ipsw/24A446/` or explicit `--os-dmg` / `--systemos-dmg`) to deterministically build:
       - `.cache/vroot-24A446/OS.vroot`       (`75,104,256` bytes, `2,347,008` blocks)
       - `.cache/vroot-24A446/SystemOS.vroot` (`47,005,696` bytes, `1,468,928` blocks)
  3. Cryptographically checks `image_bytes`, `block_count`, `volume_uuid`, `image_sha256`, and
     `hash_table_sha256` against the signed 544-byte `manifest.header.bin` and `verification.json`.
  4. Confirms the resulting SHNGROOT v2 layout totals exactly `15,753,805,824` bytes (`3,756 x 4 MiB`),
     and optionally invokes `./unixnu build userdata --os ipados-27`.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import struct
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve()
REPO = HERE.parents[1]
DEFAULT_POLICIES = REPO / "scripts/policies/ipados-27.0.1-24A446"
DEFAULT_UNIXNU = REPO.parent / "refs/UniXNU"
DEFAULT_IPSW_DIR = DEFAULT_UNIXNU / "out/ipsw/24A446"
DEFAULT_OUT_DIR = REPO / ".cache/vroot-24A446"

WINDOWS = ("OS", "SystemOS")
MIB = 1 << 20
FOUR_MIB = 4 * MIB
BLOCK_BYTES = 4096
CHUNK_BYTES = 8 * MIB
EXPECTED_TOTAL_USERDATA_BYTES = 15_753_805_824  # 3,756 * 4 MiB

# RFC 8017 EMSA-PKCS1-v1_5 DER DigestInfo prefix for SHA-256 (19 bytes)
PKCS1_SHA256_DER_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def align_mib(size: int) -> int:
    return ((size + MIB - 1) // MIB) * MIB


def parse_and_verify_policy_header(policy_dir: Path) -> dict:
    """Parse `manifest.header.bin` (544 B) and verify its RSA-3072 signature with `trusted-key.bin` (395 B)."""
    hdr_path = policy_dir / "manifest.header.bin"
    key_path = policy_dir / "trusted-key.bin"
    ver_path = policy_dir / "verification.json"
    for p in (hdr_path, key_path, ver_path):
        if not p.is_file():
            raise ValueError(f"Missing policy file: {p}")

    envelope = hdr_path.read_bytes()
    anchor = key_path.read_bytes()
    record = json.loads(ver_path.read_text(encoding="utf-8"))

    if len(envelope) != 544:
        raise ValueError(f"{hdr_path}: expected 544 bytes, got {len(envelope)}")
    if len(anchor) != 395 or anchor[:8] != b"VROOTKEY" or anchor[392:395] != b"\x01\x00\x01":
        raise ValueError(f"{key_path}: invalid 395-byte RSA-3072 VROOTKEY anchor")

    modulus_bytes = anchor[8:392]
    if not (modulus_bytes[0] & 0x80) or not (modulus_bytes[-1] & 0x01):
        raise ValueError(f"{key_path}: invalid 3072-bit RSA modulus")

    header_raw = envelope[:160]
    sig_raw = envelope[160:544]
    (
        magic,
        version,
        hdr_len,
        block_bytes,
        flags,
        image_bytes,
        block_count,
        vol_uuid_bytes,
        image_sha,
        table_sha,
        key_sha,
        generation,
    ) = struct.unpack("<8s4I2Q16s32s32s32sQ", header_raw)

    if magic != b"VROOT01\0" or version != 1 or hdr_len != 160 or block_bytes != BLOCK_BYTES or flags != 0:
        raise ValueError(f"{hdr_path}: unexpected VROOT01 header constants")

    anchor_sha_hex = hashlib.sha256(anchor).hexdigest()
    if key_sha.hex() != anchor_sha_hex or record.get("trusted_key_sha256") != anchor_sha_hex:
        raise ValueError(f"{policy_dir}: trusted-key.bin SHA-256 mismatch")

    vol_uuid = str(uuid.UUID(bytes=vol_uuid_bytes)).upper()
    expected_blocks = (image_bytes + BLOCK_BYTES - 1) // BLOCK_BYTES
    if (
        block_count != expected_blocks
        or image_bytes != record.get("image_bytes")
        or block_count != record.get("blocks_verified")
        or image_sha.hex() != record.get("image_sha256")
        or vol_uuid != str(uuid.UUID(record["volume_uuid"])).upper()
        or generation != record.get("generation")
    ):
        raise ValueError(f"{policy_dir}: manifest.header.bin and verification.json disagree")

    # Verify RSA-3072 PKCS#1 v1.5 SHA-256 signature over header_raw (160 B)
    n = int.from_bytes(modulus_bytes, "big")
    s = int.from_bytes(sig_raw, "big")
    if s <= 0 or s >= n:
        raise ValueError(f"{hdr_path}: RSA signature integer out of range")
    em = pow(s, 65537, n).to_bytes(384, "big")
    digest = hashlib.sha256(header_raw).digest()
    ps_len = 384 - 3 - len(PKCS1_SHA256_DER_PREFIX) - len(digest)
    expected_em = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + PKCS1_SHA256_DER_PREFIX + digest
    if em != expected_em:
        raise ValueError(f"{hdr_path}: RSA-3072 PKCS#1 v1.5 signature verification FAILED")

    return {
        "image_bytes": image_bytes,
        "block_count": block_count,
        "volume_uuid": vol_uuid,
        "generation": generation,
        "image_sha256": image_sha.hex(),
        "hash_table_sha256": table_sha.hex(),
        "trusted_key_sha256": anchor_sha_hex,
        "vroot_bytes": block_count * 32,
    }


def compute_expected_userdata_bytes(policies_root: Path = DEFAULT_POLICIES) -> tuple[int, dict[str, dict]]:
    """Compute exact SHNGROOT v2 userdata-root.img size with OS + SystemOS + 2 .vroot tables."""
    cursor = MIB  # 1 MiB manifest block + padding
    specs: dict[str, dict] = {}
    for name in WINDOWS:
        spec = parse_and_verify_policy_header(policies_root / name)
        specs[name] = spec
        cursor += align_mib(spec["image_bytes"])
    for name in WINDOWS:
        cursor += align_mib(specs[name]["vroot_bytes"])
    return cursor, specs


def dmg_raw_size(path: Path, unixnu_root: Path) -> int:
    if path.suffix.lower() not in (".dmg", ".aea"):
        return path.stat().st_size
    if platform.system() == "Darwin":
        out = subprocess.check_output(["hdiutil", "imageinfo", "-plist", str(path)])
        return int(plistlib.loads(out)["Size Information"]["Total Bytes"])
    sys.path.insert(0, str(unixnu_root / "scripts"))
    from unixnu import udif  # type: ignore
    return int(udif.Image(path).size)


@contextlib.contextmanager
def open_raw_disk_blocks(path: Path, expected_bytes: int, unixnu_root: Path):
    """Yield raw disk chunks totalling `expected_bytes` without mounting any filesystem."""
    if path.stat().st_size == expected_bytes and path.suffix.lower() != ".dmg":
        def _raw_gen():
            with path.open("rb") as f:
                done = 0
                while done < expected_bytes:
                    buf = f.read(min(CHUNK_BYTES, expected_bytes - done))
                    if not buf:
                        raise RuntimeError(f"Short read from {path} at {done}")
                    done += len(buf)
                    yield buf
        yield _raw_gen()
        return

    if platform.system() != "Darwin":
        sys.path.insert(0, str(unixnu_root / "scripts"))
        from unixnu import udif  # type: ignore
        yield udif.Image(path).blocks()
        return

    out = subprocess.check_output(
        ["hdiutil", "attach", "-nomount", "-readonly", "-noverify", "-noautofsck", str(path)],
        text=True,
    )
    dev = None
    for line in out.splitlines():
        m = re.match(r"(/dev/disk\d+)\s", line)
        if m:
            dev = m.group(1)
            break
    if not dev:
        raise RuntimeError(f"Could not parse attached block device from hdiutil output:\n{out}")
    rdev = dev.replace("/dev/disk", "/dev/rdisk", 1)
    read_node = rdev if Path(rdev).exists() else dev
    try:
        def _dev_gen():
            with open(read_node, "rb") as f:
                done = 0
                while done < expected_bytes:
                    buf = f.read(min(CHUNK_BYTES, expected_bytes - done))
                    if not buf:
                        raise RuntimeError(f"Short read from {read_node} at {done}/{expected_bytes}")
                    done += len(buf)
                    yield buf
        yield _dev_gen()
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", dev], check=False)


def build_vroot_from_chunks(chunks, spec: dict, out_path: Path) -> dict:
    """Stream arbitrary byte chunks, hash every 4 KiB block, and verify image + table SHA-256."""
    image_hasher = hashlib.sha256()
    table_hasher = hashlib.sha256()
    carry = bytearray()
    total_bytes = 0
    blocks_done = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".vroot.tmp")

    with tmp_path.open("wb") as out_f:
        for chunk in chunks:
            if not chunk:
                continue
            image_hasher.update(chunk)
            total_bytes += len(chunk)
            carry.extend(chunk)
            full_end = (len(carry) // BLOCK_BYTES) * BLOCK_BYTES
            if full_end:
                mv = memoryview(carry)
                batch = bytearray()
                for off in range(0, full_end, BLOCK_BYTES):
                    digest = hashlib.sha256(mv[off : off + BLOCK_BYTES]).digest()
                    batch.extend(digest)
                    blocks_done += 1
                mv.release()
                out_f.write(batch)
                table_hasher.update(batch)
                del carry[:full_end]

        if carry:
            digest = hashlib.sha256(carry).digest()
            out_f.write(digest)
            table_hasher.update(digest)
            blocks_done += 1
            carry.clear()

    img_hex = image_hasher.hexdigest()
    tbl_hex = table_hasher.hexdigest()
    if total_bytes != spec["image_bytes"] or blocks_done != spec["block_count"]:
        tmp_path.unlink(missing_ok=True)
        raise ValueError(
            f"{out_path.name}: size/block mismatch (got {total_bytes} B / {blocks_done} blocks, "
            f"expected {spec['image_bytes']} B / {spec['block_count']} blocks)"
        )
    if img_hex != spec["image_sha256"]:
        tmp_path.unlink(missing_ok=True)
        raise ValueError(f"{out_path.name}: raw image SHA-256 {img_hex} != signed header {spec['image_sha256']}")
    if tbl_hex != spec["hash_table_sha256"]:
        tmp_path.unlink(missing_ok=True)
        raise ValueError(f"{out_path.name}: vroot table SHA-256 {tbl_hex} != signed header {spec['hash_table_sha256']}")

    tmp_path.replace(out_path)
    return {
        "path": str(out_path),
        "image_bytes": total_bytes,
        "block_count": blocks_done,
        "vroot_bytes": blocks_done * 32,
        "image_sha256": img_hex,
        "hash_table_sha256": tbl_hex,
    }


def locate_window_image(name: str, ipsw_dir: Path, expected_bytes: int, unixnu_root: Path) -> Path:
    candidates = sorted(p for p in ipsw_dir.glob("*.dmg*") if p.is_file() and not p.name.endswith(".trustcache"))
    for cand in candidates:
        try:
            if dmg_raw_size(cand, unixnu_root) == expected_bytes:
                return cand
        except Exception:
            continue
    raise SystemExit(
        f"Could not find {name} disk image ({expected_bytes} raw bytes) in {ipsw_dir}.\n"
        f"Ensure `./unixnu defconfig tb321fu_ipados27_defconfig -D {REPO} --os ipados-27` or IPSW extraction has populated {ipsw_dir}."
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policies-dir", type=Path, default=DEFAULT_POLICIES)
    ap.add_argument("--unixnu-dir", type=Path, default=DEFAULT_UNIXNU)
    ap.add_argument("--ipsw-dir", type=Path, default=DEFAULT_IPSW_DIR)
    ap.add_argument("--os-dmg", type=Path, default=None)
    ap.add_argument("--systemos-dmg", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--verify-policies-only", action="store_true", help="Only verify RSA-3072 policy headers and SHNGROOT 4 MiB geometry")
    ap.add_argument("--force", action="store_true", help="Recompute .vroot files even if cached copies already pass SHA-256")
    ap.add_argument("--build-userdata", action="store_true", help="Also run `./unixnu build userdata --os ipados-27` with both .vroot objects")
    args = ap.parse_args()

    total_bytes, specs = compute_expected_userdata_bytes(args.policies_dir.resolve())
    if total_bytes != EXPECTED_TOTAL_USERDATA_BYTES or total_bytes % FOUR_MIB != 0:
        raise SystemExit(f"Unexpected SHNGROOT total bytes {total_bytes} (expected {EXPECTED_TOTAL_USERDATA_BYTES})")

    if args.verify_policies_only:
        print(json.dumps({"ok": True, "expected_userdata_bytes": total_bytes, "windows": specs}, indent=2))
        return

    out_dir = args.out_dir.resolve()
    unixnu_dir = args.unixnu_dir.resolve()
    ipsw_dir = args.ipsw_dir.resolve()
    explicit = {"OS": args.os_dmg, "SystemOS": args.systemos_dmg}
    built: dict[str, dict] = {}

    for name in WINDOWS:
        spec = specs[name]
        vroot_path = out_dir / f"{name}.vroot"
        if not args.force and vroot_path.is_file() and vroot_path.stat().st_size == spec["vroot_bytes"]:
            existing_sha = hashlib.sha256(vroot_path.read_bytes()).hexdigest()
            if existing_sha == spec["hash_table_sha256"]:
                print(f"[OK] Cached {vroot_path} matches signed hash_table_sha256 ({existing_sha[:16]}...)")
                built[name] = {"path": str(vroot_path), "hash_table_sha256": existing_sha, "vroot_bytes": spec["vroot_bytes"]}
                continue

        src_img = explicit[name].resolve() if explicit[name] else locate_window_image(name, ipsw_dir, spec["image_bytes"], unixnu_dir)
        print(f"[..] Computing {name}.vroot from {src_img} ({spec['image_bytes']} bytes, {spec['block_count']} x 4K blocks) ...", flush=True)
        with open_raw_disk_blocks(src_img, spec["image_bytes"], unixnu_dir) as chunks:
            built[name] = build_vroot_from_chunks(chunks, spec, vroot_path)
        print(f"[OK] Verified {vroot_path} ({built[name]['vroot_bytes']} B, sha256={built[name]['hash_table_sha256'][:16]}...)")

    if args.build_userdata:
        clean_env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
        cmd = [
            str(unixnu_dir / "unixnu"),
            "build",
            "userdata",
            "-D",
            str(REPO),
            "--os",
            "ipados-27",
            "--object",
            f"OS.vroot={out_dir / 'OS.vroot'}",
            "--object",
            f"SystemOS.vroot={out_dir / 'SystemOS.vroot'}",
        ]
        subprocess.run(cmd, cwd=unixnu_dir, env=clean_env, check=True)
        img_out = unixnu_dir / "out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27/userdata/userdata-root.img"
        if img_out.is_file() and img_out.stat().st_size != EXPECTED_TOTAL_USERDATA_BYTES:
            raise SystemExit(f"userdata-root.img size {img_out.stat().st_size} != {EXPECTED_TOTAL_USERDATA_BYTES}")
        print(f"[OK] Built 4 MiB-aligned userdata-root.img ({EXPECTED_TOTAL_USERDATA_BYTES} bytes) at {img_out}")


if __name__ == "__main__":
    main()
