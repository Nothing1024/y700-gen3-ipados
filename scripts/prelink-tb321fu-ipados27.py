#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Verify named XNU imports for the 24A446 HID, watchdog and graphics drivers.

Run the stock matcher with an isolated fixture directory. Retain the original
input checks, matching signature, closure, and regression policy. No executable
code or global value is supplied here. XNU supplies all implementations.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


CACHE = "38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a"
KERNEL = "com.apple.kernel"
HID = "com.apple.iokit.IOHIDFamily"
GLOBAL = "_kext_assertions_enable"
INPUTS = {"kernelcache_sha256": CACHE, "entry": KERNEL}
REFERENCE = "0xfffffe000b8b3ce8"
WATCHDOG = "com.apple.driver.AppleARMWatchdogTimer"
HOOK = "_PE_arm_debug_panic_hook"
GPU = "com.apple.iokit.IOGPUFamily"
SURFACE = "com.apple.iokit.IOSurface"
# 24A446 iPad reference addresses, lengths and hashes, independently read
# from the pinned iPad input. The other device's original hashes can differ.
GRAPHICS = {
    "_thread_set_allocation_name": (GPU, "0xfffffe000ad94e9c", 84,
        "15e9c81465efac6623f23e50ec9ccfe028aa75f4b8d009b2ad9962c2639727a8"),
    "_vm_map_page_size": (GPU, "0xfffffe000ae14d08", 32,
        "5fb51dd740f43c93bdf2a80fe754b033423025c869862799b89c4b5b92f72325"),
    "__ZN18IOMemoryDescriptor26ktraceEmitPhysicalSegmentsEv": (SURFACE, "0xfffffe000b4b6724", 308,
        "c378259811821b6a5a228380edfe89cab21a3f9a336cd1a4d34a3409a129d92a"),
}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def fixture(source, records):
    # The donor's own original address is for another image. Its reviewed
    # reference_original is explicitly keyed to this iPad kernelcache.
    require(source.get("reference_kernelcache_sha256") == CACHE and
            source["inputs"]["entry"] == KERNEL, "Missing exact 24A446 reference")
    matches = [row for row in source["data"] if row.get("native_symbol") == GLOBAL]
    require(len(matches) == 1, "Ambiguous HID data evidence")
    row = matches[0]
    require(row.get("reference_original") == REFERENCE and row.get("clients") == {HID: 1}
            and row.get("evidence") and row.get("addend", 0) == 0,
            "Unexpected HID data identity, clients or addend")
    already_known = False
    for record in records:
        if any(record["inputs"].get(k) != v for k, v in INPUTS.items()):
            continue
        for item in record.get("functions", []):
            require(int(item["original"], 16) != int(REFERENCE, 16), "Conflicting function identity")
        for item in record.get("data", []):
            if int(item["original"], 16) == int(REFERENCE, 16):
                require(item["native_symbol"] == GLOBAL and item.get("addend", 0) == 0
                        and item.get("evidence"), "Conflicting HID data identity")
                already_known = True
    if already_known:
        return None
    evidence = ("24A446 IOHIDFamily data import. Reference identity from "
                "fileset-24A446-v57ap-symbols.json, review wsl-24A446-hid-assert. "
                "XNU osfmk/kern/assert.h declares an int, osfmk/kern/debug.c defines it "
                "and config/Libkern.exports exports the same variable. No addend.")
    return dict(inputs=INPUTS, functions=[], sites=[],
                data=[dict(original=REFERENCE, native_symbol=GLOBAL,
                           clients={HID: 1}, evidence=evidence)])


def named(image, name, section):
    found = [address for address, names in image.symbols().items() if name in names]
    require(len(found) == 1, f"Expected one definition of {name}")
    desc = image.section(found[0])
    require(desc and (desc["segment"], desc["name"]) == section, f"Unexpected section for {name}")
    return found[0]


def version_anchor(original, reference):
    # This XNU RELEASE build places the exported pointer in __const. The 40 bytes
    # alone are not unique. Include the adjacent named version string.
    require(len(reference) == 72 and reference[40:].startswith(b"@(#)VERSION: Darwin Kernel ")
            and original.count(reference) == 1, "Missing or ambiguous version metadata")
    return original.index(reference)


