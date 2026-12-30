# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Accept only one bounded iPadOS FFmpeg software-control result."""
import json

CRC = (0x7FC98CE4, 0xCED04A05)
# Running NV12 CRC after 0..30 verified frames, including the empty prefix.
HD_PREFIX = (
    (
        0x00000000, 0x5398afa8, 0xe44820ef, 0x9d2b24fb, 0xf8197590, 0xd39aa73e,
        0xaf7ef28c, 0xf6e82b14, 0xd2e52d0a, 0x5ccd0a0f, 0x1fb1b5c8, 0x6a080ea7,
        0x76f72de3, 0x082e8d2f, 0x3de3ca9f, 0xa992fe62, 0x71e0020d, 0x538d6ea1,
        0x3d75a81e, 0x4e23b421, 0x179a8c4b, 0x726e2522, 0xd8be93e5, 0x4a3ec553,
        0x9e390fd9, 0xb13dc7c8, 0x8b40bbdf, 0x532948ba, 0x60ba57cf, 0x1c43d931,
        0xc23d2372,
    ),
    (
        0x00000000, 0x848353e4, 0xbb8f5d1c, 0x00c94ef0, 0xa8b337b3, 0xf42dccd8,
        0x9ba2f4ac, 0x24106739, 0x2d6f0cb5, 0xdb443ec4, 0x269e5d54, 0x748bf5e1,
        0x42b5b2de, 0xabfdca15, 0x055e487e, 0x00c4a7a5, 0x416dc3ee, 0x26be1f43,
        0xe6bcdbf1, 0xf9637927, 0xf544d6f4, 0x45fd611b, 0x8d434d72, 0xf123a088,
        0xd0ca71da, 0xbcce01db, 0x74c53bca, 0x195abaf4, 0x61cf5dd5, 0xcb65a967,
        0x77217939,
    ),
)
# Running RGBA CRC after 0..30 checked, released images (hd/checks.json rgbPrefix).
RGB_PREFIX = (
    (
        0x00000000, 0x96f3bfd6, 0xc3137c33, 0x76163225, 0xcd80955f, 0xacc3e5d8,
        0xb81cd841, 0x58eae623, 0x7e984a5e, 0x1532f712, 0xe55bb58c, 0xedaecff3,
        0x4863389b, 0x100aecc3, 0x554026ad, 0x2b4eb5e9, 0xc553a047, 0x7a57b9fd,
        0x78348cc9, 0x28c8af24, 0x39e8c569, 0xacce4cf8, 0xc0dcfaf8, 0xeea6ef06,
        0xfe35dac5, 0x8eada30e, 0x6f49a5d2, 0x46eea284, 0x73dcfd75, 0xd44a64d1,
        0xb862e2cc,
    ),
    (
        0x00000000, 0x39f46def, 0xbac3bd38, 0x7ff92e35, 0x33e0936b, 0x500adb04,
        0xc70c6ee8, 0xf66984e4, 0xadddce57, 0xa2da39d5, 0x02e569f0, 0x2393ee9e,
        0x4946f2ee, 0x77499570, 0x5b602435, 0x432f7eb1, 0x4d2deb73, 0x33b2ac5c,
        0x0960f141, 0xc41be18f, 0xc5b4e9a7, 0xa8af273d, 0xf7995d1c, 0x4f2a3fa2,
        0xebe55868, 0xbe33721e, 0x32e9ca56, 0x8491fb89, 0x3e01d3b1, 0xbafa1127,
        0x4e3d7a83,
    ),
)
ENGINES = {1: "ffmpeg-9.0.2-software", 2: "ffmpeg-9.0.2-neon", 3: "ffmpeg-9.0.2-neon",
           4: "ffmpeg-9.0.2-neon", 5: "ffmpeg-9.0.2-neon", 6: "ffmpeg-9.0.2-neon",
           7: "ffmpeg-9.0.2-neon", 8: "ffmpeg-9.0.2-neon", 9: "ffmpeg-9.0.2-neon",
           10: "ffmpeg-9.0.2-neon", 11: "ffmpeg-9.0.2-neon", 12: "ffmpeg-9.0.2-neon",
           13: "ffmpeg-9.0.2-neon", 14: "ffmpeg-9.0.2-neon"}
RGBA_CRC = (0x96f3bfd6, 0x39f46def)
CORE_FRAMES = (1, 4, 8, 16, 24, 30)
HALT = {"thermal", "snapshot", "timeout"}
PRECHECK_ERRORS = {"asset_error": "asset", "url_error": "url"}
FAIL = {"alloc", "decoder", "open", "packet", "send", "receive", "order", "layout", "crc", "count"}
KEYS = {"platform", "version", "engine", "status", "ok", "t", "cpu_mc", "clips"}
METRICS = {"error", "frames", "checked", "crc32", "elapsed_us"}


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Repeated software decoder field")
    return obj


