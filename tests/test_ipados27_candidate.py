# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Only synthetic host data. Never launch prelink, pack, adb or fastboot."""
from pathlib import Path
import hashlib
import json
import runpy
import sys
import tempfile
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tb321fu_ipados27_gate2 as gate

PAIR = runpy.run_path(str(ROOT / "scripts/check-tb321fu-ipados27-candidate.py"))
HID = runpy.run_path(str(ROOT / "scripts/prelink-tb321fu-ipados27.py"))


class CandidateTests(unittest.TestCase):
    def test_pair_must_have_identical_inputs_and_only_one_extra_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = tomllib.loads((ROOT / "board.toml").read_text())["os_overrides"][
                "ipados-27.0.1-24A446"]["payload"]["kernel_args"]
            args = [a for a in base if not a.startswith("autoreset=")]
            features = gate.feature_args(wifi=True, bluetooth=True, iris=True)
            args += features + ["autoreset=135", "tb-fb=3", "tb-g2=2"]
            files = []
            for tag in ("control", "repeat"):
                image = Path(tmp) / f"tb321fu_ipados27_{tag}_live.img"
                files.append(image)
                image.write_bytes(tag.encode())
                line = " ".join(args + (["tb-rp=1"] if tag == "repeat" else []))
                variant = dict(image=str(image), image_bytes=len(tag), kernel_args=line,
                               kernel_args_len=len(line), image_sha256=hashlib.sha256(tag.encode()).hexdigest())
                obj = dict(tag=tag, kernel_sha256="kernel", os="ipados-27.0.1-24A446",
                           partition="sda18 (ipados)", audio_workers_disabled=True,
                           data_seed_sha256="seed", vroot_policies_sha256="p", fd_sha256="fd",
                           addon_sha256="a", owner_trust_sha256="t", features=features, variants=dict(live=variant))
                path = Path(tmp) / f"tb321fu_ipados27_{tag}_report.json"
                path.write_text(json.dumps(obj))
            self.assertEqual([i["repeat_enabled"] for i in PAIR["verify_pair"](files, "kernel")],
                             [False, True])
            for pair in (files[::-1], files[:1], [files[1], files[1]]):
                with self.assertRaises(ValueError):
                    PAIR["verify_pair"](pair, "kernel")
            for key in ("kernel_sha256", "data_seed_sha256", "fd_sha256", "addon_sha256", "owner_trust_sha256"):
                path.write_text(json.dumps(dict(obj, **{key: "changed"})))
                with self.assertRaises(ValueError):
                    PAIR["verify_pair"](files, "kernel")
            variant["kernel_args"] = line.replace("135", "130")
            path.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                PAIR["verify_pair"](files, "kernel")

    def test_hid_identity_rejects_ambiguous_or_foreign_input(self):
        entry = dict(original="0x1000", native_symbol=HID["GLOBAL"], reference_original=HID["REFERENCE"],
                     clients={HID["HID"]: 1}, evidence="reviewed")
        donor = dict(inputs=dict(entry=HID["KERNEL"], kernelcache_sha256="other"), data=[entry],
                     reference_kernelcache_sha256=HID["CACHE"])
        bind = HID["fixture"]
        result = bind(donor, [donor])
        self.assertEqual(result["functions"], [])
        self.assertEqual(result["sites"], [])
        self.assertEqual(result["data"][0]["original"], entry["reference_original"])
        self.assertIsNone(bind(donor, [result]))
        for bad in [dict(donor, reference_kernelcache_sha256="unknown"),
                    dict(donor, data=[entry, entry]), dict(donor, data=[])] + [
                        dict(donor, data=[dict(entry, **x)]) for x in
                        (dict(clients={}), dict(reference_original="0x1000"),
                         dict(addend=4), dict(evidence=""), dict(native_symbol="_other"))]:
            with self.assertRaises(ValueError):
                bind(bad, [])
        result["data"][0]["native_symbol"] = "_other"
        with self.assertRaises(ValueError):
            bind(donor, [result])

    def test_link_requires_native_data_and_hid_driver(self):
        row = dict(name=HID["GLOBAL"], how="reviewed")
        matched = dict(inputs=HID["INPUTS"], functions={}, data={HID["REFERENCE"]: row})
        report = dict(closure=[HID["HID"]], missing={}, stubbed={})
        HID["verify_map"](matched, report)
        for bad in (dict(closure=[]), dict(missing={HID["HID"]: {}}), dict(stubbed={HID["HID"]: {}})):
            with self.assertRaises(ValueError):
                HID["verify_map"](matched, dict(report, **bad))
        for bad in (dict(name="_other"), dict(how="refs"), dict(addend=8)):
            with self.assertRaises(ValueError):
                HID["verify_map"](dict(matched, data={HID["REFERENCE"]: dict(row, **bad)}), report)

    def test_version_context_and_ambiguous_metadata(self):
        anchor = HID["version_anchor"]
        context = bytes(40) + b"@(#)VERSION: Darwin Kernel ".ljust(32, b"x")
        self.assertEqual(anchor(b"first" + context + b"other", context), 5)
        for raw, ref in [(context * 2, context), (context, context[:40]),
                         (bytes(72), bytes(72)), (bytes(100), context)]:
            with self.assertRaises(ValueError):
                anchor(raw, ref)

    def test_graphics_requires_precise_reference_and_separate_ipad_digest(self):
        donor = dict(inputs=dict(entry=HID["KERNEL"], kernelcache_sha256="other"),
                     reference_kernelcache_sha256=HID["CACHE"], functions=[])
        for name, (owner, key, _, _) in HID["GRAPHICS"].items():
            donor["functions"].append(dict(native_symbol=name, reference_original=key,
                clients={owner: 1}, original="0x100", original_sha256="other",
                review_run="wsl-b20add1b", evidence="qualified"))
        bind = HID["graphics_fixture"]
        functions = bind(donor, [donor])
        self.assertEqual(len(functions), 3)
        for row in functions:
            _, key, size, digest = HID["GRAPHICS"][row["native_symbol"]]
            self.assertEqual((row["original"], row["original_size"], row["original_sha256"]),
                             (key, size, digest))
        record = dict(inputs=HID["INPUTS"], functions=functions)
        self.assertFalse(bind(donor, [record]))
        for change in (dict(evidence=""), dict(review_run="other"), dict(reference_original="0x10"),
                       dict(clients={}), dict(addend=1)):
            first, *rest = donor["functions"]
            with self.assertRaises(ValueError):
                bind(dict(donor, functions=[dict(first, **change), *rest]), [])
        for bad in (dict(record, data=functions), dict(record, functions=functions * 2),
                    dict(record, functions=[dict(functions[0], original_sha256="other")])):
            with self.assertRaises(ValueError):
                bind(donor, [bad])

    def test_graphics_only_accepts_exact_native_function(self):
        check = HID["verify_graphics"]
        report = dict(closure=[HID["GPU"], HID["SURFACE"]], missing={}, stubbed={}, page_size=4096)
        expected = {key: (name, i) for i, (name, (_, key, _, _)) in enumerate(HID["GRAPHICS"].items(), 1)}
        rows = {k: dict(name=name, how="reviewed", native=hex(i)) for k, (name, i) in expected.items()}
        mapping = dict(functions=rows, data={})
        check(mapping, report, expected)
        for bad in (dict(page_size=16384), dict(closure=[HID["GPU"]]),
                    dict(stubbed={HID["GPU"]: {}}), dict(missing={HID["SURFACE"]: {}})):
            with self.assertRaises(ValueError):
                check(mapping, dict(report, **bad), expected)
        key = next(iter(rows))
        for bad in (dict(addend=1), dict(name="_wrong"), dict(how="shape"), dict(native="0x5")):
            changed = {**rows, key: dict(rows[key], **bad)}
            with self.assertRaises(ValueError):
                check(dict(mapping, functions=changed), report, expected)
        with self.assertRaises(ValueError):
            check(dict(mapping, data={key: {}}), report, expected)

    def test_watchdog_links_only_to_existing_named_variable(self):
        address = "0x42"
        wd = HID["WATCHDOG"]
        data = HID["add_watchdog"](None, address, [])
        self.assertEqual(data["functions"], [])
        self.assertEqual(data["sites"], [])
        self.assertIsNone(HID["add_watchdog"](None, address, [data]))
        for key in ("functions", "data"):
            change = {key: [dict(original=address, native_symbol="_wrong")]}
            with self.assertRaises(ValueError):
                HID["add_watchdog"](None, address, [dict(data, **change)])
        report = dict(closure=[HID["HID"], wd], missing={}, stubbed={wd: {"unrelated": 1}})
        mapping = dict(inputs=HID["INPUTS"], functions={}, data={
            HID["REFERENCE"]: dict(name=HID["GLOBAL"], how="reviewed", native="0x3000"),
            address: dict(name=HID["HOOK"], how="reviewed", native="0x7300")})
        expected = {HID["REFERENCE"]: (HID["GLOBAL"], 0x3000), address: (HID["HOOK"], 0x7300)}
        HID["verify_map"](mapping, report, expected)
        mapping["data"][address]["native"] = "0x7400"
        with self.assertRaises(ValueError):
            HID["verify_map"](mapping, report, expected)
        with self.assertRaises(ValueError):
            HID["verify_map"](mapping, dict(report, missing={wd: 1}), expected)
