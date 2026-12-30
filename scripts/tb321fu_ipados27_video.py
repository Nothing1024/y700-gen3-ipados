#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the timed video JSONL and compare it to one boot's verified AUX5."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import runpy

# Independently decoded active Y and UV bytes, excluding row padding. These
# match Tb321fuVideoSamples.h and Tb321fuVideoClips.json in patches/video.
CLIPS = (
    ("default", 264, 320, 192, 3, "fnv1a32", 2931918277),
    ("default", 265, 320, 192, 3, "fnv1a32", 1369928389),
    ("hardware", 264, 1280, 720, 30, "crc32", 0x7FC98CE4),
    ("hardware", 265, 1280, 720, 30, "crc32", 0xCED04A05),
)
SOFTWARE_CLIPS = tuple(("software", *clip[1:]) for clip in CLIPS[:2]) + CLIPS[:2]
UINTS = {"codec", "width", "height", "frames", "callbacks", "expected", "stage",
         "reference", "init_us", "decode_and_check_us", "max_frame_us"}
DELIVERY_FIELDS = (
    "sessions framesIn framesOut framesDropped framesSkipped errors unknown "
    "directSent copySent demtReplies demtErrors demtLastError dbufReplies dbufErrors dbufLastError "
    "dfrmSync dfrmAsync dfrmDecodeOrder demtMissingStatus dbufMissingStatus "
    "dfrmSyncDeferred dfrmSyncReplies dfrmAsyncReplies dbufNoSurface"
).split()
TRACE_UINTS = {"submitted", "submit_errors", "submit_flags", "callback_errors", "callback_flags"}
TRACE_STATUSES = {"submit_status", "callback_status"}
STOPS = ("thermal", "snapshot", "deadline")
BLACK_UINTS = {"width", "height", "format", "us"}
BLACK_FLAGS = {"pts", "duration", "image", "surface", "shared"}
BLACK_STATUSES = {"status", "lock", "unlock"}
FIXTURE_FIELDS = ("avcMatched", "avcPassed", "avcMismatch", "avcInvalid",
                  "hevcMatched", "hevcPassed", "hevcMismatch", "hevcInvalid")
POOL_TRIALS = ("jpeg420v", "avc420v", "avcBGRA")
POOL_FIELDS = ("format", "create", "black", "blackImage", "sharedStatus", "shared",
               "poolStatus", "surfaceKey", "allocate", "poolImage")


def _object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate video field")
    return obj


def delivery_fields(words):
    """Keep the wire format unsigned, render the two OSStatus words as signed."""
    if (not isinstance(words, list) or len(words) != len(DELIVERY_FIELDS)
            or any(type(w) is not int or not 0 <= w < 2**32 for w in words)):
        raise ValueError("Invalid VT delivery snapshot")
    fields = dict(zip(DELIVERY_FIELDS, words, strict=True))
    for name in ("demtLastError", "dbufLastError"):
        if fields[name] >= 2**31:
            fields[name] -= 2**32
    return fields


def _validate_trace(row):
    t = row["trace"]
    if (not isinstance(t, dict) or set(t) != TRACE_UINTS | TRACE_STATUSES | {"callback_image"}
            or any(type(t[k]) is not int or not 0 <= t[k] < 2**32 for k in TRACE_UINTS)
            or any(type(t[k]) is not int or not -(2**31) <= t[k] < 2**31 for k in TRACE_STATUSES)
            or type(t["callback_image"]) not in (bool, type(None))):
        raise ValueError("Invalid VT callback trace")
    # Bit 1 is kVTDecodeInfo_FrameDropped. The callback and the synchronous
    # DecodeFrame return are separate observations and may disagree.
    if (t["submitted"] > row["expected"] or t["submit_errors"] > t["submitted"]
            or t["callback_errors"] > row["callbacks"]
            or (t["callback_image"] is None) != (row["callbacks"] == 0)
            or bool(t["submit_errors"]) != bool(t["submit_status"] or t["submit_flags"] & 2)
            or bool(t["callback_errors"]) != bool(t["callback_status"] or t["callback_flags"] & 2
                                                  or t["callback_image"] is False)
            or (row["ok"] and (t["submitted"] != row["expected"] or t["submit_errors"]
                               or t["callback_errors"] or not t["callback_image"]))):
        raise ValueError("VT trace conflicts with frame counts or verdict")


