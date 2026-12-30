#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline consistency checks for a 24A446 pair of timed RAM test builds."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys

from tb321fu_ipados27_gate2 import verify_live_image


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_pair(paths, kernel_hash):
    configs, images, inputs = [], [], []
    for path in paths:
        digest = verify_live_image(path)
        meta = json.loads(path.with_name(path.name.removesuffix("_live.img") + "_report.json").read_bytes())
        require(meta["kernel_sha256"] == kernel_hash, "Different kernel in pack report")
        require(set(meta["variants"]) == {"live"}, "Expected live-only pack report")
        variant = meta["variants"]["live"]
        args = variant["kernel_args"].split()
        require({"tb-fb=3", "tb-g2=2", "nt01-auto-swipe=0", "data-persist=2"} <= set(args),
                "Expected passive daily profile with existing data")
        require(not any(a.startswith(("data-reset=", "tb-ws=1")) for a in args),
                "Unexpected data reset or active scan")
        configs.append(args)
        inputs.append([meta[k] for k in ("os", "partition", "features", "data_seed_sha256",
                       "vroot_policies_sha256", "fd_sha256", "addon_sha256", "owner_trust_sha256")])
        images.append(dict(file=path.name, sha256=digest, args_bytes=variant["kernel_args_len"],
                           repeat_enabled="tb-rp=1" in args, size=path.stat().st_size))
    require(len(images) == 2 and inputs[0] == inputs[1], "Pack inputs differ")
    require(not images[0]["repeat_enabled"] and images[1]["repeat_enabled"] and
            images[0]["sha256"] != images[1]["sha256"] and
            configs[0] == [x for x in configs[1] if x != "tb-rp=1"], "Expected only tb-rp=1 to differ")
    return images


def verify_final_imports(tree, kernel_file):
    """Check the relocated collection independently of the linker's map."""
    sys.path.insert(0, str(tree / "kits/XnuPrelink"))
    try:
        from kc_image import Image
        from fileset_names import owner_of
    finally:
        sys.path.pop(0)
    spec = runpy.run_path(str(Path(__file__).with_name("prelink-tb321fu-ipados27.py")))
    must = {spec["GLOBAL"]: (spec["HID"], "__got"),
            spec["HOOK"]: (spec["WATCHDOG"], "__got")}
    must.update({name: (row[0], "__auth_got") for name, row in spec["GRAPHICS"].items()})
    raw = kernel_file.read_bytes()
    collection = Image(raw)
    owner = owner_of(collection, raw)
    native = Image(raw, collection.entries[spec["KERNEL"]][1])
    exports = {va: name for va, names in native.symbols().items() for name in names if name in must}
    require(len(exports) == len(must) and set(exports.values()) == must.keys(),
            "Missing or ambiguous native driver exports")
    found = {}
    for site, fix in collection.fixups().items():
        if fix[0] not in exports:
            continue
        client = owner(site)
        if client == spec["KERNEL"]:
            continue
        name = exports[fix[0]]
        require(client == must[name][0] and name not in found, f"Unexpected consumer of {name}")
        section = Image(raw, collection.entries[client][1]).section(site)
        require(section and section["segment"] == "__DATA_CONST" and section["name"] == must[name][1],
                f"Unexpected import section for {name}")
        found[name] = client
    require(found.keys() == must.keys(), "Incomplete native driver imports")
    return found


def check(out, paths):
    tree = out / "tree"
    display = tree / "build/native-legacy-display"
    build = json.loads((display / "build-report.json").read_bytes())
    source = build["source_sha256"]
    require(source and not [k for k, v in source.items() if sha(tree / k) != v],
            "Source files changed since compilation")
    for key, file in (("compiled_object_sha256", "NativeLegacyDisplay.o"),
                      ("archive_sha256", "libNativeLegacyDisplay.late.a"),
                      ("generated_abi_sha256", "OriginalLegacyFramebufferABI.h")):
        require(sha(display / file) == build[key], f"Unexpected digest for {file}")
    kernel = json.loads((out / "kernel/kernel.json").read_bytes())
    digest = sha(out / "kernel/kernel.macho")
    require(kernel["candidate_sha256"] == digest and kernel["page_size"] == 4096 and
            kernel["inputs"]["kernelcache_sha256"] == build["kernelcache_sha256"],
            "Kernel build report differs from local files")
    details = {}
    if "scripts/prelink-tb321fu-ipados27.py" in source or "gpu_archive_sha256" in build:
        for key, path in (("stage_archive_sha256", "tb321fu-stage3b/libTb321fuStage3B.a"),
                          ("gpu_archive_sha256", "adreno740/libAdreno740.a")):
            require(sha(tree / "build" / path) == build[key], f"Unexpected digest for {path}")
            details[key] = build[key]
        details["native_imports"] = verify_final_imports(tree, out / "kernel/kernel.macho")
    return dict(scope="Build consistency only. No device access or approval for persistent installation.",
                checked_sources=len(source), kernel_sha256=digest, images=verify_pair(paths, digest),
                missing={k: sum(v.values()) for k, v in kernel["missing"].items()},
                stubbed={k: sum(v.values()) for k, v in kernel["stubbed"].items()},
                **details, **{k: kernel[k] for k in ("mapping_complete", "runtime_qualified", "loadable")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_output", type=Path)
    parser.add_argument("control", type=Path)
    parser.add_argument("repeat", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.build_output, (args.control, args.repeat)), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
