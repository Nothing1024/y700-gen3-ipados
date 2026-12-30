#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Opt-in CPU timing for the standalone silent 1080p first-frame test only."""
import argparse
import plistlib
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE / "delivery_build.py"))
SYSTEM, TEMPLATE = BASE["SYSTEM"], BASE["TEMPLATE"]
NAME = "Check27DeliveryCPU186"
PBX = NAME + ".xcodeproj/project.pbxproj"
HEADER = "DeliveryCost186.h"
FLAG = "-DCHECK27_PROCESS_CPU186=1"
STAMP = b"Check27Delivery/self-user-system/worker-total/186\0"


def sources():
    files = BASE["sources"]()
    del files[BASE["PBX"]]
    files[HEADER] = SYSTEM["read"](HERE / HEADER)
    if (files[HEADER].count(STAMP[:-1]) != 1 or
            files["Check27Delivery.m"].count(b"CPU186Now()") != 2):
        raise ValueError("Missing self CPU sampler")
    info = plistlib.loads(files["Info.plist"])
    info["CFBundleDisplayName"] = "首帧计时"
    files["Info.plist"] = plistlib.dumps(info)
    tree = plistlib.loads(SYSTEM["video_project"](
        TEMPLATE["sources"]()[TEMPLATE["PBX"]], NAME, "DeliveryCPU186",
        BASE["SOURCES"], (*BASE["HEADERS"], HEADER), (BASE["MOVIE"],), BASE["LINK"],
        strict_objc=True))
    objects = tree["objects"]
    target, = (objects[k] for k in objects[tree["rootObject"]]["targets"])
    for key in objects[target["buildConfigurationList"]]["buildConfigurations"]:
        objects[key]["buildSettings"]["OTHER_CFLAGS"].append(FLAG)
    files[PBX] = plistlib.dumps(tree)
    return files


def verify(folder):
    SYSTEM["verify_files"](folder, PBX, sources())


def export(dest):
    SYSTEM["export_files"](dest, PBX, sources, verify)


def audit(binary):
    names = SYSTEM["sdk_imports"](binary, BASE["FRAMEWORKS"])
    BASE["check_delivery_imports"](names, BASE["delivery_imports"]() | {"_clock_gettime", "_getrusage"})
    if binary.read_bytes().count(STAMP) != 1:
        raise ValueError("Missing or ambiguous self CPU marker")


def build(folder, temp):
    verify(folder)
    binary = temp / NAME
    SYSTEM["run"]("xcrun", "--sdk", "iphoneos", "clang", "-target", "arm64-apple-ios27.0",
                  "-Wl,-no_adhoc_codesign", "-fobjc-arc", "-fobjc-arc-exceptions", "-fblocks",
                  "-fno-modules", "-Os", "-Wall", "-Wextra", "-Werror", FLAG,
                  *(folder / n for n in BASE["SOURCES"]), *BASE["LINK"], "-o", binary)
    audit(binary)
    return binary


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--process-cpu186", action="store_true", required=True,
                     help="measure self process CPU and per-call worker CPU")
    cli.add_argument("--project", type=Path, metavar="NEW_DIR")
    cli.add_argument("--link", action="store_true", help="temporary unsigned SDK link")
    args = cli.parse_args()
    if args.link:
        with tempfile.TemporaryDirectory(prefix="check27-cpu186-") as path:
            tmp = Path(path)
            export(tmp / "app")
            build(tmp / "app", tmp)
    if args.project:
        export(args.project)
    elif not args.link:
        sources()
    print("Verified standalone CPU186 inputs. No signing, installation or execution.")


if __name__ == "__main__":
    main()
