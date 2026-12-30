# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate one bounded report from the local iPadOS CoreVideo control."""
import json

LAYOUTS = ((320, 192, 4096, 0), (1280, 720, 4096, 16), (320, 192, 256, 0), (1280, 720, 256, 0))
GEOMETRY = ("width", "height", "alignment", "padding")
FIELDS = {*GEOMETRY, "bottom", "surface", "stride", "attrs", "values", "source", "direct", "port"}
COMMON = {"ok", "attributes", "layout", "planes", "lock", "unlock"}
CONTROLS = {"plain_420v", "surface_420v", "plain_bgra", "surface_bgra", "bytes_bgra",
            "raw_420v", "port_420v", "raw_bgra", "port_bgra"}
ALLOCATIONS = {"size16", "size4", "unformatted", "auto_bgra", "aligned_bgra"}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate CV field")
    return obj


def _unsigned(v):
    return type(v) is int and 0 <= v < 2**32


def _check(value, path, count):
    allowed = COMMON | ({"create", "surface"} if path == "source" else {"rewrap", "pixels"})
    if path == "port":
        allowed |= {"export", "import"}
    if type(value) is not list or len(value) != 4:
        raise ValueError("Invalid CV path")
    stage, rc, checked, errors = value
    if (type(stage) is not str or stage not in allowed or type(rc) is not int or not -(2**31) <= rc < 2**31
            or not _unsigned(checked) or checked > count or not _unsigned(errors) or errors > checked
            or (stage == "ok" and (rc or checked != count or errors))
            or (stage == "pixels" and (rc or checked != count or not errors))
            or (stage in {"lock", "unlock"} and not rc)
            or (stage not in {"ok", "pixels", "unlock", "planes"} and checked)
            or (stage not in {"lock", "unlock", "create", "rewrap"} and rc)
            or (path == "source" and errors)):
        raise ValueError("Inconsistent CV path")
    return stage == "ok"


def _case(row, layout):
    if (type(row) is not dict or row.keys() != FIELDS
            or not all(_unsigned(row[k]) for k in (*GEOMETRY, "bottom"))
            or tuple(row[k] for k in GEOMETRY) != layout
            or any(type(row[k]) is not bool for k in ("attrs", "values"))
            or any(type(row[k]) is not list or len(row[k]) != 2 or not all(map(_unsigned, row[k]))
                   for k in ("surface", "stride"))):
        raise ValueError("Invalid CV layout")
    w, h, _, padding = layout
    count = w * h * 3 // 2
    if not _check(row["source"], "source", count):
        for k in ("direct", "port"):
            if type(row[k]) is not list or row[k] != ["skipped", 0, 0, 0] or not all(map(_unsigned, row[k][1:])):
                raise ValueError("Missing source for CV rewrap")
        return "source"
    if (row["bottom"] != padding or row["surface"] not in ([w, h], [w, h + padding])
            or any(s < w or s % 128 for s in row["stride"])):
        raise ValueError("Inconsistent CV layout")
    direct = _check(row["direct"], "direct", count)
    port = _check(row["port"], "port", count)
    if not direct:
        return "direct"
    if not port:
        return "port"
    return "ok" if row["values"] and row["attrs"] else "dictionary"


def _controls(c):
    if (type(c) is not dict or set(c) != CONTROLS | {"page_size", "available_bytes", "memory_ok"}
            or not _unsigned(c["page_size"]) or not c["page_size"] or c["page_size"] & (c["page_size"] - 1)
            or type(c["available_bytes"]) is not int or not 0 <= c["available_bytes"] < 2**64
            or type(c["memory_ok"]) is not bool):
        raise ValueError("Invalid CV controls")
    ok = True
    for key in CONTROLS:
        result = c[key]
        if type(result) is not list or len(result) != 3:
            raise ValueError("Invalid CV control result")
        stage, code, surface = result
        kind = key.split("_")[0]
        allowed = {
            "plain": {"create"}, "bytes": {"memory", "create"},
            "surface": {"attributes", "create", "binding"},
            "raw": {"attributes", "surface", "rewrap", "binding"},
            "port": {"skipped", "export", "import", "rewrap", "binding"},
        }[kind]
        if (type(stage) is not str or stage not in allowed | {"ok", "layout"}
                or type(code) is not int or not -(2**31) <= code < 2**31 or type(surface) is not bool
                or (code and stage not in {"create", "memory", "rewrap"})
                or (surface and stage not in {"ok", "layout", "binding"})
                or (stage == "ok" and kind not in {"plain", "bytes"} and not surface)
                or (kind == "bytes" and c["memory_ok"] == (stage == "memory"))):
            raise ValueError("Contradictory CV control result")
        ok &= stage == "ok"
    for fmt in ("420v", "bgra"):
        if (c["raw_" + fmt][0] in {"attributes", "surface"}) != (c["port_" + fmt][0] == "skipped"):
            raise ValueError("Inconsistent local IOSurface round trip")
    return ok


def _size(v):
    return type(v) is int and 0 <= v < 2**64


