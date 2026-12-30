#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Stage the optional, time-limited iPadOS snapshot reader in an isolated directory."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile

NAME = "tb321fu-telemetry27"
LABEL = "org.unixnu.tb321fu.telemetry27"
SOURCE = Path(__file__).resolve().with_name("telemetry.c")


def build(output_dir: Path | str, *, sensors=False, load_stats=False, startup_stats=False,
          host_vm=False, host_sched=False, governor_stats=False, thermal_peaks=False,
          idle_detail=False, thermal_runs=False, bt_timing=False, bt_accept=False,
          bt_commit=False, gpu_fences=False) -> dict[str, Path]:
    if type(sensors) is not bool or type(load_stats) is not bool or (load_stats and not sensors):
        raise ValueError("CPU1 history requires sensor counts in the 95-second timed image")
    if type(startup_stats) is not bool or (startup_stats and not load_stats):
        raise ValueError("SYS1 history requires sensor counts and CPU load history")
    if type(host_vm) is not bool or (host_vm and not startup_stats):
        raise ValueError("SNS2 host statistics require SYS1 history")
    if type(host_sched) is not bool or (host_sched and not host_vm):
        raise ValueError("SNS3 scheduler statistics require SNS2 host statistics")
    if type(governor_stats) is not bool or (governor_stats and not host_sched):
        raise ValueError("GOV1 history requires SNS3 scheduler statistics")
    if type(thermal_peaks) is not bool or (thermal_peaks and not governor_stats):
        raise ValueError("TMP1 history requires GOV1 history")
    if type(idle_detail) is not bool or (idle_detail and not thermal_peaks):
        raise ValueError("IDL1 history requires TMP1 history")
    if type(thermal_runs) is not bool or (thermal_runs and not idle_detail):
        raise ValueError("THR1 history requires IDL1 history")
    if type(bt_timing) is not bool or (bt_timing and not thermal_runs):
        raise ValueError("BTT1 history requires THR1 history")
    if type(bt_accept) is not bool or (bt_accept and not bt_timing):
        raise ValueError("BTT2 history requires Bluetooth timing")
    if type(bt_commit) is not bool or (bt_commit and not bt_accept):
        raise ValueError("BTT3 history requires Bluetooth acceptance timing")
    if type(gpu_fences) is not bool or (gpu_fences and not bt_commit):
        raise ValueError("FNS1 status requires BTT3 history")
    destination = Path(output_dir)
    binary = destination / "bin" / NAME
    plist = destination / "daemons" / (LABEL + ".plist")
    env = {k: v for k, v in os.environ.items() if k != "SDKROOT"}

    def run(*args):
        return subprocess.run(args, check=True, env=env, text=True, stdout=subprocess.PIPE)

    binary.parent.mkdir(parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix="stage-") as tmp:
        exe = Path(tmp) / NAME
        sdk = run("xcrun", "--sdk", "iphoneos", "--show-sdk-path").stdout.strip()
        run("xcrun", "clang", "-target", "arm64e-apple-ios27.0", "-isysroot", sdk,
            "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
            f"-DTB_SENSOR_STATS={int(sensors)}", f"-DTB_LOAD_STATS={int(load_stats)}",
            f"-DTB_STARTUP_STATS={int(startup_stats)}", *(["-DTB_HOST_VM=1"] if host_vm else []),
            *(["-DTB_HOST_SCHED=1"] if host_sched else []),
            *(["-DTB_GOVERNOR_STATS=1"] if governor_stats else []),
            *(["-DTB_THERMAL_PEAKS=1"] if thermal_peaks else []),
            *(["-DTB_IDLE_DETAIL=1"] if idle_detail else []),
            *(["-DTB_THERMAL_RUNS=1"] if thermal_runs else []),
            *(["-DTB_BT_TIMING=1"] if bt_timing else []),
            *(["-DTB_BT_ACCEPT=1"] if bt_accept else []),
            *(["-DTB_BT_COMMIT=1"] if bt_commit else []),
            *(["-DTB_GPU_FENCES=1"] if gpu_fences else []), SOURCE, "-o", exe)
        run("codesign", "--force", "--sign", "-", "--pagesize", "4096",
            "--digest-algorithm", "sha256", "--identifier", LABEL, exe)
        run("codesign", "--verify", "--strict", exe)
        details = subprocess.run(["codesign", "-d", "--verbose=4", exe], check=True,
                                 env=env, capture_output=True, text=True).stderr.splitlines()
        if "Page size=4096" not in details or f"Identifier={LABEL}" not in details:
            raise ValueError("Unexpected telemetry code signature")
        # Stage the executable under the existing wifi-bin -> /usr/libexec
        # overlay in the packer. xpcproxy requires a system executable path.
        job = {
            "Label": LABEL, "ProgramArguments": [f"/usr/libexec/{NAME}"],
            "UserName": "mobile", "RunAtLoad": True, "KeepAlive": False,
            "ProcessType": "Background",
        }
        staged = Path(tmp) / plist.name
        staged.write_bytes(plistlib.dumps(job))
        exe.replace(binary)
        staged.replace(plist)
    return {"binary": binary, "plist": plist}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--sensors", action="store_true")
    parser.add_argument("--load-stats", action="store_true", help="Append CPU1 history (95 s sensor images only)")
    parser.add_argument("--startup-stats", action="store_true", help="Append SYS1 after CPU2 history")
    parser.add_argument("--host-vm", action="store_true", help="Include aggregate host statistics in SNS2")
    parser.add_argument("--host-sched", action="store_true", help="Include aggregate scheduler statistics in SNS3")
    parser.add_argument("--governor-stats", action="store_true", help="Append GOV1 to the CPU2 and SYS1 archive")
    parser.add_argument("--thermal-peaks", action="store_true", help="Append TMP1 after GOV1 in the same archive")
    parser.add_argument("--idle-detail", action="store_true", help="Append IDL1 after TMP1 in the same archive")
    parser.add_argument("--thermal-runs", action="store_true", help="Append THR1 after IDL1 in the same archive")
    parser.add_argument("--bt-timing", action="store_true", help="Append BTT1 after THR1 in the same archive")
    parser.add_argument("--bt-accept", action="store_true", help="Use BTT2 in place of the BTT1 archive tail")
    parser.add_argument("--bt-commit", action="store_true", help="Use BTT3 in place of the BTT2 archive tail")
    parser.add_argument("--gpu-fences", action="store_true", help="Append the 28-byte FNS1 status block after BTT3")
    args = parser.parse_args()
    if args.load_stats and not args.sensors:
        parser.error("--load-stats requires --sensors")
    if args.startup_stats and not args.load_stats:
        parser.error("--startup-stats requires --sensors and --load-stats")
    if args.host_vm and not args.startup_stats:
        parser.error("--host-vm requires --startup-stats")
    if args.host_sched and not args.host_vm:
        parser.error("--host-sched requires --host-vm")
    if args.governor_stats and not args.host_sched:
        parser.error("--governor-stats requires --host-sched")
    if args.thermal_peaks and not args.governor_stats:
        parser.error("--thermal-peaks requires --governor-stats")
    if args.idle_detail and not args.thermal_peaks:
        parser.error("--idle-detail requires --thermal-peaks")
    if args.thermal_runs and not args.idle_detail:
        parser.error("--thermal-runs requires --idle-detail")
    if args.bt_timing and not args.thermal_runs:
        parser.error("--bt-timing requires --thermal-runs")
    if args.bt_accept and not args.bt_timing:
        parser.error("--bt-accept requires --bt-timing")
    if args.bt_commit and not args.bt_accept:
        parser.error("--bt-commit requires --bt-accept")
    if args.gpu_fences and not args.bt_commit:
        parser.error("--gpu-fences requires --bt-commit")
    for item in build(args.output, sensors=args.sensors, load_stats=args.load_stats,
                      startup_stats=args.startup_stats, host_vm=args.host_vm,
                      host_sched=args.host_sched, governor_stats=args.governor_stats,
                      thermal_peaks=args.thermal_peaks, idle_detail=args.idle_detail,
                      thermal_runs=args.thermal_runs, bt_timing=args.bt_timing,
                      bt_accept=args.bt_accept, bt_commit=args.bt_commit,
                      gpu_fences=args.gpu_fences).values():
        print(item)
