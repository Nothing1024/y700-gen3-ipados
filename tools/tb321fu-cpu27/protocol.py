# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check the single short tb321fu-cpu27 device result, including skipped runs."""
import json
from statistics import median


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate CPU field")
    return obj


def _pair(row):
    fields = {"t", "cpu_mc", "check", "elapsed_us", "q0", "v"}
    arrays = {"ints_us", "copies_us", "thread_us"}
    if (set(row) != fields | arrays | {"platform", "ok", "status", "order"}
            or any(type(row[k]) is not int or not 0 <= row[k] <= 0xffffffff for k in fields)
            or row["v"] != 2 or row["platform"] != "ipados" or row["order"] != "BUUBUBBU"
            or row["q0"] not in (0, 9, 17, 21, 25, 33) or type(row["ok"]) is not bool):
        raise ValueError("Invalid paired CPU header")
    for name in arrays:
        a = row[name]
        if type(a) is not list or len(a) != 8 or any(type(x) is not int or not 0 <= x < 250000 for x in a):
            raise ValueError("Invalid paired CPU timings")
    status = row["status"]
    if (status not in ("ok", "qos", "timeout", "verify", "skip_snapshot", "skip_thermal")
            or row["ok"] != (status == "ok")):
        raise ValueError("Inconsistent paired CPU verdict")
    if status == "ok":
        if (row["check"] != 41986675 or not all(row["ints_us"]) or not all(row["copies_us"])
                or not sum(row["ints_us"] + row["copies_us"]) <= row["elapsed_us"] < 250000
                or any(c > w for c, w in zip(row["thread_us"], row["ints_us"]))):
            raise ValueError("Bad paired CPU reference or duration")
    elif row["elapsed_us"] or row["check"] or any(any(row[k]) for k in arrays):
        raise ValueError("Partial pair cannot be reported as a benchmark")
    if status == "skip_snapshot":
        if row["q0"] or row["t"] or row["cpu_mc"]:
            raise ValueError("Missing sample cannot have readings")
    elif status == "skip_thermal":
        if row["q0"] or row["t"] != 85 or row["cpu_mc"] > 150000:
            raise ValueError("Invalid thermal skip in paired CPU report")
    elif row["t"] not in (45, 50, 55, 75, 80, 85) or not 0 < row["cpu_mc"] < 80000:
        raise ValueError("Paired CPU run outside thermal gate")
    return row


def compare_pair(row):
    """Return paired background / user-initiated durations in acquisition order."""
    if not _pair(row)["ok"]:
        return None
    out = {}
    for key in ("ints_us", "copies_us", "thread_us"):
        x = row[key]
        if not all(x):
            continue
        ratios = [x[b] / x[u] for b, u in ((0, 1), (3, 2), (5, 4), (6, 7))]
        out[key] = dict(background_over_user=ratios, median_ratio=median(ratios),
                        user_faster_pairs=sum(r > 1 for r in ratios))
    return out


def parse_cpu(data: bytes) -> dict:
    if (not isinstance(data, bytes) or not 0 < len(data) <= 512 or
            data.count(b"\n") != 1 or not data.endswith(b"\n")):
        raise ValueError("Expected one complete CPU report")
    row = json.loads(data.decode("ascii"), object_pairs_hook=_unique)
    if isinstance(row, dict) and "v" in row:
        return _pair(row)
    if len(data) > 256:
        raise ValueError("Oversized v1 CPU report")
    numbers = {"t", "cpu_mc", "int_us", "copy_us", "check"}
    if not isinstance(row, dict) or set(row) != numbers | {"status", "ok", "platform"}:
        raise ValueError("Missing or unknown CPU fields")
    if (row["platform"] != "ipados" or type(row["ok"]) is not bool or
            any(type(row[k]) is not int or not 0 <= row[k] <= 0xffffffff for k in numbers)):
        raise ValueError("Invalid CPU platform or type")
    status = row["status"]
    if (status not in ("ok", "skip_snapshot", "skip_thermal", "timeout", "verify")
            or row["ok"] != (status == "ok")):
        raise ValueError("Inconsistent CPU verdict")
    if status == "skip_snapshot":
        if any(row[k] for k in numbers):
            raise ValueError("A missing snapshot cannot supply readings")
        return row
    if row["t"] not in (45, 50, 55, 75, 80, 85) or row["cpu_mc"] > 150000:
        raise ValueError("Invalid CPU sample")
    if status == "skip_thermal":
        if row["t"] != 85 or row["int_us"] or row["copy_us"] or row["check"]:
            raise ValueError("Thermal skip must have no workload")
        return row
    if not 0 < row["cpu_mc"] < 80000:
        raise ValueError("CPU run outside temperature gate")
    if status == "ok":
        if (row["check"] != 57099291 or not row["int_us"] or not row["copy_us"]
                or row["int_us"] + row["copy_us"] >= 250000):
            raise ValueError("Bad CPU reference or duration")
    elif row["int_us"] or row["copy_us"]:
        raise ValueError("A failed CPU run cannot report benchmark timings")
    return row
