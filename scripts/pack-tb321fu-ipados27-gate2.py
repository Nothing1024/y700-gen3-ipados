#!/usr/bin/env python3
"""Assemble and offline-verify TB321FU iPadOS 27.0.1 (24A446) Gate-2+ tri-boot images.

Produces TWO UNXNFAT1-compressed Android boot v4 images (BootShim + SILICIUM_UEFI.fd + UNXNFAT1 payload)
targeting the dedicated 64 GiB sda18 ("ipados") partition (Android sda16 & macOS sda17 are physically locked out):
  1. tb321fu_ipados27_<tag>_initdata.img  (includes data-reset=1; boot ONCE to initialize 48 GiB persistent Data)
  2. tb321fu_ipados27_<tag>_live.img      (NO data-reset=1; used for all subsequent boots)

Quiet disables audio and ADSP. Optional, time-limited diagnostics are live-only.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import zlib

import tb321fu_ipados27_gate2 as gate
import tb321fu_ipados27_native_metal as metal_lab

HERE = Path(__file__).resolve()
DEVICE = Path(os.environ.get("UNIXNU_DEVICE", HERE.parents[1])).resolve()
UNIXNU = DEVICE.parent
CORE = UNIXNU / "refs/UniXNU" if (UNIXNU / "refs/UniXNU/unixnu").is_file() else UNIXNU / "refs-ipados27/UniXNU"
UEFI = UNIXNU / "mu-silicium"
MU_BASECORE = UEFI / "Mu_Basecore"
WORK = CORE / "out/tb321fu/ipados-27.0.1-24A446/tb321fu_ipados27"
FD_PATH = UEFI / "Build/tb321fuPkg/DEBUG_CLANGPDB/FV/SILICIUM_UEFI.fd"
KERNEL_PATH = WORK / "kernel/kernel.macho"
VROOT_POLICIES = WORK / "tree/build/tb321fu-source-storage/root-policies.bin"
DATA_SEED = WORK / "data-ipados27-48g.dbr"
RUNTIME = DEVICE / ".cache/ipados27-runtime"
APPLE_TRUST = RUNTIME / "apple-trust-24A446.bundle"
NMV2_BUNDLE = DEVICE / ".cache/nm-ios27/NativeAdrenoMetal.bundle"
WIFI_FW_STAGE = DEVICE / ".cache/tb321fu-wifi-stage/firmware"
BT_FW_STAGE = DEVICE / ".cache/tb321fu-bt-fw-stage/firmware"
IRIS_FW_STAGE = DEVICE / ".cache/tb321fu-iris-fw-stage/firmware"
LPASS_FW_STAGE = DEVICE / ".cache/tb321fu-lpass-fw-stage/firmware"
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


def resolve_pack_build_id() -> str:
    try:
        sha12 = subprocess.check_output(
            ["git", "-C", str(DEVICE), "rev-parse", "--short=12", "HEAD"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
        dirty = subprocess.run(["git", "-C", str(DEVICE), "diff", "--quiet", "HEAD"]).returncode != 0
        return f"{sha12}-dirty" if dirty else sha12
    except Exception:
        return "unknown"


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def pack_lock(work: Path):
    # Every tag uses the same payload/stage and payload.img. Keep the lock
    # inode in place so waiting packers and new arrivals always serialize.
    with (work / ".ipados27-gate2-pack.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield


def pad8(b: bytes) -> bytes:
    return b + bytes((-len(b)) % 8)


def pad4k(b: bytes) -> bytes:
    return b + bytes((-len(b)) % 4096)


def write_ngpuadd2(path: Path, entries: list[tuple[str, int, bytes]]) -> None:
    dedup: dict[str, tuple[int, bytes]] = {}
    order: list[str] = []
    for name, mode, body in entries:
        if name not in dedup:
            order.append(name)
        dedup[name] = (mode, body)
    out = bytearray()
    for name in order:
        mode, body = dedup[name]
        raw = name.encode("utf-8") + b"\0"
        if not (1 < len(raw) <= 160) or name.startswith("/") or ".." in Path(name).parts:
            raise SystemExit(f"Invalid NGPUADD2 entry path: {name}")
        packed = zlib.compress(body, 9)
        out += struct.pack("<IIQQ", len(raw), mode, len(body), len(packed))
        out += pad8(raw)
        out += pad8(packed)
    blob = b"NGPUADD2" + struct.pack("<IIQ", len(order), 0, 24 + len(out)) + bytes(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)


def add_dir_entries(entries: list[tuple[str, int, bytes]], prefix: str, base: Path) -> None:
    if not base.is_dir():
        raise SystemExit(f"Missing addon staging directory for {prefix}: {base}")
    for p in sorted(x for x in base.rglob("*") if x.is_file()):
        rel = p.relative_to(base).as_posix()
        name = f"{prefix.rstrip('/')}/{rel}" if prefix else rel
        mode = 0o755 if (os.access(p, os.X_OK) or p.name == "NativeAdrenoMetal" or p.suffix == ".dylib") else 0o644
        entries.append((name, mode, p.read_bytes()))


def verify_and_collect_cdhashes(
    addon_path: Path,
    system_executables: dict[str, str],
    expected_metal_sha256: str,
) -> dict:
    data = addon_path.read_bytes()
    if data[:8] != b"NGPUADD2" or struct.unpack_from("<Q", data, 16)[0] != len(data):
        raise SystemExit("Malformed NGPUADD2 blob")
    count = struct.unpack_from("<I", data, 8)[0]
    at = 24
    names: list[str] = []
    hashes: set[str] = set()
    metal_sha256 = None
    with tempfile.TemporaryDirectory(prefix="tb321fu-ipados27-addon-") as td:
        work = Path(td)
        exe_paths: list[tuple[str, Path, bool]] = []
        for _ in range(count):
            plen, mode, size, packed = struct.unpack_from("<IIQQ", data, at)
            at += 24
            name = data[at : at + plen - 1].decode("utf-8")
            at += (plen + 7) & ~7
            body = zlib.decompress(data[at : at + packed])
            at += (packed + 7) & ~7
            if len(body) != size:
                raise SystemExit(f"Size mismatch in NGPUADD2 entry {name}")
            if name == "addons/NativeAdrenoMetal.bundle/NativeAdrenoMetal":
                if metal_sha256 is not None:
                    raise SystemExit("Duplicate NativeAdrenoMetal in NGPUADD2")
                metal_sha256 = sha_bytes(body)
                if metal_sha256 != expected_metal_sha256:
                    raise SystemExit("NativeAdrenoMetal in NGPUADD2 differs from the selected bundle")
            names.append(name)
            dst = work / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(body)
            dst.chmod(mode & 0o777)
            if body[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                unchanged_sha = system_executables.get(name)
                if unchanged_sha and sha_bytes(body) != unchanged_sha:
                    raise SystemExit(f"Unchanged system executable tampered in addon: {name}")
                exe_paths.append((name, dst, bool(unchanged_sha) or name.startswith("audio/")))
        if at != len(data):
            raise SystemExit("Trailing bytes in NGPUADD2 blob")
        if metal_sha256 is None:
            raise SystemExit("Missing NativeAdrenoMetal in NGPUADD2")
        for name, dst, is_apple_sys in exe_paths:
            if not is_apple_sys:
                subprocess.run(["codesign", "--verify", "--strict", str(dst)], check=True)
            detail = subprocess.run(
                ["codesign", "--display", "--verbose=4", str(dst)],
                check=True,
                capture_output=True,
                text=True,
            ).stderr
            m = re.search(r"^CDHash=([0-9a-f]{40})$", detail, re.M)
            if not m:
                raise SystemExit(f"No CDHash on {name}")
            hashes.add(m.group(1))
        cache = work / "xpc/launchd.plist"
        if cache.is_file():
            sig = cache.with_suffix(".plist.sig")
            if not sig.is_file():
                raise SystemExit("xpc/launchd.plist missing detached .sig")
            subprocess.run(["codesign", "--verify", "--strict", "--detached", str(sig), str(cache)], check=True)
            detail = subprocess.run(
                ["codesign", "--display", "--verbose=4", "--detached", str(sig), str(cache)],
                check=True,
                capture_output=True,
                text=True,
            ).stderr
            m = re.search(r"^CDHash=([0-9a-f]{40})$", detail, re.M)
            if not m:
                raise SystemExit("No CDHash on detached xpc/launchd.plist")
            hashes.add(m.group(1))
    return {"addon_files": names, "addon_cdhashes": sorted(hashes),
            "addon_bytes": len(data), "addon_sha256": sha_bytes(data),
            "metal_executable_sha256": metal_sha256}


def build_owner_trust(apple_trust: Path, out_trust: Path, cdhashes: list[str]) -> tuple[dict, str]:
    raw = apple_trust.read_bytes()
    count = struct.unpack_from("<I", raw)[0]
    offsets = list(struct.unpack_from(f"<{count}I", raw, 4)) + [len(raw)]
    known: set[str] = set()
    for idx in range(count):
        mod = raw[offsets[idx] : offsets[idx + 1]]
        ver, _, entries = struct.unpack_from("<I16sI", mod)
        stride = {0: 20, 1: 22, 2: 24}[ver]
        if len(mod) != 24 + entries * stride:
            raise SystemExit(f"Invalid trust module {idx}")
        for i in range(entries):
            known.add(mod[24 + i * stride : 44 + i * stride].hex())
    missing = sorted(set(cdhashes) - known)
    if missing:
        subprocess.run(
            [sys.executable, str(CORE / "scripts/trust-append-module.py"), str(apple_trust), str(out_trust), *missing],
            check=True,
        )
    else:
        shutil.copyfile(apple_trust, out_trust)
    bundle = out_trust.read_bytes()
    bcount = struct.unpack_from("<I", bundle)[0]
    boffs = list(struct.unpack_from(f"<{bcount}I", bundle, 4)) + [len(bundle)]
    if bcount < 2 or boffs[0] != 4 + 4 * bcount:
        raise SystemExit("Invalid owner trust bundle header")
    for idx in range(bcount):
        mod = bundle[boffs[idx] : boffs[idx + 1]]
        ver, _, entries = struct.unpack_from("<I16sI", mod)
        stride = {0: 20, 1: 22, 2: 24}[ver]
        if len(mod) != 24 + entries * stride:
            raise SystemExit(f"Invalid owner trust module {idx}")
    return {"base_modules": count, "final_modules": bcount, "appended_cdhashes": missing}, sha_bytes(bundle)


def build_bootshim(scratch: Path) -> bytes:
    shim_o = scratch / "shim.o"
    shim_bin = scratch / "shim.bin"
    clang = CLANG_BIN / "clang"
    objcopy = CLANG_BIN / "llvm-objcopy"
    for cand_c, cand_o in (
        (Path("/opt/homebrew/opt/llvm@23/bin/clang"), Path("/opt/homebrew/opt/llvm@23/bin/llvm-objcopy")),
        (Path("/opt/homebrew/opt/llvm/bin/clang"), Path("/opt/homebrew/opt/llvm/bin/llvm-objcopy")),
    ):
        if not clang.is_file() and cand_c.is_file():
            clang = cand_c
        if not objcopy.is_file() and cand_o.is_file():
            objcopy = cand_o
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


def patch_fat_adt_and_verify(fat_img: Path, expected_sha256: dict[str, str]) -> dict:
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1", TZ="UTC")
    with tempfile.TemporaryDirectory(prefix="tb321fu-ipados27-fat-adt-") as td:
        work = Path(td)
        adt_file = work / "kernel.macho.adt"
        toml_file = work / "unixnu.toml"
        subprocess.run(["mcopy", "-i", str(fat_img), "::/EFI/UniXNU/Payloads/kernel.macho.adt", str(adt_file)], check=True, env=env)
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
        # Verify the final FAT, including files copied by the upstream builder
        # from paths shared with other build tools.
        for name in ("kernel.macho", "kernel.macho.trustcache", "kernel.macho.gpuaddon",
                     "kernel.macho.vroot", "scratch-data.img"):
            extracted = work / name
            subprocess.run(["mcopy", "-i", str(fat_img), f"::/EFI/UniXNU/Payloads/{name}",
                            str(extracted)], check=True, env=env)
            if sha_file(extracted) != expected_sha256[name]:
                raise SystemExit(f"FAT {name} differs from the verified input")
            extracted.unlink()
        subprocess.run(["mcopy", "-i", str(fat_img), "::/EFI/UniXNU/unixnu.toml", str(toml_file)], check=True, env=env)
        tree, end = parse_adt(rb_bytes)
        if end != len(rb_bytes):
            raise SystemExit("Patched ADT parse length mismatch")

        root_model = dict(tree[0]).get("model", b"").rstrip(b"\0").decode("utf-8", errors="ignore")
        if root_model != "iPad17,3":
            raise SystemExit(f"Expected root ADT model 'iPad17,3', got {root_model!r}")

        nt01_nodes = []
        memmap_keys = []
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
                for cp, _ in children:
                    cpm = dict(cp)
                    if cpm.get("name", b"").rstrip(b"\0") == b"memory-map":
                        memmap_keys = [k for k, _ in cp if k != "name"]

        required_map = {"PackedRAMDisk", "TrustCache", "GpuAddon", "RootPolicies"}
        if len(nt01_nodes) != 16:
            raise SystemExit(f"Expected 16 nt01-* GPU nodes in ADT, got {len(nt01_nodes)}: {nt01_nodes}")
        if chosen_chip_id != 0x8142:
            raise SystemExit(f"Expected /chosen/chip-id=0x8142, got {chosen_chip_id!r}")
        if not required_map.issubset(set(memmap_keys)):
            raise SystemExit(f"Missing /chosen/memory-map entries: got {memmap_keys}, need {required_map}")

        config = tomllib.loads(toml_file.read_text())
        entries = [e for e in config.get("entry", []) if e.get("type") != "action"]
        if (config.get("boot", {}).get("default") != "xnu" or config.get("driver")
                or len(entries) != 1 or entries[0].get("id") != "xnu" or entries[0].get("type") != "xnu"
                or entries[0].get("path") != "Payloads/kernel.macho"
                or entries[0].get("initrd") != "Payloads/scratch-data.img"):
            raise SystemExit("Unexpected boot entry in unixnu.toml")
        args_line = entries[0].get("args")
        if not isinstance(args_line, str):
            raise SystemExit("Missing kernel arguments in unixnu.toml")
        return {
            "root_model": root_model,
            "chip_id": hex(chosen_chip_id),
            "adt_orig_bytes": len(orig_adt),
            "adt_patched_bytes": len(patched_adt),
            "adt_sha256": sha_bytes(patched_adt),
            "nt01_nodes": len(nt01_nodes),
            "memory_map_keys": memmap_keys,
            "kernel_args": args_line,
            "kernel_args_len": len(args_line),
        }


def pack_boot_image(shim: bytes, fd: bytes, unxnfat_blob: bytes, out_img: Path) -> dict:
    prefix = pad4k(shim + fd)
    if len(prefix) != EMBED_OFFSET:
        raise SystemExit(f"BootShim+FD prefix size 0x{len(prefix):x} != 0x{EMBED_OFFSET:x}")
    kernel = bytearray(prefix + pad4k(unxnfat_blob))
    struct.pack_into("<Q", kernel, 8, 0)
    struct.pack_into("<Q", kernel, 16, len(kernel))
    struct.pack_into("<Q", kernel, 24, 0xA)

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
    payload_start = 4096 + EMBED_OFFSET
    payload_end = payload_start + len(unxnfat_blob)
    if (check[payload_start:payload_end] != unxnfat_blob or len(check) != len(image)
            or any(check[payload_end:])):
        raise SystemExit("Embedded UNXNFAT1 payload differs from the round-trip verified bytes")
    embed_hdr = check[payload_start:payload_start + 24]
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


def build_variant(
    variant_name: str,
    extra_kernel_args: list[str],
    addon_path: Path,
    owner_trust: Path,
    shim: bytes,
    fd: bytes,
    out_img: Path,
    scratch: Path,
    features: list[str],
    expected_sha256: dict[str, str],
    allow_audio: bool = False,
    data_seed: Path = DATA_SEED,
) -> dict:
    variant_fat = scratch / f"payload-{variant_name}.img"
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
            "--data-ramdisk",
            str(data_seed),
            "--owner-trust-cache",
            str(owner_trust),
            "--gpu-addon",
            str(addon_path),
        ]
        for karg in extra_kernel_args:
            cli_args.append(f"--kernel-arg={karg}")
        parsed = cli.parser().parse_args(cli_args)
        ctx = Context(parsed)
        ctx.board["payload"]["runtime"]["enabled"] = False
        # Match payload.build's override order, using this invocation's inputs
        # before any files are staged in the shared upstream directory.
        overridden = {item.split("=", 1)[0] for item in extra_kernel_args}
        defaults = [item for item in ctx.board["payload"].get("kernel_args", [])
                    if item.split("=", 1)[0] not in overridden]
        expected_args = payload.check_args(extra_kernel_args + defaults)
        payload.begin_build(ctx)
        fat_img = payload.build(ctx)
        shutil.copyfile(fat_img, variant_fat)
        payload.finish_build(ctx)
    finally:
        os.chdir(old_cwd)

    adt_info = patch_fat_adt_and_verify(variant_fat, expected_sha256)
    if adt_info["kernel_args"] != expected_args:
        raise SystemExit(f"FAT kernel arguments differ from the requested {variant_name} build")
    try:
        gate.validate_args(adt_info["kernel_args"], init=variant_name == "initdata",
                           features=features, allow_audio=allow_audio)
    except ValueError as exc:
        raise SystemExit(f"Rejected {variant_name} payload: {exc}") from exc

    packed_fat = scratch / f"payload-{variant_name}.unxnfat1"
    checked_fat_sha256 = sha_file(variant_fat)
    ramdisk.encode(variant_fat, packed_fat, MU_BASECORE)

    decoded_fat = scratch / f"payload-{variant_name}.decoded.img"
    packed_sha256 = sha_file(packed_fat)
    ramdisk.decode(packed_fat, decoded_fat, MU_BASECORE)
    if sha_file(decoded_fat) != checked_fat_sha256:
        raise SystemExit(f"{variant_name} UNXNFAT1 round-trip decode SHA-256 mismatch!")
    decoded_fat.unlink()

    packed_bytes = packed_fat.read_bytes()
    if sha_bytes(packed_bytes) != packed_sha256:
        raise SystemExit(f"{variant_name} UNXNFAT1 changed during verification")
    img_info = pack_boot_image(shim, fd, packed_bytes, out_img)
    img_info.update(adt_info)
    return img_info


def stage_live_tools(entries, scratch, *, video, perf=False, app=False,
                     async_video=False, video_software=False, cv=False, gpu_callback=False, gpu_copy=False,
                     gpu_submit="default", gpu_supervise=False, cpu_qos=False, av=False, gpu_no_ubwc=False,
                     gpu_no_vsc=False, draw=False, draw_no_vsc=False, draw_offline=False,
                     swdecode=False, av_local=False, swdecode_neon=False, draw_triple=False, frame=False,
                     frame_progress=False, frame_deferred=False, vt_sequence=False, frame_compact=False,
                     frame_all=False, cv_surface=False, frame_profile=False, frame_pair=False,
                     app_suite=False, sensor_stats=False, load_stats=False, app_phases=False, frame_poll=False,
                     app_mtu=False, frame_notify=False, app_text_steps=False, startup_stats=False,
                     frame_color_pair=False, app_pcm=False, host_vm=False, frame_full_res=False,
                     frame_stripes=False, frame_single=False, frame_neon_pair=False, app_rate=False,
                     host_sched=False, frame_row_pair=False, app_text_timing=False, frame_yuv_gpu=False,
                     frame_nv12_prefetch=False, governor_stats=False, thermal_peaks=False,
                     video_negotiation=False, frame_local=False, idle_detail=False, video_colors=False,
                     frame_paced=False, frame_deadlines=False, frame_motion=False, frame_rows180=False,
                     frame_lead=False, thermal_runs=False, frame_reader_wake=False, frame_reorder=False, bt_timing=False,
                     frame_linear_target=False, app_planar=False, bt_accept=False, app_resume=False,
                     video_pool_order=False, video_raster=False, bt_commit=False, idle_pairs=False,
                     frame_linear_upload=False, gpu_fences=False, app_orientation=False,
                     frame_three_stripes=False, app_early_repeat=False, frame_asset_parts=False,
                     app_power_state=False, cv_transfer=False, swdecode_hd=False, swdecode_progress=False, swdecode_alloc=False,
                     swdecode_footprint=False,
                     swdecode_base_dispatch=False, swdecode_hevc_first=False, swdecode_parts=False,
                     video_layout=False, video_attrs=False, app_image_pair=False, app_image_eager=False,
                     frame_verified_read=False, app_text_profile=False, frame_first_step=False,
                     frame_early_asset=False, swdecode_early_asset=False, swdecode_local_url=False,
                     av_hd=False, av_hd_hevc=False, app_heic_rgb=False, av_delivery=False, swdecode_cost=False,
                     swdecode_cores=False, ddr_votes=False, av_idr=False, app_jpeg420=False, swdecode_color=False,
                     swdecode_spans=False, av_handoff=False, swdecode_pixels=False,
                     swdecode_asset_pixels=False, swdecode_pixel_qos=False, swdecode_pixel_user=False,
                     swdecode_pixel_map=False, app_apng=False, app_cpu_events=False,
                     swdecode_pixel_hevc=False, swdecode_pixel_prep=False, av_shared=False,
                     swdecode_sample420=False, av_eligibility=False, av_main720=False,
                     app_irq_observe157=False, app_usage291=False, app_usage320=False,
                     av_surface185=False, av_wait215=False, av_async215=False,
                     av_port227=False, av_record227=False, av_hevc_main_lab=False, av_sync271=False,
                     av_format305=False, av_reader329=False, av_player349=False,
                     av_plain377=False, av_native389=False, av_error399=False):
    """Use the existing libexec union and a private copy of the launchd cache."""
    if type(ddr_votes) is not bool or (ddr_votes and not all(v is True for v in (
            gpu_fences, bt_commit, bt_accept, bt_timing, thermal_runs, idle_pairs, idle_detail,
            thermal_peaks, governor_stats, host_sched, host_vm, startup_stats, load_stats, sensor_stats))):
        raise ValueError("DDR vote observations require the complete GPU fence and idle pair capture")
    if type(idle_pairs) is not bool or (idle_pairs and idle_detail is not True):
        raise ValueError("Adjacent idle samples require idle detail")
    if type(gpu_fences) is not bool or (gpu_fences and bt_commit is not True):
        raise ValueError("GPU progress status requires Bluetooth batch timing")
    if type(bt_commit) is not bool or (bt_commit and bt_accept is not True):
        raise ValueError("Bluetooth batch timing requires queue timing")
    if type(bt_accept) is not bool or (bt_accept and bt_timing is not True):
        raise ValueError("Bluetooth queue timing requires Bluetooth timing")
    if type(av_player349) is not bool or type(av_reader329) is not bool or (av_player349 and av_reader329):
        raise ValueError("Select a single decoded output mode")
    if type(av_plain377) is not bool or (av_plain377 and not av_reader329):
        raise ValueError("The uncompressed control requires the decoded reader")
    if type(av_native389) is not bool or (av_native389 and not av_plain377):
        raise ValueError("Native output requires the uncompressed control")
    if type(av_error399) is not bool or (av_error399 and not av_native389):
        raise ValueError("Reader error chains require the native control")
    if (av_reader329 or av_player349) and (
            not all(v is True for v in (av, av_local, av_hd, av_hd_hevc, av_hevc_main_lab)) or
            not all(v is False for v in (av_delivery, av_idr, av_handoff, av_shared, av_eligibility,
                                         av_main720, av_surface185, av_wait215, av_async215, av_port227,
                                         av_record227, av_sync271, av_format305))):
        raise ValueError("AV decoded output requires only the local HD HEVC Main lab")
    if type(av_format305) is not bool or (av_format305 and av_sync271 is not True):
        raise ValueError("AV format counters require synchronization counts")
    if type(av_sync271) is not bool or type(av_hevc_main_lab) is not bool or (av_sync271 and (
            av_record227 is not True or av_hevc_main_lab is not True)):
        raise ValueError("AV direct-sync observation requires the callback record and HEVC Main lab")
    if type(av_record227) is not bool or (av_record227 and av_port227 is not True):
        raise ValueError("AV callback record requires the callback port")
    if type(av_port227) is not bool or (av_port227 and av_async215 is not True):
        raise ValueError("AV callback port requires asynchronous submission")
    if type(av_async215) is not bool or (av_async215 and av_wait215 is not True):
        raise ValueError("AV asynchronous submission requires the explicit wait")
    if type(av_wait215) is not bool or (av_wait215 and av_surface185 is not True):
        raise ValueError("AV wait requires the surface request")
    if type(av_surface185) is not bool or (av_surface185 and av_main720 is not True):
        raise ValueError("AV surface observation requires Main 720p")
    if type(av_main720) is not bool or (av_main720 and av_eligibility is not True):
        raise ValueError("HEVC Main 720p requires eligibility observations")
    if type(av_eligibility) is not bool or (av_eligibility and av_shared is not True):
        raise ValueError("HEVC playback eligibility requires the shared pool observation")
    if type(av_shared) is not bool or (av_shared and av_handoff is not True):
        raise ValueError("Shared pool observation requires the HEVC handoff counters")
    if type(av_handoff) is not bool or (av_handoff and av_idr is not True):
        raise ValueError("Handoff counters require the individual HEVC IDR reader")
    if type(av_idr) is not bool or (av_idr and (av_hd_hevc is not True or av_delivery is not False)):
        raise ValueError("AV IDR requires the HD HEVC reader without delivery counters")
    if type(av_delivery) is not bool or (av_delivery and av_hd_hevc is not True):
        raise ValueError("Delivery observations require the HD HEVC reader")
    if type(av_hd_hevc) is not bool or (av_hd_hevc and av_hd is not True):
        raise ValueError("HEVC requires the HD reader")
    if type(av_hd) is not bool or (av_hd and (
            av is not True or av_local is not True or vt_sequence is not False or
            any((video, perf, app, cv, draw, swdecode, frame, frame_local,
                 swdecode_early_asset, swdecode_local_url)))):
        raise ValueError("HD reader requires only the local AVFoundation probe")
    if type(swdecode_sample420) is not bool or (swdecode_sample420 and swdecode_pixel_prep is not True):
        raise ValueError("420v sample verification requires HEVC-first pixel preparation timings")
    if type(swdecode_pixel_prep) is not bool or (swdecode_pixel_prep and swdecode_pixel_hevc is not True):
        raise ValueError("Preparation timing requires the complete HEVC-first pixel control")
    if type(swdecode_pixel_hevc) is not bool or (swdecode_pixel_hevc and (
            swdecode_pixel_map is not True or swdecode_pixel_user is not True or swdecode_hevc_first is not False)):
        raise ValueError("Reversed picture checks require pixel map and user QoS without the old HEVC order mode")
    if type(swdecode_pixel_map) is not bool or (swdecode_pixel_map and swdecode_pixel_qos is not True):
        raise ValueError("Per-frame CPU samples require pixel QoS observations")
    if type(swdecode_pixel_user) is not bool or (swdecode_pixel_user and swdecode_pixel_qos is not True):
        raise ValueError("The user-initiated pixel check requires QoS observations")
    if type(swdecode_pixel_qos) is not bool or (swdecode_pixel_qos and swdecode_asset_pixels is not True):
        raise ValueError("Pixel QoS observations require the asset RGB check")
    if type(swdecode_asset_pixels) is not bool or (swdecode_asset_pixels and (
            swdecode_early_asset is not True or swdecode_pixels is not False or swdecode_cost is not False)):
        raise ValueError("Asset RGB checks require the ordinary early AVC asset mode")
    if type(swdecode_pixels) is not bool or (swdecode_pixels and (
            swdecode_parts is not True or swdecode_early_asset is not False or swdecode_local_url is not False)):
        raise ValueError("Per-frame RGB checks require ordinary AVC-first parts without a movie precheck")
    if type(swdecode_spans) is not bool or (swdecode_spans and swdecode_color is not True):
        raise ValueError("First-frame timing spans require color verification")
    if type(swdecode_color) is not bool or (swdecode_color and swdecode_cores is not True):
        raise ValueError("First-frame RGBA checks require the observed 1080p decoder")
    if type(swdecode_cores) is not bool or (swdecode_cores and swdecode_cost is not True):
        raise ValueError("Decoder CPU observations require cost measurement")
    if type(swdecode_cost) is not bool or (swdecode_cost and swdecode_early_asset is not True):
        raise ValueError("Decoder cost observation requires early asset construction")
    if type(swdecode_local_url) is not bool or (swdecode_local_url and
            (swdecode_parts is not True or swdecode_early_asset is not False)):
        raise ValueError("Local AVC URL check requires first-packet phases without AVURLAsset")
    if type(swdecode_early_asset) is not bool or (swdecode_early_asset and swdecode_parts is not True):
        raise ValueError("Early local asset requires the first AVC packet phase control")
    if type(swdecode_parts) is not bool or (swdecode_parts and (
            swdecode_footprint is not True or swdecode_base_dispatch is not False or swdecode_hevc_first is not False)):
        raise ValueError("First-packet phases require the ordinary AVC-first footprint control")
    if type(swdecode_hevc_first) is not bool or (swdecode_hevc_first and
            (swdecode_footprint is not True or swdecode_base_dispatch is not False)):
        raise ValueError("HEVC first requires the normal footprint configuration")
    if type(swdecode_base_dispatch) is not bool or (swdecode_base_dispatch and swdecode_footprint is not True):
        raise ValueError("Baseline dispatch requires self memory observations")
    if type(swdecode_footprint) is not bool or (swdecode_footprint and swdecode_alloc is not True):
        raise ValueError("Self memory observation requires software decoder allocation progress")
    if type(swdecode_alloc) is not bool or (swdecode_alloc and swdecode_progress is not True):
        raise ValueError("AVC buffer observation requires software decoder progress")
    if type(swdecode_progress) is not bool or (swdecode_progress and swdecode_hd is not True):
        raise ValueError("Decoder progress requires the 1080p job")
    if type(swdecode_hd) is not bool or (swdecode_hd and (
            swdecode is not True or swdecode_neon is not True or
            any((video, perf, app, cv, av, draw, frame, av_local, vt_sequence)))):
        raise ValueError("1080p requires a separate NEON software decoder job")
    if type(cv_transfer) is not bool or (cv_transfer and (
            cv is not True or cv_surface is not False or
            any((video, perf, app, av, draw, swdecode, frame, av_local, vt_sequence)))):
        raise ValueError("CV transfer requires the standalone CoreVideo tool")
    if type(app_usage320) is not bool or (app_usage320 and app_usage291 is not True):
        raise ValueError("Early self CPU time comparison requires the v25 workload")
    if type(app_usage291) is not bool or (app_usage291 and app_irq_observe157 is not True):
        raise ValueError("Self CPU time comparison requires the full v24 suite")
    if type(app_irq_observe157) is not bool or (app_irq_observe157 and app_cpu_events is not True):
        raise ValueError("Joint CPU observations require the full v23 suite")
    if type(app_cpu_events) is not bool or (app_cpu_events and app_apng is not True):
        raise ValueError("CPU event samples require the APNG suite")
    if type(app_apng) is not bool or (app_apng and app_jpeg420 is not False):
        raise ValueError("APNG and JPEG 4:2:0 are separate app probes")
    if type(app_jpeg420) is not bool or ((app_jpeg420 or app_apng) and (
            app_power_state is not True or app_image_pair is not False or app_image_eager is not False or
            app_heic_rgb is not False or app_text_profile is not False)):
        raise ValueError("The app image probe requires the unmodified v16 power-state suite")
    if type(app_heic_rgb) is not bool or (app_heic_rgb and (
            app_image_pair is not True or app_image_eager is not False or app_text_profile is not False)):
        raise ValueError("RGB HEIC requires the image pair without eager creation or text profiling")
    if type(app_text_profile) is not bool or (app_text_profile and (
            app_power_state is not True or app_image_pair is not False or app_image_eager is not False)):
        raise ValueError("Text profiling requires the unmodified v16 power-state suite")
    if type(app_image_eager) is not bool or (app_image_eager and app_image_pair is not True):
        raise ValueError("Immediate HEIC creation requires the image pair")
    if type(app_image_pair) is not bool or (app_image_pair and app_power_state is not True):
        raise ValueError("WebP and HEIC checks require the power state suite")
    if type(app_power_state) is not bool or (app_power_state and app_early_repeat is not True):
        raise ValueError("Passive power state requires the 55-second follow-up")
    if type(app_early_repeat) is not bool or (app_early_repeat and app_orientation is not True):
        raise ValueError("The 55-second follow-up requires the full thumbnail suite")
    if type(app_orientation) is not bool or (app_orientation and (
            not all(flag is True for flag in (app, app_suite, app_phases, app_mtu, app_text_steps)) or
            not all(flag is False for flag in (app_pcm, app_rate, app_text_timing, app_planar, app_resume,
                                                video, perf, cv, av, draw, swdecode, frame, av_local, vt_sequence)))):
        raise ValueError("Image orientation requires the standalone non-PCM text steps suite")
    if type(app_resume) is not bool or (app_resume and app_planar is not True):
        raise ValueError("PCM resumption requires the planar PCM suite")
    if type(app_planar) is not bool or (app_planar and (
            not all(flag is True for flag in (app, app_suite, app_phases, app_mtu, app_text_steps,
                                               app_pcm, app_rate, app_text_timing)) or
            any((video, perf, cv, av, draw, swdecode, frame, av_local, vt_sequence)))):
        raise ValueError("Planar PCM requires the complete, standalone text timing suite")
    if type(frame_early_asset) is not bool or (frame_early_asset and frame_first_step is not True):
        raise ValueError("Early AVURLAsset requires first frame steps")
    if type(frame_first_step) is not bool or (frame_first_step and frame_verified_read is not True):
        raise ValueError("First frame steps require the verified MP4 reader")
    if type(frame_verified_read) is not bool or (frame_verified_read and frame_asset_parts is not True):
        raise ValueError("Verified MP4 input requires the full v29 reader audit")
    if type(frame_asset_parts) is not bool or (frame_asset_parts and frame_three_stripes is not True):
        raise ValueError("Asset timing requires the three-stripe reader")
    if type(frame_three_stripes) is not bool or (frame_three_stripes and frame_linear_upload is not True):
        raise ValueError("Three 240-row stripes require the shared input and target")
    if type(frame_linear_upload) is not bool or (frame_linear_upload and frame_linear_target is not True):
        raise ValueError("Shared input requires the shared render target")
    if type(frame_linear_target) is not bool or (frame_linear_target and frame_reorder is not True):
        raise ValueError("Linear Metal target requires the reordered MP4s")
    if type(frame_reorder) is not bool or (frame_reorder and frame_reader_wake is not True):
        raise ValueError("B-picture timing requires the measured reader")
    if type(frame_reader_wake) is not bool or (frame_reader_wake and frame_lead is not True):
        raise ValueError("Reader wake timing requires HEVC preroll")
    if type(frame_lead) is not bool or (frame_lead and frame_rows180 is not True):
        raise ValueError("HEVC preroll requires the four-band comparison")
    if type(frame_rows180) is not bool or (frame_rows180 and frame_motion is not True):
        raise ValueError("Four 180-row bands require the motion fixtures")
    if type(frame_motion) is not bool or (frame_motion and frame_deadlines is not True):
        raise ValueError("Motion fixtures require frame deadlines")
    if type(frame_deadlines) is not bool or (frame_deadlines and frame_paced is not True):
        raise ValueError("Frame deadlines require paced local frames")
    if type(frame_paced) is not bool or (frame_paced and frame_local is not True):
        raise ValueError("Paced frames require local MP4s")
    if type(frame_local) is not bool or (frame_local and (
            not all(flag is True for flag in (frame, frame_progress, frame_deferred, frame_compact,
                                               frame_all, frame_profile, frame_pair, frame_poll, frame_notify,
                                               frame_full_res, frame_stripes, frame_single)) or
            any((frame_color_pair, frame_neon_pair, frame_row_pair, frame_yuv_gpu, frame_nv12_prefetch,
                 video, perf, app, cv, av, draw, swdecode, av_local, vt_sequence)))):
        raise ValueError("Local MP4 frames require only the single 720p CPU color conversion pass")
    # NGPUADD2 keeps the last entry for duplicate names. Refuse ambiguous media before merging.
    if av_plain377 and any(name.lower().endswith(".mov") for name, _, _ in entries):
        raise ValueError("Unexpected pre-existing QuickTime control")
    if (av_hd or swdecode_local_url or swdecode_early_asset or swdecode_pixels) and any(
            name.startswith("wifi-bin/tb321fu-av27-") or name.lower().endswith(".mp4") for name, _, _ in entries):
        raise ValueError("Unexpected pre-existing HD movie fixture")
    if frame_local and any(name.startswith("wifi-bin/tb321fu-av27-") or
                           ((frame_motion or name.startswith("wifi-bin/")) and name.lower().endswith(".mp4"))
                           for name, _, _ in entries):
        raise ValueError("Unexpected pre-existing local video fixture")
    if type(video_attrs) is not bool or (video_attrs and video_layout is not True):
        raise ValueError("Public pool attributes require the video layout probe")
    if type(video_layout) is not bool or (video_layout and (video is not True or
            not all(x is False for x in (async_video, video_software, video_negotiation, video_colors,
                                         video_pool_order, video_raster, vt_sequence, perf, app, cv, av,
                                         draw, swdecode, frame, av_local, frame_local)))):
        raise ValueError("Video pool layout requires an exclusive synchronous video probe")
    if type(video_raster) is not bool or (video_raster and video_pool_order is not True):
        raise ValueError("Video copy counters require the synchronous pool order probe")
    if type(video_pool_order) is not bool or (video_pool_order and
            (video is not True or any((async_video, video_software, video_negotiation, video_colors,
                                       vt_sequence, perf, app, cv, av, draw, swdecode, frame, av_local, frame_local)))):
        raise ValueError("Pool order requires an exclusive synchronous video probe")
    if type(video_colors) is not bool or (video_colors and
            (video is not True or any((async_video, video_software, video_negotiation, vt_sequence, perf, app,
                                       cv, av, draw, swdecode, frame, av_local, frame_local)))):
        raise ValueError("Color checks require an exclusive synchronous video probe")
    if type(video_negotiation) is not bool or (video_negotiation and
            (video is not True or any((async_video, video_software, vt_sequence, perf, app, cv,
                                       av, draw, swdecode, frame)))):
        raise ValueError("Negotiation requires an exclusive synchronous video probe")
    source = RUNTIME / "xpc/launchd.plist"
    runtime = runpy.run_path(str(CORE / "scripts/build-boot-runtime.py"))
    runtime["verified_cdhash"](source, source.with_suffix(".plist.sig"))
    with tempfile.TemporaryDirectory(prefix="timed-", dir=scratch) as work:
        path = Path(work)
        tools = DEVICE / "tools"
        reader = runpy.run_path(str(tools / "tb321fu-telemetry27/build.py"))["build"]
        if type(bt_timing) is not bool or (bt_timing and thermal_runs is not True):
            raise ValueError("Bluetooth timing requires the thermal runs archive")
        if type(thermal_runs) is not bool or (thermal_runs and idle_detail is not True):
            raise ValueError("Thermal runs require idle detail")
        if type(idle_detail) is not bool or (idle_detail and thermal_peaks is not True):
            raise ValueError("Idle detail requires thermal peaks")
        if type(thermal_peaks) is not bool or (thermal_peaks and governor_stats is not True):
            raise ValueError("Thermal peaks require governor statistics")
        if type(governor_stats) is not bool or (governor_stats and host_sched is not True):
            raise ValueError("Governor window timing requires processor set statistics")
        if host_sched and not host_vm:
            raise ValueError("Processor set statistics require host VM statistics")
        if host_vm:
            if not startup_stats:
                raise ValueError("Mach host statistics require startup counters")
            output = reader(path, sensors=True, load_stats=True, startup_stats=True, host_vm=True,
                            **({"host_sched": True} if host_sched else {}),
                            **({"governor_stats": True} if governor_stats else {}),
                            **({"thermal_peaks": True} if thermal_peaks else {}),
                            **({"idle_detail": True} if idle_detail else {}),
                            **({"thermal_runs": True} if thermal_runs else {}),
                            **({"bt_timing": True} if bt_timing else {}),
                            **({"bt_accept": True} if bt_accept else {}),
                            **({"bt_commit": True} if bt_commit else {}),
                            **({"gpu_fences": True} if gpu_fences else {}))
        elif startup_stats:
            output = reader(path, sensors=True, load_stats=True, startup_stats=True)
        elif load_stats:
            output = reader(path, sensors=True, load_stats=True)
        else:
            output = reader(path, sensors=True) if sensor_stats else reader(path)
        executables = [output["binary"]]
        daemons = path / "daemons"
        jobs = []
        if perf:
            jobs.extend(("cpu", "gpu"))
        if video:
            jobs.append("video")
        if app:
            jobs.append("app")
        if cv:
            jobs.append("cv")
        if av:
            jobs.append("av")
        if draw:
            jobs.append("draw")
        if swdecode:
            jobs.append("swdecode")
        if frame:
            jobs.append("frame")
        for kind in jobs:
            name = f"tb321fu-{kind}27"
            tool = runpy.run_path(str(tools / name / "build.py"))
            build = tool["build"]
            if kind == "video" and video_layout:
                binary = build(path, layout=True, **({"attrs": True} if video_attrs else {}))
            elif kind == "video" and video_pool_order:
                binary = build(path, pool_order=True, **({"raster": True} if video_raster else {}))
            elif kind == "video" and video_colors:
                binary = build(path, colors=True)
            elif kind == "video" and video_negotiation:
                binary = build(path, negotiation=True)
            elif kind == "video" and async_video:
                binary = build(path, async_decode=True)
            elif kind == "video" and video_software:
                binary = build(path, compare_software=True)
            elif kind == "cv" and cv_transfer:
                binary = build(path, transfer=True)
            elif kind == "cv" and cv_surface:
                binary = build(path, surface=True)
            elif kind == "app" and app_text_steps:
                binary = build(path, suite=True, phases=True, mtu=True, text_steps=True,
                               **({"pcm": True} if app_pcm else {}),
                               **({"rate": True} if app_rate else {}),
                               **({"text_timing": True} if app_text_timing else {}),
                               **({"planar": True} if app_planar else {}),
                               **({"resume": True} if app_resume else {}),
                               **({"orientation": True} if app_orientation else {}),
                               **({"early_repeat": True} if app_early_repeat else {}),
                               **({"power_state": True} if app_power_state else {}),
                               **({"image_pair": True} if app_image_pair else {}),
                               **({"jpeg420": True} if app_jpeg420 else {}),
                               **({"apng": True} if app_apng else {}),
                               **({"cpu_events": True} if app_cpu_events else {}),
                               **({"irq_observe157": True} if app_irq_observe157 else {}),
                               **({"usage291": True} if app_usage291 else {}),
                               **({"usage320": True} if app_usage320 else {}),
                               **({"heic_rgb": True} if app_heic_rgb else {}),
                               **({"text_profile": True} if app_text_profile else {}),
                               **({"image_eager": True} if app_image_eager else {}))
            elif kind == "app" and app_mtu:
                binary = build(path, suite=True, phases=True, mtu=True)
            elif kind == "app" and app_suite:
                binary = build(path, suite=True, phases=True) if app_phases else build(path, suite=True)
            elif kind == "cpu" and cpu_qos:
                binary = build(path, qos_pair=True)
            elif kind == "gpu" and gpu_callback:
                binary = build(path, callback=True)
            elif kind == "gpu" and gpu_copy:
                binary = build(path, copy_only=True)
            elif kind == "gpu" and gpu_supervise:
                binary = build(path, supervise=True)
            elif kind == "draw" and draw_triple:
                binary = build(path, offline=True, triple=True)
            elif kind == "draw" and draw_offline:
                binary = build(path, offline=True)
            elif kind == "swdecode" and swdecode_neon:
                binary = build(path, neon=True, **({"hd": True} if swdecode_hd else {}),
                               **({"progress": True} if swdecode_progress else {}),
                               **({"alloc": True} if swdecode_alloc else {}),
                               **({"footprint": True} if swdecode_footprint else {}),
                               **({"base_dispatch": True} if swdecode_base_dispatch else {}),
                               **({"hevc_first": True} if swdecode_hevc_first else {}),
                               **({"local_url": True} if swdecode_local_url else {}),
                               **({"early_asset": True} if swdecode_early_asset else {}),
                               **({"cost": True} if swdecode_cost else {}),
                               **({"cores": True} if swdecode_cores else {}),
                               **({"color": True} if swdecode_color else {}),
                               **({"spans": True} if swdecode_spans else {}),
                               **({"pixels": True} if swdecode_pixels else {}),
                               **({"asset_pixels": True} if swdecode_asset_pixels else {}),
                               **({"pixel_qos": True} if swdecode_pixel_qos else {}),
                               **({"pixel_user": True} if swdecode_pixel_user else {}),
                               **({"pixel_prep": True} if swdecode_pixel_prep else {}),
                               **({"sample420": True} if swdecode_sample420 else {}),
                               **({"pixel_hevc": True} if swdecode_pixel_hevc else {}),
                               **({"pixel_map": True} if swdecode_pixel_map else {}),
                               **({"parts": True} if swdecode_parts else {}))
            elif kind == "frame" and frame_notify:
                binary = build(path, progress=True, deferred=True, compact=True, all_frames=True,
                               profile=True, pair=True, poll=True, notify=True,
                               **({"color_pair": True} if frame_color_pair else {}),
                               **({"neon_pair": True} if frame_neon_pair else {}),
                               **({"full_res": True} if frame_full_res else {}),
                               **({"stripes": True} if frame_stripes else {}),
                               **({"single": True} if frame_single else {}),
                               **({"local": True} if frame_local else {}),
                               **({"paced": True} if frame_paced else {}),
                               **({"deadlines": True} if frame_deadlines else {}),
                               **({"motion": True} if frame_motion else {}),
                               **({"rows180": True} if frame_rows180 else {}),
                               **({"lead": True} if frame_lead else {}),
                               **({"reader_wake": True} if frame_reader_wake else {}),
                               **({"reorder": True} if frame_reorder else {}),
                               **({"three_stripes": True} if frame_three_stripes else {}),
                               **({"early_asset": True} if frame_early_asset else {}),
                               **({"first_step": True} if frame_first_step else {}),
                               **({"verified_read": True} if frame_verified_read else {}),
                               **({"asset_parts": True} if frame_asset_parts else {}),
                               **({"linear_upload": True} if frame_linear_upload else {}),
                               **({"linear_target": True} if frame_linear_target else {}),
                               **({"row_pair": True} if frame_row_pair else {}),
                               **({"yuv_gpu": True} if frame_yuv_gpu else {}),
                               **({"nv12_prefetch": True} if frame_nv12_prefetch else {}))
            elif kind == "frame" and frame_poll:
                binary = build(path, progress=True, deferred=True, compact=True, all_frames=True,
                               profile=True, pair=True, poll=True)
            elif kind == "frame" and frame_pair:
                binary = build(path, progress=True, deferred=True, compact=True, all_frames=True,
                               profile=True, pair=True)
            elif kind == "frame" and frame_profile:
                binary = build(path, progress=True, deferred=True, compact=True, all_frames=True, profile=True)
            elif kind == "frame" and frame_all:
                binary = build(path, progress=True, deferred=True, compact=True, all_frames=True)
            elif kind == "frame" and frame_compact:
                binary = build(path, progress=True, deferred=True, compact=True)
            elif kind == "frame" and frame_deferred:
                binary = build(path, progress=True, deferred=True)
            elif kind == "frame" and frame_progress:
                binary = build(path, progress=True)
            elif kind == "av" and av_hd:
                binary = build(path, local=True, hd=True, **({"hd_hevc": True} if av_hd_hevc else {}),
                               **({"delivery": True} if av_delivery else {}),
                               **({"idr": True} if av_idr else {}),
                               **({"handoff": True} if av_handoff else {}),
                               **({"shared": True} if av_shared else {}),
                               **({"eligibility": True} if av_eligibility else {}),
                               **({"main720": True} if av_main720 else {}),
                               **({"surface185": True} if av_surface185 else {}),
                               **({"wait215": True} if av_wait215 else {}),
                               **({"async215": True} if av_async215 else {}),
                               **({"port227": True} if av_port227 else {}),
                               **({"record227": True} if av_record227 else {}),
                               **({"sync271": True} if av_sync271 else {}),
                               **({"format305": True} if av_format305 else {}),
                               **({"reader329": True} if av_reader329 else {}),
                               **({"plain377": True} if av_plain377 else {}),
                               **({"native389": True} if av_native389 else {}),
                               **({"error399": True} if av_error399 else {}),
                               **({"player349": True} if av_player349 else {}))
            elif kind == "av" and av_local:
                binary = build(path, local=True, sequence=True) if vt_sequence else build(path, local=True)
            else:
                binary = build(path)
            if kind == "av" and (av_main720 or av_reader329 or av_player349):
                movie = gate.main720_asset()
                if (type(movie) is not bytes or len(movie) != gate.MAIN720_BYTES
                        or sha_bytes(movie) != gate.MAIN720_SHA):
                    raise ValueError("Unexpected HEVC Main 720p asset")
                entries.append(("wifi-bin/" + gate.MAIN720_NAME, 0o644, movie))
                if av_plain377:
                    control = gate.plain377_asset()
                    if (type(control) is not bytes or len(control) != gate.PLAIN377_BYTES
                            or sha_bytes(control) != gate.PLAIN377_SHA):
                        raise ValueError("Unexpected uncompressed 720p control")
                    entries.append(("wifi-bin/" + gate.PLAIN377_NAME, 0o644, control))
            elif kind == "av" and av_hd_hevc:
                entries.append(("wifi-bin/" + gate.HD_HEVC_NAME, 0o644, gate.hd_asset(hevc=True)))
            elif ((kind == "av" and av_hd) or
                  (kind == "swdecode" and (swdecode_early_asset or swdecode_local_url))):
                entries.append(("wifi-bin/" + gate.HD_ASSET_NAME, 0o644, gate.hd_asset()))
            elif (kind == "av" and av_local) or (kind == "frame" and frame_local):
                if frame_motion:
                    pins = runpy.run_path(str(tools / name / ("reorder.py" if frame_reorder else "motion.py")))["INPUTS"]
                    expected = {f"tb321fu-av27-{codec}-{digest[:16]}.mp4": (size, digest)
                                for codec, (size, digest, *_) in enumerate(pins, 264)}
                    clips = tool["fixtures"](motion=True, **({"reorder": True} if frame_reorder else {}))
                else:
                    clips = tool["fixtures"]()
                    expected = gate.av_fixtures()
                if not isinstance(clips, dict) or len(clips) != 2 or clips.keys() != expected.keys() or any(
                        not isinstance(data, bytes) or (len(data), sha_bytes(data)) != expected[key]
                        for key, data in clips.items()):
                    raise ValueError("Unexpected AVFoundation file fixtures")
                for key, data in sorted(clips.items()):
                    entries.append(("wifi-bin/" + key, 0o644, data))
            if binary != path / "bin" / name:
                raise ValueError(f"Unexpected output path for {name}")
            executables.append(binary)
            label = f"org.unixnu.tb321fu.{kind}27"
            job = {"Label": label, "RunAtLoad": True, "KeepAlive": False, "UserName": "mobile",
                   "ProgramArguments": [f"/usr/libexec/{name}", "--timed-probe"],
                   "ProcessType": "Background"}
            # Scope NativeMetal controls to this one diagnostic process.
            if kind == "gpu" and gpu_no_ubwc:
                job["EnvironmentVariables"] = {"NATIVE_METAL_DISABLE_UBWC": "1"}
            if (kind == "gpu" and gpu_no_vsc) or (kind == "draw" and draw_no_vsc):
                job["EnvironmentVariables"] = {"NATIVE_METAL_DISABLE_HW_VSC": "1"}
            if kind == "gpu" and gpu_submit != "default":
                key = {"inline": "NM_V2_INLINE_COMMIT_MAX_OPS", "gcd": "NM_V2_GCD_SUBMIT"}[gpu_submit]
                job["EnvironmentVariables"] = {key: "1"}
            (daemons / (label + ".plist")).write_bytes(plistlib.dumps(job))
        cache = path / "xpc/launchd.plist"
        info = runtime["merge_launchd_cache"](source, daemons, cache)
        if not info["original_entries_preserved"] or len(info["added_jobs"]) != len(executables):
            raise ValueError("Unexpected diagnostic launchd jobs")
        runtime["sign_launchd_cache"](cache, pagesize=4096)
        for binary in executables:
            body = binary.read_bytes()
            if binary.name == "tb321fu-av27":
                gate.check_av_sync271_worker(body, av_sync271, av_format305, av_reader329, av_player349,
                                             av_plain377, av_native389, av_error399)
            entries.append(("wifi-bin/" + binary.name, 0o755, body))
        for filename in (cache, cache.with_suffix(".plist.sig")):
            entries.append(("xpc/" + filename.name, 0o644, filename.read_bytes()))
    return info


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tag", default="gate2", help="Output image tag (default: gate2)")
    ap.add_argument("--live-only", action="store_true", help="Only build the live (non-data-reset) image")
    ap.add_argument("--live-telemetry", action="store_true",
                    help="Stage a timed loopback-only snapshot reader (75–95 seconds, tb-g2=2)")
    ap.add_argument("--video-probe", action="store_true",
                    help="Run one silent VideoToolbox trial after 35 seconds (requires --live-telemetry)")
    ap.add_argument("--vt-fixture", action="store_true",
                    help="Compare the two known first frames on Iris before the VT pixel copy")
    ap.add_argument("--vt-sequence", action="store_true",
                    help="Verify known Iris sequences during --av-probe --av-local without thumbnails")
    ap.add_argument("--async-video", action="store_true",
                    help="Use asynchronous submissions with a wait after each frame (requires --video-probe)")
    ap.add_argument("--video-software", action="store_true",
                    help="Compare requested software and default decoding of two small clips without forcing IOSurface")
    ap.add_argument("--video-attrs", action="store_true",
                    help="Classify public attributes rejected by --video-layout, without loosening its checks")
    ap.add_argument("--video-layout", action="store_true",
                    help="Observe the output pool after a matching first H.264 callback failure")
    ap.add_argument("--video-raster", action="store_true",
                    help="Read timed VideoToolbox copy counters with --video-pool-order")
    ap.add_argument("--video-pool-order", action="store_true",
                    help="Compare 720p first images with and without querying the VT output pool before decoding")
    ap.add_argument("--video-colors", action="store_true",
                    help="Use a fixed JPEG and two 720p IDRs for the public color checks")
    ap.add_argument("--video-negotiation", action="store_true",
                    help="Compare public VideoToolbox client properties in an exclusive muted 95s video probe")
    ap.add_argument("--perf-probe", action="store_true",
                    help="Run one short CPU check and one offscreen Metal check during a muted telemetry trial")
    ap.add_argument("--draw-probe", action="store_true",
                    help="Compile and draw a single offscreen triangle during a 95s muted telemetry trial")
    ap.add_argument("--draw-no-vsc", action="store_true",
                    help="Disable hardware visibility only for the single triangle process")
    ap.add_argument("--draw-offline", action="store_true",
                    help="Precompile the triangle's own shaders with the iOS Metal toolchain")
    ap.add_argument("--draw-triple", action="store_true",
                    help="Split the offline triangle check across three direct draws, including indexed draws")
    ap.add_argument("--cpu-qos", action="store_true",
                    help="Use a short paired CPU QoS comparison instead of the standard CPU workload")
    gpu_mode = ap.add_mutually_exclusive_group()
    gpu_mode.add_argument("--gpu-callback", action="store_true",
                    help="Compare a Metal completion handler with the default status poll (requires --perf-probe)")
    gpu_mode.add_argument("--gpu-copy", action="store_true",
                          help="Use a single 32 KiB shared buffer copy in the Metal probe")
    gpu_mode.add_argument("--gpu-supervise", action="store_true",
                          help="Observe exit status of one full Metal check as a same-user child")
    gpu_mode.add_argument("--gpu-no-ubwc", action="store_true",
                          help="Request uncompressed private textures for one full Metal check")
    gpu_mode.add_argument("--gpu-no-vsc", action="store_true",
                          help="Request no hardware visibility allocation for one full Metal check")
    ap.add_argument("--gpu-submit", choices=("default", "inline", "gcd"), default="default",
                    help="Request a NativeMetal scheduling mode for the GPU probe process alone")
    ap.add_argument("--metal-lab", choices=metal_lab.VARIANTS,
                    help="Use a verified isolated driver in 95s quiet/muted telemetry with default Metal settings")
    ap.add_argument("--app-probe", action="store_true",
                    help="Run local JavaScript and image checks plus passive Wi-Fi path observation")
    ap.add_argument("--app-suite", action="store_true",
                    help="Add local SQLite, text and PDF tests to a dedicated muted app probe")
    ap.add_argument("--app-phases", action="store_true",
                    help="Time the queue and framework calls separately in the muted app suite")
    ap.add_argument("--app-mtu", action="store_true",
                    help="Read back interface and device MTU in the timed app suite without modifying en0")
    ap.add_argument("--app-text-steps", action="store_true",
                    help="Record fixed text phases in the timed app suite starting at t=45")
    ap.add_argument("--app-text-profile", action="store_true",
                    help="Time five CoreText steps with the v16 suite, no PCM or HEIC extension (v19)")
    ap.add_argument("--app-image-eager", action="store_true",
                    help="Measure one immediate HEIC creation and compare the output with the initial pixel values")
    ap.add_argument("--app-apng", action="store_true",
                    help="Check fixed APNG frames and observe the volume read-only flag with the v16 power suite")
    ap.add_argument("--app-usage291", action="count", default=0,
                    help="Compare self CPU ticks and resource usage at the final v24 event (v25)")
    ap.add_argument("--app-usage320", action="count", default=0,
                    help="Read self CPU time before the first event baseline (v26, requires --app-usage291)")
    ap.add_argument("--app-irq-observe157", action="store_true",
                    help="Compute four anonymous joint CPU values at existing v23 power checks (v24)")
    ap.add_argument("--app-cpu-events", action="store_true",
                    help="Sample aggregate CPU event counters at the five --app-apng power observations")
    ap.add_argument("--app-jpeg420", action="store_true",
                    help="Check the fixed JPEG 4:2:0 image with the v16 power-state suite")
    ap.add_argument("--app-heic-rgb", action="store_true",
                    help="Use the RGB HEIC control with the fixed WebP and HEIC pair (v20)")
    ap.add_argument("--app-image-pair", action="store_true",
                    help="Check two fixed WebP and HEIC images inside the existing app suite deadline")
    ap.add_argument("--app-power-state", action="store_true",
                    help="Observe system thermal state and Low Power Mode after --app-early-repeat")
    ap.add_argument("--app-early-repeat", action="store_true",
                    help="Require a second app path observation at 55 seconds with --app-orientation")
    ap.add_argument("--app-orientation", action="store_true",
                    help="Check all eight in-memory ImageIO thumbnail orientations with --app-text-steps")
    ap.add_argument("--app-pcm", action="store_true",
                    help="Check numeric PCM conversion in memory only, without an audio endpoint")
    ap.add_argument("--app-rate", action="store_true",
                    help="Compare whole and split memory-only 44.1 to 48 kHz conversion with --app-pcm")
    ap.add_argument("--app-text-timing", action="store_true",
                    help="Time completed CoreText stages on the test thread with --app-rate")
    ap.add_argument("--app-planar", action="store_true",
                    help="Check in-memory packed 24-bit PCM and planar Float32 across blocks with --app-text-timing")
    ap.add_argument("--app-resume", action="store_true",
                    help="Check in-memory sample rate conversion across temporary input gaps with --app-planar")
    ap.add_argument("--sensor-stats", action="store_true",
                    help="Return 12 aggregate sensor counters and masks with timed snapshots, without readings")
    ap.add_argument("--load-stats", action="store_true",
                    help="Include CPU time and idle entry history with the muted 95s sensor capture")
    ap.add_argument("--kernel-time", action="store_true",
                    help="Include aggregate kernel task time in the 95s CPU history")
    ap.add_argument("--startup-stats", action="store_true",
                    help="Include aggregate paging, storage and launchd counters with kernel task time")
    ap.add_argument("--host-vm", action="store_true",
                    help="Read public aggregate memory and expired task counters in the 95s sampler")
    ap.add_argument("--host-sched", action="store_true",
                    help="Include processor set load and expired task wake counts with --host-vm")
    ap.add_argument("--governor-stats", action="store_true",
                    help="Include the governor window and idle read timing with --host-sched")
    ap.add_argument("--ddr-votes", action="store_true",
                    help="Include DDR vote counters in the governor history with --gpu-fences and --idle-pairs")
    ap.add_argument("--thermal-peaks", action="store_true",
                    help="Include the eight TSENS group maxima since startup with --governor-stats")
    ap.add_argument("--idle-pairs", action="store_true",
                    help="Count same-core, opposite idle anomalies in adjacent ticks with --idle-detail (IDL2)")
    ap.add_argument("--idle-detail", action="store_true",
                    help="Include the matching governor idle counters with --thermal-peaks")
    ap.add_argument("--bt-timing", action="store_true",
                    help="Include anonymous Bluetooth first-event times after the thermal runs archive")
    ap.add_argument("--gpu-fences", action="store_true",
                    help="Include one status for the existing GPU progress read with --bt-commit (FNS1)")
    ap.add_argument("--bt-commit", action="store_true",
                    help="Include the first accepted batch commit with --bt-accept (BTT3)")
    ap.add_argument("--bt-accept", action="store_true",
                    help="Include Bluetooth worker acceptance time with --bt-timing (BTT2)")
    ap.add_argument("--thermal-runs", action="store_true",
                    help="Count consecutive hot TSENS publications with --idle-detail")
    ap.add_argument("--cv-probe", action="store_true",
                    help="Check local pixel buffer and IOSurface round trips with synthetic images")
    ap.add_argument("--cv-transfer", action="store_true",
                    help="Check ordinary 720p pools and two in-memory VideoToolbox pixel transfers")
    ap.add_argument("--cv-surface", action="store_true",
                    help="Collect the CV tool's own allocation counters on a dedicated 95 s muted live boot")
    ap.add_argument("--av-probe", action="store_true",
                    help="Test silent, local AVFoundation decoding independently of the other probes")
    ap.add_argument("--av-local", action="store_true",
                    help="Use pinned, read-only media files for the AVFoundation comparison")
    ap.add_argument("--av-hd", action="store_true",
                    help="Read one silent movie with --av-probe --av-local (1080p H.264 by default)")
    ap.add_argument("--av-hd-hevc", action="store_true",
                    help="With --av-hd, use 1080p HEVC unless --av-main720, --av-reader329 or --av-player349 is set")
    ap.add_argument("--av-hevc-main-lab", action="store_true",
                    help="Use the lab kernel with --av-eligibility, --av-reader329 or --av-player349")
    ap.add_argument("--av-player349", action="count", default=0,
                    help="Observe paused 720p HEVC output with a muted AVPlayer (AV v24)")
    ap.add_argument("--av-reader329", action="count", default=0,
                    help="Observe decoded 720p HEVC pixels with AVAssetReader alone (AV v23)")
    ap.add_argument("--av-plain377", action="count", default=0,
                    help="With --av-reader329, also verify one fixed silent 720p 2vuy control (AV v25)")
    ap.add_argument("--av-native389", action="count", default=0,
                    help="With --av-plain377, read the original 2vuy sample before conversion (AV v26)")
    ap.add_argument("--av-error399", action="count", default=0,
                    help="With --av-native389, collect numeric Reader error chains (AV v27)")
    ap.add_argument("--av-format305", action="count", default=0,
                    help="With --av-sync271, count slot and direct notification pixel formats (AV v22)")
    ap.add_argument("--av-sync271", action="count", default=0,
                    help="With --av-record227 and --av-hevc-main-lab, sample direct-sync counters (AV v21)")
    ap.add_argument("--av-record227", action="store_true",
                    help="With --av-port227, use a session callback record for the same HEVC submission (AV v20)")
    ap.add_argument("--av-port227", action="store_true",
                    help="With --av-async215, route the output block through the callback port (AV v19)")
    ap.add_argument("--av-async215", action="store_true",
                    help="With --av-wait215, also allow asynchronous decoding (AV v18)")
    ap.add_argument("--av-wait215", action="store_true",
                    help="With --av-surface185, wait after a successful HEVC submission (AV v17)")
    ap.add_argument("--av-surface185", action="store_true",
                    help="With --av-main720, request an IOSurface for the same synchronous AV v16 check")
    ap.add_argument("--av-main720", action="store_true",
                    help="With --av-eligibility, select the fixed 720p HEVC Main IDR (AV v15)")
    ap.add_argument("--av-eligibility", action="store_true",
                    help="With --av-shared, observe HEVC hardware support and local asset and track eligibility")
    ap.add_argument("--av-shared", action="store_true",
                    help="With --av-handoff, observe pool sharing only on a single hardware no-image callback")
    ap.add_argument("--av-handoff", action="store_true",
                    help="Observe delivery and raster counters around one --av-idr sample")
    ap.add_argument("--av-idr", action="store_true",
                    help="Verify the first HEVC sample via VideoToolbox with --av-hd-hevc")
    ap.add_argument("--av-delivery", action="store_true",
                    help="Observe delivery counters for the single --av-hd-hevc reader")
    ap.add_argument("--swdecode-probe", action="store_true",
                    help="Check two fixed synthetic video sequences with a standalone CPU decoder")
    ap.add_argument("--swdecode-neon", action="store_true",
                    help="Use the isolated ARM NEON build of the standalone CPU decoder")
    ap.add_argument("--swdecode-local-url", action="store_true",
                    help="check the fixed 1080p AVC file URL and bytes without creating an AVURLAsset")
    ap.add_argument("--swdecode-early-asset", action="store_true",
                    help="construct one restricted local asset before the two embedded 1080p clips")
    ap.add_argument("--swdecode-cost", action="store_true",
                    help="Measure preparation and decode costs with --swdecode-early-asset")
    ap.add_argument("--swdecode-asset-pixels", action="store_true",
                    help="Check every RGB frame after the pinned AVC precheck with --swdecode-early-asset")
    ap.add_argument("--swdecode-pixel-qos", action="store_true",
                    help="Observe decoder thread QoS and CPU time with --swdecode-asset-pixels")
    ap.add_argument("--swdecode-pixel-user", action="store_true",
                    help="Request user-initiated QoS for the --swdecode-pixel-qos decode interval")
    ap.add_argument("--swdecode-sample420", action="store_true",
                    help="With --swdecode-pixel-prep, verify 420v CMSampleBuffers in place of RGBA frames")
    ap.add_argument("--swdecode-pixel-prep", action="store_true",
                    help="Record asset preparation on the first HEVC open with --swdecode-pixel-hevc")
    ap.add_argument("--swdecode-pixel-hevc", action="store_true",
                    help="Run HEVC then AVC with --swdecode-pixel-map --swdecode-pixel-user and the same asset precheck")
    ap.add_argument("--swdecode-pixel-map", action="store_true",
                    help="Sample the CPU after each verified RGB frame with --swdecode-pixel-qos")
    ap.add_argument("--swdecode-pixels", action="store_true",
                    help="Verify every decoded 1080p frame as RGBA with --swdecode-parts, without a movie precheck")
    ap.add_argument("--swdecode-spans", action="store_true",
                    help="Measure the first-frame color stages with --swdecode-color")
    ap.add_argument("--swdecode-color", action="store_true",
                    help="Verify both full-size first frames as RGBA with --swdecode-cores")
    ap.add_argument("--swdecode-cores", action="store_true",
                    help="Sample the decoding thread's logical CPU at six verified frames per clip with --swdecode-cost")
    ap.add_argument("--swdecode-parts", action="store_true",
                    help="Observe two phases during the first H.264 software send with --swdecode-footprint")
    ap.add_argument("--swdecode-hevc-first", action="store_true",
                    help="Decode the pinned HEVC clip before AVC with normal NEON dispatch")
    ap.add_argument("--swdecode-base-dispatch", action="store_true",
                    help="Restrict FFmpeg runtime dispatch to ARMv8 in the footprint control")
    ap.add_argument("--swdecode-footprint", action="store_true",
                    help="Observe this process's own footprint at the first AVC buffer request")
    ap.add_argument("--swdecode-alloc", action="store_true",
                    help="Observe the first 1080p AVC buffer request and send result (needs --swdecode-progress)")
    ap.add_argument("--swdecode-progress", action="store_true",
                    help="Report 1080p decoder progress over its single loopback connection")
    ap.add_argument("--swdecode-hd", action="store_true",
                    help="Check 30 frames per 1080p sequence and record verified frame times")
    ap.add_argument("--frame-probe", action="store_true",
                    help="Check decoded CPU frames through offscreen Metal in one isolated 95s muted job")
    ap.add_argument("--frame-progress", action="store_true",
                    help="Stream bounded startup and rendering checkpoints for --frame-probe")
    ap.add_argument("--frame-deferred", action="store_true",
                    help="Release both decoders before Metal setup (requires --frame-probe --frame-progress)")
    ap.add_argument("--frame-compact", action="store_true",
                    help="Convert decoded pictures by row and record own footprint (requires --frame-deferred)")
    ap.add_argument("--frame-all", action="store_true",
                    help="Render and read back all 60 reference frames (requires --frame-compact)")
    ap.add_argument("--frame-profile", action="store_true",
                    help="Time CPU preparation, submission, completion and verification with --frame-all")
    ap.add_argument("--frame-pair", action="store_true",
                    help="Compare copied and direct readback of identical frames with --frame-profile")
    ap.add_argument("--frame-poll", action="store_true",
                    help="Compare fixed and adaptive status polling with direct readback and no prefetch")
    ap.add_argument("--frame-notify", action="store_true",
                    help="Compare adaptive polling and bounded Metal completion notifications")
    ap.add_argument("--frame-color-pair", action="store_true",
                    help="Compare the original and NEON color loops for the same decoded frames")
    ap.add_argument("--frame-neon-pair", action="store_true",
                    help="Compare 32-bit and 16-bit NEON color conversion on identical 640x360 frames")
    ap.add_argument("--frame-full-res", action="store_true",
                    help="Compare polling and completion with original-size 1280x720 RGBA")
    ap.add_argument("--frame-stripes", action="store_true",
                    help="Reuse a 1280x180 Metal target for four stripes per 720p image")
    ap.add_argument("--frame-single", action="store_true",
                    help="Only render each striped 720p image once with completion notification")
    ap.add_argument("--frame-local", action="store_true",
                    help="Read the two pinned silent MP4 files via AVAssetReader with --frame-single")
    ap.add_argument("--frame-paced", action="store_true",
                    help="Pace the single 720p pass over the two silent MP4 files with --frame-local")
    ap.add_argument("--frame-deadlines", action="store_true",
                    help="Check individual frame deadlines with --frame-paced")
    ap.add_argument("--frame-motion", action="store_true",
                    help="Use the two pinned motion MP4s with --frame-deadlines")
    ap.add_argument("--frame-rows180", action="store_true",
                    help="Compare four 180-row commands per frame with --frame-motion")
    ap.add_argument("--frame-early-asset", action="store_true",
                    help="construct a restricted asset after the first verified local MP4 read")
    ap.add_argument("--frame-first-step", action="store_true",
                    help="record bounded progress for the first H.264 picture after verified file reads")
    ap.add_argument("--frame-verified-read", action="store_true",
                    help="Require two verified MP4 reads and post-playback AVAssetReader validation (v30)")
    ap.add_argument("--frame-asset-parts", action="store_true",
                    help="Split asset loading and reader startup timing over the v28 path (v29)")
    ap.add_argument("--frame-three-stripes", action="store_true",
                    help="Use three 240-row bands over the complete v27 shared-buffer path (v28)")
    ap.add_argument("--frame-linear-upload", action="store_true",
                    help="Write each RGBA stripe into a separate shared input buffer (v27)")
    ap.add_argument("--frame-linear-target", action="store_true",
                    help="Draw the reordered clips into a shared, linear Metal target without blitting (v26)")
    ap.add_argument("--frame-reorder", action="store_true",
                    help="Check both pinned B-picture clips in display order with one final drain (v25)")
    ap.add_argument("--frame-reader-wake", action="store_true",
                    help="Wake the reader loop on completion and split both local reads into eight spans (v24)")
    ap.add_argument("--frame-lead", action="store_true",
                    help="Use up to 12 ms for HEVC preroll with --frame-rows180")
    ap.add_argument("--frame-row-pair", action="store_true",
                    help="Compare one-row and two-row YUV conversion in the single 720p pass")
    ap.add_argument("--frame-yuv-gpu", action="store_true",
                    help="Use GPU color conversion on the original decoded samples with --frame-single")
    ap.add_argument("--frame-nv12-prefetch", action="store_true",
                    help="Restore the next NV12 stripe during pending GPU work with --frame-yuv-gpu")
    ap.add_argument("--autoreset", type=int, default=180, help="Live image autoreset seconds (default: 180; 0=disable)")
    ap.add_argument("--initdata-autoreset", type=int, default=120, help="Initdata autoreset seconds (default: 120)")
    ap.add_argument("--no-wifi", action="store_true", help="Disable the Wi-Fi driver")
    ap.add_argument("--no-bluetooth", action="store_true", help="Disable the Bluetooth driver")
    ap.add_argument("--no-iris", action="store_true", help="Disable Iris33 VPU and VT")
    mode_grp = ap.add_mutually_exclusive_group()
    mode_grp.add_argument("--quiet", action="store_true",
                          help="Silent profile: ADSP, battery and audio workers disabled (default)")
    mode_grp.add_argument("--muted", action="store_true",
                          help="Keep ADSP, sensors and battery, never start the audio worker (audio=0)")
    mode_grp.add_argument("--full", action="store_true",
                          help="Full-system profile: stage LPASS firmware and enable adsp=2 battery=1 audio=1")
    ap.add_argument("--extra-arg", action="append", default=[],
                    help="Extra kernel boot-arg. Ordinary live defaults to tb-fb=3, tb-fb=1 selects CPU conversion")
    args = ap.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.tag):
        ap.error("Use only letters, digits, underscore and hyphen in --tag")
    if args.autoreset < 0 or args.initdata_autoreset <= 0:
        ap.error("Invalid autoreset deadline")
    if args.live_telemetry and (not args.live_only or args.autoreset not in range(75, 96, 5)
                                or "tb-g2=2" not in args.extra_arg):
        ap.error("--live-telemetry requires --live-only --autoreset 75..95 in 5 s steps and --extra-arg=tb-g2=2")
    if args.video_probe and (not args.live_telemetry or args.no_iris):
        ap.error("--video-probe requires --live-telemetry and Iris")
    if args.video_colors and args.video_negotiation:
        ap.error("--video-colors cannot run with --video-negotiation")
    if args.video_raster and not args.video_pool_order:
        ap.error("--video-raster requires --video-pool-order")
    if args.video_pool_order and (args.video_negotiation or args.video_colors):
        ap.error("--video-pool-order cannot run with --video-negotiation or --video-colors")
    if args.video_attrs and not args.video_layout:
        ap.error("--video-attrs requires --video-layout")
    if args.video_layout and (args.video_negotiation or args.video_colors or args.video_pool_order or args.video_raster):
        ap.error("--video-layout conflicts with other video comparisons")
    if (args.video_negotiation or args.video_colors or args.video_pool_order or args.video_layout) and (
            not args.video_probe or not args.muted or args.autoreset != 95 or
            args.async_video or args.video_software or args.vt_fixture or args.vt_sequence or
            args.perf_probe or args.app_probe or args.cv_probe or args.av_probe or
            args.draw_probe or args.swdecode_probe or args.frame_probe or
            any(a.partition('=')[0] in ('vt-direct', 'tb-vf') for a in args.extra_arg)):
        name = ("--video-layout" if args.video_layout else "--video-pool-order" if args.video_pool_order else
                "--video-colors" if args.video_colors else "--video-negotiation")
        ap.error(name + " requires only 95s --muted --live-telemetry --video-probe with default VT routing")
    if args.av_plain377 and (args.av_plain377 != 1 or not args.av_reader329):
        ap.error("Specify --av-plain377 exactly once with --av-reader329")
    args.av_plain377 = bool(args.av_plain377)
    if args.av_native389 and (args.av_native389 != 1 or not args.av_plain377):
        ap.error("Specify --av-native389 exactly once with --av-plain377")
    args.av_native389 = bool(args.av_native389)
    if args.av_error399 and (args.av_error399 != 1 or not args.av_native389):
        ap.error("Specify --av-error399 exactly once with --av-native389")
    args.av_error399 = bool(args.av_error399)
    if args.av_reader329 or args.av_player349:
        mode = "--av-player349" if args.av_player349 else "--av-reader329"
        wanted = ("--av-probe", "--av-local", "--av-hd", "--av-hd-hevc", "--av-hevc-main-lab", mode)
        if args.av_plain377:
            wanted += ("--av-plain377",)
        if args.av_native389:
            wanted += ("--av-native389",)
        if args.av_error399:
            wanted += ("--av-error399",)
        if (args.av_reader329 + args.av_player349 != 1 or
                sorted(a for a in sys.argv[1:] if a.startswith("--av-")) != sorted(wanted)):
            ap.error("Specify exactly once each of " + " ".join(wanted) + " and no other AV switches")
    args.av_reader329 = bool(args.av_reader329)
    args.av_player349 = bool(args.av_player349)
    if (args.av_hevc_main_lab and (not (args.av_eligibility or args.av_reader329 or args.av_player349) or
            any(a.partition('=')[0] in gate.HEVC_MAIN_EXCLUDE for a in args.extra_arg))):
        ap.error("--av-hevc-main-lab requires eligibility, decoded reader or paused player and unmodified Iris settings")
    if args.av_sync271 and (args.av_sync271 != 1 or sys.argv[1:].count("--av-sync271") != 1 or
                            not args.av_record227 or not args.av_hevc_main_lab):
        ap.error("Specify --av-sync271 exactly once with --av-record227 and --av-hevc-main-lab")
    args.av_sync271 = bool(args.av_sync271)
    if args.av_format305 and (args.av_format305 != 1 or sys.argv[1:].count("--av-format305") != 1
                              or not args.av_sync271):
        ap.error("Specify --av-format305 exactly once with --av-sync271")
    args.av_format305 = bool(args.av_format305)
    if args.av_record227 and not args.av_port227:
        ap.error("--av-record227 requires --av-port227")
    if args.av_port227 and not args.av_async215:
        ap.error("--av-port227 requires --av-async215")
    if args.av_async215 and not args.av_wait215:
        ap.error("--av-async215 requires --av-wait215")
    if args.av_wait215 and not args.av_surface185:
        ap.error("--av-wait215 requires --av-surface185")
    if args.av_surface185 and not args.av_main720:
        ap.error("--av-surface185 requires --av-main720")
    if args.av_main720 and not args.av_eligibility:
        ap.error("--av-main720 requires --av-eligibility")
    if args.av_eligibility and not args.av_shared:
        ap.error("--av-eligibility requires --av-shared")
    if args.av_shared and not args.av_handoff:
        ap.error("--av-shared requires --av-handoff")
    if args.av_handoff and not args.av_idr:
        ap.error("--av-handoff requires --av-idr")
    if args.av_idr and (not args.av_hd_hevc or args.av_delivery):
        ap.error("--av-idr requires --av-hd-hevc and excludes --av-delivery")
    if args.av_delivery and not args.av_hd_hevc:
        ap.error("--av-delivery requires --av-hd-hevc")
    if args.av_hd_hevc and not args.av_hd:
        ap.error("--av-hd-hevc requires --av-hd")
    if args.av_hd and (not args.av_local or not args.av_probe or not args.muted or not args.live_only or
                       not args.live_telemetry or args.autoreset != 95 or args.full or args.no_iris or
                       args.vt_fixture or args.vt_sequence or args.video_probe or args.app_probe or
                       args.perf_probe or args.cv_probe or args.draw_probe or args.swdecode_probe or
                       args.frame_probe or any(a.partition('=')[0] in ('tb-vf', 'vt-direct') for a in args.extra_arg)):
        ap.error("--av-hd requires only 95s --muted --live-only --live-telemetry --av-probe --av-local with Iris")
    if args.av_local and not args.av_probe:
        ap.error("--av-local requires --av-probe")
    if args.vt_sequence and (not args.av_local or not args.muted or args.vt_fixture or
                             any(a.partition('=')[0] == 'vt-direct' for a in args.extra_arg)):
        ap.error("--vt-sequence requires --muted --av-probe --av-local and controls vt-direct itself")
    if args.swdecode_sample420 and not args.swdecode_pixel_prep:
        ap.error("--swdecode-sample420 requires --swdecode-pixel-prep")
    if args.swdecode_pixel_prep and not args.swdecode_pixel_hevc:
        ap.error("--swdecode-pixel-prep requires --swdecode-pixel-hevc")
    if args.swdecode_pixel_hevc and (not args.swdecode_pixel_map or not args.swdecode_pixel_user or
                                     args.swdecode_hevc_first):
        ap.error("--swdecode-pixel-hevc requires --swdecode-pixel-map and --swdecode-pixel-user "
                 "without --swdecode-hevc-first")
    if args.swdecode_pixel_map and not args.swdecode_pixel_qos:
        ap.error("--swdecode-pixel-map requires --swdecode-pixel-qos")
    if args.swdecode_pixel_user and not args.swdecode_pixel_qos:
        ap.error("--swdecode-pixel-user requires --swdecode-pixel-qos")
    if args.swdecode_pixel_qos and not args.swdecode_asset_pixels:
        ap.error("--swdecode-pixel-qos requires --swdecode-asset-pixels")
    if args.swdecode_asset_pixels and (not args.swdecode_early_asset or args.swdecode_pixels or args.swdecode_cost):
        ap.error("--swdecode-asset-pixels requires --swdecode-early-asset without --swdecode-pixels or --swdecode-cost")
    if args.swdecode_pixels and (not args.swdecode_parts or args.swdecode_early_asset or args.swdecode_local_url):
        ap.error("--swdecode-pixels requires --swdecode-parts without --swdecode-early-asset or --swdecode-local-url")
    if args.swdecode_spans and not args.swdecode_color:
        ap.error("--swdecode-spans requires --swdecode-color")
    if args.swdecode_color and not args.swdecode_cores:
        ap.error("--swdecode-color requires --swdecode-cores")
    if args.swdecode_cores and not args.swdecode_cost:
        ap.error("--swdecode-cores requires --swdecode-cost")
    if args.swdecode_cost and not args.swdecode_early_asset:
        ap.error("--swdecode-cost requires --swdecode-early-asset")
    if args.swdecode_local_url and (not args.swdecode_parts or args.swdecode_early_asset):
        ap.error("--swdecode-local-url requires --swdecode-parts and excludes --swdecode-early-asset")
    if args.swdecode_early_asset and not args.swdecode_parts:
        ap.error("--swdecode-early-asset requires --swdecode-parts")
    if args.swdecode_parts and (not args.swdecode_footprint or args.swdecode_hevc_first or args.swdecode_base_dispatch):
        ap.error("--swdecode-parts requires --swdecode-footprint with the standard AVC-first NEON selection")
    if args.swdecode_hevc_first and (not args.swdecode_footprint or args.swdecode_base_dispatch):
        ap.error("--swdecode-hevc-first requires --swdecode-footprint without --swdecode-base-dispatch")
    if args.swdecode_base_dispatch and not args.swdecode_footprint:
        ap.error("--swdecode-base-dispatch requires --swdecode-footprint")
    if args.swdecode_footprint and not args.swdecode_alloc:
        ap.error("--swdecode-footprint requires --swdecode-alloc")
    if args.swdecode_alloc and not args.swdecode_progress:
        ap.error("--swdecode-alloc requires --swdecode-progress")
    if args.swdecode_progress and not args.swdecode_hd:
        ap.error("--swdecode-progress requires --swdecode-hd")
    if args.swdecode_hd and (not args.swdecode_probe or not args.swdecode_neon or
                             not args.muted or not args.live_only or args.frame_probe):
        ap.error("--swdecode-hd requires --swdecode-probe --swdecode-neon --muted --live-only in isolation")
    if args.swdecode_neon and not args.swdecode_probe:
        ap.error("--swdecode-neon requires --swdecode-probe")
    if args.frame_progress and not args.frame_probe:
        ap.error("--frame-progress requires --frame-probe")
    if args.frame_deferred and not args.frame_progress:
        ap.error("--frame-deferred requires --frame-progress")
    if args.frame_compact and not args.frame_deferred:
        ap.error("--frame-compact requires --frame-deferred")
    if args.frame_all and not args.frame_compact:
        ap.error("--frame-all requires --frame-compact")
    if args.frame_profile and (not args.frame_all or not args.muted):
        ap.error("--frame-profile requires --muted and --frame-all")
    if args.frame_pair and not args.frame_profile:
        ap.error("--frame-pair requires --frame-profile")
    if args.frame_poll and not args.frame_pair:
        ap.error("--frame-poll requires --frame-pair")
    if args.frame_notify and not args.frame_poll:
        ap.error("--frame-notify requires --frame-poll")
    if args.frame_color_pair and not args.frame_notify:
        ap.error("--frame-color-pair requires --frame-notify")
    if args.frame_neon_pair and (not args.frame_notify or args.frame_color_pair or args.frame_full_res
                                or args.frame_stripes or args.frame_single):
        ap.error("--frame-neon-pair requires --frame-notify without another color or full-size comparison")
    if args.frame_full_res and (not args.frame_notify or args.frame_color_pair):
        ap.error("--frame-full-res requires --frame-notify without --frame-color-pair")
    if args.frame_stripes and not args.frame_full_res:
        ap.error("--frame-stripes requires --frame-full-res")
    if args.frame_single and not args.frame_stripes:
        ap.error("--frame-single requires --frame-stripes")
    if args.frame_local and (not args.frame_single or args.frame_row_pair or args.frame_yuv_gpu
                             or args.frame_nv12_prefetch or args.frame_neon_pair or args.frame_color_pair):
        ap.error("--frame-local requires --frame-single alone with CPU color conversion")
    if args.frame_paced and not args.frame_local:
        ap.error("--frame-paced requires --frame-local")
    if args.frame_deadlines and not args.frame_paced:
        ap.error("--frame-deadlines requires --frame-paced")
    if args.frame_motion and not args.frame_deadlines:
        ap.error("--frame-motion requires --frame-deadlines")
    if args.frame_rows180 and not args.frame_motion:
        ap.error("--frame-rows180 requires --frame-motion")
    if args.frame_early_asset and not args.frame_first_step:
        ap.error("--frame-early-asset requires --frame-first-step")
    if args.frame_first_step and not args.frame_verified_read:
        ap.error("--frame-first-step requires --frame-verified-read")
    if args.frame_verified_read and not args.frame_asset_parts:
        ap.error("--frame-verified-read requires --frame-asset-parts")
    if args.frame_asset_parts and not args.frame_three_stripes:
        ap.error("--frame-asset-parts requires --frame-three-stripes")
    if args.frame_three_stripes and not args.frame_linear_upload:
        ap.error("--frame-three-stripes requires --frame-linear-upload")
    if args.frame_linear_upload and not args.frame_linear_target:
        ap.error("--frame-linear-upload requires --frame-linear-target")
    if args.frame_linear_target and not args.frame_reorder:
        ap.error("--frame-linear-target requires --frame-reorder")
    if args.frame_reorder and not args.frame_reader_wake:
        ap.error("--frame-reorder requires --frame-reader-wake")
    if args.frame_reader_wake and not args.frame_lead:
        ap.error("--frame-reader-wake requires --frame-lead")
    if args.frame_lead and not args.frame_rows180:
        ap.error("--frame-lead requires --frame-rows180")
    if args.frame_row_pair and (not args.frame_single or args.frame_color_pair or args.frame_neon_pair):
        ap.error("--frame-row-pair requires --frame-single without another color comparison")
    if args.frame_yuv_gpu and (not args.frame_single or args.frame_row_pair):
        ap.error("--frame-yuv-gpu requires --frame-single without --frame-row-pair")
    if args.frame_nv12_prefetch and not args.frame_yuv_gpu:
        ap.error("--frame-nv12-prefetch requires --frame-yuv-gpu")
    if args.frame_probe and (not args.live_telemetry or args.full or args.autoreset != 95 or
                             args.metal_lab != "small" or args.swdecode_probe or args.av_probe or
                             args.app_probe or args.cv_probe or args.perf_probe or args.draw_probe or
                             args.video_probe):
        ap.error("--frame-probe requires 95s silent telemetry, --metal-lab=small and no other probe")
    if args.swdecode_probe and (not args.live_telemetry or args.full or args.autoreset != 95 or
                                args.av_probe or args.app_probe or args.cv_probe or args.perf_probe or
                                args.draw_probe or args.video_probe):
        ap.error("--swdecode-probe requires quiet/muted 95s telemetry and no other probe")
    if args.av_probe and (not args.live_telemetry or args.no_iris or args.full or
                          args.autoreset != 95 or args.video_probe or args.perf_probe or
                          args.app_probe or args.cv_probe):
        ap.error("--av-probe requires quiet/muted 95s telemetry, Iris and no other probe")
    if args.async_video and not args.video_probe:
        ap.error("--async-video requires --video-probe")
    if args.video_software and (not args.video_probe or args.async_video or args.full or args.autoreset != 95):
        ap.error("--video-software requires quiet/muted 95s synchronous --video-probe")
    if args.vt_fixture and (not args.video_probe or not args.muted or args.autoreset != 95
                            or args.async_video or args.video_software
                            or any(a.partition('=')[0] == 'vt-direct' for a in args.extra_arg)):
        ap.error("--vt-fixture requires synchronous 95s --muted --video-probe and controls vt-direct itself")
    if (args.draw_no_vsc or args.draw_offline) and not args.draw_probe:
        ap.error("--draw-no-vsc and --draw-offline require --draw-probe")
    if args.draw_triple and (not args.draw_offline or args.draw_no_vsc):
        ap.error("--draw-triple requires --draw-offline and the driver's normal visibility policy")
    if args.draw_probe and (not args.live_telemetry or args.full or args.autoreset != 95 or
                            args.av_probe or args.app_probe or args.cv_probe or args.perf_probe or args.video_probe):
        ap.error("--draw-probe requires quiet/muted 95s telemetry and no other probe")
    if args.perf_probe and (not args.live_telemetry or args.full or args.video_probe or args.autoreset < 90):
        ap.error("--perf-probe requires quiet/muted 90..95s telemetry without a video probe")
    if args.gpu_callback and not args.perf_probe:
        ap.error("--gpu-callback requires --perf-probe")
    if args.cpu_qos and not args.perf_probe:
        ap.error("--cpu-qos requires --perf-probe")
    if (args.gpu_supervise or args.gpu_no_ubwc or args.gpu_no_vsc) and args.gpu_submit != "default":
        ap.error("Supervised, UBWC and VSC checks require the default GPU submission mode")
    if (args.gpu_copy or args.gpu_supervise or args.gpu_no_ubwc or args.gpu_no_vsc or
            args.gpu_submit != "default") and not args.perf_probe:
        ap.error("GPU workload and submission options require --perf-probe")
    if args.app_probe and (not args.live_telemetry or args.full or args.video_probe or
                           args.perf_probe or args.autoreset < 90):
        ap.error("--app-probe requires quiet/muted 90..95s telemetry without video or performance probes")
    if args.app_suite and (not args.app_probe or not args.muted or args.autoreset != 95 or args.cv_probe
                           or args.av_probe or args.draw_probe or args.swdecode_probe or args.frame_probe):
        ap.error("--app-suite requires --app-probe alone, --muted and --autoreset 95")
    if args.sensor_stats and (not args.live_telemetry or not args.muted or args.autoreset != 95):
        ap.error("--sensor-stats requires --live-telemetry with --muted and --autoreset 95")
    if args.load_stats and not args.sensor_stats:
        ap.error("--load-stats requires --sensor-stats")
    if args.kernel_time and not args.load_stats:
        ap.error("--kernel-time requires --load-stats")
    if args.startup_stats and not args.kernel_time:
        ap.error("--startup-stats requires --kernel-time")
    if args.host_vm and not args.startup_stats:
        ap.error("--host-vm requires --startup-stats")
    if args.host_sched and not args.host_vm:
        ap.error("--host-sched requires --host-vm")
    if args.ddr_votes and not (args.gpu_fences and args.idle_pairs):
        ap.error("--ddr-votes requires --gpu-fences and --idle-pairs")
    if args.governor_stats and not args.host_sched:
        ap.error("--governor-stats requires --host-sched")
    if args.thermal_peaks and not args.governor_stats:
        ap.error("--thermal-peaks requires --governor-stats")
    if args.idle_pairs and not args.idle_detail:
        ap.error("--idle-pairs requires --idle-detail")
    if args.idle_detail and not args.thermal_peaks:
        ap.error("--idle-detail requires --thermal-peaks")
    if args.bt_timing and not args.thermal_runs:
        ap.error("--bt-timing requires --thermal-runs")
    if args.gpu_fences and not args.bt_commit:
        ap.error("--gpu-fences requires --bt-commit")
    if args.bt_commit and not args.bt_accept:
        ap.error("--bt-commit requires --bt-accept")
    if args.bt_accept and not args.bt_timing:
        ap.error("--bt-accept requires --bt-timing")
    if args.thermal_runs and not args.idle_detail:
        ap.error("--thermal-runs requires --idle-detail")
    if args.app_phases and not args.app_suite:
        ap.error("--app-phases requires --app-suite")
    if args.app_mtu and not args.app_phases:
        ap.error("--app-mtu requires --app-phases")
    if args.app_text_steps and not args.app_mtu:
        ap.error("--app-text-steps requires --app-mtu")
    if args.app_usage291 and (not args.app_irq_observe157 or args.app_usage291 != 1 or
                              sys.argv[1:].count("--app-usage291") != 1):
        ap.error("Specify --app-usage291 exactly once with --app-irq-observe157")
    if args.app_usage320 and (not args.app_usage291 or args.app_usage320 != 1 or
                              sys.argv[1:].count("--app-usage320") != 1):
        ap.error("Specify --app-usage320 exactly once with --app-usage291")
    if args.app_irq_observe157 and (not args.app_cpu_events or sys.argv[1:].count("--app-irq-observe157") != 1):
        ap.error("Specify --app-irq-observe157 exactly once with --app-cpu-events")
    if args.app_cpu_events and not args.app_apng:
        ap.error("--app-cpu-events requires --app-apng")
    if args.app_apng and args.app_jpeg420:
        ap.error("--app-apng and --app-jpeg420 are mutually exclusive")
    if (args.app_apng or args.app_jpeg420) and (not args.app_power_state or args.app_image_pair or
                                               args.app_image_eager or args.app_heic_rgb or args.app_text_profile):
        name = "--app-apng" if args.app_apng else "--app-jpeg420"
        ap.error(f"{name} requires the original --app-power-state suite without image or text extensions")
    if args.app_heic_rgb and (not args.app_image_pair or args.app_image_eager or args.app_text_profile):
        ap.error("--app-heic-rgb requires --app-image-pair without --app-image-eager or --app-text-profile")
    if args.app_text_profile and (not args.app_power_state or args.app_image_pair or args.app_image_eager):
        ap.error("--app-text-profile requires --app-power-state without --app-image-pair or --app-image-eager")
    if args.app_image_eager and not args.app_image_pair:
        ap.error("--app-image-eager requires --app-image-pair")
    if args.app_image_pair and not args.app_power_state:
        ap.error("--app-image-pair requires --app-power-state")
    if args.app_power_state and not args.app_early_repeat:
        ap.error("--app-power-state requires --app-early-repeat")
    if args.app_early_repeat and not args.app_orientation:
        ap.error("--app-early-repeat requires --app-orientation")
    if args.app_orientation and (not args.app_text_steps or args.app_pcm or args.app_rate or
                                 args.app_text_timing or args.app_planar or args.app_resume):
        ap.error("--app-orientation requires --app-text-steps without PCM or text timing")
    if args.app_pcm and not args.app_text_steps:
        ap.error("--app-pcm requires --app-text-steps")
    if args.app_rate and not args.app_pcm:
        ap.error("--app-rate requires --app-pcm")
    if args.app_text_timing and not args.app_rate:
        ap.error("--app-text-timing requires --app-rate")
    if args.app_planar and not args.app_text_timing:
        ap.error("--app-planar requires --app-text-timing")
    if args.app_resume and not args.app_planar:
        ap.error("--app-resume requires --app-planar")
    if args.cv_probe and (not args.live_telemetry or args.full or args.video_probe or
                          args.perf_probe or args.autoreset < 90):
        ap.error("--cv-probe requires quiet/muted 90..95s telemetry without video or performance probes")
    if args.cv_transfer and (not args.cv_probe or not args.muted or args.autoreset != 95 or
                             args.cv_surface or args.app_probe or args.av_probe or args.draw_probe or
                             args.swdecode_probe or args.frame_probe):
        ap.error("--cv-transfer requires --cv-probe alone with --muted and --autoreset 95")
    if args.cv_surface and (not args.cv_probe or not args.muted or args.autoreset != 95 or
                            args.app_probe or args.av_probe or args.draw_probe or args.swdecode_probe or
                            args.frame_probe):
        ap.error("--cv-surface requires --cv-probe alone with --muted and --autoreset 95")
    try:
        gate.validate_extra(args.extra_arg, allow_audio=args.full)
    except ValueError as exc:
        ap.error(str(exc))

    metal_bundle = NMV2_BUNDLE
    if args.metal_lab:
        if (not args.live_telemetry or args.full or args.autoreset != 95 or args.gpu_supervise or
                args.gpu_no_ubwc or args.gpu_no_vsc or args.gpu_submit != "default" or
                args.gpu_copy or args.gpu_callback or args.cpu_qos or args.draw_no_vsc):
            ap.error("--metal-lab requires quiet/muted 95s telemetry and default Metal settings")
        metal_bundle = metal_lab.verify(metal_lab.CACHE / metal_lab.revision(args.metal_lab), args.metal_lab)
    required = [
        FD_PATH,
        KERNEL_PATH,
        APPLE_TRUST,
        VROOT_POLICIES,
        DATA_SEED,
        metal_bundle / "NativeAdrenoMetal",
        RUNTIME / "appsync/report.json",
        RUNTIME / "apple-auth-compat/report.json",
        RUNTIME / "wallpaper",
        RUNTIME / "wallpaper-floating",
        RUNTIME / "wifi/wifi-bin/unixnu-wpa_supplicant",
        RUNTIME / "bluetooth/report.json",
        RUNTIME / "xpc/launchd.plist",
        RUNTIME / "xpc/launchd.plist.sig",
        MU_BASECORE / "BaseTools/Source/C/bin/TianoCompress",
    ]
    for req in required:
        if not req.exists():
            raise SystemExit(f"Missing required iPadOS 27 Gate-2 input: {req}")
    if args.full or args.muted:
        for fw_name in ("lpass/adsp.mbn", "lpass/adsp_dtb.mbn"):
            if not (LPASS_FW_STAGE / fw_name).is_file():
                raise SystemExit(f"Missing required LPASS firmware for --full/--muted: {LPASS_FW_STAGE / fw_name}")

    with pack_lock(WORK):
        build_images(args, metal_bundle)


def build_images(args, metal_bundle: Path) -> None:
    # Hard guard: verify DATA_SEED APFS volume UUID matches tb321fu_ipados27_defconfig
    from unixnu import runtime as ux_runtime
    seed_sha256 = sha_file(DATA_SEED)
    vroot_sha256 = sha_file(VROOT_POLICIES)
    seed_uuid = ux_runtime.seed_uuid(WORK / "tree", DATA_SEED)
    defcfg_txt = (DEVICE / "configs/tb321fu_ipados27_defconfig").read_text()
    m_uuid = re.search(r'^CONFIG_XNU_OWNER_DATA_VOLUME_UUID="([^"]+)"', defcfg_txt, re.M)
    if not m_uuid or m_uuid.group(1).upper() != seed_uuid.upper():
        raise SystemExit(
            f"Data seed UUID mismatch: {DATA_SEED.name} has {seed_uuid}, "
            f"defconfig has {m_uuid.group(1) if m_uuid else None!r}"
        )
    kernel_bytes = KERNEL_PATH.read_bytes()
    verified_kernel_sha256 = sha_bytes(kernel_bytes)
    if (gate.HEVC_MAIN_MARKER in kernel_bytes) != args.av_hevc_main_lab:
        raise SystemExit("Match TB321FU_IPADOS27_HEVC_MAIN_LAB and --av-hevc-main-lab")
    if kernel_bytes.count(gate.VT_SYNC271_KERNEL) != int(args.av_sync271 or args.av_reader329 or args.av_player349):
        raise SystemExit("Match TB321FU_IPADOS27_VT_SYNC271 and --av-sync271")
    if not gate.check_av_format305_kernel(kernel_bytes, args.av_format305 or args.av_reader329 or args.av_player349):
        raise SystemExit("Match TB321FU_IPADOS27_VT_FORMAT305 and --av-format305")
    if args.sensor_stats and b"S,tb321fu_sensorcounts27\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: sensorcounts27 unavailable")
    if args.load_stats and (b"S,tb321fu_loadhistory27\0" not in kernel_bytes or b"early27\0" not in kernel_bytes):
        raise SystemExit("Rebuild kernel first: loadhistory27 or early27 unavailable")
    if args.kernel_time and b"tb-kt\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: kernel task counter unavailable")
    if args.startup_stats and b"tb-su\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: boot counters unavailable")
    if args.governor_stats and b"tb-go\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: governor window timing unavailable")
    if args.ddr_votes and b"TBG2GOV2\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: DDR vote history unavailable")
    if args.thermal_peaks and b"tb-tp\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: TSENS peak history unavailable")
    if args.idle_detail and b"tb-gi\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: idle detail history unavailable")
    if args.idle_pairs and b"TBG2IDL2\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: adjacent idle history unavailable")
    if args.bt_timing and b"tb-bm\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: Bluetooth timing history unavailable")
    if args.bt_accept and b"TBG2BTT2\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: Bluetooth queue history unavailable")
    if args.gpu_fences and (b"tb-fn\0" not in kernel_bytes or b"TBG2FNS1\0" not in kernel_bytes):
        raise SystemExit("Rebuild kernel first: GPU progress history unavailable")
    if args.bt_commit and b"TBG2BTT3\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: Bluetooth batch history unavailable")
    if args.thermal_runs and b"tb-th\0" not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: thermal runs history unavailable")
    if args.cv_surface != (b"S,tb321fu_cvself26\0" in kernel_bytes):
        raise SystemExit("The CV self-observation kernel and --cv-surface must be used together")
    if args.vt_fixture and b"S,tb321fu_vtfixture27\0" not in kernel_bytes:
        raise SystemExit("Rebuild the lab kernel with TB321FU_IPADOS27_VT_FIXTURE=1")
    if args.vt_sequence and b"S,tb321fu_vtsequence27\0" not in kernel_bytes:
        raise SystemExit("Rebuild the lab kernel with TB321FU_IPADOS27_VT_FIXTURE=sequence")
    if gate.SILENT_KERNEL not in kernel_bytes:
        raise SystemExit("Rebuild kernel first: missing iPadOS 27 Gate 2 audio shutdown marker")
    if seed_uuid.upper().encode("ascii") not in kernel_bytes:
        raise SystemExit(
            f"Stale kernel.macho: Data seed UUID {seed_uuid} not found in {KERNEL_PATH}! "
            f"Delete stale kern_exec.o and rebuild kernel."
        )
    print(f"[OK] Data seed UUID verified in defconfig AND kernel.macho: {seed_uuid}")

    scratch = WORK / f"{args.tag}-pack"
    scratch.mkdir(parents=True, exist_ok=True)

    # 1. Assemble NGPUADD2 gpuaddon.bin for iPadOS 27 (4 KiB)
    build_id = resolve_pack_build_id()
    entries: list[tuple[str, int, bytes]] = []
    system_executables: dict[str, str] = {}

    entries.append(("etc/tb321fu-build-id", 0o644, (build_id + "\n").encode("utf-8")))
    if args.metal_lab:
        # The bundle may have been regenerated while this process waited.
        metal_lab.verify(metal_bundle.parent, args.metal_lab)
        metal_sha256 = json.loads((metal_bundle.parent / "bundle-receipt.json").read_bytes())["signed_executable_sha256"]
    else:
        metal_sha256 = sha_file(metal_bundle / "NativeAdrenoMetal")
    add_dir_entries(entries, "addons/NativeAdrenoMetal.bundle", metal_bundle)
    entries.append(("addons/NativeAdrenoMetal.publish", 0o644, b"1\n"))

    # Wallpapers (PNG replacement for missing HEIC HW decode on wallpaper layers)
    add_dir_entries(entries, "wallpaper", RUNTIME / "wallpaper")
    add_dir_entries(entries, "wallpaper-floating", RUNTIME / "wallpaper-floating")

    # AppSync + BacklightMode.m (required for iPadOS KTZ8866 brightness slider with vmm-present=1)
    appsync_rep = json.loads((RUNTIME / "appsync/report.json").read_text())
    for prefix, rel_dir in appsync_rep["directories"].items():
        add_dir_entries(entries, prefix, RUNTIME / "appsync" / rel_dir)
    system_executables.update(appsync_rep.get("system_executables", {}))

    # AppleAuthStore (iOS/iPadOS Apple ID / iCloud / APNs compat)
    auth_rep = json.loads((RUNTIME / "apple-auth-compat/report.json").read_text())
    for prefix, rel_dir in auth_rep["directories"].items():
        add_dir_entries(entries, prefix, RUNTIME / "apple-auth-compat" / rel_dir)

    # Wi-Fi 7 WCN7850 userspace + firmware
    add_dir_entries(entries, "wifi-bin", RUNTIME / "wifi/wifi-bin")
    add_dir_entries(entries, "etc/wifi", RUNTIME / "wifi/etc/wifi")
    add_dir_entries(entries, "daemons", RUNTIME / "wifi/daemons")
    if WIFI_FW_STAGE.is_dir():
        add_dir_entries(entries, "firmware", WIFI_FW_STAGE)

    # Bluetooth WCN7850 ios27 userland + firmware
    add_dir_entries(entries, "bluetooth-bin", RUNTIME / "bluetooth/bin")
    add_dir_entries(entries, "bluetooth-lib", RUNTIME / "bluetooth/lib")
    if BT_FW_STAGE.is_dir():
        add_dir_entries(entries, "firmware", BT_FW_STAGE)

    # Iris33 VPU firmware
    if IRIS_FW_STAGE.is_dir():
        add_dir_entries(entries, "firmware", IRIS_FW_STAGE)

    # LPASS / ADSP + SEE sensor firmware (independent of speaker startup)
    if args.full or args.muted:
        add_dir_entries(entries, "firmware", LPASS_FW_STAGE)

    # Merged & detached-signed 24A446 launchd.plist
    timed_tools = None
    if args.live_telemetry:
        if b"snapshot27" not in kernel_bytes:
            raise SystemExit("Rebuild kernel first: snapshot27 unavailable")
        timed_tools = stage_live_tools(entries, scratch, video=args.video_probe,
                                       video_negotiation=args.video_negotiation,
                                       **({"video_colors": True} if args.video_colors else {}),
                                       **({"video_pool_order": True} if args.video_pool_order else {}),
                                       **({"video_raster": True} if args.video_raster else {}),
                                       **({"video_layout": True} if args.video_layout else {}),
                                       **({"video_attrs": True} if args.video_attrs else {}),
                                       perf=args.perf_probe, app=args.app_probe,
                                       async_video=args.async_video, video_software=args.video_software, cv=args.cv_probe,
                                       gpu_callback=args.gpu_callback, gpu_copy=args.gpu_copy,
                                       gpu_submit=args.gpu_submit, gpu_supervise=args.gpu_supervise,
                                       cpu_qos=args.cpu_qos, av=args.av_probe, gpu_no_ubwc=args.gpu_no_ubwc,
                                       gpu_no_vsc=args.gpu_no_vsc, draw=args.draw_probe,
                                       draw_no_vsc=args.draw_no_vsc, draw_offline=args.draw_offline,
                                       swdecode=args.swdecode_probe, av_local=args.av_local,
                                       swdecode_neon=args.swdecode_neon, draw_triple=args.draw_triple,
                                       frame=args.frame_probe, frame_progress=args.frame_progress,
                                       frame_deferred=args.frame_deferred, vt_sequence=args.vt_sequence,
                                       frame_compact=args.frame_compact, frame_all=args.frame_all,
                                       cv_surface=args.cv_surface, frame_profile=args.frame_profile,
                                       **({"swdecode_hd": True} if args.swdecode_hd else {}),
                                       **({"swdecode_progress": True} if args.swdecode_progress else {}),
                                       **({"swdecode_alloc": True} if args.swdecode_alloc else {}),
                                       **({"swdecode_footprint": True} if args.swdecode_footprint else {}),
                                       **({"swdecode_base_dispatch": True} if args.swdecode_base_dispatch else {}),
                                       **({"swdecode_hevc_first": True} if args.swdecode_hevc_first else {}),
                                       **({"swdecode_parts": True} if args.swdecode_parts else {}),
                                       **({"av_hd_hevc": True} if args.av_hd_hevc else {}),
                                       **({"av_delivery": True} if args.av_delivery else {}),
                                       **({"av_idr": True} if args.av_idr else {}),
                                       **({"av_handoff": True} if args.av_handoff else {}),
                                       **({"av_shared": True} if args.av_shared else {}),
                                       **({"av_eligibility": True} if args.av_eligibility else {}),
                                       **({"av_main720": True} if args.av_main720 else {}),
                                       **({"av_surface185": True} if args.av_surface185 else {}),
                                       **({"av_wait215": True} if args.av_wait215 else {}),
                                       **({"av_async215": True} if args.av_async215 else {}),
                                       **({"av_port227": True} if args.av_port227 else {}),
                                       **({"av_record227": True} if args.av_record227 else {}),
                                       **({"av_sync271": True, "av_hevc_main_lab": args.av_hevc_main_lab}
                                          if args.av_sync271 else {}),
                                       **({"av_format305": True} if args.av_format305 else {}),
                                       **({"av_reader329": True, "av_hevc_main_lab": args.av_hevc_main_lab}
                                          if args.av_reader329 else {}),
                                       **({"av_plain377": True} if args.av_plain377 else {}),
                                       **({"av_native389": True} if args.av_native389 else {}),
                                       **({"av_error399": True} if args.av_error399 else {}),
                                       **({"av_player349": True, "av_hevc_main_lab": args.av_hevc_main_lab}
                                          if args.av_player349 else {}),
                                       **({"av_hd": True} if args.av_hd else {}),
                                       **({"swdecode_local_url": True} if args.swdecode_local_url else {}),
                                       **({"swdecode_early_asset": True} if args.swdecode_early_asset else {}),
                                       **({"swdecode_cost": True} if args.swdecode_cost else {}),
                                       **({"swdecode_cores": True} if args.swdecode_cores else {}),
                                       **({"swdecode_color": True} if args.swdecode_color else {}),
                                       **({"swdecode_spans": True} if args.swdecode_spans else {}),
                                       **({"swdecode_pixels": True} if args.swdecode_pixels else {}),
                                       **({"swdecode_asset_pixels": True} if args.swdecode_asset_pixels else {}),
                                       **({"swdecode_pixel_qos": True} if args.swdecode_pixel_qos else {}),
                                       **({"swdecode_pixel_user": True} if args.swdecode_pixel_user else {}),
                                       **({"swdecode_pixel_prep": True} if args.swdecode_pixel_prep else {}),
                                       **({"swdecode_sample420": True} if args.swdecode_sample420 else {}),
                                       **({"swdecode_pixel_hevc": True} if args.swdecode_pixel_hevc else {}),
                                       **({"swdecode_pixel_map": True} if args.swdecode_pixel_map else {}),
                                       **({"cv_transfer": True} if args.cv_transfer else {}),
                                       frame_pair=args.frame_pair, app_suite=args.app_suite,
                                       sensor_stats=args.sensor_stats, load_stats=args.load_stats,
                                       app_phases=args.app_phases, frame_poll=args.frame_poll,
                                       app_mtu=args.app_mtu, frame_notify=args.frame_notify,
                                       frame_color_pair=args.frame_color_pair,
                                       frame_neon_pair=args.frame_neon_pair,
                                       frame_full_res=args.frame_full_res,
                                       frame_stripes=args.frame_stripes,
                                       frame_single=args.frame_single,
                                       frame_local=args.frame_local,
                                       **({"frame_paced": True} if args.frame_paced else {}),
                                       **({"frame_deadlines": True} if args.frame_deadlines else {}),
                                       **({"frame_lead": True} if args.frame_lead else {}),
                                       **({"frame_reader_wake": True} if args.frame_reader_wake else {}),
                                       **({"frame_reorder": True} if args.frame_reorder else {}),
                                       **({"frame_three_stripes": True} if args.frame_three_stripes else {}),
                                       **({"frame_asset_parts": True} if args.frame_asset_parts else {}),
                                       **({"frame_verified_read": True} if args.frame_verified_read else {}),
                                       **({"frame_first_step": True} if args.frame_first_step else {}),
                                       **({"frame_early_asset": True} if args.frame_early_asset else {}),
                                       **({"frame_linear_upload": True} if args.frame_linear_upload else {}),
                                       **({"frame_linear_target": True} if args.frame_linear_target else {}),
                                       **({"frame_rows180": True} if args.frame_rows180 else {}),
                                       **({"frame_motion": True} if args.frame_motion else {}),
                                       frame_row_pair=args.frame_row_pair,
                                       frame_yuv_gpu=args.frame_yuv_gpu,
                                       frame_nv12_prefetch=args.frame_nv12_prefetch,
                                       app_text_steps=args.app_text_steps, startup_stats=args.startup_stats,
                                       app_pcm=args.app_pcm, app_rate=args.app_rate, host_vm=args.host_vm,
                                       app_text_timing=args.app_text_timing,
                                       **({"app_planar": True} if args.app_planar else {}),
                                       **({"app_resume": True} if args.app_resume else {}),
                                       **({"app_orientation": True} if args.app_orientation else {}),
                                       **({"app_early_repeat": True} if args.app_early_repeat else {}),
                                       **({"app_power_state": True} if args.app_power_state else {}),
                                       **({"app_image_pair": True} if args.app_image_pair else {}),
                                       **({"app_jpeg420": True} if args.app_jpeg420 else {}),
                                       **({"app_apng": True} if args.app_apng else {}),
                                       **({"app_cpu_events": True} if args.app_cpu_events else {}),
                                       **({"app_irq_observe157": True} if args.app_irq_observe157 else {}),
                                       **({"app_usage291": True} if args.app_usage291 else {}),
                                       **({"app_usage320": True} if args.app_usage320 else {}),
                                       **({"app_heic_rgb": True} if args.app_heic_rgb else {}),
                                       **({"app_image_eager": True} if args.app_image_eager else {}),
                                       **({"app_text_profile": True} if args.app_text_profile else {}),
                                       host_sched=args.host_sched, governor_stats=args.governor_stats,
                                       thermal_peaks=args.thermal_peaks, idle_detail=args.idle_detail,
                                       **({"idle_pairs": True} if args.idle_pairs else {}),
                                       **({"ddr_votes": True} if args.ddr_votes else {}),
                                       thermal_runs=args.thermal_runs, bt_timing=args.bt_timing,
                                       **({"bt_accept": True} if args.bt_accept else {}),
                                       **({"bt_commit": True} if args.bt_commit else {}),
                                       **({"gpu_fences": True} if args.gpu_fences else {}))
    else:
        entries.append(("xpc/launchd.plist", 0o644, (RUNTIME / "xpc/launchd.plist").read_bytes()))
        entries.append(("xpc/launchd.plist.sig", 0o644, (RUNTIME / "xpc/launchd.plist.sig").read_bytes()))

    addon_path = scratch / "gpuaddon.bin"
    write_ngpuadd2(addon_path, entries)
    addon_info = verify_and_collect_cdhashes(addon_path, system_executables, metal_sha256)
    cdhashes = addon_info["addon_cdhashes"]
    print(f"[OK] NGPUADD2 {addon_path.name}: {len(addon_info['addon_files'])} files, "
          f"{addon_info['addon_bytes']} bytes, {len(cdhashes)} CDHashes")

    # 2. Build owner-trust-24A446.bundle
    owner_trust = scratch / "owner-trust-24A446.bundle"
    trust_info, trust_sha256 = build_owner_trust(APPLE_TRUST, owner_trust, cdhashes)
    print(f"[OK] TrustCache {owner_trust.name}: {trust_info['final_modules']} modules (+{len(trust_info['appended_cdhashes'])} owner CDHashes)")

    # 3. Build BootShim + read FD
    shim = build_bootshim(scratch)
    fd = FD_PATH.read_bytes()
    if len(fd) != FD_SIZE:
        raise SystemExit(f"Unexpected FD size: 0x{len(fd):x}")

    features = gate.feature_args(
        wifi=not args.no_wifi,
        bluetooth=not args.no_bluetooth,
        iris=not args.no_iris,
        adsp=2 if args.full or args.muted else 0,
        battery=1 if args.full or args.muted else 0,
        audio=1 if args.full else 0,
    )
    common_extra = features + args.extra_arg
    if args.av_hevc_main_lab:
        common_extra.append("tb-hc143=1")
    if args.sensor_stats:
        common_extra.append("tb-sn=1")
    if args.load_stats:
        common_extra.append("tb-ld=1")
    if args.kernel_time:
        common_extra.append("tb-kt=1")
    if args.startup_stats:
        common_extra.append("tb-su=1")
    if args.governor_stats:
        common_extra.append("tb-go=2" if args.ddr_votes else "tb-go=1")
    if args.thermal_peaks:
        common_extra.append("tb-tp=1")
    if args.idle_detail:
        common_extra.append("tb-gi=2" if args.idle_pairs else "tb-gi=1")
    if args.thermal_runs:
        common_extra.append("tb-th=1")
    if args.bt_timing:
        common_extra.append("tb-bm=3" if args.bt_commit else "tb-bm=2" if args.bt_accept else "tb-bm=1")
    if args.gpu_fences:
        common_extra.append("tb-fn=1")
    if args.cv_surface:
        common_extra.append("tb-sf=1")
    if args.vt_fixture:
        common_extra.extend(("vt-direct=2", "tb-vf=1"))
    if args.vt_sequence:
        common_extra.extend(("vt-direct=2", "tb-vf=2"))
    if timed_tools:
        common_extra.append("tb-live=1")

    expected_sha256 = {
        "kernel.macho": verified_kernel_sha256,
        "kernel.macho.gpuaddon": addon_info["addon_sha256"],
        "kernel.macho.trustcache": trust_sha256,
        "kernel.macho.vroot": vroot_sha256,
        "scratch-data.img": seed_sha256,
    }
    variants = {}
    if not args.live_only:
        init_img = OUT_DIR / f"tb321fu_ipados27_{args.tag}_initdata.img"
        variants["initdata"] = build_variant(
            "initdata",
            [f"autoreset={args.initdata_autoreset}", "data-reset=1", *common_extra],
            addon_path,
            owner_trust,
            shim,
            fd,
            init_img,
            scratch,
            features,
            expected_sha256,
            allow_audio=args.full or args.muted,
        )
        print(
            f"[OK] Packed {init_img.name}: {variants['initdata']['image_bytes']} bytes "
            f"({variants['initdata']['image_mib']} MiB), args={variants['initdata']['kernel_args_len']}B, "
            f"SHA256={variants['initdata']['image_sha256']}"
        )

    live_img = OUT_DIR / f"tb321fu_ipados27_{args.tag}_live.img"
    live_args = [f"autoreset={args.autoreset}", *gate.live_extras(common_extra)]
    variants["live"] = build_variant(
        "live",
        live_args,
        addon_path,
        owner_trust,
        shim,
        fd,
        live_img,
        scratch,
        features,
        expected_sha256,
        allow_audio=args.full or args.muted,
    )
    print(
        f"[OK] Packed {live_img.name}: {variants['live']['image_bytes']} bytes "
        f"({variants['live']['image_mib']} MiB), args={variants['live']['kernel_args_len']}B, "
        f"SHA256={variants['live']['image_sha256']}"
    )

    report = {
        "tag": args.tag,
        "build_id": build_id,
        "os": "ipados-27.0.1-24A446",
        "partition": "dynamic GPT 'ipados' (dual-boot sda17 or tri-boot sda18, 32..150 GiB)",
        "kernel_sha256": verified_kernel_sha256,
        "audio_workers_disabled": not args.full,
        "muted_adsp": args.muted,
        "features": features,
        "vroot_policies_sha256": vroot_sha256,
        "data_seed": str(DATA_SEED),
        "data_seed_sha256": seed_sha256,
        "fd_sha256": sha_bytes(fd),
        **addon_info,
        "timed_tools": timed_tools,
        "early_telemetry": bool(args.live_telemetry and b"early27\0" in kernel_bytes),
        "async_video": args.async_video,
        "video_software": args.video_software,
        **({"video_negotiation": True} if args.video_negotiation else {}),
        **({"video_colors": True} if args.video_colors else {}),
        **({"video_pool_order": True} if args.video_pool_order else {}),
        **({"video_raster": True} if args.video_raster else {}),
        **({"video_layout": True} if args.video_layout else {}),
        **({"video_attrs": True} if args.video_attrs else {}),
        "vt_fixture": args.vt_fixture,
        "cv_surface": args.cv_surface,
        **({"cv_transfer": True} if args.cv_transfer else {}),
        "vt_sequence": args.vt_sequence,
        "gpu_callback": args.gpu_callback,
        "gpu_copy": args.gpu_copy,
        "gpu_submit": args.gpu_submit,
        "gpu_supervise": args.gpu_supervise,
        "gpu_no_ubwc": args.gpu_no_ubwc,
        "gpu_no_vsc": args.gpu_no_vsc,
        "metal_lab": args.metal_lab,
        "cpu_qos": args.cpu_qos,
        "av_probe": args.av_probe,
        "av_local": args.av_local,
        "av_marker_stats": args.av_local and not args.av_hd,
        **({"av_hd_hevc": True} if args.av_hd_hevc else {}),
        **({"av_delivery": True} if args.av_delivery else {}),
        **({"av_idr": True} if args.av_idr else {}),
        **({"av_handoff": True} if args.av_handoff else {}),
        **({"av_shared": True} if args.av_shared else {}),
        **({"av_eligibility": True} if args.av_eligibility else {}),
        **({"av_main720": True} if args.av_main720 else {}),
        **({"av_surface185": True} if args.av_surface185 else {}),
        **({"av_wait215": True} if args.av_wait215 else {}),
        **({"av_async215": True} if args.av_async215 else {}),
        **({"av_port227": True} if args.av_port227 else {}),
        **({"av_record227": True} if args.av_record227 else {}),
        **({"av_sync271": True} if args.av_sync271 else {}),
        **({"av_format305": True} if args.av_format305 else {}),
        **({"av_reader329": True} if args.av_reader329 else {}),
        **({"av_plain377": True} if args.av_plain377 else {}),
        **({"av_native389": True} if args.av_native389 else {}),
        **({"av_error399": True} if args.av_error399 else {}),
        **({"av_player349": True} if args.av_player349 else {}),
        **({"av_hd": True} if args.av_hd else {}),
        **({"av_hevc_main_lab": True} if args.av_hevc_main_lab else {}),
        "draw_probe": args.draw_probe,
        "draw_no_vsc": args.draw_no_vsc,
        "draw_offline": args.draw_offline,
        "draw_triple": args.draw_triple,
        "swdecode_probe": args.swdecode_probe,
        "swdecode_neon": args.swdecode_neon,
        **({"swdecode_progress": True} if args.swdecode_progress else {}),
        **({"swdecode_alloc": True} if args.swdecode_alloc else {}),
        **({"swdecode_footprint": True} if args.swdecode_footprint else {}),
        **({"swdecode_base_dispatch": True} if args.swdecode_base_dispatch else {}),
        **({"swdecode_hevc_first": True} if args.swdecode_hevc_first else {}),
        **({"swdecode_parts": True} if args.swdecode_parts else {}),
        **({"swdecode_local_url": True} if args.swdecode_local_url else {}),
        **({"swdecode_early_asset": True} if args.swdecode_early_asset else {}),
        **({"swdecode_cost": True} if args.swdecode_cost else {}),
        **({"swdecode_cores": True} if args.swdecode_cores else {}),
        **({"swdecode_color": True} if args.swdecode_color else {}),
        **({"swdecode_spans": True} if args.swdecode_spans else {}),
        **({"swdecode_pixels": True} if args.swdecode_pixels else {}),
        **({"swdecode_asset_pixels": True} if args.swdecode_asset_pixels else {}),
        **({"swdecode_pixel_qos": True} if args.swdecode_pixel_qos else {}),
        **({"swdecode_pixel_user": True} if args.swdecode_pixel_user else {}),
        **({"swdecode_pixel_prep": True} if args.swdecode_pixel_prep else {}),
        **({"swdecode_sample420": True} if args.swdecode_sample420 else {}),
        **({"swdecode_pixel_hevc": True} if args.swdecode_pixel_hevc else {}),
        **({"swdecode_pixel_map": True} if args.swdecode_pixel_map else {}),
        **({"swdecode_hd": True} if args.swdecode_hd else {}),
        "frame_probe": args.frame_probe,
        "frame_progress": args.frame_progress,
        "frame_deferred": args.frame_deferred,
        "frame_compact": args.frame_compact,
        "frame_all": args.frame_all,
        "frame_profile": args.frame_profile,
        "frame_pair": args.frame_pair,
        "frame_poll": args.frame_poll,
        "frame_notify": args.frame_notify,
        "frame_color_pair": args.frame_color_pair,
        "frame_neon_pair": args.frame_neon_pair,
        "frame_full_res": args.frame_full_res,
        "frame_stripes": args.frame_stripes,
        "frame_single": args.frame_single,
        **({"frame_local": True} if args.frame_local else {}),
        **({"frame_paced": True} if args.frame_paced else {}),
        **({"frame_deadlines": True} if args.frame_deadlines else {}),
        **({"frame_motion": True} if args.frame_motion else {}),
        **({"frame_rows180": True} if args.frame_rows180 else {}),
        **({"frame_lead": True} if args.frame_lead else {}),
        **({"frame_reader_wake": True} if args.frame_reader_wake else {}),
        **({"frame_reorder": True} if args.frame_reorder else {}),
        **({"frame_three_stripes": True} if args.frame_three_stripes else {}),
        **({"frame_asset_parts": True} if args.frame_asset_parts else {}),
        **({"frame_verified_read": True} if args.frame_verified_read else {}),
        **({"frame_first_step": True} if args.frame_first_step else {}),
        **({"frame_early_asset": True} if args.frame_early_asset else {}),
        **({"frame_linear_upload": True} if args.frame_linear_upload else {}),
        **({"frame_linear_target": True} if args.frame_linear_target else {}),
        "frame_row_pair": args.frame_row_pair,
        **({"frame_paired_pack": True} if args.frame_single and not args.frame_row_pair else {}),
        **({"frame_yuv_gpu": True} if args.frame_yuv_gpu else {}),
        **({"frame_nv12_prefetch": True} if args.frame_nv12_prefetch else {}),
        "app_media": args.app_probe,
        "app_suite": args.app_suite,
        "sensor_stats": args.sensor_stats,
        "app_phases": args.app_phases,
        "app_mtu": args.app_mtu,
        "app_text_steps": args.app_text_steps,
        "app_pcm": args.app_pcm,
        "app_rate": args.app_rate,
        **({"app_text_timing": True} if args.app_text_timing else {}),
        **({"app_planar": True} if args.app_planar else {}),
        **({"app_resume": True} if args.app_resume else {}),
        **({"app_orientation": True} if args.app_orientation else {}),
        **({"app_early_repeat": True} if args.app_early_repeat else {}),
        **({"app_power_state": True} if args.app_power_state else {}),
        **({"app_image_pair": True} if args.app_image_pair else {}),
        **({"app_jpeg420": True} if args.app_jpeg420 else {}),
        **({"app_apng": True} if args.app_apng else {}),
        **({"app_cpu_events": True} if args.app_cpu_events else {}),
        **({"app_irq_observe157": True} if args.app_irq_observe157 else {}),
        **({"app_usage291": True} if args.app_usage291 else {}),
        **({"app_usage320": True} if args.app_usage320 else {}),
        **({"app_heic_rgb": True} if args.app_heic_rgb else {}),
        **({"app_image_eager": True} if args.app_image_eager else {}),
        **({"app_text_profile": True} if args.app_text_profile else {}),
        "load_stats": args.load_stats,
        "kernel_time": args.kernel_time,
        "startup_stats": args.startup_stats,
        "host_vm": args.host_vm,
        "host_sched": args.host_sched,
        **({"host_sched_on_tick": True} if args.host_sched else {}),
        **({"governor_stats": True} if args.governor_stats else {}),
        **({"ddr_votes": True} if args.ddr_votes else {}),
        **({"thermal_peaks": True} if args.thermal_peaks else {}),
        **({"idle_detail": True} if args.idle_detail else {}),
        **({"idle_pairs": True} if args.idle_pairs else {}),
        **({"thermal_runs": True} if args.thermal_runs else {}),
        **({"bt_timing": True} if args.bt_timing else {}),
        **({"bt_accept": True} if args.bt_accept else {}),
        **({"bt_commit": True} if args.bt_commit else {}),
        **({"gpu_fences": True} if args.gpu_fences else {}),
        "owner_trust_sha256": trust_sha256,
        "trust_info": trust_info,
        "variants": variants,
    }
    report_path = OUT_DIR / f"tb321fu_ipados27_{args.tag}_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"[OK] Report written to {report_path}")


if __name__ == "__main__":
    main()
