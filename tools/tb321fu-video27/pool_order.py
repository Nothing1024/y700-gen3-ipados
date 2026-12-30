# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Strict single-IDR output pool comparison. Mac controls are explicitly opt-in."""
import json

FIELDS = frozenset("version probe platform mode codec t us query hardware stage status skip steps".split())
ORDER = (("none1", 264), ("read1", 265), ("read1", 264), ("none1", 265),
         ("read2", 264), ("none2", 265), ("none2", 264), ("read2", 265))
NV12 = 875704438
LIMIT = 10_000_000


def _object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("Duplicate output pool key")
    return value


def _int32(value, signed=False):
    return type(value) is int and (-(1 << 31) <= value < (1 << 31) if signed else 0 <= value < (1 << 32))


def _callback(step, stage, code):
    if (type(step) is not list or len(step) != 9
            or any(not _int32(x, i in (0, 3)) for i, x in enumerate(step))):
        raise ValueError("Invalid IDR submission")
    submit, flags, count, status, output, image, timing, fmt, checked = step
    if (image > 1 or timing > 7 or checked > 1 or (not count and any(step[3:]))
            or ((fmt or checked) and (status or output & ~4 or not image or timing != 7))
            or (checked and fmt != NV12)):
        raise ValueError("Invalid IDR callback")
    # First failure wins. A synchronous callback can fail before submit returns.
    if count and (status or output & ~4):
        expected = (9, status)
    elif count and timing != 7:
        expected = (10, 0)
    elif count and not image:
        expected = (9, 0)
    elif count and not checked:
        if (stage not in (11, 12, 13, 15) or (stage == 11 and code & 0xffffffff != fmt)
                or (stage != 11 and fmt != NV12) or (stage == 12 and not code)
                or (stage == 15 and code)):
            raise ValueError("Inconsistent IDR image check")
        return
    elif count > 1:
        expected = (10, 0)
    elif submit or flags & ~4:
        expected = (8, submit)
    else:
        expected = (0 if count else 10, 0)
    if (stage, code) != expected:
        raise ValueError("IDR status differs from the callback")


def _validate(row, index, platform, previous, *, layout=False):
    version = row.get("version") if type(row) is dict else None
    if (type(version) is not int or version not in (1, 2)
            or (previous and previous["version"] != version)):
        raise ValueError("Invalid or mixed output pool versions")
    fields = FIELDS | {"layout"} if layout else FIELDS
    if version == 2:
        fields = fields | ({"evidence"} if layout else {"raster"} if index else {"raster", "baseline"})
    if (set(row) != fields
            or row["probe"] != ("layout" if layout else "pool_order") or row["platform"] != platform
            or type(row["codec"]) is not int or (row["mode"], row["codec"]) != ORDER[index]
            or any(not _int32(row[k]) for k in ("t", "us", "stage")) or not _int32(row["status"], True)
            or (row["hardware"] is not None and type(row["hardware"]) is not bool)):
        raise ValueError("Invalid output pool session")
    t, us, stop = row["t"], row["us"], row["skip"]
    if version == 2 and not layout:
        for name in ("baseline", "raster"):
            value = row.get(name)
            if value is not None and (platform != "ipados" or not t or (name == "raster" and stop)
                                      or type(value) is not list or len(value) != 8
                                      or not all(_int32(word) for word in value)):
                raise ValueError("Invalid or out-of-window raster counters")
    stage, code, steps = row["stage"], row["status"], row["steps"]
    if (type(steps) is not list or len(steps) > 1 or stop not in (None, "thermal", "snapshot", "deadline")
            or (not stop and us >= LIMIT)
            or (previous and (us < previous["us"] or t < previous["t"]))
            or (previous and previous["skip"] and
                (stop != previous["skip"] or t != previous["t"] or stage != 16 or row["query"] is not None))):
        raise ValueError("Invalid output pool timing or sticky stop")
    if platform == "macos":
        if t or (stop and (stop != "deadline" or us < LIMIT)):
            raise ValueError("Unexpected Mac thermal sample")
    elif t not in range(45, 75, 5) and not (
            (not t and stop == "snapshot" and stage == 16 and row["query"] is None)
            or (t == 75 and stop == "deadline")):
        raise ValueError("Invalid device thermal sample")
    if steps:
        _callback(steps[0], stage, code)
        callbacks, images, frames = (steps[0][i] for i in (2, 5, 8))
    else:
        if (stage not in (1, 2, 3, 4, 5, 6, 7, 16) or (stage in (1, 2, 4, 16) and code)
                or (stage == 16 and not stop) or row["hardware"] is not None):
            raise ValueError("Missing IDR or unexpected hardware status")
        callbacks = images = frames = 0
    query, read = row["query"], row["mode"].startswith("read")
    if query is not None:
        if (not read or stage in (1, 2, 3, 4, 5)
                or type(query) is not list or len(query) != 2 or not _int32(query[0], True)
                or not _int32(query[1]) or query[1] > 2 or (query[0] and query[1])):
            raise ValueError("Invalid output pool property result")
    elif read and (steps or stage in (6, 7)):
        raise ValueError("Missing output pool property result")
    query_ok = None if query is None else query == [0, 1]
    decode_ok = stage == 0 and not stop
    row.update(width=1280, height=720, expected=1, callbacks=callbacks, images=images, frames=frames,
               query_ok=query_ok, decode_ok=decode_ok, ok=decode_ok and (not read or query_ok is True))


