#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Summarize one timed SUM4 capture. No device access or cross-boot merging."""
import argparse
import json
from pathlib import Path
import runpy

DECODER = runpy.run_path(str(Path(__file__).with_name("decode-tb321fu-ipados27.py")))
BINS = DECODER["INTERVAL_FIELDS"]
SERVICES = DECODER["SERVICE_BITS"]
FAULTS = ("dataErrors", "mapFailure", "storm", "scanOverlap", "timeout",
          "transferStatus", "rejected", "wifiError", "btError", "touchError", "pairClipped")
CUMULATIVE = ("accepted", "retire", "fp16Submit", "fp16Latch", "cpuCount", "transfer")
DISPLAY_SNAPSHOT = ("fallbackSameSlot", "fallbackSameAddress", "fallbackPinned",
                    "fallbackOther", "latchSpanMs", *BINS)


def snapshot(row):
    if row.get("version") != 4:
        raise ValueError("Expected a CRC-verified SUM4 record")
    if not (row["sampleCount"] * 5 == row["t"]):
        raise ValueError("Invalid SUM4 sampling clock")
    # A valid CRC cannot prove the clock was actually read. Older captures
    # can have a broken counter but independent display timestamps and counts.
    timing = (row["elapsedMs"] >= row["t"] * 990 and
              row["elapsedMs"] <= row["sampleCount"] * row["maxGapMs"] and
              row["maxGapMs"] >= 4950)
    recent = []
    for i, values in enumerate(row.get("recentWindows", [])):
        if values and timing and values[0] >= 4950:
            duration, frames = values
            recent.append(dict(sample=row["sampleCount"] - 4 + i, duration_ms=duration,
                               fp16Latch=frames, confirmations_per_second=round(frames * 1000 / duration, 3)))
    mask = row["everMask"]
    if mask & ~63 or any(row[k] & ~mask for k in ("presentMask", "missedMask", "changedMask")):
        raise ValueError("Invalid service history")
    # The histogram and the counters are published separately by the display
    # workloop. Do not compute rates across an interrupted snapshot.
    n = sum(row[k] for k in BINS)
    valid = (n == max(0, row["fp16Latch"] - 1) and
             row["fp16Latch"] <= row["fp16Submit"] and
             (not n or row["latchSpanMs"] > 0))
    return {
        "sample": row["sampleCount"], "nominal_s": row["t"], "timing_valid": timing,
        "elapsed_ms": row["elapsedMs"] if timing else None,
        "max_sampling_gap_ms": row["maxGapMs"] if timing else None,
        "recent_windows": recent,
        "services": {k: [name for i, name in enumerate(SERVICES) if row[k] & (1 << i)]
                     for k in ("presentMask", "everMask", "missedMask", "changedMask")},
        "nonzero_counters": {k: row[k] for k in FAULTS if row[k]},
        "gpu": {k: row[k] for k in ("submitted", "retired", "fenceWaits")},
        "display": {k: row[k] for k in (
            "accepted", "retire", "transfer", "fp16Submit", "fp16Latch", "cpuCount",
            "cpuAvgUs", "latchAvgUs", "latchMaxUs", "best32DeciHz", "reasonMask", "pipeCheck",
            "fallbackSameSlot", "fallbackSameAddress", "fallbackPinned", "fallbackOther",
            "panelOff", "asleep", "repeatConfirmed", "repeatCount", "link1_mHz", "link2_mHz") if k in row},
        "intervals": (dict(counts=[row[k] for k in BINS], span_ms=row["latchSpanMs"],
                           max_us=row["maxIntervalUs"],
                           mean_hz=round(1000 * n / row["latchSpanMs"], 3) if n else None)
                      if valid else None),
        "peripherals": {k: row[k] for k in ("usb", "usbHalt", "adsp", "brightness", "blWrites",
                                              "hidReady", "touchFrames", "en0", "btActive")},
        "readings": {k: row[k] for k in ("cpuMaxMC", "gpuMC", "batteryMC", "batteryMV", "batteryMA",
                                         "batteryMW", "online", "batteryPercent", "fwStatus",
                                         *(f"d{i}{suffix}" for i in range(4) for suffix in ("MHz", "Busy")))
                     if k in row},
    }


def sampled_peaks(rows):
    """Only use valid measured fields. A sparse sample maximum can miss the true peak."""
    result = {}
    for key in ("cpuMaxMC", "gpuMC", "batteryMC"):
        samples = [(r[key], r["t"]) for r in rows if key in r]
        if samples:
            value, at = max(samples, key=lambda pair: pair[0])
            result[key] = dict(milliC=value, nominal_s=at, observations=len(samples))
    return result


def describe(report):
    terminal = report.get("compact")
    timeline = report.get("dailyTimeline", [])
    if not terminal and not timeline:
        raise ValueError("No verified daily record")
    final = snapshot(terminal) if terminal else None
    windows, samples, missing = [], [], []
    previous = None
    for row in timeline:
        s = snapshot(row)
        last = previous["sampleCount"] if previous else 0
        if s["sample"] <= last:
            raise ValueError("Repeated or out-of-order sample")
        missing.extend(range(last + 1, s["sample"]))
        if previous:
            ms = row["elapsedMs"] - previous["elapsedMs"]
            if ms <= 0 or any(row[k] < previous[k] for k in CUMULATIVE):
                raise ValueError("Clock or cumulative counters moved backwards")
            coherent = s["intervals"] is not None and samples[-1]["intervals"] is not None
            if coherent and any(row[k] < previous[k] for k in DISPLAY_SNAPSHOT):
                raise ValueError("Display snapshot moved backwards")
            if last + 1 == s["sample"] and coherent and s["timing_valid"] and samples[-1]["timing_valid"]:
                counts = {k: row[k] - previous[k] for k in ("accepted", "retire", "fp16Latch", "cpuCount")}
                windows.append(dict(end_ms=s["elapsed_ms"], duration_ms=ms, **counts,
                                    confirmations_per_second=round(counts["fp16Latch"] * 1000 / ms, 3)))
        samples.append(s)
        previous = row
    # Keep the separate text ring and reset record distinct. A missing time
    # slice, even one matching the reset timestamp, must not be fabricated.
    agrees = None
    if terminal and timeline:
        match = next((row for row in timeline if row["sampleCount"] == terminal["sampleCount"]), None)
        if match is not None:
            agrees = match == terminal
    # Count matching records once and do not silently merge conflicting samples.
    measured = timeline + ([terminal] if terminal and agrees is None else [])
    return dict(terminal=final, text_samples=samples, matching_terminal=agrees,
                sampled_peaks=sampled_peaks(measured) if agrees is not False else None,
                radio_samples=report.get("radio_samples", []),
                auxiliary_terminal=report.get("auxiliaryTerminal") if final else None,
                auxiliary_samples=report.get("auxiliaryTimeline", []),
                missing_text_before_last=missing, adjacent_windows=windows, interval_names=BINS,
                panic_lines=len(report.get("panic_lines", [])) if report.get("text_ok") else None,
                limits="Intervals include idle gaps and fallback. Window rates count hardware confirmations. "
                       "Samples cannot establish motion, frame loss, battery life or continuous service uptime.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    try:
        with args.capture.open("rb") as file:
            _, report = DECODER["decode"](file.read(DECODER["FRAME"] * DECODER["COPIES"] + 1))
        print(json.dumps(describe(report), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
