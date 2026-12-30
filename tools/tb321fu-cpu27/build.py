#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build the one-shot arm64e iPadOS CPU probe or a local macOS control."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


NAME = "tb321fu-cpu27"
SOURCE = Path(__file__).resolve().with_name("TbCpu27.c")


def build_executable(output, host=False, *, qos_pair=False):
    if type(qos_pair) is not bool:
        raise ValueError("qos_pair must be boolean")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    sdk = "macosx" if host else "iphoneos"
    flags = [] if host else ["-target", "arm64e-apple-ios27.0"]
    if qos_pair:
        flags.append("-DTB_CPU_QOS_PAIR=1")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        exe = Path(tmp) / NAME
        subprocess.run(["xcrun", "--sdk", sdk, "clang", *flags, "-std=c11", "-O2",
                        "-Wall", "-Wextra", "-Werror", SOURCE, "-o", exe], env=env, check=True)
        if not host:
            subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "4096",
                            "--digest-algorithm", "sha256", "--identifier", "org.unixnu." + NAME,
                            exe], env=env, check=True)
            subprocess.run(["codesign", "--verify", "--strict", exe], env=env, check=True)
        exe.replace(output)


def build(output_dir, *, qos_pair=False):
    destination = Path(output_dir) / "bin" / NAME
    build_executable(destination, qos_pair=qos_pair)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    parser.add_argument("--qos-pair", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build_executable(args.output, args.host, qos_pair=args.qos_pair)
