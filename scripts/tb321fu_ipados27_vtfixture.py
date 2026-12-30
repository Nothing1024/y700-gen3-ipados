#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Generate read-only VtHost fixtures for pinned board-owned 720p pictures."""
import argparse
import base64
from hashlib import sha256
from itertools import groupby
import json
import os
from pathlib import Path
import subprocess

CLIPS = Path(__file__).resolve().parents[1] / "patches/video/Tb321fuVideoClips.json"
CLIP_PIN = "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"
# First submitted Annex B access unit including parameter sets, then its NV12 output.
PINS = {
    264: ("bc5032b32800c745dd2cbbe5549c7bde0282ce79ead563f35ae9ebbb8a7a9f60",
          "7c6a1d3ea05af06922ca100ef5aa2428dd7f979a1e46a25ada7002be81261f4d"),
    265: ("e3fbf0f6f46358a09c7839c78c0274ce39d3411a263cf9565686f8ef8407903c",
          "ee8f3654cef18ea2cae793fd803fb885547c3aa2f8d1471a947e8a5160c325c0"),
}
WIDTH, HEIGHT = 1280, 720


def reference(codec):
    content = CLIPS.read_bytes()
    if sha256(content).hexdigest() != CLIP_PIN:
        raise ValueError("Changed video clips")
    clip, = (c for c in json.loads(content)
             if (c["codec"], c["width"], c["height"]) == (codec, WIDTH, HEIGHT))
    count, fmt = (3, "h264") if codec == 264 else (4, "hevc")
    annex = b"".join(b"\0\0\0\1" + base64.b64decode(u, validate=True)
                     for u in clip["units"][:count])
    if sha256(annex).hexdigest() != PINS[codec][0]:
        raise ValueError("Changed parameter sets or first access unit")
    frame = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "none", "-threads", "1",
        "-f", fmt, "-i", "pipe:0", "-frames:v", "1", "-pix_fmt", "nv12",
        "-f", "rawvideo", "pipe:1"], input=annex, timeout=15,
        env={k: v for k, v in os.environ.items() if k != "SDKROOT"})
    if len(frame) != WIDTH * HEIGHT * 3 // 2 or sha256(frame).hexdigest() != PINS[codec][1]:
        raise ValueError("Unverified software decode")
    return annex, frame


def row_runs(frame):
    """Index each visible row into a shared list of repeated byte pairs."""
    runs, rows, offsets = [], [], {}
    for y in range(HEIGHT * 3 // 2):
        row = frame[y * WIDTH:(y + 1) * WIDTH]
        if row not in offsets:
            offsets[row] = len(runs)
            pairs = zip(row[::2], row[1::2], strict=True)
            for (a, b), group in groupby(pairs):
                runs.append((sum(1 for _ in group), a, b))
        rows.append(offsets[row])
    if len(runs) >= 65536:
        raise ValueError("Reference row index overflow")
    return runs, rows


def array(typename, name, values, columns):
    lines = [f"static constexpr {typename} {name}[] = {{"]
    for i in range(0, len(values), columns):
        lines.append("    " + ",".join(map(str, values[i:i + columns])) + ",")
    return [*lines, "};"]


# Whole 30-frame software decodes. The input JSON and its independently
# recorded per-picture CRCs must also agree. No digest is sent to the kernel.
SEQUENCE_PINS = {
    264: "1c2e903661fb73f4becc30dddd0409f5244e499b906a18c6fc3871cccb386dd1",
    265: "d073cb20cc34834e6ec13c2ae4e0a709c591d4c61ee0f545facd656f8927355f",
}
PICTURES = 30
PICTURE_BYTES = WIDTH * HEIGHT * 3 // 2


def sequence(codec):
    import zlib

    content = CLIPS.read_bytes()
    if sha256(content).hexdigest() != CLIP_PIN:
        raise ValueError("Changed video clips")
    clip, = (c for c in json.loads(content)
             if (c["codec"], c["width"], c["height"]) == (codec, WIDTH, HEIGHT))
    fmt = "h264" if codec == 264 else "hevc"
    units = [base64.b64decode(u, validate=True) for u in clip["units"]]
    types = [u[0] & 31 if codec == 264 else (u[0] >> 1) & 63 for u in units]
    first = [7, 8, 5] if codec == 264 else [32, 33, 34, 20]
    if types != first + [1] * (PICTURES - 1):
        raise ValueError("Expected one IDR and 29 P pictures")
    units = [b"\0\0\0\1" + unit for unit in units]
    prefix = b"".join(units[:-PICTURES])
    units = units[-PICTURES:]
    units[0] = prefix + units[0]
    annex = b"".join(units)
    if (sha256(annex).hexdigest() != clip["annex_b_sha256"] or len(annex) >= 65536
            or sha256(units[0]).hexdigest() != PINS[codec][0] or len(set(units)) != PICTURES):
        raise ValueError("Unexpected sequence inputs")
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "none", "-threads", "1",
        "-f", fmt, "-i", "pipe:0", "-pix_fmt", "nv12", "-f", "rawvideo", "pipe:1"],
        input=annex, timeout=30, env={k: v for k, v in os.environ.items() if k != "SDKROOT"})
    if (len(raw) != PICTURES * PICTURE_BYTES or sha256(raw).hexdigest() != SEQUENCE_PINS[codec]
            or [zlib.crc32(raw[i:i+PICTURE_BYTES]) for i in range(0, len(raw), PICTURE_BYTES)]
            != clip["frame_crc32"]):
        raise ValueError("Unverified software decode sequence")
    return units, len(prefix), raw


