#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build isolated, pinned NativeMetal controls for the timed iPadOS 27 lab."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REVISION = "60018118a0ca668852f2dfb896ca17b0f2a80468"
MESA = "85fda3b36405bcaea8bffc64aa4f2651dc90770d"
DEVICE = Path(__file__).resolve().parents[1]
ROOT = (DEVICE.parent / "refs" if (DEVICE.parent / "refs/NativeMetal").is_dir() else DEVICE.parent / "refs-ipados27")
SOURCE = ROOT / "NativeMetal"
BUILDER = ROOT / "UniXNU/scripts/build-native-metal-plugin.py"
CACHE = DEVICE / ".cache/nm-ios27-lab"
PATCH = DEVICE / "package/native-metal25/skip-empty-vsc.patch"
PATCHES = {"nodraw": PATCH, "small": PATCH.with_name("skip-small-vsc.patch")}
PREDICATES = {"nodraw": "has_draw_op", "small": "may_need_a750_vsc"}
VARIANTS = ("reference", *PATCHES)


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def revision(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown NativeMetal control")
    return REVISION if variant == "reference" else f"{REVISION}+{variant}.{digest(PATCHES[variant])[:16]}"


def verify(folder, variant):
    bundle = folder / "NativeAdrenoMetal.bundle"
    report = json.loads((folder / "bundle-receipt.json").read_bytes())
    expected = dict(target="ios27", page_size=4096, build_mode="release", driver_rev=revision(variant),
                    mesa_compiler_commit=MESA, air_cache_entries=0,
                    signed_executable_sha256=digest(bundle / "NativeAdrenoMetal"))
    if any(report.get(key) != val for key, val in expected.items()):
        raise ValueError("Unexpected NativeMetal build receipt")
    subprocess.run(["codesign", "--verify", "--strict", bundle], check=True)
    return bundle


def build(variant):
    rev = revision(variant)
    CACHE.mkdir(exist_ok=True, parents=True)
    dst = CACHE / rev
    if dst.exists():
        return verify(dst, variant)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    with tempfile.TemporaryDirectory(dir=CACHE, prefix="lab-") as tmp:
        stage = Path(tmp)
        src, out = stage / "source", stage / "built"
        src.mkdir()
        out.mkdir()
        archive = subprocess.check_output(["git", "-C", SOURCE, "archive", "--format=tar", REVISION])
        subprocess.run(["tar", "-x", "-C", src, "-f", "-"], input=archive, check=True)
        if variant in PATCHES:
            # The temporary export is beneath the board checkout. Prevent
            # Git from finding the outer .git and silently skipping paths.
            isolated = dict(env, GIT_CEILING_DIRECTORIES=str(stage.resolve()))
            for key in ("GIT_WORK_TREE", "GIT_DIR", "GIT_INDEX_FILE"):
                isolated.pop(key, None)
            subprocess.run(["git", "apply", "--whitespace=error", PATCHES[variant]],
                           cwd=src, env=isolated, check=True)
            method = PREDICATES[variant]
            if f"taken_plan.{method}()" not in (src / "rust/native-metal-v2-ffi/src/lib.rs").read_text() or \
               f"pub fn {method}(" not in (src / "rust/metal-plan/src/batch_builder.rs").read_text():
                raise ValueError("Expected the two VSC patch hunks in the temporary source")
        (src / ".driver-rev").write_text(rev + "\n")
        subprocess.run([sys.executable, BUILDER, "--source", src, "--target", "ios27",
                        "--no-seed-cache", "--pagesize", "4096", "--work", stage / "work",
                        "--out", out / "NativeAdrenoMetal.bundle"], env=env, check=True)
        verify(out, variant)
        if revision(variant) != rev:
            raise ValueError("Patch changed during build")
        out.rename(dst)
    return verify(dst, variant)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=VARIANTS)
    print(build(parser.parse_args().variant))
