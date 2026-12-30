#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read one 24A446 pmsg capture or one --ips crash report. Emit only allowlisted evidence.

PID samples cannot prove launch success, responsiveness or crash causality. ReportCrash
can handle a different incident. A zero PID is a sampled absence, not an exit event.
This tool never contacts the device or correlates separate files by PID.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import runpy

DECODER = runpy.run_path(str(Path(__file__).with_name("decode-tb321fu-ipados27.py")))
CORE = DECODER["SERVICE_BITS"]
SERVICES = CORE + ("Preferences", "audiomxd", "mediaserverd", "thermalmonitord",
                   "runningboardd", "ReportCrash")
# bsd/sys/reason.h OS_REASON_* in xnu-12377.121.6. Unknowns are never echoed.
REASONS = {1: "JETSAM", 2: "SIGNAL", 3: "CODESIGNING", 6: "DYLD", 7: "LIBXPC",
           8: "OBJC", 9: "EXEC", 10: "SPRINGBOARD", 11: "TCC", 13: "COREANIMATION",
           15: "RUNNINGBOARD", 20: "WATCHDOG", 21: "METAL", 23: "GUARD",
           25: "SANDBOX", 31: "WEBKIT", 33: "MEDIA", 39: "AUDIO", 45: "BACKBOARD"}
NAMESPACES = (*REASONS.values(), "FRONTBOARD", "LIBSYSTEM", "FOUNDATION")
EXCEPTIONS = ("EXC_CRASH", "EXC_BAD_ACCESS", "EXC_BAD_INSTRUCTION", "EXC_ARITHMETIC",
              "EXC_BREAKPOINT", "EXC_RESOURCE", "EXC_GUARD", "EXC_SYSCALL")
SIGNALS = ("SIGABRT", "SIGKILL", "SIGSEGV", "SIGBUS", "SIGTRAP", "SIGILL",
           "SIGQUIT", "SIGFPE", "SIGSYS", "SIGTERM")
# Matches proc_prepareexit in zzzz-sheng-ipados27-bringup.patch. The description
# can contain personal data and is never copied. Do not treat status 0 as a crash.
EXIT = re.compile(rb"(?m)^sheng-exit: (SpringBoard|backboardd|chronod)\[[0-9]{1,10}\] "
                  rb"status 0x([a-fA-F0-9]{1,8}) reason ns ([0-9]{1,10}) code 0x[a-fA-F0-9]{1,16}:")