def _check_cores(cores, clips):
    # Instantaneous samples after successful verification, not frame residency.
    # An unavailable query (?) is distinct from a frame never reached (.).
    if type(cores) is not str or len(cores) != 2 * len(CORE_FRAMES):
        raise ValueError("Invalid decoder CPU sample shape")
    for i, clip in enumerate(clips):
        for j, frame in enumerate(CORE_FRAMES):
            allowed = "01234567?" if frame <= clip["frames"] else "."
            if cores[i * len(CORE_FRAMES) + j] not in allowed:
                raise ValueError("CPU sample disagrees with verified frame count")


QOS_FIRST = ("pxkeep", "pxuser")
MAP_FIRST = ("pxstay", "pxmove")
PREP_STEPS = ("pxprep", "px420v")
MAP_STEPS = (*MAP_FIRST, "pxhevc", *PREP_STEPS)
QOS_STEPS = QOS_FIRST + MAP_STEPS
HEVC_LEADS = ("hevc1", "pxhevc", *PREP_STEPS)


def _allocation_codec(first):
    # Only the older hevc1 control follows HEVC's first allocation.
    # pxhevc and the preparation controls reverse the order but keep the AVC-only packet observations.
    return 265 if first == "hevc1" else 264


def _check_pixel_map(core, clips, *, sample420=False):
    # Each observation follows one completed output. A verified source can
    # still have an unfinished image, with no CPU observation for that slot.
    if type(core) is not str or len(core) != 60:
        raise ValueError("Invalid software image CPU map shape")
    for i, clip in enumerate(clips):
        block = core[30*i:30*(i+1)]
        n = len(clip["buf_end_us" if sample420 else "rgb_end_us"])
        if any(x not in "01234567?" for x in block[:n]) or block[n:] != "." * (30-n):
            raise ValueError("CPU observations disagree with completed images")


def _check_pixel_qos(q, clips, step):
    # The requested thread class and two core endpoints per clip do not
    # establish effective priority or CPU residency. -1 means unavailable.
    if type(q) is not list or len(q) != 10 or any(type(v) is not int for v in q):
        raise ValueError("Invalid software pixel QoS observation")
    if all(c["stage"] == "skipped" for c in clips):
        if q != [-1, 0] + [-1] * 8:
            raise ValueError("QoS observations without software work")
        return
    original, relative, during, after = q[:4]
    # An unspecified initial class cannot be explicitly restored. The
    # active-request worker returns to background in that case and exits.
    expected = (25, original or 9) if step in ("pxuser", "pxmove", "pxhevc", *PREP_STEPS) else (original, original)
    if (original not in (0, 9, 17, 21, 25, 33) or not -15 <= relative <= 0 or
            original == 0 and relative != 0 or (during, after) != expected):
        raise ValueError("Unexpected software thread class transition")
    for clip, offset in zip(clips, (4, 7), strict=True):
        cpu, start, end = q[offset:offset+3]
        if (clip["stage"] == "skipped" and (cpu, start, end) != (-1, -1, -1) or
                not -1 <= cpu <= clip["elapsed_us"] or not -1 <= start <= 7 or not -1 <= end <= 7):
            raise ValueError("Invalid software thread CPU or endpoint")