def _validate_black(row):
    # This is a side observation on a failed session. Even a valid black
    # buffer is never a decoded frame and must not affect the clip verdict.
    b, t = row["black"], row.get("trace")
    if (row["mode"] not in ("default", "software") or row["stage"] != 9 or not row["status"]
            or row["callbacks"] != 1 or row["frames"] or not t
            or ("delivery" not in row and row.get("probe") != "software")
            or t["submitted"] != 1 or t["submit_errors"] or t["callback_errors"] != 1
            or t["callback_image"] is not False or t["callback_status"] != row["status"]):
        raise ValueError("Black buffer check requires a failed first output callback")
    if (not isinstance(b, dict) or set(b) != BLACK_UINTS | BLACK_FLAGS | BLACK_STATUSES | {"gate"}
            or b["gate"] not in (*STOPS, "ready", "unavailable")
            or any(type(b[k]) is not int or not 0 <= b[k] < 2**32 for k in BLACK_UINTS)
            or any(type(b[k]) not in (bool, type(None)) for k in BLACK_FLAGS)
            or any(b[k] is not None and (type(b[k]) is not int or not -(2**31) <= b[k] < 2**31)
                   for k in BLACK_STATUSES)):
        raise ValueError("Invalid black buffer fields")
    attempted = b["gate"] == "ready"
    inspected = b["status"] == 0 and b["image"] is True
    if (attempted != (b["status"] is not None) or attempted != (b["image"] is not None)
            or (not attempted and (b["us"] or b["shared"] is not None))
            or (not inspected and (b["width"] or b["height"] or b["format"] or b["surface"] is not None))
            or inspected != (b["lock"] is not None)
            or (b["lock"] == 0) != (b["unlock"] is not None)):
        raise ValueError("Black buffer result conflicts with attempted operations")


def fixture_fields(words):
    if (type(words) is not list or len(words) != len(FIXTURE_FIELDS)
            or any(type(w) is not int or w not in (0, 1) for w in words)
            or any(sum(words[i+1:i+4]) > words[i] for i in (0, 4))):
        raise ValueError("Invalid Iris fixture snapshot")
    return dict(zip(FIXTURE_FIELDS, words, strict=True))


def pool_fields(pool):
    if (type(pool) is not dict or set(pool) != {*POOL_TRIALS, "stop"}
            or pool["stop"] not in (*STOPS, "timeout", "unavailable", None)):
        raise ValueError("Invalid VT pool structure")
    skipped = False
    result = {"stop": pool["stop"]}
    for name in POOL_TRIALS:
        values = pool[name]
        if values is None:
            result[name] = None
            skipped = True
            continue
        if (skipped or type(values) is not list or len(values) != len(POOL_FIELDS)
                or any(values[i] is not None and
                       (type(values[i]) is not int or not -(2**31) <= values[i] < 2**31)
                       for i in (0, 1, 2, 4, 6, 8))
                or any(type(values[i]) not in (bool, type(None)) for i in (5, 7))
                or any(type(values[i]) is not int or values[i] not in range(4) for i in (3, 9))):
            raise ValueError("Invalid VT pool trial fields")
        fmt, create, black, image, prop, shared, get, key, allocate, buffer = values
        if (fmt is None or (fmt != 0 and create is not None)
                or (create != 0 and black is not None)
                or (black is None) != (prop is None) or (black is None) != (get is None)
                or (black != 0 and image) or (prop != 0 and shared is not None)
                or (get != 0 and allocate is not None) or (allocate is None and key is not None)
                or (allocate != 0 and buffer)):
            raise ValueError("Inconsistent VT pool trial")
        result[name] = dict(zip(POOL_FIELDS, values, strict=True))
    if skipped != (pool["stop"] is not None):
        raise ValueError("VT pool cutoff conflicts with results")
    return result