def parse_pool_order(data: bytes, *, platform="ipados") -> list[dict]:
    """Return all sessions, preserving image and pixel results even when a property read failed."""
    if (platform not in ("ipados", "macos") or type(data) is not bytes or len(data) > 4096
            or not data.endswith(b"\n") or data.count(b"\n") != 8 or b"\r" in data):
        raise ValueError("Expected eight complete output pool records")
    rows = []
    for index, line in enumerate(data[:-1].split(b"\n")):
        try:
            row = json.loads(line.decode("ascii"), object_pairs_hook=_object)
        except RecursionError as exc:
            raise ValueError("Invalid output pool nesting") from exc
        _validate(row, index, platform, rows[-1] if rows else None)
        rows.append(row)
    return rows


# The layout probe uses precisely the first no-preflight AVC session. A null
# diagnostic never means a successful decode. All times are in microseconds.
LAYOUT_FIELDS = frozenset("stop us hw_status shared pool attrs a b c".split())
LAYOUT_LIMIT = 500_000
ALLOCATION_ERRORS = (-6662, -6690)


def _layout_tuple(value, count):
    return type(value) is list and len(value) == count


def _layout_allocation(row, original):
    if not _layout_tuple(row, 6):
        raise ValueError("Invalid pool allocation shape")
    create, allocate, kind, y, uv, bottom = row
    if ((create is not None if original else not _int32(create, True))
            or (allocate is not None if create else
                not _int32(allocate, True) and (original or allocate is not None))
            or not all(_int32(n) for n in row[2:]) or kind > 3
            or kind and (create or allocate != 0)
            or (kind < 2 and (y or uv or bottom))
            or (kind >= 2 and not (1280 <= y <= 16384 and 1280 <= uv <= 16384 and bottom <= 16384))):
        raise ValueError("Invalid allocation status or surface geometry")
    # Only ordinary allocation failures can be followed by another control.
    if create or allocate:
        return (create or allocate) not in ALLOCATION_ERRORS
    return kind < 2


def _layout_evidence(row):
    d, steps, skip = row["layout"], row["steps"], row["skip"]
    match = (row["stage"] == 9 and row["status"] == -12911 and steps
             and steps[0][0] == 0 and steps[0][1] in (0, 4) and steps[0][2:4] == [1, -12911]
             and steps[0][4] in (0, 4) and steps[0][5:] == [0, 7, 0, 0])
    if d is None:
        if match and not skip:
            raise ValueError("Missing layout observation after a qualifying failure")
        return
    if not match or type(d) is not dict or set(d) != LAYOUT_FIELDS:
        raise ValueError("Layout observation without a matching first callback")
    stop, elapsed, hw = d["stop"], d["us"], d["hw_status"]
    if (not _int32(elapsed) or elapsed > row["us"]
            or stop not in (None, "budget", "thermal", "snapshot", "deadline", "error", "attributes", "resource")
            or stop in ("thermal", "snapshot", "deadline") and stop != skip
            or (stop == "budget" and elapsed < LAYOUT_LIMIT)
            or (stop is None and elapsed >= LAYOUT_LIMIT)
            or (hw is not None and not _int32(hw, True)) or (hw != 0 and row["hardware"] is not None)):
        raise ValueError("Invalid layout clock or hardware property")
    count = 0
    blocked = hw != 0
    order = ("shared", "pool", "attrs", "a", "b", "c")
    for name in order:
        value = d[name]
        if value is None:
            continue
        if blocked or name != order[count]:
            raise ValueError("Unexpected work after stop or missing layout prefix")
        count += 1
        if name in ("shared", "pool"):
            if (not _layout_tuple(value, 2) or not _int32(value[0], True)
                    or not _int32(value[1]) or value[0] and value[1]
                    or value[1] > (3 if name == "shared" else 2)):
                raise ValueError("Invalid layout property")
            blocked = value[1] not in ((1, 2) if name == "shared" else (1,))
        elif name == "attrs":
            if not _layout_tuple(value, 6) or not all(_int32(n) for n in value):
                raise ValueError("Invalid layout attribute types")
            shape, stride, plane, bottom, surface, extra = value
            if (shape not in (1, 2) or stride > 4096 or stride & (stride-1)
                    or plane > 16384 or plane & (plane-1)
                    or bottom > 32 or surface > 1 or extra > 61
                    or 3 + bool(stride) + bool(plane) + bool(bottom) + surface + extra > 64):
                raise ValueError("Invalid layout attribute limits")
        else:
            blocked = _layout_allocation(value, name == "a")
    if ((stop == "error") != blocked or stop == "attributes" and count != 2
            or stop == "resource" and count not in (2, 4)
            or stop is None and count != 6):
        raise ValueError("Layout stop contradicts completed observations")