def _pid(value):
    if isinstance(value, str) and re.fullmatch("[0-9]{1,10}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value < 1 << 31:
        raise ValueError("Invalid PID")
    return value


def histories(rows, names):
    """Treat each series independently so a missing log line never amounts to PID zero."""
    result = {}
    for name in names:
        times, changes, absences = [], [], []
        first, previous = None, 0
        for row in rows:
            if name not in row:
                continue
            t = row["t"]
            if (type(t) is not int or not 5 <= t <= 180 or t % 5 or
                    (times and t <= times[-1])):
                raise ValueError("Invalid observation order")
            times.append(t)
            pid = _pid(row[name])
            if pid:
                if previous and pid != previous:
                    changes.append(t)
                first = first or t
                previous = pid
            elif previous:
                absences.append(t)
        if times:
            result[name] = dict(observed_s=times, first_seen_s=first,
                                absent_after_seen_s=absences, changed_s=changes)
    return result


def service_masks(timeline, terminal):
    """SUM4 changed/missed bits latch any event even when a text sample is lost."""
    rows = list(timeline)
    if terminal:
        if rows and rows[-1] == terminal:
            rows.pop()
        rows.append(terminal)
    if not rows:
        return None
    previous = {}
    for row in rows:
        ever = row["everMask"]
        if (row["version"] != 4 or row["sampleCount"] * 5 != row["t"] or
                row["t"] <= previous.get("t", 0) or ever & ~63 or
                (row["presentMask"] | row["missedMask"] | row["changedMask"]) & ~ever or
                ever & ~row["presentMask"] & ~row["missedMask"] or
                any(previous.get(k, 0) & ~row[k] for k in ("everMask", "changedMask", "missedMask"))):
            raise ValueError("Inconsistent SUM4 history")
        previous = row
    last = rows[-1]
    masks = {label: [name for i, name in enumerate(CORE) if last[label + "Mask"] & (1 << i)]
             for label in ("present", "ever", "missed", "changed")}
    return dict(**masks, observed_until_s=last["t"], samples=last["sampleCount"],
                text_rows=len(timeline), terminal=bool(terminal))


def describe(body, report):
    terminal = report.get("compact")
    daily = terminal if terminal and terminal.get("version") == 4 else None
    legacy = None
    if terminal and not daily and not terminal.get("pairClipped"):
        legacy = dict(t=terminal["t"], present=[], absent=[])
        for name in CORE:
            if name in terminal:
                legacy["present" if _pid(terminal[name]) else "absent"].append(name)

    panic, exits = None, None
    if report.get("text_ok"):
        # A decayed line can still retain its marker. Surface a disputed marker
        # without accepting the damaged text as a verified panic.
        accepted = len(report["panic_lines"])
        panic = dict(accepted=accepted, disputed=body.count(b"[TB321FU_PANIC] ") - accepted)
        # The decoder filters weak TB-G2 and panic lines but does not expose
        # per-byte confidence for other text. Decline to parse ambiguous exits.
        if report.get("uncertain_bytes") == 0:
            exits = []
            for name, status, reason in EXIT.findall(body):
                wait = int(status, 16)
                signal = wait & 127
                exits.append(dict(process=name.decode("ascii"), namespace=REASONS.get(int(reason), "other"),
                                  signal=signal or None, exit_code=None if signal else (wait >> 8) & 255))
    return dict(sum4=service_masks(report.get("dailyTimeline", []), daily),
                legacy_terminal=legacy, text_pids=histories(report.get("samples", []), CORE),
                rad1=histories(report.get("radio_samples", []), SERVICES), panic=panic, exits=exits,
                limits="Sampled absence or PID change does not prove a crash. Times are nominal seconds. "
                       "Empty histories lack observations. A null field is unavailable. "
                       "Exit logging covers only SpringBoard, backboardd and chronod in undisputed text.")


def capture(raw):
    return describe(*DECODER["decode"](raw))


def _lifetime_ms(data):
    """Keep launch-to-capture duration only. A short lifetime alone is not a launch failure."""
    try:
        start, end = (datetime.strptime(data[k], "%Y-%m-%d %H:%M:%S.%f %z")
                      for k in ("procLaunch", "captureTime"))
    except (KeyError, TypeError, ValueError):
        return None
    return round((end - start).total_seconds() * 1000) if end >= start else None


def ips(raw):
    """Single two-part IPS incident. See Apple, Interpreting the JSON format of a crash report."""
    first, _, rest = raw.partition(b"\n")
    header, data = json.loads(first), json.loads(rest)
    if not isinstance(header, dict) or header.get("bug_type") != "309" or not isinstance(data, dict):
        raise ValueError("Expected a type 309 crash report")
    if header.get("incident_id") and data.get("incident") and header["incident_id"] != data["incident"]:
        raise ValueError("Mismatched incident")
    exception, termination = data.get("exception", {}), data.get("termination", {})
    if (not isinstance(exception, dict) or not isinstance(termination, dict) or
            not (exception.get("type") or termination.get("namespace"))):
        raise ValueError("Missing incident evidence")

    def category(value, options):
        return value if value in options else "other"

    namespace = category(termination.get("namespace"), NAMESPACES)
    # Apple, Addressing watchdog terminations. SIGKILL alone is ambiguous.
    watchdog = namespace == "WATCHDOG" or (
        namespace in ("SPRINGBOARD", "FRONTBOARD", "RUNNINGBOARD") and
        termination.get("code") in (0x8badf00d, "0x8badf00d", "0x8BADF00D"))
    return dict(process=category(data.get("procName") or header.get("name"), SERVICES + ("chronod",)),
                exception=category(exception.get("type"), EXCEPTIONS),
                signal=category(exception.get("signal"), SIGNALS), namespace=namespace, watchdog=watchdog,
                lifetime_ms=_lifetime_ms(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ips", action="store_true", help="Read an Apple type 309 .ips instead of a pmsg")
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    limit = 32 << 20 if args.ips else DECODER["FRAME"] * DECODER["COPIES"]
    try:
        with args.input.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized input")
        print(json.dumps(ips(data) if args.ips else capture(data), indent=2))
    except (OSError, ValueError, RecursionError) as exc:
        # Never print input paths, JSON excerpts or raw exception text.
        print(json.dumps({"error": type(exc).__name__}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
