#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Rebuild UniXNUAppSync.dylib in TB321FU's iPadOS 27 runtime cache with Tb321fuBacklightMode.m."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve()
DEVICE = HERE.parents[1]
CORE = (DEVICE.parent / "refs/UniXNU" if (DEVICE.parent / "refs/UniXNU/unixnu").is_file() else DEVICE.parent / "refs-ipados27/UniXNU")
APPSYNC_SRC = CORE / "scripts/appsync"
TB_BACKLIGHT_M = DEVICE / "scripts/appsync/Tb321fuBacklightMode.m"
DEFAULT_OUTPUT = DEVICE / ".cache/ipados27-runtime/appsync"
DYLIB_INSTALL_NAME = "/usr/lib/UniXNUAppSync.dylib"
DYLIB_REL = "lib/UniXNUAppSync.dylib"


def run(*args: object, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(a) for a in args],
        check=True,
        capture_output=capture,
        text=capture,
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def codesign_details(path: Path) -> dict[str, str]:
    stderr = run("codesign", "-d", "--verbose=4", path, capture=True).stderr
    out: dict[str, str] = {}
    for key, label in (("cdhash", "CDHash"), ("identifier", "Identifier"), ("pagesize", "Page size")):
        m = re.search(rf"^{label}=(.+)$", stderr, re.M)
        if not m:
            raise ValueError(f"Missing {label} in codesign output for {path}")
        out[key] = m.group(1).strip()
    return out


def rebuild_dylib(output: Path, pagesize: int = 4096) -> dict[str, str]:
    if pagesize not in (4096, 16384):
        raise ValueError(f"pagesize must be 4096 or 16384, got {pagesize}")
    report_path = output / "report.json"
    if not report_path.is_file():
        raise FileNotFoundError(f"Existing AppSync staging report missing: {report_path}")
    for src in (APPSYNC_SRC / "AppSync.m", APPSYNC_SRC / "Signing.m", TB_BACKLIGHT_M):
        if not src.is_file():
            raise FileNotFoundError(f"Missing AppSync source file: {src}")

    report = json.loads(report_path.read_text(encoding="utf-8"))
    files = report.get("files")
    if not isinstance(files, dict) or DYLIB_REL not in files:
        raise ValueError(f"Malformed AppSync report.json: missing {DYLIB_REL}")

    # Verify all non-dylib staged files remain intact before updating the dylib.
    for rel, meta in files.items():
        if rel == DYLIB_REL:
            continue
        staged = output / rel
        if not staged.is_file() or sha256_file(staged) != meta.get("sha256"):
            raise ValueError(f"Staged AppSync file mismatch for {rel}")

    sdk = run("xcrun", "--sdk", "iphoneos", "--show-sdk-path", capture=True).stdout.strip()
    flags = [
        "-target", "arm64e-apple-ios27.0",
        "-isysroot", sdk,
        "-fobjc-arc",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-framework", "Foundation",
    ]
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tb321fu-appsync-", dir=output) as td:
        tmp_dylib = Path(td) / "UniXNUAppSync.dylib"
        run(
            "xcrun", "clang", *flags, "-dynamiclib",
            APPSYNC_SRC / "AppSync.m",
            APPSYNC_SRC / "Signing.m",
            TB_BACKLIGHT_M,
            "-install_name", DYLIB_INSTALL_NAME,
            "-Wl,-reexport_framework,Foundation",
            "-Wl,-compatibility_version,3000",
            "-Wl,-current_version,5027.0.69",
            "-o", tmp_dylib,
        )
        run(
            "codesign", "--force", "--sign", "-",
            "--pagesize", str(pagesize),
            "--digest-algorithm", "sha256",
            "--identifier", "org.unixnu.appsync",
            tmp_dylib,
        )
        run("codesign", "--verify", "--strict", tmp_dylib)
        info = codesign_details(tmp_dylib)
        if info["pagesize"] != str(pagesize) or info["identifier"] != "org.unixnu.appsync":
            raise ValueError(f"Unexpected codesign metadata: {info}")
        digest = sha256_file(tmp_dylib)

        dst_dylib = output / DYLIB_REL
        dst_dylib.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp_dylib), str(dst_dylib))

        files[DYLIB_REL] = {
            "cdhash": info["cdhash"],
            "identifier": info["identifier"],
            "sha256": digest,
        }
        tmp_report = Path(td) / "report.json"
        tmp_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        shutil.move(str(tmp_report), str(report_path))

    return files[DYLIB_REL]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Staged appsync directory")
    ap.add_argument("--pagesize", type=int, choices=(4096, 16384), default=4096)
    args = ap.parse_args()
    meta = rebuild_dylib(args.output.resolve(), pagesize=args.pagesize)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
