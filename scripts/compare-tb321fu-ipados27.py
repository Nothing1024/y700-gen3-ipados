#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Compare two independent timed SUM4 captures. No device or log merging."""
import argparse
import hashlib
import json
from pathlib import Path

import tb321fu_ipados27_daily as daily
from tb321fu_ipados27_display import HW_BITS, REASONS


def summarize(report):
    analysis = daily.describe(report)
    sample = analysis["terminal"]
    if not sample or analysis["matching_terminal"] is False:
        raise ValueError("Missing or conflicting terminal SUM4")
    row = report["compact"]
    intervals = sample["intervals"]
    if not intervals or not intervals["mean_hz"]:
        raise ValueError("Incomplete or inconsistent confirmation intervals")
    n = sum(intervals["counts"])
    hw = {key: bool(row["hwMask"] & (1 << i)) for i, key in enumerate(HW_BITS, 20)}
    pipes = (row["hwMask"] & 0xfffff == 0xf3f3f and not row["pipeCheck"] >> 4
             and all(hw[k] for k in ("previous_layout_checked", "fp16_slot_checked",
                                      "fp16_latched", "return_checked", "return_observed")))
    links = None
    if (row.get("linkMask") == 3 and row.get("linkStatus") == 1 and
            row.get("link1_mHz") and row.get("link2_mHz")):
        links = [row[k] / 1000 for k in ("link1_mHz", "link2_mHz")]
    problems = list(sample["nonzero_counters"])
    if not pipes:
        problems.append("pipe_or_return_checks")
    if row["fp16Submit"] > row["accepted"] or row["fp16Latch"] > row["retire"]:
        problems.append("swap_count_inconsistent")
    for name, sent, done in (("swap", "accepted", "retire"), ("direct", "fp16Submit", "fp16Latch")):
        if row[sent] != row[done]:
            problems.append(name + "_imbalance")
    if "repeatCount" in row and bool(row["repeatConfirmed"]) != bool(row["repeatCount"]):
        problems.append("repeat_count_conflict")
    if row.get("repeatCount", 0) > row["fp16Latch"]:
        problems.append("repeat_count_out_of_range")
    if links is None:
        problems.append("missing_dual_link_rate")
    if row["adsp"]:
        problems.append("adsp_active")
    if analysis["panic_lines"]:
        problems.append("panic")
    if (row["presentMask"] != 63 or row["changedMask"] or row["missedMask"]):
        problems.append("service_history")
    if row["panelOff"] or row["asleep"]:
        problems.append("display_inactive_at_sample")
    aux = analysis["auxiliary_terminal"]
    return dict(nominal_s=sample["nominal_s"], clock_valid=sample["timing_valid"],
                elapsed_ms=sample["elapsed_ms"], issues=problems,
                fallback_reasons=[s for bit, s in enumerate(REASONS) if row["reasonMask"] & (1 << bit)],
                panic_lines=analysis["panic_lines"], link_hz=links,
                confirms=row["fp16Latch"], repeated=row.get("repeatCount"),
                other_transfers=row["transfer"], same_slot_refusals=row["fallbackSameSlot"],
                cpu_copies=row["cpuCount"], estimated_copy_ms=row["cpuCount"] * row["cpuAvgUs"] / 1000,
                interval_count=n, span_ms=intervals["span_ms"], inclusive_hz=intervals["mean_hz"],
                within_9ms_pct=round(100 * intervals["counts"][0] / n, 3),
                within_17ms_pct=round(100 * sum(intervals["counts"][:3]) / n, 3),
                over_100ms=intervals["counts"][-1], max_interval_ms=intervals["max_us"] / 1000,
                gpu_outstanding=row["submitted"] - row["retired"],
                timer_callbacks=aux["latchCallbacks"] if aux else None,
                merged_deadlines=aux["latchMerged"] if aux else None)


def compare(before, after):
    if before["nominal_s"] != after["nominal_s"]:
        raise ValueError("Terminal samples cover different nominal durations")
    delta = None
    if not before["issues"] and not after["issues"]:
        delta = {k: round(after[k] - before[k], 3) for k in
                 ("same_slot_refusals", "cpu_copies", "estimated_copy_ms", "inclusive_hz",
                  "over_100ms", "max_interval_ms")}
        for k in ("within_9ms", "within_17ms"):
            delta[k + "_percentage_points"] = round(after[k + "_pct"] - before[k + "_pct"], 3)
    return dict(before=before, after=after, observed_display_deltas=delta,
                limits="Display intervals use independent timestamps, including inactivity. "
                       "Nominal duration does not establish the same workload or wall time. "
                       "No claim about visible FPS, energy, absence of panic or daily readiness.")


def read(path):
    with path.open("rb") as stream:
        blob = stream.read(daily.DECODER["FRAME"] * daily.DECODER["COPIES"] + 1)
    _, report = daily.DECODER["decode"](blob)
    return dict(capture_sha256=hashlib.sha256(blob).hexdigest(), **summarize(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        first, second = read(args.before), read(args.after)
        if first["capture_sha256"] == second["capture_sha256"]:
            raise ValueError("Expected two distinct captures")
        print(json.dumps(compare(first, second), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))
