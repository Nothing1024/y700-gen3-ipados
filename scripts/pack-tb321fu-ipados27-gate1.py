#!/usr/bin/env python3
"""Assemble and offline-verify the zero-disk pure-RAM TB321FU iPadOS 27.0.1 (24A446) Gate-1 boot image.

Validates on live hardware via `fastboot -s <DEVICE_SERIAL> boot` (pure RAM, zero flash, zero UFS touch):
  - 8-core arm64e SMP bring-up (armcpu-spi-ipi=1, armcpu-self-ipi=1)
  - 8-core EL1 PAC probe + ID_AA64MMFR0_EL1.TGran16 probe (tb321fu-pac-probe=1)
  - Gunyah EL2 watchdog keepalive (tb321fu-wdt-pet=1)
  - 31-copy ECC Ramoops console capture at PA 0xA2000000 + clean warm reset after --autoreset seconds
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
DEVICE = Path(os.environ.get("UNIXNU_DEVICE", HERE.parents[1])).resolve()
UNIXNU = DEVICE.parent
CORE = UNIXNU / "refs/UniXNU" if (UNIXNU / "refs/UniXNU/unixnu").is_file() else UNIXNU / "refs-ipados27/UniXNU"
UEFI = UNIXNU / "mu-silicium"
MU_BASECORE = UEFI / "Mu_Basecore"
WORK = CORE / "out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27"
FD_PATH = UEFI / "Build/tb321fuPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd"
KERNEL_PATH = WORK / "kernel/kernel.macho"
OUT_DIR = UNIXNU / "out_images"
CLANG_BIN = UNIXNU / "toolchain-llvm23"

UNIQUE_CHIP_ID = os.environ.get("TB321FU_UNIQUE_CHIP_ID", "321f0027")
FD_BASE = 0xA7100000
FD_SIZE = 0x300000
EMBED_OFFSET = 0x301000  # PA 0xA8000000 + 0x301000 = 0xA8301000
MAX_IMAGE_BYTES = 204480512

sys.path.insert(0, str(CORE / "scripts"))
sys.path.insert(0, str(HERE.parent))
from unixnu import cli, payload, ramdisk  # noqa: E402
from unixnu.config import Context  # noqa: E402
from inject_gpu_adt import parse_adt, patch_adt_bytes  # noqa: E402


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def pad4k(data: bytes) -> bytes:
    rem = len(data) & 4095
    return data + (b"\x00" * (4096 - rem) if rem else b"")


def build_bootshim(scratch: Path) -> bytes:
    shim_o = scratch / "shim.o"
    shim_bin = scratch / "shim.bin"
    clang = CLANG_BIN / "clang"
    objcopy = CLANG_BIN / "llvm-objcopy"
    if not clang.is_file():
        clang = Path("/opt/homebrew/opt/llvm@23/bin/clang")
    if not objcopy.is_file():
        objcopy = Path("/opt/homebrew/opt/llvm@23/bin/llvm-objcopy")
    if not clang.is_file():
        clang = Path("/opt/homebrew/opt/llvm/bin/clang")
    if not objcopy.is_file():
        objcopy = Path("/opt/homebrew/opt/llvm/bin/llvm-objcopy")
    subprocess.run(
        [
            str(clang),
            "--target=aarch64-none-elf",
            "-c",
            f"-DFD_BASE={FD_BASE}",
            f"-DFD_SIZE={FD_SIZE}",
            "-DREQUIRES_KERNEL_HEADER=1",
            str(UEFI / "BootShim/BootShim.S"),
            "-o",
            str(shim_o),
        ],
        check=True,
    )
    subprocess.run([str(objcopy), "-O", "binary", str(shim_o), str(shim_bin)], check=True)
    shim = shim_bin.read_bytes()
    if shim[56:60] != b"ARM\x64":
        raise SystemExit("BootShim missing ARM64 magic")
    shim_text, shim_size = struct.unpack_from("<QQ", shim, 8)
    if shim_text != FD_BASE or shim_size != FD_SIZE + len(shim):
        raise SystemExit("BootShim header mismatch")
    return shim


def patch_fat_adt_and_verify(fat_img: Path) -> dict:
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1", TZ="UTC")
    with tempfile.TemporaryDirectory(prefix="tb321fu-ipados27-adt-") as td:
        work = Path(td)
        adt_file = work / "kernel.macho.adt"
        toml_file = work / "unixnu.toml"
        subprocess.run(["mcopy", "-i", str(fat_img), "::/EFI/UniXNU/Payloads/kernel.macho.adt", str(adt_file)], check=True, env=env)
        subprocess.run(["mcopy", "-i", str(fat_img), "::/EFI/UniXNU/unixnu.toml", str(toml_file)], check=True, env=env)
        orig_adt = adt_file.read_bytes()
        patched_adt = patch_adt_bytes(orig_adt)
        adt_file.write_bytes(patched_adt)
        subprocess.run(["mdel", "-i", str(fat_img), "::/EFI/UniXNU/Payloads/kernel.macho.adt"], check=True, env=env)
        subprocess.run(["mcopy", "-i", str(fat_img), "-m", str(adt_file), "::/EFI/UniXNU/Payloads/kernel.macho.adt"], check=True, env=env)

        readback = work / "readback.adt"
        subprocess.run(["mcopy", "-i", str(fat_img), "::/EFI/UniXNU/Payloads/kernel.macho.adt", str(readback)], check=True, env=env)
        rb_bytes = readback.read_bytes()
        if rb_bytes != patched_adt:
            raise SystemExit("FAT read-back ADT bytes differ from patched ADT")
        tree, end = parse_adt(rb_bytes)
        if end != len(rb_bytes):
            raise SystemExit("Patched ADT parse length mismatch")

        root_model = dict(tree[0]).get("model", b"").rstrip(b"\0").decode("utf-8", errors="ignore")
        if root_model != "iPad17,3":
            raise SystemExit(f"Expected root ADT model 'iPad17,3', got {root_model!r}")

        nt01_nodes = []
        chosen_chip_id = None
        for props, children in tree[1]:
            pm = dict(props)
            name = pm.get("name", b"").rstrip(b"\0").decode("utf-8", errors="ignore")
            if name == "arm-io":
                for cp, _ in children:
                    cn = dict(cp).get("name", b"").rstrip(b"\0").decode("utf-8", errors="ignore")
                    if cn.startswith("nt01-"):
                        nt01_nodes.append(cn)
            elif name == "chosen":
                if "chip-id" in pm and len(pm["chip-id"]) == 4:
                    chosen_chip_id = struct.unpack("<I", pm["chip-id"])[0]

        if len(nt01_nodes) != 16:
            raise SystemExit(f"Expected 16 nt01-* GPU nodes in ADT, got {len(nt01_nodes)}: {nt01_nodes}")
        if chosen_chip_id != 0x8142:
            raise SystemExit(f"Expected /chosen/chip-id=0x8142, got {chosen_chip_id!r}")

        toml_text = toml_file.read_text()
        m_args = re.search(r'^args = "([^"]*)"$', toml_text, re.M)
        if not m_args:
            raise SystemExit("Could not find args line in unixnu.toml")
        args_line = m_args.group(1)
        if len(args_line) > 1000:
            raise SystemExit(f"kernel args length {len(args_line)} exceeds 1000-byte DarwinBoot limit")
        for forbidden in ("native-ufs-root=", "native-source-storage=", "data-persist=", "data-reset="):
            if forbidden in args_line:
                raise SystemExit(f"Gate-1 pure-RAM image must NOT contain storage boot-arg {forbidden!r}")
        return {
            "root_model": root_model,
            "chip_id": hex(chosen_chip_id),
            "adt_orig_bytes": len(orig_adt),
            "adt_patched_bytes": len(patched_adt),
            "adt_sha256": sha_bytes(patched_adt),
            "nt01_nodes": len(nt01_nodes),
            "kernel_args": args_line,
            "kernel_args_len": len(args_line),
        }


def pack_boot_image(shim: bytes, fd: bytes, unxnfat_blob: bytes, out_img: Path) -> dict:
    prefix = pad4k(shim + fd)
    if len(prefix) != EMBED_OFFSET:
        raise SystemExit(f"BootShim+FD prefix size 0x{len(prefix):x} != 0x{EMBED_OFFSET:x}")
    kernel = bytearray(prefix + pad4k(unxnfat_blob))
    struct.pack_into("<Q", kernel, 8, 0)             # text_offset = 0 -> loads at PA 0xA8000000
    struct.pack_into("<Q", kernel, 16, len(kernel))  # image_size = BootShim + FD + UNXNFAT1
    struct.pack_into("<Q", kernel, 24, 0xA)          # LE, 4K pages, anywhere

    hdr = bytearray(4096)
    struct.pack_into("<8sIIII", hdr, 0, b"ANDROID!", len(kernel), 0, 0, 1584)
    struct.pack_into("<I", hdr, 40, 4)
    struct.pack_into("<I", hdr, 1580, 0)
    image = bytes(hdr) + bytes(kernel)
    if len(image) > MAX_IMAGE_BYTES:
        raise SystemExit(f"Packed boot.img {len(image)} exceeds max_image_bytes {MAX_IMAGE_BYTES}")
    out_img.parent.mkdir(parents=True, exist_ok=True)
    out_img.write_bytes(image)

    check = out_img.read_bytes()
    if check[:8] != b"ANDROID!" or check[4096 + 56 : 4096 + 60] != b"ARM\x64":
        raise SystemExit("Boot image header verification failed")
    if check[4096 + len(shim) : 4096 + len(shim) + len(fd)] != fd:
        raise SystemExit("Embedded FD mismatch")
    embed_hdr = check[4096 + EMBED_OFFSET : 4096 + EMBED_OFFSET + 24]
    magic, logical_bytes, chunk_size, chunk_count = struct.unpack("<8sQII", embed_hdr)
    if magic != b"UNXNFAT1" or chunk_size != 1024 * 1024:
        raise SystemExit("Embedded UNXNFAT1 magic/header verification failed")
    return {
        "image": str(out_img),
        "image_bytes": len(check),
        "image_mib": round(len(check) / (1024 * 1024), 2),
        "image_sha256": sha_bytes(check),
        "unxnfat1_bytes": len(unxnfat_blob),
        "logical_fat_bytes": logical_bytes,
        "chunk_count": chunk_count,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--autoreset", type=int, default=35, help="Warm-reset deadline in seconds (default: 35)")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "tb321fu_ipados27_gate1_probe.img")
    args = ap.parse_args()

    for req in (FD_PATH, KERNEL_PATH, UEFI / "BootShim/BootShim.S", MU_BASECORE / "BaseTools/Source/C/bin/TianoCompress"):
        if not req.is_file():
            raise SystemExit(f"Missing required Gate-1 input: {req}")

    scratch = WORK / "gate1-pack"
    scratch.mkdir(parents=True, exist_ok=True)

    gate1_args = [
        "-v",
        "serial=3",
        "debug=0x14e",
        "kt_fixed_zones=120",
        "vm_compression_limit=262144",
        "-no_slto_panic",
        "use_contiguous_hint=0",
        "smp=1",
        "armcpu-spi-ipi=1",
        "armcpu-self-ipi=1",
        "tb321fu-pac-probe=1",
        "tb321fu-gate1-hold=1",
        "ramoops=0xa2000000",
        "ramoops_reset=1",
        "tb321fu-wdt-pet=1",
        f"autoreset={args.autoreset}",
    ]

    old_cwd = os.getcwd()
    try:
        os.chdir(CORE)
        cli_args = [
            "build",
            "payload",
            "--os",
            "ipados-27",
            "-D",
            str(DEVICE),
            "--unique-chip-id",
            UNIQUE_CHIP_ID,
            "--kernel",
            str(KERNEL_PATH),
        ]
        parsed = cli.parser().parse_args(cli_args)
        ctx = Context(parsed)
        ctx.board["payload"]["runtime"]["enabled"] = False
        ctx.board["payload"]["adt"]["packed_data_ramdisk"] = False
        ctx.board["payload"]["adt"]["persistent_data"] = False
        ctx.board["payload"]["root_policies"] = None
        ctx.board["payload"]["size_mib"] = 96
        ctx.board["payload"]["kernel_args"] = gate1_args
        # Pure-RAM Gate-1 probe holds bsd_init before root/Data mount; bypass Data seed check in memory only.
        ctx.config.pop("XNU_OWNER_DATA_MOUNT", None)
        payload.begin_build(ctx)
        fat_img = payload.build(ctx)
        payload.finish_build(ctx)
    finally:
        os.chdir(old_cwd)

    variant_fat = scratch / "payload-gate1.img"
    shutil.copyfile(fat_img, variant_fat)
    adt_info = patch_fat_adt_and_verify(variant_fat)

    packed_fat = scratch / "payload-gate1.unxnfat1"
    ramdisk.encode(variant_fat, packed_fat, MU_BASECORE)

    # Lossless UNXNFAT1 round-trip decode check
    decoded_fat = scratch / "payload-gate1.decoded.img"
    ramdisk.decode(packed_fat, decoded_fat, MU_BASECORE)
    if sha_file(decoded_fat) != sha_file(variant_fat):
        raise SystemExit("UNXNFAT1 round-trip decode SHA-256 mismatch!")
    decoded_fat.unlink()

    shim = build_bootshim(scratch)
    fd = FD_PATH.read_bytes()
    if len(fd) != FD_SIZE:
        raise SystemExit(f"Unexpected FD size: 0x{len(fd):x}")

    out_img = args.out.resolve()
    img_info = pack_boot_image(shim, fd, packed_fat.read_bytes(), out_img)
    img_info.update(adt_info)
    img_info["kernel_sha256"] = sha_file(KERNEL_PATH)
    img_info["fd_sha256"] = sha_bytes(fd)

    report_path = out_img.with_suffix(".json")
    report_path.write_text(json.dumps(img_info, indent=2) + "\n")
    print(f"[OK] Packed Gate-1 pure-RAM image: {out_img}")
    print(f"     size   : {img_info['image_bytes']} bytes ({img_info['image_mib']} MiB)")
    print(f"     ADT    : model={img_info['root_model']} chip_id={img_info['chip_id']} nt01={img_info['nt01_nodes']}")
    print(f"     args   : ({img_info['kernel_args_len']}B) {img_info['kernel_args']}")
    print(f"     SHA256 : {img_info['image_sha256']}")


if __name__ == "__main__":
    main()