def _iosurface(s):
    if (type(s) is not dict or s.keys() != ALLOCATIONS | {"type_ok", "maximum", "alignment", "aligned_row"}
            or type(s["type_ok"]) is not bool or not _size(s["aligned_row"])
            or any(type(s[k]) is not list or len(s[k]) != 3 or not all(map(_size, s[k]))
                   for k in ("maximum", "alignment"))):
        raise ValueError("Invalid IOSurface properties")
    ok = s["type_ok"]
    for name in ALLOCATIONS:
        record = s[name]
        if type(record) is not list or len(record) != 7:
            raise ValueError("Invalid surface allocation record")
        stage, observed, size, row, w, h, fmt = record
        if (type(stage) is not str or stage not in {"attributes", "limit", "create", "ok", "layout"}
                or type(observed) is not int or not -(2**31) <= observed < 2**31
                or not all(map(_size, record[2:6])) or not _unsigned(fmt)):
            raise ValueError("Invalid surface allocation fields")
        limited = name == "aligned_bgra" and not 256 <= s["aligned_row"] <= 1024
        if (stage == "limit" and not limited) or (limited and stage not in {"attributes", "limit"}):
            raise ValueError("Invalid surface allocation bound")
        if stage in {"attributes", "limit", "create"}:
            if any(record[2:]) or (stage != "create" and observed):
                raise ValueError("Unexpected properties on missing surface")
            ok = False
            continue
        minimum = s["aligned_row"] * 64 if name == "aligned_bgra" else 4096 if name == "size4" else 16384
        valid = size >= minimum
        if name not in {"size16", "size4"}:
            valid &= w == h == 64 and 256 <= row <= size // 64
        if name in {"auto_bgra", "aligned_bgra"}:
            valid &= fmt == int.from_bytes(b"BGRA", "big")
        if name == "aligned_bgra":
            valid &= row == s["aligned_row"]
        if (stage == "ok") != valid:
            raise ValueError("Surface layout does not match the reported stage")
        ok &= valid
    return ok


def _observation(o):
    if (type(o) is not dict or o.keys() != {"read_errno", "stats", "metal"}
            or any(type(o[k]) is not list or len(o[k]) != n
                   for k, n in (("read_errno", 5), ("stats", 5), ("metal", 8)))):
        raise ValueError("Invalid CV observation fields")
    previous = [0] * 13
    for error, stats in zip(o["read_errno"], o["stats"]):
        if (not _unsigned(error) or error >= 2**31 or type(stats) is not list
                or len(stats) != 13 or not all(map(_unsigned, stats))):
            raise ValueError("Invalid CV observation record")
        if error:
            if any(stats):
                raise ValueError("Counters present for failed CV read")
            continue
        lookups, hits, opens, root, new, new_rc, done, ok, open_rc, calls, surface, failures, last = stats
        if (hits > lookups or not ok <= done <= root <= opens or new > root or ok > new
                or not failures <= surface <= calls or (new_rc and not new)
                or bool(open_rc) != (done > ok) or bool(last) != bool(failures)
                or any((old and not cur) if i in (5, 8, 12) else old > cur
                       for i, (old, cur) in enumerate(zip(previous, stats)))):
            raise ValueError("Inconsistent CV observation counters")
        previous = stats
    valid = True
    for i in (0, 4):
        rc, buffer, backing, geometry = o["metal"][i:i+4]
        if (type(rc) is not int or not -(2**31) <= rc < 2**31
                or not all(type(x) is int and x in (0, 1) for x in (buffer, backing, geometry))
                or (not buffer and (backing or geometry)) or (rc == -(2**31) and buffer)):
            raise ValueError("Invalid CV Metal control")
        valid &= not rc and bool(buffer and geometry and (not i or backing))
    return "observe" if any(o["read_errno"]) else "ok" if valid else "metal"


TRANSFER_FIELDS = set("platform version probe t cpu_mc gpu_mc status ok elapsed_us rows".split())
ROW_FIELDS = set("stage rc dst dst_surface src src_surface checked changed max_error errors us".split())
TRANSFER_STAGES = set("source_layout source_lock source_unlock destination_layout write_lock write_unlock "
                      "matrix session transfer read_lock read_unlock pixels source_changed ok".split())


def _integer(v, low, high):
    return type(v) is int and low <= v <= high