def graphics_fixture(source, records):
    require(source.get("reference_kernelcache_sha256") == CACHE and
            source["inputs"]["entry"] == KERNEL, "Wrong graphics reference")
    result = []
    for symbol, (client, key, size, digest) in GRAPHICS.items():
        rows = [row for row in source["functions"] if row["native_symbol"] == symbol]
        require(len(rows) == 1 and rows[0].get("clients") == {client: 1}
                and rows[0].get("reference_original") == key and rows[0].get("evidence")
                and rows[0].get("review_run") == "wsl-b20add1b" and not rows[0].get("addend"),
                f"Unverified reference identity for {symbol}")
        fields = dict(original=key, original_size=size, original_sha256=digest,
                      native_symbol=symbol, clients={client: 1})
        matches = []
        for record in records:
            if any(record["inputs"].get(k) != v for k, v in INPUTS.items()):
                continue
            for kind in ("functions", "data"):
                for row in record.get(kind, []):
                    if int(row["original"], 16) == int(key, 16) or row["native_symbol"] == symbol:
                        require(kind == "functions" and row.get("evidence") and not row.get("addend")
                                and all(row.get(k) == v for k, v in fields.items()),
                                f"Conflicting 24A446 identity for {symbol}")
                        matches.append(row)
        require(len(matches) <= 1, f"Duplicate 24A446 identity for {symbol}")
        if not matches:
            result.append(dict(**fields, evidence="24A446 iPad reference_original from "
                "fileset-24A446-v57ap-symbols.json, wsl-b20add1b. " + rows[0]["evidence"]))
    return result


def verify_inputs(kit, opts):
    sys.path.insert(0, str(kit))
    from kc_image import Image
    from fileset_names import owner_of
    raw = opts.prelinked.read_bytes()
    cache = Image(raw)
    entry = Image(raw, cache.entries[KERNEL][1])
    release = Image(opts.fileset_reference.read_bytes())
    native = Image(opts.kernel.read_bytes())
    const = ("__TEXT", "__const")
    exported = ("__DATA", "__data")
    hook = named(release, HOOK, const)
    require(named(release, "___kernelVersionString", const) == hook + 40
            and named(release, "_empty_label", const) == hook + 8,
            "Reference object layout changed")
    marker = release.read(hook, 72)
    require(release.data.count(marker) == 1, "Ambiguous reference metadata")
    start = version_anchor(raw, marker)
    targets = [s["va"] + start - s["fileoff"] for s in entry.segments
               if s["name"] == "__TEXT" and s["fileoff"] <= start
               and start + 72 <= s["fileoff"] + s["filesize"]]
    require(len(targets) == 1, "Missing kernel constant section")
    target = targets[0]
    require(entry.section(target)["name"] == "__const" and entry.read(target, 72) == marker,
            "Unexpected reference location")
    src = int(REFERENCE, 16)
    require(entry.section(src)["name"] == "__common", "Unexpected HID storage class")
    owner = owner_of(cache, raw)
    addrs = {src, target} | {int(row[1], 16) for row in GRAPHICS.values()}
    consumers = [(owner(site), fix[0]) for site, fix in cache.fixups().items() if fix[0] in addrs]
    require(consumers.count((WATCHDOG, target)) == consumers.count((HID, src)) == 1,
            "Unexpected data consumers")
    # Bind the native variable by its own symbol. The DEVELOPMENT definition
    # is writable. Do not copy the RELEASE pointer value or install a handler.
    expected = {REFERENCE: (GLOBAL, named(native, GLOBAL, exported)),
                hex(target): (HOOK, named(native, HOOK, exported))}
    code = ("__TEXT_EXEC", "__text")
    functions = {}
    for symbol, (client, key, length, digest) in GRAPHICS.items():
        address = int(key, 16)
        require(consumers.count((client, address)) == 1 and
                hashlib.sha256(entry.read(address, length)).hexdigest() == digest,
                f"Unexpected 24A446 graphics dependency for {client}")
        named(release, symbol, code)
        functions[key] = (symbol, named(native, symbol, code))
    return expected, functions


