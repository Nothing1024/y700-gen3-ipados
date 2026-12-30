#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent full-resolution reference. Only the two pinned local synthetic streams."""
import base64
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import subprocess
import zlib


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]  # In tools/tb321fu-frame27 when installed in the repository.
FIXTURE = ROOT / "patches/video/Tb321fuVideoClips.json"
DIGEST = "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"
W, H, FRAMES = 1280, 720, 30
Y = W * H
FRAME = Y * 3 // 2


def channel(value):
    return max(0, min(255, (value + 128) // 256))


def rgba_row(y, u, v):
    if len(y) != W or len(u) != W//2 or len(v) != W//2:
        raise ValueError("Invalid active row length")
    row = bytearray()
    for x, value in enumerate(y):
        c = 298 * (value - 16)
        d = u[x >> 1] - 128
        e = v[x >> 1] - 128
        row.extend((channel(c + 459*e), channel(c - 55*d - 136*e), channel(c + 541*d), 255))
    return bytes(row)


def rgba(planes):
    if len(planes) != FRAME:
        raise ValueError("Invalid active plane lengths")
    out = bytearray()
    last = None
    for y in range(H):
        uv = (y >> 1) * (W//2)
        u = Y + uv
        v = Y + Y//4 + uv
        key = (planes[y*W:(y+1)*W], planes[u:u+W//2], planes[v:v+W//2])
        if key != last:
            row = rgba_row(*key)
            last = key
        out.extend(row)
    return out


def encoded_length(pixels):
    if len(pixels) != 4*Y:
        raise ValueError("Invalid RGBA size")
    last, count = None, 0
    for pos in range(0, len(pixels), 4*W):
        row = pixels[pos:pos+4*W]
        if row != last:
            count += 2 + 6 * sum(1 for _ in groupby(memoryview(row).cast("I")))
            last = row
    return count


def decode():
    raw = FIXTURE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unknown synthetic fixture")
    clips = json.loads(raw)
    for index, fmt in enumerate(("h264", "hevc")):
        clip = clips[index]
        if (clip["codec"],clip["width"],clip["height"]) != (264+index,W,H):
            raise ValueError("Unexpected fixture layout")
        stream = b"".join(b"\0\0\0\1" + base64.b64decode(unit, validate=True) for unit in clip["units"])
        if hashlib.sha256(stream).hexdigest() != clip["annex_b_sha256"]:
            raise ValueError("Unexpected compressed stream")
        data = subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror",
             "-threads", "1", "-hwaccel", "none", "-protocol_whitelist", "pipe",
             "-f", fmt, "-i", "pipe:0", "-map", "0:v:0", "-an", "-sn", "-dn", "-threads:v", "1",
             "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"],
            input=stream, env={k: v for k,v in os.environ.items() if k not in ("SDKROOT","FFREPORT")}, timeout=20)
        if len(data) != FRAME * FRAMES:
            raise ValueError("Unexpected raw video size")
        total = 0
        for n in range(FRAMES):
            p = data[n*FRAME:(n+1)*FRAME]
            nv12 = bytearray(p)
            nv12[Y::2], nv12[Y+1::2] = p[Y:Y+Y//4], p[Y+Y//4:]
            if zlib.crc32(nv12) != clip["frame_crc32"][n]:
                raise ValueError("Unexpected decoded pixels")
            total = zlib.crc32(nv12, total)
            if n == FRAMES - 1 and total != clip["all_crc32"]:
                raise ValueError("Unexpected movie digest")
            yield index, n, p
        del data


def generate():
    clips = [{"rgba_frame": [], "rgba_prefix": [0], "lengths": []} for _ in range(2)]
    for index, _, yuv in decode():
        clip = clips[index]
        pixels = rgba(yuv)
        clip["rgba_frame"].append(zlib.crc32(pixels))
        clip["rgba_prefix"].append(zlib.crc32(pixels, clip["rgba_prefix"][-1]))
        clip["lengths"].append(encoded_length(pixels))
    return {"clips": clips}


if __name__ == "__main__":
    print(json.dumps(generate(), indent=2))