_DIGITS36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _frame36(value):
    return "".join(_DIGITS36[value // p % 36] for p in (36**4, 36**3, 36**2, 36, 1))


def color_to_wire(clip, *, spans=False):
    """Repack a normalized v6 or v7 clip for offline replay without changing the caller's record."""
    if (type(spans) is not bool or type(clip) is not dict or "frame_end_hex" in clip or "ends36" in clip or
            type(clip.get("frames")) is not int or
            not 0 <= clip["frames"] <= 30 or type(clip.get("frame_end_us")) is not list or
            len(clip["frame_end_us"]) != clip["frames"] or
            any(type(x) is not int or not 0 < x < 40000000 for x in clip["frame_end_us"])):
        raise ValueError("Invalid normalized software frame times")
    result = clip.copy()
    ends = result.pop("frame_end_us")
    if spans:
        result["ends36"] = "".join(_frame36(x) for x in ends)
    else:
        result["frame_end_hex"] = "".join(f"{x:07x}" for x in ends)
    return result


def pixels_to_wire(clip, *, sample420=False):
    """Repack the two clocks of one normalized output mode without changing the input."""
    result = color_to_wire(clip, spans=True)
    output = "buf" if sample420 else "rgb"
    other = "rgb" if sample420 else "buf"
    times = result.pop(output + "_end_us", None)
    if (type(sample420) is not bool or output + "36" in result or
            any(other + suffix in result for suffix in ("36", "_end_us", "_crc32")) or
            type(times) is not list or result["frames"] - len(times) not in (0, 1) or
            any(type(x) is not int or not 0 < x < 40000000 for x in times)):
        raise ValueError("Invalid normalized 420v clock" if sample420 else "Invalid normalized RGBA clock")
    result[output + "36"] = "".join(_frame36(x) for x in times)
    return result


def _unpack_pixels(clip, index, *, sample420=False):
    output = "buf" if sample420 else "rgb"
    failure = "sbuf" if sample420 else "rgba"
    prefix = HD_PREFIX if sample420 else RGB_PREFIX
    for wire, key in (("ends36", "frame_end_us"), (output + "36", output + "_end_us")):
        text = clip.pop(wire)
        if (type(text) is not str or len(text) > 150 or len(text) % 5 or
                any(c not in _DIGITS36 for c in text)):
            raise ValueError("Invalid software image clock encoding")
        clip[key] = [int(text[j:j+5], 36) for j in range(0, len(text), 5)]
    ends, times, stage = clip["frame_end_us"], clip[output + "_end_us"], clip["stage"]
    crc = clip[output + "_crc32"]
    gap = len(ends) - len(times)
    # Only the final verified source can lack its output, on a stop or output failure.
    if (len(ends) != clip["frames"] or gap not in (0, 1) or
            (stage == failure and not gap) or (gap and stage not in HALT | {failure}) or
            type(crc) is not int or crc != prefix[index][len(times)] or
            any(not ends[n] < t <= clip["elapsed_us"] or n+1 < len(ends) and t >= ends[n+1]
                for n, t in enumerate(times))):
        label = "420v" if sample420 else "RGBA"
        raise ValueError(f"Invalid {label} completion count, checksum or ordering")


def _check_spans(detail, elapsed):
    # Seven non-overlapping wall totals are floored independently, so at
    # most six microseconds can be lost. The CPU clock overlaps all seven.
    if (type(detail) is not list or len(detail) != 8 or
            any(type(x) is not int or x < 0 for x in detail[:7]) or
            not 0 <= elapsed - sum(detail[:7]) <= 6 or
            detail[7] is not None and (type(detail[7]) is not int or not 0 <= detail[7] <= elapsed)):
        raise ValueError("Invalid software color spans")


def _unpack_color(clip, index, spans):
    text = clip.pop("ends36" if spans else "frame_end_hex")
    width, base = (5, 36) if spans else (7, 16)
    frames = clip["frames"]
    if (type(text) is not str or len(text) != frames * width or
            any(c not in _DIGITS36[:base] for c in text)):
        raise ValueError("Invalid software frame time encoding")
    ends = clip["frame_end_us"] = [int(text[j:j+width], base) for j in range(0, len(text), width)]
    rgba = clip["rgba"]
    if not frames:
        if rgba is not None or clip["stage"] == "rgba":
            raise ValueError("Color conversion before the first verified frame")
        return
    if (type(rgba) is not list or len(rgba) != (5 if spans else 4) or type(rgba[0]) is not str or
            any(type(x) is not int for x in rgba[1:4])):
        raise ValueError("Invalid software color fields")
    step, crc, us, kib = rgba[:4]
    # This job follows the first frame marker and ends before frame 2
    # or cleanup. The difference of floored endpoints covers its floor.
    until = ends[1] if frames > 1 else clip["elapsed_us"]
    if not 0 <= crc < 2**32 or not 0 <= us <= until - ends[0]:
        raise ValueError("Invalid software color clock or checksum")
    if step == "ok":
        if (clip["stage"] == "rgba" or not us or crc != RGBA_CRC[index] or
                kib != -1 and not 1 <= kib <= 2147483647):
            raise ValueError("Invalid software color success")
        if spans:
            _check_spans(rgba[4], us)
        return
    if spans and rgba[4] is not None:
        raise ValueError("Color spans for an incomplete operation")
    if frames != 1 or kib != -1 or clip["error"]:
        raise ValueError("Unexpected software color failure")
    if step in HALT:
        if clip["stage"] != step or crc or us:
            raise ValueError("Invalid software color interruption")
    elif (clip["stage"] != "rgba" or step not in ("input", "alloc", "guard", "pixels", "image") or
          (step in ("input", "alloc", "guard") and crc) or (step == "image") != (crc == RGBA_CRC[index])):
        raise ValueError("Invalid software color failure stage")


def _validate(line, *, host=False, hevc_first=False, early_asset=False, local_url=False,
              cost=False, cores=False, color=False, spans=False, pixels=False, qos_step=None):
    if (not isinstance(line, bytes) or len(line) > 1536 or not line.endswith(b"\n") or
            line.count(b"\n") != 1 or any(b < 32 or b > 126 for b in line[:-1])):
        raise ValueError("Expected one bounded software decoder line")
    try:
        r = json.loads(line, object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("Malformed decoder line") from exc
    if qos_step is not None and qos_step not in QOS_STEPS:
        raise ValueError("Unknown software pixel QoS mode")
    keys = KEYS | {"prep_us"} if cost else KEYS
    if qos_step:
        keys = keys | {"qos"}
    if qos_step in MAP_STEPS:
        keys = keys | {"core"}
    if cores:
        keys = keys | {"cores"}
    if (type(r) is not dict or r.keys() != keys or
            r["platform"] != ("macos" if host else "ipados") or
            any(type(r[k]) is not int for k in ("version", "t", "cpu_mc")) or
            r["version"] not in ENGINES or (r["version"] in (4, 5, 6, 7)) != cost or
            (r["version"] in (5, 6, 7)) != cores or (r["version"] in (6, 7)) != color or
            (r["version"] == 7) != spans or (r["version"] in (8, 9, 10, 11, 12, 13, 14)) != pixels or
            (r["version"] == 10) != (qos_step in QOS_FIRST) or
            (r["version"] == 11) != (qos_step in MAP_FIRST) or
            (r["version"] == 12) != (qos_step == "pxhevc") or
            (r["version"] == 13) != (qos_step == "pxprep") or
            (r["version"] == 14) != (qos_step == "px420v") or
            pixels and (hevc_first or local_url or (r["version"] in (9, 10, 11, 12, 13, 14)) != early_asset) or
            r["engine"] != ENGINES[r["version"]] or
            type(r["status"]) is not str or r["status"] not in HALT | {"decode", "library", *PRECHECK_ERRORS, "ok", "qos_error"} or
            type(r["ok"]) is not bool or r["ok"] != (r["status"] == "ok") or
            type(r["clips"]) is not list or len(r["clips"]) != 2):
        raise ValueError("Unexpected software decoder metadata")
    status = r["status"]
    hd = r["version"] in (3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)
    sample420 = qos_step == "px420v"
    fail = FAIL | {"sbuf" if sample420 else "rgba"} if color or pixels else FAIL
    fields = METRICS | {"codec", "stage"}
    if pixels:
        fields.update(("ends36", "buf36", "buf_crc32") if sample420 else ("ends36", "rgb36", "rgb_crc32"))
    elif color:
        fields.update(("ends36" if spans else "frame_end_hex", "rgba"))
    elif hd:
        fields.add("frame_end_us")
    if cost:
        fields.update(("cost_us", "prefix16_us"))
    stages = []
    # The report is always [AVC, HEVC]. Check halts and skips in run order.
    for i in ((1, 0) if hevc_first or qos_step in ("pxhevc", *PREP_STEPS) else (0, 1)):
        clip = r["clips"][i]
        if (type(clip) is not dict or clip.keys() != fields or
                any(type(clip[k]) is not int for k in METRICS | {"codec"}) or clip["codec"] != 264 + i or
                type(clip["stage"]) is not str or clip["stage"] not in fail | HALT | {"ok", "skipped"} or
                not -(2**31) <= clip["error"] <= 0 or not 0 <= clip["frames"] <= 30 or
                clip["checked"] != clip["frames"] * (3110400 if hd else 1382400) or not 0 <= clip["crc32"] < 2**32 or
                not 0 <= clip["elapsed_us"] < 40000000 or (not clip["frames"] and clip["crc32"])):
            raise ValueError("Invalid software clip counters")
        if pixels:
            _unpack_pixels(clip, i, sample420=sample420)
        elif color:
            _unpack_color(clip, i, spans)
        if hd:
            ends = clip["frame_end_us"]
            if (type(ends) is not list or len(ends) != clip["frames"] or
                    any(type(v) is not int or not 0 < v <= clip["elapsed_us"] for v in ends) or
                    any(a >= b for a, b in zip(ends, ends[1:])) or
                    clip["crc32"] != HD_PREFIX[i][clip["frames"]]):
                raise ValueError("Invalid 1080p decoded prefix or timing")
        stage = clip["stage"]
        if (stage == "ok" and (clip["frames"] != 30 or clip["crc32"] != (HD_PREFIX[i][-1] if hd else CRC[i]) or not clip["elapsed_us"]) or
                stage == "skipped" and any(clip[k] for k in METRICS) or
                stage in {"open", "send", "receive"} and not clip["error"] or
                stage not in {"open", "send", "receive", "packet"} and clip["error"] or
                stage in {"decoder", "alloc", "open"} and clip["frames"] or
                stage in HALT and stage != status or
                stages and stages[-1] in HALT | {"skipped"} and stage != "skipped"):
            raise ValueError("Unexpected software clip stage")
        stages.append(stage)
    if cores:
        _check_cores(r["cores"], r["clips"])
    if qos_step:
        _check_pixel_qos(r["qos"], r["clips"], qos_step)
    if qos_step in MAP_STEPS:
        _check_pixel_map(r["core"], r["clips"], sample420=sample420)
    untouched = stages == ["skipped", "skipped"]
    if (status == "ok" and stages != ["ok", "ok"] or
            status == "decode" and ("skipped" in stages or not fail.intersection(stages)) or
            status == "library" and not untouched or
            status == "qos_error" and (not qos_step or not untouched) or
            early_asset and local_url or
            status in PRECHECK_ERRORS and (not hd or hevc_first or not untouched or
                PRECHECK_ERRORS[status] != ("asset" if early_asset else "url" if local_url else None)) or
            status in {"snapshot", "thermal"} and stages[-1] not in {status, "skipped"} or
            status != "timeout" and sum(c["elapsed_us"] for c in r["clips"]) > 1500000):
        raise ValueError("Contradictory software decode outcome")
    t, cpu = r["t"], r["cpu_mc"]
    if host:
        if t or cpu or status in {"snapshot", "thermal"}:
            raise ValueError("Unexpected control sample")
    elif t == 0:
        if cpu or status != "snapshot" or not untouched:
            raise ValueError("Missing initial thermal sample")
    elif (t not in {45, 50, 55} or not 0 <= cpu <= 150000 or
          (not 0 < cpu < 80000 and not (t == 55 and status == "thermal" and untouched))):
        raise ValueError("Unsafe decoder start")
    return r


def parse_swdecode(line):
    return _validate(line)


# The first three counters are emitted before decoding, then frame numbers
# 1, 10, 20 and 30 and a release marker. A marker alone is never a terminal.
MARK_KEYS = {"p", "step", "t", "cpu_mc", "codec", "n", "crc32", "us"}
MARK_STEPS = {"start", "gate", "open", "send", "receive", "frame", "done"}
CHECKPOINTS = (1, 10, 20, 30)
# First packet of the designated 1080p clip only. A failed send can precede any buffer request.
ALLOC_NEXT = {
    "request": {"buffer": "allocating", "reject": "rejected"},
    "allocating": {"ready": "allocated", "denied": "failed"},
    "allocated": {"sent": "accepted", "reject": "rejected"},
    "failed": {"reject": "rejected"},
    "accepted": {"receive": "frame"},
}
ALLOC_STEPS = MARK_STEPS | {"memory", "base8", "hevc1", "init", "buffer", "ready", "denied", "sent", "reject"}


# Only the single-threaded, first H.264 send in the parts control has these
# callbacks. Rejection is possible before, between or after them.
PARTS_NEXT = {**ALLOC_NEXT,
              "allocated": {"slice": "inside", "reject": "rejected"},
              "inside": {"mark": "marked", "reject": "rejected"},
              "marked": {"sent": "accepted", "reject": "rejected"}}
COST_FIRST = ("cost", "cores", "color", "spans")
PIXEL_FIRST = ("pixels", "pxasset", *QOS_STEPS)
PARTS_FIRST = ("parts", *PIXEL_FIRST, "asset", "url", *COST_FIRST)
MEMORY_FIRST = ("memory", "base8", "hevc1", *PARTS_FIRST)
PARTS_STEPS = ALLOC_STEPS | {*PARTS_FIRST, "slice", "mark"}


def _check_prep(prep, interval):
    # dispatch, file, init and cleanup partition part of asset wall time.
    # The thread clock is nested in init and may be unavailable.
    if (type(prep) is not list or len(prep) != 6 or
            any(type(v) is not int or not 0 <= v < 1500000 for v in prep[:5]) or
            not sum(prep[1:5]) <= prep[0] <= interval or
            prep[5] is not None and (type(prep[5]) is not int or not 0 <= prep[5] <= prep[3])):
        raise ValueError("Invalid software asset preparation times")


def _check_marks(marks, host):
    first = marks[0].get("step") if marks and type(marks[0]) is dict else None
    memory = first in MEMORY_FIRST
    first_codec = 265 if first in HEVC_LEADS else 264
    allocation_codec = _allocation_codec(first)
    parts = first in PARTS_FIRST
    states = PARTS_NEXT if parts else ALLOC_NEXT
    retries = 0
    alloc = memory or first == "init"
    if not 1 <= len(marks) <= (23 if parts else 21 if alloc else 18):
        raise ValueError("Missing or excessive software progress")
    clock = (0, 0)
    phase, codec, count, previous = (first if memory else "init" if alloc else "start"), 0, 0, 0
    for index, m in enumerate(marks):
        sampled = (memory and type(m) is dict and (m.get("step") == "done" or
                   m.get("codec") == allocation_codec and m.get("step") in ("send", "buffer", "ready", "denied", "sent", "reject")))
        if parts and type(m) is dict and m.get("step") in ("slice", "mark"):
            sampled = True
        keys = MARK_KEYS | {"kib"} if sampled else MARK_KEYS
        # Both preparation controls require the vector on the first HEVC open.
        prep_open = first in PREP_STEPS and index == 2
        if prep_open:
            keys = keys | {"prep"}
        if parts and sampled:
            keys = keys | {"retry"}
            used = m.get("retry")
            if type(used) is not int or not retries <= used <= 1:
                raise ValueError("Invalid write retry observation")
            retries = used
        if (type(m) is not dict or m.keys() != keys or m["p"] != ("macos" if host else "ipados")
                or type(m["step"]) is not str or m["step"] not in (PARTS_STEPS if parts else ALLOC_STEPS if alloc else MARK_STEPS)
                or any(type(m[k]) is not int for k in MARK_KEYS - {"p", "step"})
                or not previous <= m["us"] < 40000000 or not 0 <= m["n"] <= 30):
            raise ValueError("Invalid software progress field")
        if prep_open:
            _check_prep(m["prep"], m["us"] - previous)
        if sampled:
            # One [physical footprint, remaining allowance] pair. Never treat
            # an unavailable budget as a zero-byte allowance.
            values = m["kib"]
            if (type(values) is not list or len(values) != 2 or
                    any(type(v) is not int or (v != -1 and not 1 <= v <= 2147483647) for v in values)):
                raise ValueError("Invalid self memory observation")
        step, n, previous = m["step"], m["n"], m["us"]
        if m["codec"] != codec:
            raise ValueError("Unexpected decoder order")
        if step == "gate" and not host:
            clock = (m["t"], m["cpu_mc"])
            if clock[0] not in (45, 50, 55) or not 0 < clock[1] < 80000:
                raise ValueError("Invalid software progress gate")
        if clock != (m["t"], m["cpu_mc"]):
            raise ValueError("Software progress clock changed")
        if m["crc32"] != (HD_PREFIX[codec-264][n] if codec else 0):
            raise ValueError("Software progress checksum mismatch")
        if phase in states:
            if n or step not in states[phase]:
                raise ValueError("Invalid first buffer transition")
            phase = states[phase][step]
        elif step == "done":
            # open/send can fail before the first returned frame. Otherwise
            # every completed checkpoint must already be present.
            if (phase not in ("send", "receive", "frame", "rejected") or
                    (n and phase != "frame") or sum(x <= n for x in CHECKPOINTS) != count):
                raise ValueError("Premature software completion")
            if codec == first_codec:
                phase, codec, count = "open", 264 if codec == 265 else 265, 0
            else:
                phase, codec, count = "final", 0, 0
        elif step != phase:
            raise ValueError("Disordered software progress")
        elif step == "frame":
            if count == len(CHECKPOINTS) or n != CHECKPOINTS[count]:
                raise ValueError("Unexpected frame checkpoint")
            count += 1
        else:
            if n:
                raise ValueError("Frames before decoder output")
            phase = {"start": "gate", "init": "gate", "memory": "gate", "base8": "gate",
                     "parts": "gate", **dict.fromkeys(PIXEL_FIRST, "gate"),
                     "asset": "gate", "url": "gate", "cost": "gate",
                     "cores": "gate", "color": "gate", "spans": "gate", "hevc1": "gate",
                     "gate": "open", "open": "send",
                     "send": "request" if alloc and codec == allocation_codec else "receive",
                     "receive": "frame"}[step]
            if step == "gate":
                codec = first_codec
    return clock, phase


def _check_vector(cost, elapsed):
    # The first three are disjoint wall intervals. The fourth is the calling
    # thread over the entire interval and may be unavailable independently.
    if (type(cost) is not list or len(cost) != 4 or
            any(type(v) is not int or not 0 <= v <= elapsed for v in cost[:3]) or
            sum(cost[:3]) > elapsed or
            cost[3] is not None and (type(cost[3]) is not int or not 0 <= cost[3] <= elapsed)):
        raise ValueError("Invalid software decoder cost interval")


def _check_progress_clock(clip, steps, earliest, color_us=0):
    ends, elapsed = clip["frame_end_us"], clip["elapsed_us"]
    output = clip.get("buf_end_us", clip.get("rgb_end_us", ()))
    # One clip start must fit every progress timestamp. A frame milestone
    # follows its own verified timestamp and precedes the next one (or cleanup).
    # Both stream and clip clocks floor to us, so adding them may carry 1 us.
    latest = min(steps[0]["us"], steps[-1]["us"] - elapsed)
    for m in steps[:-1]:
        n = m["n"]
        if n:
            latest = min(latest, m["us"] - ends[n-1])
        following = ends[n] if n < len(ends) else elapsed
        if 0 < n <= len(output):
            # The source checkpoint precedes completion of this same output.
            following = output[n-1]
        if n == 1 and color_us:
            # Keep the same one-us carry for the two time origins. The
            # frame and done markers themselves share one origin.
            if m["us"] + color_us > steps[-1]["us"]:
                raise ValueError("Color conversion exceeds observed frame interval")
            following -= color_us
        earliest = max(earliest, m["us"] - following - 1)
    if earliest > latest:
        raise ValueError("No compatible software clip start")

def _check_cost(clip, steps, earliest):
    cost, prefix = clip["cost_us"], clip["prefix16_us"]
    ends, elapsed = clip["frame_end_us"], clip["elapsed_us"]
    _check_vector(cost, elapsed)
    if len(ends) >= 16:
        _check_vector(prefix, ends[15])
        # Each difference of two floored cumulative clocks may gain <1 us.
        if (any(p > c for p, c in zip(prefix, cost) if p is not None and c is not None) or
                sum(cost[:3]) - sum(prefix[:3]) > elapsed - ends[15] + 3):
            raise ValueError("Inconsistent software decoder prefix cost")
    elif prefix is not None:
        raise ValueError("Cost before frame 16")

    # RGBA work is disjoint from send, receive and verify but overlaps
    # the thread clock. It is already included in the frame-16 prefix.
    color_us = clip["rgba"][2] if clip.get("rgba") else 0
    if (color_us + sum(cost[:3]) > elapsed or
            prefix and color_us + sum(prefix[:3]) > ends[15]):
        raise ValueError("Color conversion exceeds software decoder cost window")

    _check_progress_clock(clip, steps, earliest, color_us)

    # A stop before the first send (including after packet preparation)
    # consumes no measured decoder calls. Failed verification still costs time.
    times = {m["step"]: m["us"] for m in steps}
    if ("send" not in times and any(cost[:3]) or
            "send" in times and "receive" not in times and
            (clip["stage"] != "send" or any(cost[1:3]) or
             cost[0] > times.get("reject", times["done"]) - times["send"]) or
            not ends and clip["stage"] not in ("order", "layout", "crc") and cost[2]):
        raise ValueError("Software decoder cost outside observed calls")
    # Buffer and slice callbacks are synchronous inside the first AVC send.
    if "buffer" in times:
        nested = max(times.get(step, 0) for step in ("ready", "denied", "slice", "mark"))
        if nested - times["buffer"] - 1 > (prefix or cost)[0]:
            raise ValueError("Decoder callbacks exceed measured send time")


def _bind_progress(marks, terminal, host):
    clock, phase = _check_marks(marks, host)
    first = marks[0]["step"]
    cost = first in COST_FIRST
    version = {"px420v": 14, "pxprep": 13, "pxhevc": 12,
               **dict.fromkeys(QOS_FIRST, 10), **dict.fromkeys(MAP_FIRST, 11),
               "pxasset": 9, "pixels": 8, "spans": 7, "color": 6, "cores": 5, "cost": 4}.get(first, 3)
    if terminal is None:
        return dict(platform="macos" if host else "ipados", version=version, engine=ENGINES[version],
                    status="interrupted", ok=False, clips=[], progress=marks,
                    t=clock[0], cpu_mc=clock[1])
    if terminal["version"] != version:
        raise ValueError("Software progress requires 1080p")
    # A local URL and an AVURLAsset are distinct controls, both before open.
    expected = PRECHECK_ERRORS.get(terminal["status"])
    if (terminal["status"] == "qos_error" or
            expected == "asset" and (cost or first in ("pxasset", *QOS_STEPS))):
        expected = first
    if expected and not (len(marks) == 2 and marks[0]["step"] == expected and phase == "open"):
        raise ValueError("Failure outside the selected pre-decode check")
    if phase == "gate":
        if (host or (terminal["t"], terminal["status"]) not in ((55, "thermal"), (0, "snapshot")) or
                any(c["stage"] != "skipped" for c in terminal["clips"])):
            raise ValueError("Missing temperature gate")
    elif (phase not in ("open", "final") or clock != (terminal["t"], terminal["cpu_mc"])):
        raise ValueError("Incomplete software progress or inconsistent gate")
    # gate and done are measured before the next clip begins. A decoder
    # cannot have checked more frames than could fit inside its own clock.
    earliest = marks[1]["us"] if len(marks) >= 2 else 0
    reverse = first in HEVC_LEADS
    clips = terminal["clips"]
    # The gate-to-done interval includes any asset and thread setup.
    # Keep the whole gate-to-done limit independent of preparation measurements.
    if (first in PIXEL_FIRST and terminal["status"] in ("ok", "decode") and
            (marks[-1]["us"] - earliest > 1500000 or sum(c["elapsed_us"] for c in clips) >= 1500000)):
        raise ValueError("Software image pass exceeded its deadline")
    if first in PREP_STEPS and len(marks) > 2:
        asset = marks[2]["prep"][0]
        if (terminal["status"] in ("ok", "decode") and
                asset + sum(c["elapsed_us"] for c in clips) >= 1500000):
            raise ValueError("Asset and decoder clocks exceed the image deadline")
        earliest += asset
    if cost:
        prep = terminal["prep_us"]
        if phase == "gate" or terminal["status"] == "library":
            if prep is not None:
                raise ValueError("Unexpected asset preparation cost")
        elif type(prep) is not int or not 0 <= prep < 40000000:
            raise ValueError("Missing asset preparation cost")
        else:
            earliest += prep
            # Budget starts before gate and is checked again after the last
            # done. Two floored markers can differ by the full budget.
            if terminal["ok"] and (marks[-1]["us"] - marks[1]["us"] > 1500000 or
                    prep + sum(c["elapsed_us"] for c in clips) >= 1500000):
                raise ValueError("Software decoder completed after its deadline")
    for clip in (reversed(clips) if reverse else clips):
        steps = [m for m in marks if m["codec"] == clip["codec"]]
        if clip["stage"] == "skipped":
            if steps or cost and (clip["cost_us"] is not None or clip["prefix16_us"] is not None):
                raise ValueError("Progress for skipped decoder")
            continue
        if first in ("init", *MEMORY_FIRST) and clip["codec"] == _allocation_codec(first):
            rejected = any(m["step"] == "reject" for m in steps)
            if rejected and (clip["stage"] != "send" or clip["error"] >= 0 or clip["frames"]):
                raise ValueError("First packet rejection and final result disagree")
        if (not steps or steps[-1]["step"] != "done" or steps[-1]["n"] != clip["frames"] or
                steps[-1]["crc32"] != clip["crc32"] or
                (clip["stage"] in ("alloc", "decoder", "open") and len(steps) != 2) or
                (clip["stage"] == "send" and len(steps) < 3) or
                (clip["stage"] in ("receive", "layout", "order", "crc", "count") and len(steps) < 4)):
            raise ValueError("Software terminal does not match milestones")
        if cost:
            _check_cost(clip, steps, earliest)
        elif first in PIXEL_FIRST:
            _check_progress_clock(clip, steps, earliest)
        if (steps[-1]["us"] < earliest + clip["elapsed_us"] or
                any(m["us"] < earliest + clip["frame_end_us"][m["n"]-1]
                    for m in steps if m["step"] == "frame")):
            raise ValueError("Decoded frames exceed the observed software progress time")
        earliest = steps[-1]["us"]
    return dict(terminal, progress=marks)


def _validate_progress(data, *, host=False):
    if (not isinstance(data, bytes) or not data.endswith(b"\n") or len(data) > 4096 or
            any(b != 10 and not 32 <= b <= 126 for b in data)):
        raise ValueError("Invalid software progress stream")
    rows = data.splitlines(keepends=True)
    if len(rows) > 24:
        raise ValueError("Too many software progress lines")
    try:
        seq = [json.loads(line, object_pairs_hook=_unique) for line in rows]
    except RecursionError as exc:
        raise ValueError("Malformed software progress stream") from exc
    first = seq[0].get("step") if type(seq[0]) is dict else None
    parts = first in PARTS_FIRST
    if not parts and len(rows) > 22:
        raise ValueError("Too many software progress lines")
    final = None
    if type(seq[-1]) is dict and "platform" in seq[-1]:
        if parts and len(rows[-1]) >= 1200:
            raise ValueError("Oversized parts report")
        final = _validate(rows.pop(), host=host, hevc_first=first == "hevc1",
                          early_asset=first in ("asset", "pxasset", *COST_FIRST, *QOS_STEPS),
                          local_url=first == "url", qos_step=first if first in QOS_STEPS else None,
                          cost=first in COST_FIRST, cores=first in ("cores", "color", "spans"),
                          color=first in ("color", "spans"), spans=first == "spans", pixels=first in PIXEL_FIRST)
        seq.pop()
    if first in MEMORY_FIRST:
        measured = [type(m) is dict and "kib" in m for m in seq]
        limit = 156 if parts else 144
        # The v13/v14 HEVC open has a larger line budget but no memory reading.
        if sum(measured) > (8 if parts else 6) or any(
                len(line) >= (limit if mem or (first in PREP_STEPS and i == 2) else 108)
                for i, (mem, line) in enumerate(zip(measured, rows, strict=True))):
            raise ValueError("Oversized memory milestone")
    elif any(len(line) >= (120 if first == "init" else 128) for line in rows):
        raise ValueError("Oversized progress milestone")
    return _bind_progress(seq, final, host)


def parse_swdecode_stream(data):
    return _validate_progress(data)