ATTRS_FIELDS = frozenset("reason count size align extended format surface".split())


def _attrs_reason(d):
    count = d["count"]
    if count == -1:
        return "source"
    if count < 3 or count > 64:
        return "count"
    shape, length, mask = d["format"]
    if shape == 2 and length != 1:
        return "format_list"
    if d["size"][0] != 1280:
        return "width"
    if d["size"][1] != 720:
        return "height"
    if mask != 1:
        return "format"
    for value, limit, name in zip(d["align"], (4096, 16384), ("row", "plane")):
        if value != -1 and (value <= 0 or value > limit or value & (value-1)):
            return name
    left, top, right, bottom = d["extended"]
    if not -1 <= bottom <= 32:
        return "bottom"
    for value, name in zip((left, top, right), ("left", "top", "right")):
        if value not in (-1, 0):
            return name
    if d["surface"] >= 2:
        return "surface"
    raise ValueError("No failed public attribute in rejected pool")


def _rejected_attributes(row):
    d, layout = row["evidence"], row["layout"]
    if layout is None or layout["stop"] != "attributes":
        if d is not None:
            raise ValueError("Attribute evidence outside a rejected pool")
        return
    if type(d) is not dict or set(d) != ATTRS_FIELDS:
        raise ValueError("Missing or unexpected attribute evidence")
    count, surface = d["count"], d["surface"]
    if (type(count) is not int or not -1 <= count <= 65
            or type(surface) is not int or not 0 <= surface <= 3):
        raise ValueError("Invalid attribute count or surface class")
    present = int(surface != 0)
    for name, size in (("size", 2), ("align", 2), ("extended", 4)):
        values = d[name]
        if not _layout_tuple(values, size) or not all(type(x) is int and -3 <= x <= 16384 for x in values):
            raise ValueError("Invalid public numeric field")
        present += sum(x != -1 for x in values)
    fmt = d["format"]
    if not _layout_tuple(fmt, 3) or not all(type(x) is int for x in fmt):
        raise ValueError("Invalid public format evidence")
    shape, length, mask = fmt
    if (shape not in (0, 1, 2, 3)
            or shape in (0, 3) and (length or mask)
            or shape == 1 and (length != 1 or mask not in (1, 2, 4, 8))
            or shape == 2 and (not 0 <= length <= 17 or not 0 <= mask <= 31
                                or bool(mask) != (1 <= length <= 16) or bin(mask).count("1") > length)):
        raise ValueError("Impossible pixel format summary")
    present += int(shape != 0)
    if present > (0 if count in (-1, 65) else count) or d["reason"] != _attrs_reason(d):
        raise ValueError("Rejected attributes contradict the public evidence")


def parse_layout(data: bytes, *, platform="ipados", attrs=False) -> list[dict]:
    """One synchronous AVC IDR, plus failure-only metadata. No pixel or address payload."""
    if (platform not in ("ipados", "macos") or type(data) is not bytes or len(data) > 4096
            or not data.endswith(b"\n") or data.count(b"\n") != 1 or b"\r" in data):
        raise ValueError("Expected one complete layout report")
    try:
        row = json.loads(data[:-1].decode("ascii"), object_pairs_hook=_object)
    except RecursionError as exc:
        raise ValueError("Invalid layout nesting") from exc
    if (type(attrs) is not bool or type(row) is not dict or row.get("version") != (2 if attrs else 1)):
        raise ValueError("Invalid layout envelope")
    _validate(row, 0, platform, None, layout=True)
    _layout_evidence(row)
    if attrs:
        _rejected_attributes(row)
    return [row]


def parse_attrs(data: bytes, *, platform="ipados") -> list[dict]:
    """Require a v2 layout record including the bounded rejection summary."""
    return parse_layout(data, platform=platform, attrs=True)
