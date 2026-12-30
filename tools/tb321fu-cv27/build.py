#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build a public CoreVideo / IOSurface local round trip."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
NAME = "tb321fu-cv27"


def build_executable(output, host=False, surface=False, *, transfer=False):
    if type(transfer) is not bool or (transfer and surface is not False):
        raise ValueError("Pixel transfer is exclusive of surface observation")
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}
    sdk = "macosx" if host else "iphoneos"
    target = [] if host else ["-target", "arm64e-apple-ios27.0"]
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        exe = Path(tmp) / NAME
        subprocess.run(["xcrun", "--sdk", sdk, "clang", *target, "-O2", "-Wall", "-Wextra", "-Werror",
                        f"-DTB_CV_SELF={int(surface)}",
                        *(["-DTB_CV_TRANSFER=1", HERE / "TbPixelTransfer27.c"] if transfer else []),
                        HERE / "TbCv27.c", "-framework", "CoreFoundation", "-framework", "CoreVideo",
                        "-framework", "VideoToolbox" if transfer else "IOSurface",
                        *(["-lz"] if transfer else []), "-o", exe], env=env, check=True)
        if not host:
            subprocess.run(["codesign", "--force", "--sign", "-", "--pagesize", "4096",
                            "--digest-algorithm", "sha256", "--identifier", "org.unixnu.tb321fu.cv27",
                            exe], env=env, check=True)
            subprocess.run(["codesign", "--verify", "--strict", exe], env=env, check=True)
        exe.replace(output)
    return output


def build(output_dir, surface=False, *, transfer=False):
    return build_executable(Path(output_dir) / "bin" / NAME, surface=surface,
                            **({} if transfer is False else {"transfer": transfer}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--surface", action="store_true", help="Require the timed CV self-observation kernel")
    modes.add_argument("--transfer", action="store_true", help="Compare ordinary 720p buffers, pools and pixel transfer")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build_executable(args.output, args.host, args.surface, **({"transfer": True} if args.transfer else {}))