def sequence_arrays(codec):
    units, prefix, raw = sequence(codec)
    runs, blocks, offsets = [], [], {}
    inputs, pictures = [0], [0]
    for i, unit in enumerate(units):
        inputs.append(inputs[-1] + len(unit))
        rows = (raw[pos:pos + WIDTH] for pos in
                range(i * PICTURE_BYTES, (i + 1) * PICTURE_BYTES, WIDTH))
        for row, group in groupby(rows):
            if row not in offsets:
                offsets[row] = len(runs)
                for (a, b), pairs in groupby(zip(row[::2], row[1::2], strict=True)):
                    runs.append((sum(1 for _ in pairs), a, b))
            blocks.append((sum(1 for _ in group), offsets[row]))
        pictures.append(len(blocks))
    if max(len(runs), len(blocks)) >= 65536:
        raise ValueError("Sequence row index overflow")
    return [
        f"static constexpr unsigned prefix{codec} = {prefix};",
        *array("uint8_t", f"stream{codec}", b"".join(units), 20),
        *array("uint16_t", f"inputs{codec}", inputs, 12),
        *array("uint16_t", f"pictures{codec}", pictures, 12),
        *array("Block", f"blocks{codec}", ["{%d,%d}" % block for block in blocks], 8),
        *array("Run", f"pairs{codec}", ["{%d,%d,%d}" % run for run in runs], 6),
    ]


def header(with_sequence=False):
    lines = ["// SPDX-License-Identifier: BSD-2-Clause-Patent",
             "// Generated by tb321fu_ipados27_vtfixture.py from the pinned 720p clips."]
    for codec in PINS:
        annex, frame = reference(codec)
        runs, rows = row_runs(frame)
        lines += array("uint8_t", f"annex{codec}", annex, 20)
        lines += array("uint16_t", f"rows{codec}", rows, 24)
        lines += array("Run", f"runs{codec}", ["{%d,%d,%d}" % run for run in runs], 6)
    if with_sequence:
        lines += ["#if TB321FU_VT_SEQUENCE", "struct Block { uint16_t rows, run; };"]
        for codec in PINS:
            lines += sequence_arrays(codec)
        lines.append("#endif")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sequence", action="store_true", help="also emit all 30 pictures per codec")
    args = parser.parse_args()
    args.output.write_text(header(args.sequence), encoding="ascii")