NEGOTIATION_FIELDS = ("probe", "platform", "mode", "codec", "t", "hardware", "stage",
                      "status", "skip", "steps", "host")
NEGOTIATION_MODES = ("auto", "420v", "auto-preroll", "420v-preroll")


def _signed(value):
    return type(value) is int and -(1 << 31) <= value < (1 << 31)


def _unsigned(value):
    return type(value) is int and 0 <= value < (1 << 32)


def _negotiation_step(step, hidden):
    """Validate wire fields and return the possible results of this submission."""
    if not isinstance(step, list) or len(step) != 9 or not all(
            (_signed(x) if i in (0, 3) else _unsigned(x)) for i, x in enumerate(step)):
        raise ValueError("Invalid VT submission")
    submit, flags, callbacks, status, output_flags, image, timing, fmt, verified = step
    if (image > 1 or timing > 7 or verified > 1 or (not callbacks and any(step[3:]))
            or (fmt and (not image or hidden or status or output_flags & 2 or timing != 7))
            or (verified and fmt != 875704438)):
        raise ValueError("Invalid VT callback")
    # The first callback runs before the synchronous submit returns. Its
    # failure takes precedence over a simultaneous submit error.
    if callbacks and (status or output_flags & 2):
        return {(9, status)}
    if callbacks and timing != 7:
        return {(10, 0)}
    if callbacks and image == hidden:
        return {(9, 0)}
    if callbacks and not hidden and not verified:
        return None  # The image exists but failed a format, lock or pixel check.
    if callbacks > 1:
        return {(10, 0)}
    if submit or flags & 2:
        return {(8, submit)}
    if not callbacks:
        return {(10, 0)}
    return {(0, 0)}


def _negotiation_result(row, mode, codec, previous, stopped):
    if (not isinstance(row, dict) or set(row) != set(NEGOTIATION_FIELDS)
            or row["probe"] != "negotiation" or row["platform"] != "ipados"
            or row["mode"] != mode or type(row["codec"]) is not int or row["codec"] != codec
            or (row["hardware"] is not None and type(row["hardware"]) is not bool)
            or not _unsigned(row["t"]) or row["t"] < previous
            or not _unsigned(row["stage"]) or not _signed(row["status"])):
        raise ValueError("Invalid VT negotiation session")
    stage, status, stop = row["stage"], row["status"], row["skip"]
    steps, host = row["steps"], row["host"]
    if (not isinstance(steps, list) or len(steps) > 2 or
            (host is not None and (not isinstance(host, list) or len(host) != 8
                                   or not all(map(_unsigned, host))))):
        raise ValueError("Invalid VT negotiation measurements")
    if (stage not in (*range(14), 15, 16) or (stage == 16) != (stop is not None)
            or stop not in (None, *STOPS) or (stopped and (not stop or steps))
            or (row["t"] not in range(45, 75, 5) and not
                ((not row["t"] and stop == "snapshot" and not steps) or
                 (row["t"] == 75 and stop == "deadline")))
            or (stage in (0, 1, 2, 4, 10, 15, 16) and status)
            or (stage in (1, 2, 3, 4, 5) and steps)
            or (stage in (1, 2, 3, 4, 5, 16) and row["hardware"] is not None)
            or (stage in (6, 7, 16) and len(steps) == 2)
            or (stage == 4 and not mode.startswith("420v"))
            or (not stage and len(steps) != 2)
            or (stage in (8, 9, 10, 11, 12, 13, 15) and not steps)):
        raise ValueError("Invalid VT negotiation outcome")
    preroll = mode.endswith("-preroll")
    for index, step in enumerate(steps):
        possible = _negotiation_step(step, preroll and not index)
        final = index == len(steps) - 1 and stage not in (6, 7, 16)
        if possible is None:
            if (not final or stage not in (11, 12, 13, 15)
                    or (stage == 11 and (status & 0xffffffff) != step[7])
                    or (stage != 11 and step[7] != 875704438)
                    or (stage == 12 and not status)):
                raise ValueError("Invalid VT image result")
        elif ((stage, status) if final else (0, 0)) not in possible:
            raise ValueError("VT outcome does not match the submitted sample")
    row.update(width=1280, height=720, expected=1 if preroll else 2, ok=stage == 0,
               frames=sum(s[8] for s in steps), callbacks=sum(s[2] for s in steps))
    return row


