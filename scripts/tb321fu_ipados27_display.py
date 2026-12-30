# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Summarize a single validated SUM3 snapshot without inferring user experience."""
import argparse
import json
from pathlib import Path
import runpy

REASONS = (
    "display_not_ready", "layout_not_supported", "smmu_before_map", "invalid_previous_slot",
    "previous_registers", "map_failed", "slot_still_in_use", "mapped_layout_or_smmu",
    "submit_rejected", "latch_50ms", "smmu_after_flush", "readback", "restore",
    "cancelled", "unmap_failed", "unknown",
)
HW_BITS = (
    "previous_layout_checked", "fp16_slot_checked", "fp16_latched", "gop_restored",
    "snapshot_converted", "return_checked", "return_observed", "gpu_irq_wake", "gpu_timer_wake",
)
PIPE_BITS = ("left_csc_reserved", "right_csc_reserved", "geometry", "operation_or_secure",
             "address_or_stride", "format", "unpack", "fp16_gamma", "routing",
             "flush_pending", "smmu_fault", "translation_off")


def describe(row):
    if "fp16Submit" not in row or row.get("version") == 4:
        raise ValueError("A CRC-checked SUM3 record is required")
    mask, reasons = row["hwMask"], row["reasonMask"]
    n, sent, ack = row["cpuCount"], row["fp16Submit"], row["fp16Latch"]
    flags = {name: bool(mask & (1 << i)) for i, name in enumerate(HW_BITS, 20)}
    if ack > sent or row["cpuWithin8ms"] > row["cpuWithin16ms"] or row["cpuWithin16ms"] > n:
        raise ValueError("Counter snapshot crossed an update, do not compare rates")
    faults = [key for key in ("timeout", "scanOverlap", "storm", "mapFailure", "rejected",
                              "transferStatus", "dataErrors", "pairClipped") if row[key]]
    initial = mask & 0xfffff == 0xf3f3f
    pipe = row.get("pipeCheck", 0)
    confirmed = (row["mode"] in (2, 3) and 0 < ack <= sent and
                 row["direct"] >= sent and flags["fp16_latched"] and
                 flags["previous_layout_checked"] and flags["fp16_slot_checked"] and
                 row["stride"] == 12800 and row["allocation"] == 32768000)
    complete = (confirmed and initial and sent-ack <= 1 and flags["return_checked"] and
                flags["return_observed"] and not faults and not reasons)
    return {
        "t_seconds": row["t"], "mode": row["mode"],
        "initial_bgra_checks": initial, "flags": flags,
        "csc10_left_right": [pipe & 3, (pipe >> 2) & 3] if flags["previous_layout_checked"] or pipe else None,
        "pipe_mismatches": [name for i, name in enumerate(PIPE_BITS, 4) if pipe & (1 << i)],
        "reasons": [name for i, name in enumerate(REASONS) if reasons & (1 << i)],
        "fault_counters_nonzero": faults,
        "cpu_frames": n,
        "cpu_conversion_avg_ms": row["cpuAvgUs"] / 1000 if n else None,
        "cpu_conversion_max_ms": row["cpuMaxUs"] / 1000 if n else None,
        "cpu_within_120hz_period": row["cpuWithin8ms"],
        "cpu_within_60hz_period": row["cpuWithin16ms"],
        "fp16_submitted": sent, "fp16_confirmed": ack, "outstanding_at_sample": sent - ack,
        "confirmed_hardware_path": confirmed,
        "source_nonblack_varied_changed": bool(confirmed and row.get("fpSampled") and
            row["fpNonBlack"] and row["fpVaried"] and row["fpChanged"]) if row.get("fpSampled") else None,
        "clean_switch_and_return_observed": bool(complete and ack >= 33 and flags["gop_restored"]),
        "no_full_frame_cpu_conversion_observed": bool(complete and row["mode"] == 3 and n == 0 and ack >= 33),
        "flush_to_readback_avg_ms": row["latchAvgUs"] / 1000 if ack else None,
        "flush_to_readback_max_ms": row["latchMaxUs"] / 1000 if ack else None,
        "best_32_latch_intervals_hz": row["best32DeciHz"] / 10 if ack >= 33 and row["best32DeciHz"] else None,
        "panel_hz": [row[k] / 1000 if row.get(k) else None for k in ("link1_mHz", "link2_mHz")],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pmsg", nargs="+", type=Path)
    args = parser.parse_args(argv)
    decoder = runpy.run_path(str(Path(__file__).with_name("decode-tb321fu-ipados27.py")))
    results = []
    failed = False
    for path in args.pmsg:
        result = {"source": path.name, "compact_ok": False}
        health = {}
        try:
            with path.open("rb") as f:
                data = f.read(decoder["FRAME"] * decoder["COPIES"] + 1)
            _, report = decoder["decode"](data, health)
            result["compact_ok"] = report["compact_ok"]
            result.update(describe(report["compact"] or {}))
        except (OSError, ValueError) as exc:
            failed = True
            result["error"] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        result.update(health)
        results.append(result)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