def _transfer_row(row, index):
    if (type(row) is not dict or row.keys() != ROW_FIELDS or type(row['stage']) is not str or
            any(type(row[k]) is not bool for k in ('src', 'dst', 'src_surface', 'dst_surface')) or
            not _integer(row['rc'], -2**31, 2**31-1) or not _integer(row['us'], 0, 999999) or
            any(not _integer(row[k], 0, 3686400) for k in ('checked', 'changed', 'max_error', 'errors'))):
        raise ValueError("Invalid transfer fields")
    stage, rc = row['stage'], row['rc']
    src, dst = row['src'], row['dst']
    if ((not dst and (src or row['dst_surface'])) or (not src and row['src_surface']) or
            (index < 4 and src)):
        raise ValueError("Inconsistent buffer presence")
    if not dst:
        allowed = {'allocate', 'attributes', 'pool'} if index in (2, 3) else {'allocate'}
    elif not src:
        allowed = {'layout', 'ok'} if index < 4 else {'layout', 'source'}
    else:
        allowed = TRANSFER_STAGES
    if stage not in allowed:
        raise ValueError("Unexpected transfer stage")
    if stage not in ('allocate', 'source', 'pool', 'session'):
        want_error = stage.endswith(('_lock', '_unlock')) or stage == 'transfer'
        if bool(rc) != want_error:
            raise ValueError("Unexpected transfer return code")
    checked, changed, peak, errors = (row[k] for k in ('checked', 'changed', 'max_error', 'errors'))
    if index < 4 or stage not in ('pixels', 'ok'):
        if checked or changed or peak or errors:
            raise ValueError("Unexpected partial transfer counts")
    elif (checked != (1382400 if index == 4 else 3686400) or
          not errors <= changed <= checked or peak > 255 or bool(changed) != bool(peak) or
          (stage == 'pixels') != bool(errors) or (index == 4 and errors != changed) or
          (index == 5 and (changed-errors > 2764800 or (peak > 1 and not errors) or
                           (peak == 1 and errors > 921600)))):
        raise ValueError("Invalid visible transfer byte counts")


def _transfer(report, platform):
    if (report.keys() != TRANSFER_FIELDS or report['platform'] != platform or
            report['probe'] != 'transfer' or type(report['ok']) is not bool or
            type(report['rows']) is not list or len(report['rows']) != 6 or
            not _integer(report['t'], 0, 55) or not _integer(report['cpu_mc'], 0, 150000) or
            not _integer(report['gpu_mc'], -40000, 150000) or
            not _integer(report['elapsed_us'], 0, 78999999)):
        raise ValueError("Invalid transfer report")
    code, ok, t, cpu, gpu, us = (report[k] for k in ('status', 'ok', 't', 'cpu_mc', 'gpu_mc', 'elapsed_us'))
    if (code not in ('ok', 'failed', 'timeout', 'thermal', 'snapshot') or
            ok != (code == 'ok') or (code == 'timeout') != (us >= 1000000)):
        raise ValueError("Contradictory transfer status or duration")
    done, total, all_ok = 0, 0, True
    for i, row in enumerate(report['rows']):
        if row is None:
            continue
        if done != i:
            raise ValueError("Transfer result follows an omitted row")
        _transfer_row(row, i)
        done += 1
        total += row['us']
        all_ok &= row['stage'] == 'ok'
    if (total > min(us, 999999) or (done == 6) != (code in ('ok', 'failed')) or
            (done == 6 and ok != all_ok)):
        raise ValueError("Inconsistent transfer prefix")
    if platform == 'macos':
        if t or cpu or gpu or code in ('thermal', 'snapshot'):
            raise ValueError("Unexpected Mac temperature")
    elif not t:
        if code != 'snapshot' or cpu or gpu or us or done:
            raise ValueError("Work without a transfer snapshot")
    elif not (code == 'thermal' and t == 55 and us == 0 and done == 0):
        if t not in (45, 50, 55) or not (0 < cpu < 80000 and 0 < gpu < 80000):
            raise ValueError("Transfer began outside its temperature window")
    return report


def parse_cv(data: bytes, *, platform="ipados") -> dict:
    """Return an iPadOS report, including valid failures, or raise ValueError."""
    if (type(data) is not bytes or len(data) > 4096 or data.count(b"\n") != 1
            or not data.endswith(b"\n") or b"\r" in data):
        raise ValueError("Expected one CV line")
    try:
        report = json.loads(data.decode("ascii"), object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("Invalid CV nesting") from exc
    if type(report) is not dict or type(report.get("version")) is not int or report["version"] not in (1, 2, 3, 4, 5):
        raise ValueError("Invalid CV version")
    if platform not in ("ipados", "macos"):
        raise ValueError("Unexpected CoreVideo platform")
    if report["version"] == 5:
        return _transfer(report, platform)
    if platform != "ipados":
        raise ValueError("Mac controls are only available for the transfer table")
    fields = {"platform", "version", "cases", "ok", "status"}
    if report["version"] >= 2:
        fields.add("controls")
    elif len(data) > 2048:
        raise ValueError("Oversized legacy CV report")
    if report["version"] >= 3:
        fields.add("iosurface")
    if report["version"] == 4:
        fields.add("observe")
    if (report.keys() != fields or report["platform"] != "ipados"
            or type(report["cases"]) is not list or len(report["cases"]) != len(LAYOUTS)
            or type(report["ok"]) is not bool):
        raise ValueError("Invalid CV report")
    states = [_case(row, layout) for row, layout in zip(report["cases"], LAYOUTS)]
    if report["version"] >= 2 and not _controls(report["controls"]):
        states.append("controls")
    if report["version"] >= 3 and not _iosurface(report["iosurface"]):
        states.append("iosurface")
    if report["version"] == 4:
        states.append(_observation(report["observe"]))
    status = next((s for s in states if s != "ok"), "ok")
    if report["status"] != status or report["ok"] != (status == "ok"):
        raise ValueError("CV verdict conflicts with observations")
    return report
