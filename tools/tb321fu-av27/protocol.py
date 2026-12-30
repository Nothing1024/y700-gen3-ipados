# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate the bounded AVFoundation report, including incomplete or skipped checks."""
import json
from functools import lru_cache

METHODS = ("generator", "demux", "reader")
READERS_FIRST = (2, 3, 4, 5, 0, 1)
ORDER = {1: tuple(range(6)), 2: READERS_FIRST, 3: READERS_FIRST, 4: READERS_FIRST,
         5: READERS_FIRST[:4], 6: READERS_FIRST, 7: READERS_FIRST[:4]}
SEQUENCE = (5, 7)
ENVELOPE = {"platform", "version", "ok", "status", "t", "cpu_mc", "results"}
TOTALS = {"generator": ((2775, 0), (2775, 0)),
          "demux": ((2636, 1144046187), (1751, 551739250)),
          "reader": ((41472000, 2143915236), (41472000, 3469756933))}
MOVIES = (3559, 2735)
COMMON = {"ok", "skipped", "timeout", "exception", "url", "asset", "loader",
          "tracks_timeout", "video_tracks", "audio_tracks", "pts"}
THUMBNAIL = {"generator", "image_timeout", "image", "pixels"}
READER = {"init", "output", "start", "count", "read"}
NUMBERS = {"frames", "checked", "peak709", "peak601", "crc32", "requests", "delivered"}
CODES = {"error", "underlying"}
FILE_ERRORS = {"file_open", "file_stat", "file_read", "file_mismatch"}
DISTRIBUTION = {"marker_pts_unique", "marker_no_pts", "marker_off_grid", "marker_empty",
                "marker_dropped", "marker_end", "marker_tagged"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate AV field")
    return obj


def _check_markers(row):
    markers = row["markers"]
    if markers and row["stage"] not in ("ok", "read", "count", "marker", "pts", "frame", "packet", "crc"):
        raise ValueError("AV markers before reading")
    if row["method"] != "reader":
        if any(row[name] for name in DISTRIBUTION):
            raise ValueError("Unexpected AV marker distribution")
        return
    mapped = markers - row["marker_no_pts"] - row["marker_off_grid"]
    unique_pts = row["marker_pts_unique"]
    tags = row["marker_empty"], row["marker_dropped"], row["marker_end"]
    if (unique_pts > min(mapped, 30) or bool(unique_pts) != bool(mapped)
            or not max(tags) <= row["marker_tagged"] <= min(markers, sum(tags))):
        raise ValueError("Inconsistent AV marker distribution")


def _check(row, i, version):
    method, k = METHODS[i // 2], i % 2
    numbers = NUMBERS | {"markers"} if version >= 2 else NUMBERS
    if version >= 3:
        numbers = numbers | {"verified"}
    if version >= 4:
        numbers = numbers | DISTRIBUTION
    readiness = version >= 6 and method == "reader"
    codes = CODES
    if readiness:
        numbers = numbers | {"marker_ready", "marker_failed"}
        codes = codes | {"marker_status"}
    if (type(row) is not dict or row.keys() != numbers | codes | {"method", "codec", "stage"}
            or row["method"] != method or type(row["codec"]) is not int or row["codec"] != 264 + k
            or any(type(row[n]) is not int or not 0 <= row[n] < 2**32 for n in numbers)
            or any(type(row[n]) is not int or not -(2**63) <= row[n] < 2**63 for n in codes)):
        raise ValueError("Invalid AV result fields")
    thumb = method == "generator"
    if readiness and (row["marker_ready"] + row["marker_failed"] > row["markers"]
                      or not -(2**31) <= row["marker_status"] < 2**31
                      or (not row["marker_failed"] and row["marker_status"])):
        raise ValueError("Invalid AV marker readiness")
    if version in SEQUENCE and thumb:
        if row["stage"] != "disabled" or any(row[f] for f in numbers | CODES):
            raise ValueError("Expected an idle AV generator")
        return "disabled"
    allowed = THUMBNAIL if thumb else READER | ({"packet"} if method == "demux" else {"frame", "crc"})
    if version >= 2:
        limit = 38 if version >= 4 and method == "reader" else 8
        if row["markers"] > (0 if thumb else limit):
            raise ValueError("Invalid AV marker count")
        if version >= 4:
            _check_markers(row)
        if not thumb:
            allowed = allowed | {"marker"}
    stage = row["stage"]
    if version >= 3:
        allowed = allowed | FILE_ERRORS
    if type(stage) is not str or stage not in COMMON | allowed:
        raise ValueError("Invalid AV stage")
    if version >= 3:
        unchecked = stage in FILE_ERRORS or stage in ("url", "exception", "timeout", "skipped")
        if (stage == "loader" or row["requests"] or row["delivered"]
                or row["verified"] != (0 if unchecked else MOVIES[k])
                or (unchecked and (any(row[f] for f in numbers) or row["underlying"]))
                or (stage in ("file_open", "file_read") and not 0 < row["error"] < 2**31)
                or (stage == "file_stat" and not 0 <= row["error"] < 2**31)
                or (stage in ("file_mismatch", "url", "exception") and row["error"])):
            raise ValueError("Inconsistent local AV fixture verification")
    if stage in ("skipped", "timeout") and any(row[f] for f in numbers | CODES):
        raise ValueError("Unexpected AV measurements")
    frames, n = row["frames"], row["checked"]
    count = 3 if thumb else 30
    total, crc = TOTALS[method][k]
    if (frames > count or n > total or max(row["peak709"], row["peak601"]) > 255
            or row["requests"] > 128 or row["delivered"] > row["requests"] * MOVIES[k]):
        raise ValueError("Out of range AV measurement")
    if thumb:
        if (row["requests"] or row["delivered"] or row["crc32"] or
                not frames * 925 <= n <= (frames + (stage == "pixels")) * 925):
            raise ValueError("Invalid generator sample count")
    elif (row["peak709"] or row["peak601"] or (not frames and row["crc32"])
          or (method == "reader" and n != frames * 1382400)
          or (method == "demux" and ((frames == 0) != (n == 0) or (frames == count) != (n == total)))):
        raise ValueError("Invalid AV track counts")
    if stage == "ok":
        if (frames != count or n != total or row["error"] or row["underlying"]
                or row["crc32"] != crc or row["peak709"] > 3
                or (version < 3 and not thumb and row["delivered"] < MOVIES[k])):
            raise ValueError("AV success does not match references")
    return stage


def _check_sequence(values):
    # A missing snapshot is distinct from eight observed zeros. Neither
    # outcome contributes to the compressed or decoded frame counts.
    if values is None:
        return
    if (type(values) is not list or len(values) != 8
            or any(type(n) is not int or not 0 <= n <= 30 for n in values)
            or any(sum(values[i+1:i+4]) > values[i] for i in (0, 4))):
        raise ValueError("Invalid AV sequence counters")


# v8 uses SystemHD82 slot zero. v9 and v10 use slot one and report empty markers.
# A complete decoded_pts result verifies the image but lacks a full time grid.
HD_FILE_BYTES = 116251
HD_BYTES = 3110400
HD_ALL = 0xc23d2372
HD_CRC = (
    0x5398afa8, 0x317018ac, 0xe5cf1d5a, 0x686fd4f0, 0x4dee3711, 0x57983341,
    0x68728c74, 0x09c16795, 0xb6996323, 0x2180ef36, 0x5a01fe45, 0x0a6f7147,
    0x1bca9f48, 0x2b9df34a, 0x748a08c8, 0x2f63512e, 0x2bb442ed, 0x80d0fa81,
    0x2329c0d2, 0x2da9d95a, 0xad173e7a, 0x84094403, 0xef693a33, 0x7a91d916,
    0xb840aef8, 0x358bbbe9, 0xffe834d3, 0x0b4439b8, 0x35c7859c, 0x4679cdbd,
)
HD_HEVC_FILE_BYTES = 92580
HD_HEVC_ALL = 0x77217939
HD_HEVC_CRC = (
    0x848353e4, 0x3a6182dd, 0xe8343719, 0xac0734f5, 0x4fdf0310, 0x9e237493,
    0x668c6596, 0x267fd724, 0xa5fb4227, 0xc1e71f1d, 0xdb89d94b, 0xc1932bb0,
    0x96113528, 0x5877ae3c, 0xf2c436de, 0xf6762f97, 0x2d330dc4, 0xd3bd1bc1,
    0xdaf2561e, 0x58539bc8, 0xf697672c, 0xa5764732, 0xe78783e1, 0x2bb84177,
    0x6a533568, 0x0155c565, 0x951d7da4, 0xfef56b5e, 0xbfc88539, 0x574199aa,
)
HD_REFERENCE = {
    8: (0, 264, HD_FILE_BYTES, HD_CRC, HD_ALL),
    9: (1, 265, HD_HEVC_FILE_BYTES, HD_HEVC_CRC, HD_HEVC_ALL),
    10: (1, 265, HD_HEVC_FILE_BYTES, HD_HEVC_CRC, HD_HEVC_ALL),
}
HD_HALT = {"thermal", "snapshot", "reader_exception", "timeout"}
HD_DECODED = {"ok", "decoded_pts"}
HD_EOF = HD_DECODED | {"count", "pts", "dts", "duration", "crc"}
HD_FILE = {"manifest", "local_file", "sha256"}
HD_TRACK = {"asset", "reference_policy", "load_tracks", "track_count", "format"}
# At most 30 images plus 38 markers can pass inspect(). The 69th call
# must return EOF or fail inspection, so call_limit cannot be reached.
HD_STAGES = HD_FILE | HD_TRACK | HD_EOF | {
    "init", "output", "start", "sample", "marker", "nv12", "read", "thumbnail", "exception"}
HD_TIMES = {"setup_us", "start_us", "first_image_us", "copy_us", "verify_us", "reader_to_eof_us"}
HD_NUMBERS = HD_TIMES | {
    "slot", "codec", "width", "height", "mp4_verified_bytes", "frames", "empty_markers", "nv12_bytes",
    "pts_match", "pts_absent", "dts_match", "dts_absent", "duration_match", "duration_invalid",
    "strict_timing", "crc_match", "all"}
HD_FLAGS = {"single_video_no_audio", "completed", "luma_verified"}


def _hd_apply(columns, crc):
    value = 0
    while crc:
        bit = crc & -crc
        value ^= columns[bit.bit_length() - 1]
        crc -= bit
    return value


@lru_cache(maxsize=1)
def _hd_shift():
    # CRC deltas through one zero byte are linear. Repeated squaring gives
    # the shift through exactly one NV12 frame without allocating frame data.
    import zlib
    base = zlib.crc32(b"\0")
    op = tuple(zlib.crc32(b"\0", 1 << i) ^ base for i in range(32))
    shifts, count = [], HD_BYTES
    while count:
        if count & 1:
            shifts.append(op)
        op = tuple(_hd_apply(op, c) for c in op)
        count >>= 1
    return tuple(shifts)


def _hd_total(crcs):
    # Fold the reported (possibly mismatching) frame CRCs, not the references.
    total = 0
    for crc in crcs:
        for op in _hd_shift():
            total = _hd_apply(op, total)
        total ^= crc
    return total


def _hd_timing(r):
    n = r["frames"]
    for matched, absent in (("pts_match", "pts_absent"), ("dts_match", "dts_absent"),
                            ("duration_match", "duration_invalid")):
        if r[matched] + r[absent] > n:
            raise ValueError("Overlapping HD sample timing counts")
    if r["strict_timing"] != int(r["pts_match"] == r["dts_match"] == r["duration_match"] == 30):
        raise ValueError("Inconsistent strict HD timing")
    last = r["last_duration"]
    missing = r["duration_invalid"]
    if last is None:
        if n and not missing:
            raise ValueError("Missing last HD duration")
    elif (type(last) is not list or len(last) != 2 or any(type(x) is not int for x in last)
          or not -(2**63) <= last[0] < 2**63 or not -(2**31) <= last[1] < 2**31
          or missing == n or (r["duration_match"] + missing == n
                               and (last[1] <= 0 or last[0] * 30 != last[1]))):
        raise ValueError("Invalid last HD duration")


def _hd_eof(r, expected_all=HD_ALL):
    # Mirror reader precedence. An absent DTS or duration may preserve the
    # image evidence, but a present off-grid value is a timing failure.
    if r["frames"] != 30:
        return "count"
    if r["pts_match"] != 30:
        return "pts"
    if r["dts_match"] + r["dts_absent"] != 30:
        return "dts"
    if r["duration_match"] + r["duration_invalid"] != 30:
        return "duration"
    if r["crc_match"] != 30 or r["all"] != expected_all:
        return "crc"
    return "decoded_pts" if r["dts_absent"] or r["duration_invalid"] else "ok"


def _hd_stage(r, file_bytes=HD_FILE_BYTES, expected_all=HD_ALL):
    stage, n, markers = r["stage"], r["frames"], r["empty_markers"]
    verified, tracks, completed = r["mp4_verified_bytes"], r["single_video_no_audio"], r["completed"]
    error = r["error"]
    # A thumbnail may fail during allocation or after the final digest.
    # An exception can preserve prior measurements, including a completed EOF.
    if stage != "exception":
        before_file = stage in HD_FILE or stage == "thumbnail" and not completed
        if (verified != (0 if before_file else file_bytes)
                or tracks != (not before_file and stage not in HD_TRACK)
                or completed != (stage in HD_EOF or stage == "thumbnail" and not before_file)):
            raise ValueError("Impossible HD reader stage")
    if (verified not in (0, file_bytes) or tracks and not verified
            or completed and (not tracks or error)
            or stage == "nv12" and n == 30
            or stage == "local_file" and not 0 <= error < 2**31
            or stage == "nv12" and not -(2**31) <= error < 2**31
            or error and stage not in {"local_file", "load_tracks", "init", "start", "nv12", "read", "exception"}):
        raise ValueError("Invalid HD verification or error code")
    if completed and stage != "exception":
        expected = _hd_eof(r, expected_all)
        if stage == "thumbnail" and expected not in HD_DECODED or stage != "thumbnail" and stage != expected:
            raise ValueError("Inconsistent HD EOF verdict")
    if (not tracks or stage in {"init", "output"}) and (n or markers or any(r[k] for k in HD_TIMES)):
        raise ValueError("HD work before reader setup")
    start, first = r["start_us"], r["first_image_us"]
    copy, verify, eof = r["copy_us"], r["verify_us"], r["reader_to_eof_us"]
    # start, copy and verify are disjoint. first_image and EOF are offsets
    # from the startReading call. Each reported microsecond value is floored.
    # An exception while releasing the first sample can precede the
    # assignment to firstImage, even after inspect() counted that sample.
    if (stage in HD_DECODED and not min(r["setup_us"], first, verify, eof)
            or stage == "start" and (n or markers or copy or verify)
            or not n and first or n and first < start and not (stage == "exception" and n == 1 and not first)
            or eof and not completed and stage not in {"read", "exception"}
            or (completed or stage == "read" or eof) and (
                max(first, start + copy + verify) > eof or
                not markers and first + verify > eof or not (n or markers) and verify)
            or r["setup_us"] + max(first, start + copy + verify, eof) >= 6000000):
        raise ValueError("Inconsistent HD reader clock")


def _hd_markers(info, count):
    # In encounter order, PTS ticks 0..30 (including EOF), invalid or other.
    # Duration is invalid, one tick, zero or other. All five bits are independent:
    # empty, permanent empty, ends previous duration, drop reason present, ready.
    if (type(info) is not list or len(info) != count or
            any(type(m) is not list or len(m) != 3 or any(type(v) is not int for v in m)
                or not 0 <= m[0] <= 32 or not 0 <= m[1] <= 3 or not 0 <= m[2] <= 31 for m in info)):
        raise ValueError("Invalid HD empty marker evidence")


def _hd_delivery(r):
    # Before the fixed file, after the first accepted marker/image, and at
    # reader termination. Each read is optional. These shared counters are
    # sampled independently, so a decrease or cross-column skew is valid.
    values = r["delivery"]
    if (type(values) is not list or len(values) != 3 or
            any(v is not None and (type(v) is not list or len(v) != 21 or
                                   any(type(n) is not int or not 0 <= n < 2**32 for n in v))
                for v in values)):
        raise ValueError("Invalid HD delivery observations")
    before, first, end = values
    # A cleanup exception can follow either a successful EOF or a read error.
    if (before is not None and r["stage"] == "thumbnail" and not r["completed"] or
            first is not None and not (r["frames"] or r["empty_markers"]) or
            end is not None and not (r["completed"] or r["stage"] == "read" or
                                      r["stage"] == "exception" and r["single_video_no_audio"])):
        raise ValueError("HD delivery observation outside reader phase")


def _check_hd(r, version=8):
    slot, codec, file_bytes, reference, expected_all = HD_REFERENCE[version]
    fields = HD_FLAGS | HD_NUMBERS | {"stage", "error", "crc", "last_duration"}
    if version in (9, 10):
        fields.add("marker_info")
    if version == 10:
        fields.add("delivery")
    if (type(r) is not dict or r.keys() != fields
            or type(r["stage"]) is not str or r["stage"] not in HD_STAGES
            or type(r["error"]) is not int or not -(2**63) <= r["error"] < 2**63
            or any(type(r[k]) is not bool for k in HD_FLAGS)
            or any(type(r[k]) is not int or not 0 <= r[k] < 2**32 for k in HD_NUMBERS)
            or (r["slot"], r["codec"], r["width"], r["height"]) != (slot, codec, 1920, 1080)
            or r["luma_verified"] != (r["stage"] in HD_DECODED)):
        raise ValueError("Invalid HD result fields")
    n, crcs = r["frames"], r["crc"]
    if (n > 30 or r["empty_markers"] > 38 or r["nv12_bytes"] != n * HD_BYTES
            or type(crcs) is not list or len(crcs) != n
            or any(type(c) is not int or not 0 <= c < 2**32 for c in crcs)
            or r["crc_match"] != sum(c == reference[i] for i, c in enumerate(crcs))
            or r["all"] != _hd_total(crcs)):
        raise ValueError("Invalid HD reader counts or checksums")
    if version in (9, 10):
        _hd_markers(r["marker_info"], r["empty_markers"])
    _hd_timing(r)
    _hd_stage(r, file_bytes, expected_all)
    if version == 10:
        _hd_delivery(r)
    return r["stage"] if r["stage"] in HD_DECODED else "reader"


# v11 uses the same HEVC file, but returns one compressed sample and a
# separate synchronous VT receipt. A thermal, deadline or exception exit
# discards the whole row. No layer and no hardware preference are involved.
IDR_VERSIONS = (11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22)
IDR_PACKET = 12095
# File bytes, first packet bytes, active NV12 bytes and first picture CRC.
# v15 through v22 use the original 720p HEVC movie. Never select a reference by receipt.
IDR_HD = (HD_HEVC_FILE_BYTES, IDR_PACKET, HD_BYTES, HD_HEVC_CRC[0])
IDR_MAIN720 = (MOVIES[1], 660, 1280 * 720 * 3 // 2, 0x877301ad)
IDR_420V = 0x34323076
IDR_READER = HD_FILE | {"asset", "tracks", "format", "reader", "start", "read", "marker",
                        "sample", "grouped", "timing", "sync", "parameters", "packet", "ok"}
IDR_TAGS = {"matrix", "primaries", "transfer"}
IDR_PIXELS = {"type", "format", "dimensions", "planes", "stride", "length", "lock", "unlock", "pixels", "ok"}


def _integer(x, lo=0, hi=2**32):
    return type(x) is int and lo <= x < hi


def _idr_eligibility(value, tracks, reader_us):
    # These are observations. Only delivered pixels can satisfy the VT check.
    if not tracks:
        if value is not None:
            raise ValueError("Unexpected eligibility before HEVC track verification")
        return
    if (type(value) is not dict or value.keys() != {"hevc", "asset", "track", "decodable", "us"}
            or type(value["hevc"]) is not bool
            or any(value[k] is not None and type(value[k]) is not bool for k in ("asset", "track", "decodable"))
            or not _integer(value["us"], 0, reader_us + 1)):
        raise ValueError("Invalid HEVC eligibility observation")


def _idr_reader(r, *, eligibility=False, reader_us=0, reference=IDR_HD):
    file_bytes, packet_bytes, _, _ = reference
    fields = {"status", "error", "file_bytes", "tracks", "markers", "samples", "timing", "packet_bytes"}
    if eligibility:
        fields.add("eligibility")
    if (type(r) is not dict or r.keys() != fields
            or type(r["status"]) is not str or r["status"] not in IDR_READER
            or type(r["tracks"]) is not bool or type(r["timing"]) is not bool
            or not _integer(r["error"], -2**63, 2**63) or not _integer(r["samples"], 0, 2**63)
            or not _integer(r["markers"], 0, 9) or not _integer(r["file_bytes"])
            or not _integer(r["packet_bytes"])):
        raise ValueError("Invalid HEVC first-packet fields")
    stage, n, error = r["status"], r["samples"], r["error"]
    verified = stage not in HD_FILE
    tracks = verified and stage not in ("asset", "tracks", "format")
    # A malformed sample can fail validation before its count is known.
    # A grouped return records the observed CMItemCount without splitting it.
    timed = stage in ("sync", "parameters", "packet", "ok")
    if (r["file_bytes"] != (file_bytes if verified else 0) or r["tracks"] != tracks
            or r["markers"] and (not tracks or stage in ("reader", "start"))
            or r["timing"] != timed or r["packet_bytes"] != (packet_bytes if stage == "ok" else 0)
            or (n > 1) != (stage == "grouped")
            or stage != "sample" and (n == 1) != (timed or stage == "timing")
            or stage == "local_file" and not 0 <= error < 2**31
            or error and stage not in ("local_file", "tracks", "reader", "start", "read")):
        raise ValueError("Inconsistent HEVC first-packet result")
    if eligibility:
        _idr_eligibility(r["eligibility"], tracks, reader_us)
    return stage == "ok"


def _idr_pixels(v, reference=IDR_HD, *, plain377=False):
    stage = v["pixel_status"]
    if (type(stage) is not str or stage not in IDR_PIXELS or type(v.get("matched")) is not bool
            or v["matched"] != (stage == "ok")):
        raise ValueError("Invalid VT pixel status")
    keys = {"pixel_status", "matched"}
    if stage != "type":
        keys |= {"format"} | IDR_TAGS
        if (not _integer(v.get("format")) or (v["format"] == IDR_420V) != (stage != "format")
                or any(v.get(tag) not in ("709", "other", "missing") for tag in IDR_TAGS)):
            raise ValueError("Invalid VT pixel format or color tags")
    if stage in ("ok", "pixels"):
        keys |= {"checked", "crc"}
        _, _, checked, crc = reference
        if (not _integer(v.get("checked")) or v["checked"] != checked
                or not _integer(v.get("crc"))):
            raise ValueError("Invalid VT active image evidence")
        expected = v["crc"] == crc
        if plain377:
            keys.add("byte_match")
            # Matching every byte implies the reference CRC. A collision alone proves nothing.
            if type(v.get("byte_match")) is not bool or (v["byte_match"] and not expected):
                raise ValueError("Invalid uncompressed Reader byte comparison")
            expected = expected and v["byte_match"]
        if v["matched"] != expected:
            raise ValueError("Invalid VT active image evidence")
    return keys


def _idr_vt_stage(v, has_pixels, *, wait215=False, async215=False):
    # Match HD97VT.receive() precedence before looking at callback counts.
    flags = v["submit_flags"] | v["callback_flags"]
    if v["submit"]:
        return "submit"
    if v.get("callback"):
        return "callback"
    if wait215:
        if v["wait"]:
            return "wait"
        # v17 rejects a first callback seen only after the return snapshot.
        # This happens before packaging, unlike a late notification at teardown.
        if not async215 and v["callbacks"] and not v["callbacks_at_return"]:
            if has_pixels:
                raise ValueError("Unexpected pixels after delayed VT callback")
            return "late"
        if async215:
            flags &= ~1  # Preserve both raw flag fields for reporting and the shared query.
    if flags & 1:
        return "async"
    if flags & (2 | 8):
        return "dropped"
    if flags & 16:
        return "interrupted"
    if flags & ~4:  # kVTDecodeInfo_ImageBufferModifiable is permitted
        return "flags"
    # An extra callback may be observed either before packaging, or after
    # it. The final count does not override a failure already recorded.
    if not has_pixels and v["late"] and v["status"] == "late":
        return "late"
    if not v["callbacks"]:
        return "no_callback"
    if v["callbacks"] != 1:
        return "duplicate"
    if not v["images"]:
        return "no_image"
    if not has_pixels:
        raise ValueError("Missing VT pixel check")
    if not v["timing"]:
        return "timing"
    if not v["matched"]:
        return "pixels"
    if v["status"] in ("format", "wrap", "identity"):
        return v["status"]
    return "late" if v["late"] else "ok"


def _idr_vt(v, *, shared=False, reference=IDR_HD, surface185=False,
            wait215=False, async215=False):
    keys = {"status", "hardware", "error"}
    if (type(v) is not dict or not keys <= v.keys() or type(v["status"]) is not str
            or v["hardware"] not in ("hardware", "software", "unknown")
            or not _integer(v["error"], -2**31, 2**31)):
        raise ValueError("Invalid HEVC VT fields")
    stage = v["status"]
    # v16 onwards request an empty IOSurface properties dictionary at session
    # creation. A failed creation still records the request, never a result.
    if surface185 and stage != "input":
        if v.get("surface_requested") is not True:
            raise ValueError("Missing VT surface request")
        keys.add("surface_requested")
    if stage in ("input", "session"):
        if v.keys() != keys or v["hardware"] != "unknown" or stage == "input" and v["error"]:
            raise ValueError("Unexpected fields before VT submission")
        return False
    counters = {"callbacks", "images", "submit_flags", "callback_flags", "late"}
    keys |= counters | {"submit", "hardware_status"}
    if (any(not _integer(v.get(k)) for k in counters)
            or any(not _integer(v.get(k), -2**31, 2**31) for k in ("submit", "hardware_status"))
            or v["images"] > v["callbacks"] or not v["callbacks"] and v["callback_flags"]
            or v["hardware_status"] and v["hardware"] != "unknown"):
        raise ValueError("Invalid VT submission or hardware observation")
    if wait215:
        keys |= {"callbacks_at_return", "async_requested"}
        if (not _integer(v.get("callbacks_at_return")) or v["callbacks_at_return"] > v["callbacks"]
                or v.get("async_requested") is not async215):
            raise ValueError("Invalid VT return snapshot or async request")
        if not v["submit"]:
            keys.add("wait")
            if not _integer(v.get("wait"), -2**31, 2**31):
                raise ValueError("Invalid VT wait result")
    if v["callbacks"]:
        keys |= {"callback", "pts", "duration", "timing"}
        if (not _integer(v.get("callback"), -2**31, 2**31)
                or any(type(v.get(k)) is not bool for k in ("pts", "duration", "timing"))
                or v["timing"] != (v["pts"] and v["duration"])):
            raise ValueError("Invalid VT callback or timing")
    # The v13 observation is optional even on this one callback error.
    # A successful property query never supplies a decoded image.
    if shared and "shared_status" in v:
        if (stage != "callback" or v["hardware_status"] or v["hardware"] != "hardware"
                or v["submit"] or (wait215 and v["wait"]) or v["submit_flags"] or v["callback_flags"]
                or v["callbacks"] != 1 or v["callback"] != -12911 or v["images"] or v["late"]
                or not v["timing"] or not _integer(v["shared_status"], -2**31, 2**31)):
            raise ValueError("Unexpected VT shared property observation")
        keys.add("shared_status")
        if "shared" in v:
            if v["shared_status"] or type(v["shared"]) is not bool:
                raise ValueError("Invalid VT shared property value")
            keys.add("shared")
    measured = "pixel_status" in v
    if measured:
        keys |= _idr_pixels(v, reference)
        # The association is observable only on a verified pixel buffer.
        # Neither outcome changes the pixel check or the VT stage.
        if surface185 and v["pixel_status"] != "type":
            if type(v.get("has_surface")) is not bool:
                raise ValueError("Invalid VT surface observation")
            keys.add("has_surface")
    expected = _idr_vt_stage(v, measured, wait215=wait215, async215=async215)
    error = v["submit"] or v.get("callback", 0) or v.get("wait", 0)
    if (v.keys() != keys or stage != expected
            or measured and stage not in ("timing", "pixels", "format", "wrap", "identity", "late", "ok")
            or stage not in ("format", "wrap") and v["error"] != error):
        raise ValueError("Inconsistent VT receipt")
    return stage == "ok"


def handoff109_valid(pair):
    """Validate v12 before/after samples. Missing or inconsistent evidence is not malformed."""
    if (type(pair) is not list or len(pair) != 2 or
            any(type(point) is not list or len(point) != 2 for point in pair)):
        raise ValueError("Invalid HEVC handoff shape")
    for point in pair:
        for words, count in zip(point, (22, 8)):
            if words is not None and (type(words) is not list or len(words) != count or
                                      any(not _integer(word) for word in words)):
                raise ValueError("Invalid HEVC handoff counters")
    # Validate all present arrays before returning a missing observation.
    if any(words is None for point in pair for words in point):
        return False
    # Positions refer to the compact 22-word record, excluding raw 11 and 14.
    if any(r[:6] != [d[i] for i in (7, 8, 9, 10, 16, 5)] for d, r in pair):
        return False
    return all(a <= b for before, after in zip(*pair) for a, b in zip(before, after))


def sync271_valid(pair, handoff):
    """Check two system-wide snapshots. Consistency cannot identify an individual frame."""
    if type(pair) is not list or len(pair) != 2:
        raise ValueError("Invalid direct-sync observation shape")
    for words in pair:
        if words is not None and (type(words) is not list or len(words) != 12 or
                                  any(not _integer(word) for word in words)):
            raise ValueError("Invalid direct-sync counters")
    # Check both inputs even when one observation is missing.
    if not handoff109_valid(handoff) or any(words is None for words in pair):
        return False
    # Only the fourth triple partitions DirectSent. Do not wrap a 33/34-bit sum.
    return (all(sum(words[9:]) == point[0][7] for words, point in zip(pair, handoff)) and
            all(a <= b for a, b in zip(*pair)))


def format305_valid(pair, sync271, handoff):
    """Check the two six-word tails from the same reads as sync271. No frame identity."""
    if (type(pair) is not list or len(pair) != 2 or
            any(words is not None and (type(words) is not list or len(words) != 6 or
                                       any(not _integer(word) for word in words)) for words in pair)):
        raise ValueError("Invalid HEVC format counters")
    valid = sync271_valid(sync271, handoff)
    if any((fmt is None) != (sync is None) for fmt, sync in zip(pair, sync271)):
        raise ValueError("Mixed HEVC counter read")
    if not valid:
        return False
    # V906 and V1074 partition their own events. Do not assume the same frame
    # or compare the two groups with each other. Never wrap the three-word sum.
    for fmt, sync in zip(pair, sync271):
        for a, b in ((0, 3), (3, 9)):
            total = sum(fmt[a:a+3])
            if total > 0xffffffff or total != sum(sync[b:b+3]):
                return False
    return all(a <= b for a, b in zip(*pair))


def _check_idr(row, *, handoff=False, shared=False, eligibility=False,
               reference=IDR_HD, surface185=False, wait215=False, async215=False, sync271=False,
               format305=False):
    fields = {"reader", "vt", "reader_us", "vt_us"}
    if handoff:
        fields.add("handoff")
    if sync271:
        if not handoff:
            raise ValueError("Direct-sync observations require HEVC handoff counters")
        fields.add("sync271")
    if format305:
        if not sync271:
            raise ValueError("Format observations require HEVC sync counters")
        fields.add("format305")
    if (type(row) is not dict or row.keys() != fields
            or not _integer(row["reader_us"]) or not _integer(row["vt_us"])
            or row["reader_us"] + row["vt_us"] >= 6000000):
        raise ValueError("Invalid HEVC IDR work or time")
    observed = (format305_valid(row["format305"], row["sync271"], row["handoff"]) if format305 else
                sync271_valid(row["sync271"], row["handoff"]) if sync271 else
                not handoff or handoff109_valid(row["handoff"]))
    if not _idr_reader(row["reader"], eligibility=eligibility, reader_us=row["reader_us"], reference=reference):
        if (row["vt"] is not None or row["vt_us"] or
                handoff and row["handoff"] != [[None, None], [None, None]] or
                sync271 and row["sync271"] != [None, None] or
                format305 and row["format305"] != [None, None]):
            raise ValueError("VT work without a verified HEVC IDR")
        return "reader"
    if not _idr_vt(row["vt"], shared=shared, reference=reference, surface185=surface185,
                   wait215=wait215, async215=async215):
        return "vt"
    return "ok" if observed else "counters"


# v23 asks the system Reader for a decoded [0,1/30) interval. No VT session
# fields or original compressed packet sizes are implied by this observation.
READER329_SETUP = {"local_file", "sha256", "asset", "tracks", "format", "reader"}
READER329_EOF = {"count", "pixels", "description", "timing", "decoded_pts", "ok"}
READER329_TIMES = {"pts", "output_pts", "dts", "duration", "output_duration"}


# v25 uses a second, fixed uncompressed file. Only the HEVC run owns the counters.
PLAIN377 = (1843941, 0, 1280 * 720 * 3 // 2, 0x7231fb6d)


def _image329(image, *, plain377=False):
    if type(image) is not dict or "pixel_status" not in image:
        raise ValueError("Missing decoded Reader pixel status")
    keys = _idr_pixels(image, PLAIN377 if plain377 else IDR_MAIN720, plain377=plain377) | READER329_TIMES
    if image["pixel_status"] != "type":
        keys |= {"has_surface", "description_matches"}
        if any(type(image.get(k)) is not bool for k in ("description_matches", "has_surface")):
            raise ValueError("Invalid decoded Reader image properties")
    if (image.keys() != keys or
            any(image[k] not in ("match", "absent", "other") for k in READER329_TIMES)):
        raise ValueError("Invalid decoded Reader timing fields")
    if not image["matched"]:
        return "pixels"
    if not image["description_matches"]:
        return "description"
    if plain377 and any(image[k] != "709" for k in IDR_TAGS):
        return "color"
    if (image["pts"] != "match" or image["output_pts"] != "match" or
            any(image[k] == "other" for k in READER329_TIMES)):
        return "timing"
    return "decoded_pts" if any(image[k] == "absent" for k in READER329_TIMES) else "ok"


# v26 uses nil outputSettings for the MOV. The independent 420v conversion
# reads the pinned payload directly and never counts as a Reader output.
NATIVE389_FORMAT = 0x32767579  # 2vuy
NATIVE389_BYTES = 1280 * 720 * 2
NATIVE389_CRC = 0xb2dddb95


def _native389_bytes(r, count, crc):
    if (type(r["matched"]) is not bool or not _integer(r["checked"])
            or r["checked"] not in (0, count)
            or (not r["checked"] and r["crc"] is not None)
            or (r["checked"] and not _integer(r["crc"]))
            or r["matched"] and (r["checked"] != count or r["crc"] != crc)):
        raise ValueError("Invalid native Reader control bytes")
    # Matching CRC alone cannot upgrade a failed active-byte comparison.


def _native389_sample(s):
    if (type(s) is not dict or s.keys() != {"kind", "one", "ready", "format", "description",
            "has_surface", "timing", "checked", "crc", "matched"}
            or s["kind"] not in ("image", "block", "both", "neither")
            or any(type(s[k]) is not bool for k in ("one", "ready", "description", "timing"))
            or s["format"] is not None and not _integer(s["format"], 1)
            or s["description"] and s["format"] != NATIVE389_FORMAT
            or s["has_surface"] is not None and (
                type(s["has_surface"]) is not bool or s["kind"] not in ("image", "both"))):
        raise ValueError("Invalid native Reader sample")
    _native389_bytes(s, NATIVE389_BYTES, NATIVE389_CRC)
    if s["checked"] and (not (s["one"] and s["ready"] and s["description"])
            or not (s["kind"] == "block" or s["kind"] == "image" and s["has_surface"] is not None)):
        raise ValueError("Unexpected native Reader payload check")
    return "payload" if not s["matched"] else "timing" if not s["timing"] else "ok"


def _native389_transfer(v):
    if (type(v) is not dict or v.keys() != {"status", "error", "src_surface", "dst_surface",
            "checked", "crc", "matched"}
            or v["status"] not in ("source", "fill", "destination", "session", "transfer", "pixels", "ok")
            or not _integer(v["error"], -2**31, 2**31)):
        raise ValueError("Invalid native Reader transfer")
    _native389_bytes(v, PLAIN377[2], PLAIN377[3])
    stage = v["status"]
    for key, reached in (("src_surface", stage != "source"),
                         ("dst_surface", stage not in ("source", "fill", "destination"))):
        if type(v[key]) is not (bool if reached else type(None)):
            raise ValueError("Invalid transfer surface observation")
    if (v["matched"] != (stage == "ok")
            or (v["error"] if stage in ("pixels", "ok") else v["checked"])):
        raise ValueError("Inconsistent transfer stage")


def _reader_errors399(r):
    # Top error first, followed by at most three underlying errors. No free text.
    errors = r["errors"]
    if (type(errors) is not list or len(errors) > 4
            or any(type(pair) is not list or len(pair) != 2 or type(pair[0]) is not str
                   or pair[0] not in ("av", "osstatus", "posix", "cocoa", "other")
                   or not _integer(pair[1], -2**63, 2**63) for pair in errors)):
        raise ValueError("Invalid Reader error chain")
    if r["status"] not in ("start", "read"):
        if errors:
            raise ValueError("Unexpected Reader error chain")
    elif (errors[0][1] if errors else 0) != r["error"]:
        raise ValueError("Inconsistent Reader error chain")


def _reader329_stage(r, *, plain377=False, native389=False, error399=False):
    file_bytes = PLAIN377[0] if plain377 or native389 else IDR_MAIN720[0]
    count, item = ("outputs", "sample") if native389 else ("images", "image")
    fields = {"status", "error", "file_bytes", "tracks", "markers", "ready_markers", "pts0_markers",
              count, item, "terminal"}
    if native389:
        fields.add("transfer")
    if error399:
        fields.add("errors")
    if (type(r) is not dict or r.keys() != fields
            or type(r["status"]) is not str or type(r["tracks"]) is not bool
            or not _integer(r["error"], -2**63, 2**63) or not _integer(r["file_bytes"])
            or not _integer(r["markers"], 0, 9) or not _integer(r[count], 0, 3)
            or not _integer(r["ready_markers"], 0, r["markers"] + 1)
            or not _integer(r["pts0_markers"], 0, r["markers"] + 1)):
        raise ValueError("Invalid decoded Reader fields")
    stage, error, terminal = r["status"], r["error"], r["terminal"]
    n, image = r[count], r[item]
    if error399:
        _reader_errors399(r)
    if (r["file_bytes"] != (0 if stage in ("local_file", "sha256") else file_bytes)
            or r["tracks"] != (stage not in READER329_SETUP or stage == "reader")
            or stage == "local_file" and not 0 <= error < 2**31
            or error and stage not in ("local_file", "tracks", "reader", "start", "read")):
        raise ValueError("Inconsistent decoded Reader setup")
    if native389:
        if r["file_bytes"]:
            _native389_transfer(r["transfer"])
        elif r["transfer"] is not None:
            raise ValueError("Transfer without verified MOV")
    if stage in READER329_SETUP:
        if terminal is not None or n or image is not None or r["markers"]:
            raise ValueError("Unexpected observations before starting the decoded Reader")
        return "reader"
    # Snapshot before cancelReading. Unknown=0, Reading=1, Completed=2, Failed=3, Cancelled=4.
    if (not _integer(terminal, 0, 5)
            or stage in ("start", "read") and terminal == 2
            or stage == "start" and (n or r["markers"])
            or (n == 2) != (stage == "extra")
            or (image is not None) != (n > 0) and not (
                not native389 and stage == "sample" and n == 1 and image is None)):
        raise ValueError("Inconsistent decoded Reader termination")
    if native389:
        outcome = _native389_sample(image) if image is not None else "count"
        eof = stage in ("count", "payload", "timing", "ok")
    else:
        outcome = _image329(image, plain377=plain377) if image is not None else "count"
        eof = stage in READER329_EOF or (plain377 and stage == "color")
    if eof:
        if terminal != 2 or stage != outcome:
            raise ValueError("Inconsistent decoded Reader EOF")
        if native389:
            return "ok" if stage == "ok" and r["transfer"]["status"] == "ok" else "native389"
        if stage in HD_DECODED:
            return stage
    elif stage not in ("start", "read"):
        if (stage not in ("marker", "sample", "extra") or terminal not in (1, 2)
                or stage == "marker" and r["markers"] != 8):
            raise ValueError("Invalid decoded Reader stop")
    return "reader"


def _check_reader329(row, *, plain377=False, native389=False, error399=False):
    fields = {"reader", "reader_us", "handoff", "sync271", "format305"}
    key = "native389" if native389 else "plain377"
    if plain377:
        fields |= {key, "plain_us"}
    if (type(row) is not dict or row.keys() != fields
            or not _integer(row["reader_us"], 0, 6000000)
            or plain377 and not _integer(row["plain_us"], 0, 6000000 - row["reader_us"])):
        raise ValueError("Invalid decoded Reader work or time")
    observed = format305_valid(row["format305"], row["sync271"], row["handoff"])
    main = _reader329_stage(row["reader"], error399=error399)
    if row["reader"]["status"] in READER329_SETUP and (
            row["handoff"] != [[None, None], [None, None]]
            or row["sync271"] != [None, None] or row["format305"] != [None, None]):
        raise ValueError("Unexpected counters before starting the decoded Reader")
    # Validate both even after a setup failure. Early stops discard the entire row.
    control = (_reader329_stage(row[key], plain377=True, native389=native389, error399=error399)
               if plain377 else "ok")
    if main not in HD_DECODED:
        return "reader"
    if control not in HD_DECODED:
        return key
    if not observed:
        return "counters"
    return "decoded_pts" if "decoded_pts" in (main, control) else "ok"


# A paused player output is an application handoff, never a layer readback.
# The query is fixed at 1/60. The returned display time must be exactly 0.
PLAYER349_INPUT = {"local_file", "sha256", "asset", "tracks", "format"}
PLAYER349_EARLY = PLAYER349_INPUT | {"setup", "ready"}
PLAYER349_IMAGE = {"pixels", "color", "timing", "ok"}


def _image349(image):
    if type(image) is not dict or "pixel_status" not in image:
        raise ValueError("Missing player pixel status")
    if (image.keys() != _idr_pixels(image, IDR_MAIN720) | {"display"} or
            image["display"] not in ("match", "absent", "other")):
        raise ValueError("Invalid player image fields")
    if not image["matched"]:
        return "pixels"
    if any(image[k] != "709" for k in IDR_TAGS):
        return "color"
    return "ok" if image["display"] == "match" else "timing"


def _check_player349(row):
    if (type(row) is not dict or row.keys() != {"player", "player_us", "handoff", "sync271", "format305"}
            or not _integer(row["player_us"], 0, 6000000)):
        raise ValueError("Invalid paused player work or time")
    observed = format305_valid(row["format305"], row["sync271"], row["handoff"])
    p = row["player"]
    if (type(p) is not dict or p.keys() != {"status", "error", "file_bytes", "tracks", "ready",
                                           "seek", "has_new", "image"}
            or type(p["status"]) is not str or type(p["tracks"]) is not bool or type(p["ready"]) is not bool
            or not _integer(p["error"], -2**63, 2**63) or not _integer(p["file_bytes"])
            or any(p[k] is not None and type(p[k]) is not bool for k in ("seek", "has_new"))):
        raise ValueError("Invalid paused player fields")
    stage, error = p["status"], p["error"]
    if (stage not in PLAYER349_EARLY | PLAYER349_IMAGE | {"seek", "position", "no_new", "copy_null"}
            or p["file_bytes"] != (0 if stage in ("local_file", "sha256") else IDR_MAIN720[0])
            or p["tracks"] != (stage not in PLAYER349_INPUT)
            or p["ready"] != (stage not in PLAYER349_EARLY)
            or stage == "local_file" and not 0 <= error < 2**31
            or error and stage not in ("local_file", "tracks", "setup", "ready", "seek", "position",
                                       "no_new", "copy_null")):
        raise ValueError("Inconsistent paused player setup or error")
    if stage in PLAYER349_INPUT and (row["handoff"] != [[None, None], [None, None]]
            or row["sync271"] != [None, None] or row["format305"] != [None, None]):
        raise ValueError("Unexpected player observations before input validation")
    # An unfinished or interrupted seek cannot yield an image. A fresh
    # output can legitimately be acquired as NULL (nothing to display).
    if (stage in PLAYER349_EARLY and p["seek"] is not None
            or stage == "seek" and p["seek"] is True
            or stage not in PLAYER349_EARLY | {"seek"} and p["seek"] is not True
            or p["has_new"] is not (False if stage == "no_new" else
                                    True if stage in PLAYER349_IMAGE | {"copy_null"} else None)
            or (p["image"] is not None) != (stage in PLAYER349_IMAGE)):
        raise ValueError("Inconsistent seek or player acquisition")
    if p["image"] is not None and _image349(p["image"]) != stage:
        raise ValueError("Inconsistent paused player image")
    if stage != "ok":
        return "player"
    return "ok" if observed else "counters"


def _check_hd_report(report):
    status, t, cpu, rows = report["status"], report["t"], report["cpu_mc"], report["results"]
    if not (status == "snapshot" and t == cpu == 0 or
            status == "thermal" and t == 55 and 0 <= cpu <= 150000 or
            t in (45, 50, 55) and 0 < cpu < 80000):
        raise ValueError("Invalid HD start sample")
    if status in HD_HALT:
        if rows or report["ok"]:
            raise ValueError("Unexpected work after HD stop")
        return
    if len(rows) != 1:
        raise ValueError("Invalid HD report termination")
    version = report["version"]
    if version == 24:
        expected = _check_player349(rows[0])
    elif version in (23, 25, 26, 27):
        expected = _check_reader329(rows[0], plain377=version in (25, 26, 27),
                                    native389=version in (26, 27), error399=version == 27)
    elif version in IDR_VERSIONS:
        expected = _check_idr(rows[0], handoff=version >= 12, shared=version >= 13,
                              eligibility=version >= 14, surface185=version >= 16,
                              wait215=version >= 17, async215=version in (18, 19, 20, 21, 22),
                              sync271=version in (21, 22), format305=version == 22,
                              reference=IDR_MAIN720 if version >= 15 else IDR_HD)
    else:
        expected = _check_hd(rows[0], version)
    if status != expected or report["ok"] != (status == "ok"):
        raise ValueError("Invalid HD report termination")


def parse_av(data: bytes) -> dict:
    """Require one complete device report. Do not accept Mac control results."""
    if (type(data) is not bytes or len(data) >= 4096 or data.count(b"\n") != 1
            or not data.endswith(b"\n") or b"\r" in data):
        raise ValueError("Expected one AV line")
    try:
        report = json.loads(data.decode("ascii"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("Invalid AV nesting") from exc
    if (type(report) is not dict or type(report.get("version")) is not int
            or report["version"] not in (*ORDER, *HD_REFERENCE, *IDR_VERSIONS, 23, 24, 25, 26, 27)):
        raise ValueError("Invalid AV version")
    version = report["version"]
    expected_fields = ENVELOPE | {"sequence"} if version in SEQUENCE else ENVELOPE
    if (report.keys() != expected_fields or report["platform"] != "ipados"
            or type(report["status"]) is not str or type(report["ok"]) is not bool
            or type(report["t"]) is not int or type(report["cpu_mc"]) is not int
            or type(report["results"]) is not list or version in ORDER and len(report["results"]) != 6):
        raise ValueError("Invalid AV envelope")
    if version in HD_REFERENCE or version in IDR_VERSIONS or version in (23, 24, 25, 26, 27):
        _check_hd_report(report)
        return report
    status, t, cpu = report["status"], report["t"], report["cpu_mc"]
    if version in SEQUENCE:
        _check_sequence(report["sequence"])
    order = ORDER[version]
    rows = [_check(row, i, version) for i, row in enumerate(report["results"])]
    stages = [rows[i] for i in order]
    for i, stage in enumerate(stages):
        if stage in ("timeout", "skipped") and any(x != "skipped" for x in stages[i+1:]):
            raise ValueError("Unexpected work after AV cutoff")
    halted = "skipped" in stages or "timeout" in stages
    if (report["ok"] != (status == "ok") or status not in (*METHODS, "ok", "thermal", "snapshot", "timeout")
            or halted != (status in ("thermal", "snapshot", "timeout"))
            or ("timeout" in stages and status != "timeout")):
        raise ValueError("Invalid AV termination")
    if stages[0] == "skipped" and status in ("thermal", "snapshot"):
        if not ((status == "snapshot" and t == cpu == 0) or
                (t == 55 and 0 <= cpu <= 150000) or (t in (45, 50) and 0 < cpu < 80000)):
            raise ValueError("Invalid skipped AV timing")
    elif t not in (45, 50, 55) or not 0 < cpu < 80000:
        raise ValueError("Invalid AV start sample")
    if not halted:
        expected = next((METHODS[i//2] for i, s in zip(order, stages) if s != "ok"), "ok")
        if status != expected:
            raise ValueError("AV verdict disagrees with results")
    return report