def add_watchdog(record, target, records):
    for rec in records:
        if not all(rec["inputs"].get(k) == v for k, v in INPUTS.items()):
            continue
        for field in ("functions", "data"):
            for row in rec.get(field, []):
                if int(row["original"], 16) == int(target, 16):
                    require(field == "data" and row["native_symbol"] == HOOK and
                            not row.get("addend") and row.get("evidence"), "Conflicting watchdog record")
                    return record
    if record is None:
        record = dict(inputs=INPUTS, functions=[], sites=[], data=[])
    record["data"].append(dict(original=target, native_symbol=HOOK, clients={WATCHDOG: 1},
        evidence="24A446 reference metadata uniquely matches 72 bytes at the exported XNU "
                 "RELEASE pointer followed by empty_label and the kernel version string. "
                 "Same pointer declaration in pexpert/pexpert/pexpert.h and IOKit.arm64.exports. "
                 "The DEVELOPMENT image defines its own initialized data object."))
    return record


def verify_map(mapping, report, expected=None):
    require(all(mapping["inputs"].get(k) == v for k, v in INPUTS.items()), "Wrong collection")
    row = mapping["data"].get(REFERENCE, {})
    require(row.get("name") == GLOBAL and row.get("how") == "reviewed" and
            row.get("addend", 0) == 0 and REFERENCE not in mapping["functions"],
            "Expected the exact exported data symbol in the generated map")
    require(HID in report["closure"] and HID not in report["missing"] and HID not in report["stubbed"],
            "Missing or incomplete IOHIDFamily")
    if expected:
        require(WATCHDOG in report["closure"] and WATCHDOG not in report["missing"],
                "Missing watchdog data import")
        for key, (symbol, address) in expected.items():
            item = mapping["data"].get(key, {})
            require(item.get("name") == symbol and item.get("how") == "reviewed"
                    and item.get("addend", 0) == 0 and int(item["native"], 16) == address
                    and key not in mapping["functions"],
                    f"Expected native data definition for {symbol}")


def verify_graphics(mapping, report, functions):
    require(report["page_size"] == 4096, "Unexpected target page size")
    for client in (GPU, SURFACE):
        require(client in report["closure"] and client not in report["missing"]
                and client not in report["stubbed"], f"Incomplete driver imports for {client}")
    for key, (symbol, address) in functions.items():
        item = mapping["functions"].get(key, {})
        require(item.get("name") == symbol and item.get("how") == "reviewed"
                and item.get("addend", 0) == 0 and int(item["native"], 16) == address
                and key not in mapping["data"], f"Expected exact native implementation of {symbol}")


def main(args):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for name in ("prelinked", "output", "kernel", "fileset-reference"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--fileset-map", type=Path)
    opts, _ = parser.parse_known_args(args)
    with opts.prelinked.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == CACHE, "Expected iPad 24A446")
    kit = Path.cwd() / "kits/XnuPrelink"
    expected, functions = verify_inputs(kit, opts)
    target, = (key for key, (symbol, _) in expected.items() if symbol == HOOK)
    with tempfile.TemporaryDirectory(prefix="tb321fu-24a446-") as temp:
        local = Path(temp) / "XnuPrelink"
        shutil.copytree(kit, local, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        folder = local / "fixtures"
        source = json.loads((folder / "fileset-24A446-v57ap-symbols.json").read_bytes())
        records = [json.loads(p.read_bytes()) for p in folder.glob("fileset-*-symbols.json")]
        record = add_watchdog(fixture(source, records), target, records)
        extra = graphics_fixture(source, records)
        if record or extra:
            if record is None:
                record = dict(inputs=INPUTS, data=[], functions=[], sites=[])
            record["functions"].extend(extra)
            with (folder / "fileset-tb321fu-24A446-symbols.json").open("x") as f:
                json.dump(record, f, indent=2)
        subprocess.run([sys.executable, "-B", str(local / "emit_prelink.py"), *args], check=True)
    path = opts.fileset_map or opts.output.with_suffix(".map.json")
    mapping = json.loads(path.read_bytes())
    report = json.loads(opts.output.with_suffix(".json").read_bytes())
    verify_map(mapping, report, expected)
    verify_graphics(mapping, report, functions)
    print("Verified two native XNU data definitions and three named graphics dependencies")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"24A446 prelink exited with status {exc.returncode}") from exc
    except (KeyError, OSError, ValueError) as exc:
        raise SystemExit(f"24A446 driver link failed: {exc}") from exc