def _parse_negotiation(lines):
    rows, previous, stopped = [], 0, False
    for index, line in enumerate(lines):
        try:
            row = json.loads(line.decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid video report nesting") from exc
        _negotiation_result(row, NEGOTIATION_MODES[index // 2], 264 + index % 2, previous, stopped)
        rows.append(row)
        previous, stopped = row["t"], bool(row["skip"])
    return rows


COLOR_FIELDS = ("probe", "platform", "mode", "codec", "t", "skip", "us", "stage", "status",
                "hw_status", "hardware", "submit", "output", "pixels", "host")
COLOR_ORDER = (("imageio", 0), ("software-bgra", 0), ("auto-bgra", 0), ("auto-420v", 0),
               ("auto-bgra", 264), ("auto-bgra", 265))


def _color_array(values, length, signed=()):
    return (isinstance(values, list) and len(values) == length and
            all((_signed(x) if i in signed else _unsigned(x)) for i, x in enumerate(values)))


def _color_result(row, index, previous, elapsed, stopped):
    if (type(row) is not dict or row.keys() != set(COLOR_FIELDS) or row["probe"] != "colors"
            or row["platform"] != "ipados" or not _unsigned(row["codec"])
            or (row["mode"], row["codec"]) != COLOR_ORDER[index]
            or not _unsigned(row["t"]) or not previous <= row["t"] <= 75
            or not _unsigned(row["us"]) or not elapsed <= row["us"] < 80000000
            or not _unsigned(row["stage"]) or not _signed(row["status"])
            or row["skip"] not in (None, *STOPS)
            or (row["hardware"] is not None and type(row["hardware"]) is not bool)
            or (row["hw_status"] is not None and not _signed(row["hw_status"]))
            or (row["host"] is not None and not _color_array(row["host"], 8))
            or (row["submit"] is not None and not _color_array(row["submit"], 2, (0,)))
            or not _color_array(row["output"], 6, (1,)) or not _color_array(row["pixels"], 6, (1, 2))):
        raise ValueError("Invalid color control fields")
    stage, status, stop = row["stage"], row["status"], row["skip"]
    t, submit, prop = row["t"], row["submit"], row["hw_status"]
    if (stage not in (*range(2, 14), 0, 16) or (stopped and (stop != stopped or stage != 16))
            or (stage == 16 and not stop) or (not stop and row["us"] >= 6000000)
            or (t not in (45, 50, 55, 60) and not
                (not t and stop == "snapshot" and stage == 16 or t in (65, 70, 75) and stop))
            or (t == 75 and stop != "deadline") or (stopped and t != previous)
            or (prop != 0 and row["hardware"] is not None)):
        raise ValueError("Invalid color gate or decoder property")
    n, rc, flags, timing, image, actual = row["output"]
    layout, lock, unlock, checked, bt601, bt709 = row["pixels"]
    wanted = 875704438 if index == 3 else 1111970369
    if (timing > 7 or image > 1 or layout > 1 or (not n and any(row["output"]))
            or (actual and (not image or rc or flags & 2 or timing != 7))
            or (lock and (layout or unlock)) or (unlock and layout) or checked != layout * 48 or max(bt601, bt709) > 255
            or not layout and (bt601 or bt709) or index < 3 and bt601 != bt709):
        raise ValueError("Invalid color callback or pixel measurements")
    if submit is None:
        if n or prop is not None or row["hardware"] is not None:
            raise ValueError("VT activity without a submission")
        if stage in (2, 3, 4, 5, 16):
            if (not index and stage != 16 or any(row["pixels"]) or stage in (4, 16) and status):
                raise ValueError("Invalid color setup failure")
            expected = stage, status
        elif index or lock or unlock:
            raise ValueError("Missing color submission")
        else:
            expected = (10 if not layout else 13 if bt601 > 5 else 0), 0
    else:
        if not index or prop is None:
            raise ValueError("Unexpected color submission")
        if (not image or rc or flags & 2 or timing != 7 or actual != wanted) and any(row["pixels"]):
            raise ValueError("Unexpected pixels on unusable output")
        # The callback can run before the submit call returns. Keep its
        # measurements even if the submitter also reports an error.
        if submit[0] or submit[1] & 2:
            expected = 6, submit[0]
        elif n != 1:
            expected = 7, 0
        elif rc or flags & 2:
            expected = 8, rc
        elif not image or timing != 7:
            expected = 9, 0
        elif lock:
            expected = 11, lock
        elif unlock:
            expected = 12, unlock
        elif actual != wanted or not layout:
            expected = 10, 0
        else:
            expected = (13 if min(bt601, bt709) > 5 else 0), 0
    if (stage, status) != expected:
        raise ValueError("Color verdict does not match observations")
    row.update(width=1280 if row["codec"] else 320, height=720 if row["codec"] else 192,
               expected=1, ok=not stage and not stop, frames=int(not stage), callbacks=n)
    return row


def _parse_colors(lines):
    if len(lines) != len(COLOR_ORDER):
        raise ValueError("Expected six color controls")
    rows, previous, elapsed, stopped = [], 0, 0, None
    for index, line in enumerate(lines):
        try:
            row = json.loads(line.decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid color report nesting") from exc
        _color_result(row, index, previous, elapsed, stopped)
        rows.append(row)
        previous, elapsed, stopped = row["t"], row["us"], row["skip"]
    return rows


def parse_video(data: bytes) -> list[dict]:
    """Validate a complete video workload, retaining individual decoder failures."""
    if not isinstance(data, bytes) or not 0 < len(data) <= 4096 or not data.endswith(b"\n"):
        raise ValueError("Invalid or truncated video report")
    lines = data[:-1].split(b"\n")
    if len(lines) == 1:
        reader = Path(__file__).resolve().parents[1] / "tools/tb321fu-video27/pool_order.py"
        try:
            header = json.loads(lines[0].decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid layout nesting") from exc
        attrs = type(header) is dict and header.get("version") == 2
        return runpy.run_path(str(reader))["parse_layout"](data, attrs=attrs)
    if len(lines) == len(COLOR_ORDER):
        return _parse_colors(lines)
    if len(lines) == 8:
        # Two distinct eight-session formats. Never fall back after a parse error.
        try:
            first = json.loads(lines[0].decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid video report nesting") from exc
        if type(first) is dict and first.get("probe") == "pool_order":
            reader = Path(__file__).resolve().parents[1] / "tools/tb321fu-video27/pool_order.py"
            return runpy.run_path(str(reader))["parse_pool_order"](data)
        return _parse_negotiation(lines)
    if len(lines) != len(CLIPS):
        raise ValueError("Expected exactly four video results")
    rows = []
    compare = False
    for index, line in enumerate(lines):
        try:
            row = json.loads(line.decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid video report nesting") from exc
        if not isinstance(row, dict):
            raise ValueError("Expected video result object")
        if not index:
            compare = row.get("probe") == "software"
        mode, codec, width, height, count, checksum, reference = (SOFTWARE_CLIPS if compare else CLIPS)[index]
        required = UINTS | {checksum, "platform", "mode", "hardware", "ok", "status"}
        if compare:
            if row.get("probe") != "software" or "trace" not in row:
                raise ValueError("Mixed video comparison or missing trace")
            required.add("probe")
            if not index:
                required.add("baseline")
                if row.get("baseline") is not None:
                    delivery_fields(row["baseline"])
        elif index == len(CLIPS) - 1 and "fixture" in row:
            required.add("fixture")
            fixture_fields(row["fixture"])
            if "pool" in row:
                required.add("pool")
                pool_fields(row["pool"])
        if set(row) - {"delivery", "trace", "black", "skip"} != required:
            raise ValueError("Unknown or incomplete video fields")
        if (any(type(row[k]) is not int or not 0 <= row[k] < 2**32 for k in UINTS | {checksum})
                or type(row["status"]) is not int or not -(2**31) <= row["status"] < 2**31
                or type(row["ok"]) is not bool or type(row["hardware"]) not in (bool, type(None))):
            raise ValueError("Invalid video result type or range")
        if (row["platform"] != "ipados" or row["stage"] > 16 or
                (row["mode"], row["codec"], row["width"], row["height"], row["expected"], row["reference"])
                != (mode, codec, width, height, count, reference)):
            raise ValueError("Unexpected platform, stage or video fixture")
        mode_ok = (mode == "default" or (mode == "hardware" and row["hardware"] is True)
                   or (mode == "software" and row["hardware"] is False))
        ok = (row["stage"] == row["status"] == 0 and row["frames"] == row["callbacks"] == count
              and row[checksum] == reference and mode_ok)
        if row["ok"] != ok:
            raise ValueError("Video verdict disagrees with the reference or requested mode")
        if "delivery" in row:
            delivery_fields(row["delivery"])
        if "trace" in row:
            _validate_trace(row)
        if "black" in row:
            _validate_black(row)
        if "skip" in row:
            if (row["skip"] not in STOPS or row["stage"] != 16 or row["hardware"] is not None
                    or any(row[k] for k in ("status", "frames", "callbacks", "init_us",
                                            "decode_and_check_us", "max_frame_us"))
                    or ("trace" in row and any(row["trace"].values()))):
                raise ValueError("Skipped clip reports work or an invalid gate")
        rows.append(row)
    return rows


def _comparison(rows):
    """Bound each short session by consecutive device snapshots. Never bridge a missing read."""
    previous = rows[0]["baseline"]
    deltas, issues = {}, {}
    for row in rows:
        key = f"{row['mode']}/{row['codec']}"
        before, previous = previous, row.get("delivery")
        problems = []
        if before is None or previous is None:
            issues[key] = ["missing_snapshot"]
            continue
        a, b = delivery_fields(before), delivery_fields(previous)
        statuses = ("demtLastError", "dbufLastError")
        d = deltas[key] = {name: b[name] - a[name] for name in DELIVERY_FIELDS if name not in statuses}
        if any(value < 0 for value in d.values()):
            problems.append("counter_regression")
        if any(a[name] != b[name] for name in statuses):
            problems.append("changed_error_status")
        if row["hardware"] is None:
            problems.append("unknown_hardware")
        elif row["mode"] == "software" and row["hardware"] is True:
            problems.append("hardware_enabled")
        if row["mode"] == "software" or row["hardware"] is False:
            if any(d.values()):
                problems.append("unexpected_iris_activity")
        elif row["hardware"] is True:
            count = row["expected"]
            for name, target in (("sessions", 1), ("framesIn", count), ("framesOut", count),
                                 ("demtReplies", count)):
                if d[name] != target:
                    problems.append(name)
            for name in ("framesDropped", "framesSkipped", "errors", "unknown", "demtErrors",
                         "dbufErrors", "demtMissingStatus", "dbufMissingStatus", "dbufNoSurface"):
                if d[name]:
                    problems.append(name)
            if d["dbufReplies"] < count:
                problems.append("dbufReplies")
            if d["directSent"] + d["copySent"] != count:
                problems.append("sent")
            if d["dfrmSync"] + d["dfrmAsync"] != count:
                problems.append("dfrm")
            if d["dfrmSync"] != d["dfrmSyncReplies"] or d["dfrmAsync"] != d["dfrmAsyncReplies"]:
                problems.append("dfrm_replies")
        if problems:
            issues[key] = problems
    return {"probe": "software", "delta": deltas, "delta_issues": issues}


def evaluate(rows, aux):
    """Compare independent signals. A cumulative device count cannot identify an app."""
    failures = [f"{r['mode']}/{r['codec']}" for r in rows if not r["ok"]]
    # Every forced session plus all default sessions reporting hardware.
    accelerated = [r for r in rows if r["mode"] == "hardware" or r["hardware"] is True]
    if rows[0].get("probe") == "colors":
        # JPEG sessions do not demonstrate H.264/HEVC use of Iris.
        accelerated = [r for r in accelerated if r["codec"] in (264, 265)]
    frames = sum(r["expected"] for r in accelerated)
    expected = {"irisObserved": 1, "irisStage": 6, "irisAttach": 1, "vtStage": 2,
                "irisError": 0, "irisFirmware": 0, "irisSmmuFault": 0, "vtHostErrors": 0,
                "mediaDrops": 0, "mediaFailedSessions": 0, "vtDrops": 0, "decodeError": 0}
    minimum = {"vtSessions": len(accelerated), "decodeInputQueued": frames,
               "decodeOutputQueued": frames, "decodePayload": frames}
    if rows[0].get("probe") == "negotiation":
        # Each preroll session receives two inputs but requests one image.
        minimum["decodeInputQueued"] = 2 * len(accelerated)
    aux = aux or {}
    issues = [k for k, v in expected.items() if aux.get(k) != v]
    issues.extend(k for k, v in minimum.items() if aux.get(k, -1) < v)
    comparison = _comparison(rows) if rows[0].get("probe") == "software" else {}
    if rows[0].get("probe") == "negotiation":
        comparison["negotiation"] = [{k: r[k] for k in NEGOTIATION_FIELDS} for r in rows]
    if rows[0].get("probe") == "colors":
        comparison["colors"] = [{k: r[k] for k in COLOR_FIELDS} for r in rows]
    if rows[0].get("probe") == "pool_order":
        comparison["pool_order"] = rows
    if rows[0].get("probe") == "layout":
        # Allocation controls never override the original decoder callback.
        comparison["layout"] = rows
    if "fixture" in rows[-1]:
        comparison["fixture"] = fixture_fields(rows[-1]["fixture"])
    if "pool" in rows[-1]:
        comparison["pool"] = pool_fields(rows[-1]["pool"])
    return dict(ok=not failures and not issues and not comparison.get("delta_issues"),
                failed_clips=failures, **comparison,
                default_hardware={str(r["codec"]): r["hardware"] for r in rows if r["mode"] == "default"},
                delivery={f"{r['mode']}/{r['codec']}": delivery_fields(r["delivery"])
                          for r in rows if "delivery" in r},
                traces={f"{r['mode']}/{r['codec']}": r["trace"] for r in rows if "trace" in r},
                black={f"{r['mode']}/{r['codec']}": r["black"] for r in rows if "black" in r},
                skipped={f"{r['mode']}/{r['codec']}": r["skip"] for r in rows if r.get("skip") is not None},
                required_minimum=minimum, auxiliary_issues=issues,
                auxiliary={k: aux.get(k) for k in (*expected, *minimum, "mediaLastIoctl", "elapsedMs")},
                limits="Supply one boot only. AUX5 counts all clients. Neither this cross-check "
                       "nor the VT property establishes which decoder a third-party app uses.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, help="The complete raw JSONL from --timed-probe")
    parser.add_argument("capture", type=Path, help="A later 768-byte live snapshot or the same boot's PMSG")
    args = parser.parse_args()
    decoder = runpy.run_path(str(Path(__file__).with_name("decode-tb321fu-ipados27.py")))
    try:
        with args.video.open("rb") as stream:
            rows = parse_video(stream.read(4097))
        with args.capture.open("rb") as stream:
            raw = stream.read(decoder["FRAME"] * decoder["COPIES"] + 1)
        report = decoder["decode_live"](raw) if len(raw) == 768 else decoder["decode"](raw)[1]
        result = evaluate(rows, report.get("auxiliaryTerminal"))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
