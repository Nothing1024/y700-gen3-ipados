#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent offline reference from the repository's two synthetic raw elementary streams."""
import base64
import hashlib
from itertools import groupby
import json
from pathlib import Path
import subprocess
import zlib

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"
PICKS = (0, 15, 29)


def rgba(planes):
    # Average the corresponding 2x2 luma block, use its single Cb and Cr value.
    w, h = 640, 360
    clamp = bytes(min(255, max(0, x)) for x in range(-384, 640))
    pixels = bytearray()
    for y in range(h):
        for x in range(w):
            pos = y * (4 * w) + 2*x
            c = 298 * ((sum(planes[pos:pos+2]) + sum(planes[pos+2*w:pos+2*w+2]) + 2)//4 - 16)
            d = planes[4*w*h + y*w + x] - 128
            e = planes[5*w*h + y*w + x] - 128
            for value in (c+459*e, c-55*d-136*e, c+541*d):
                pixels.append(clamp[384 + ((value+128)//256)])
            pixels.append(255)
    return pixels


def encoded_length(pixels):
    """Independent v4/v5 byte count for identical consecutive rows and pixel runs."""
    length = 0
    previous = None
    for offset in range(0, len(pixels), 640*4):
        row = pixels[offset:offset+640*4]
        if row != previous:
            length += 2 + 6 * sum(1 for _ in groupby(memoryview(row).cast("I")))
            previous = row
    return length


def generate(prefixes=None, *, all_frames=False):
    raw = (ROOT / "patches/video/Tb321fuVideoClips.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unknown fixture")
    result = []
    for fixture, fmt in zip(json.loads(raw)[:2], ("h264", "hevc")):
        stream = b"".join(b"\0\0\0\1" + base64.b64decode(unit, validate=True) for unit in fixture["units"])
        if hashlib.sha256(stream).hexdigest() != fixture["annex_b_sha256"]:
            raise ValueError("Unexpected elementary stream")
        data = subprocess.check_output(
            ["env", "-u", "SDKROOT", "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
             "-threads", "1", "-hwaccel", "none", "-protocol_whitelist", "pipe", "-f", fmt,
             "-i", "pipe:0", "-an", "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"],
            input=stream, timeout=20)
        size = 1280 * 720
        frame_size = size * 3 // 2
        if len(data) != frame_size * 30:
            raise ValueError("Unexpected decoded size")
        images, cumulative, partial = [], 0, [0]
        rgb_prefix, lengths = [0], []
        for n in range(30):
            p = data[frame_size*n:frame_size*(n+1)]
            yuv = bytearray(p)
            yuv[size::2], yuv[size+1::2] = p[size:size*5//4], p[size*5//4:]
            if zlib.crc32(yuv) != fixture["frame_crc32"][n]:
                raise ValueError("Unexpected decoded frame")
            cumulative = zlib.crc32(yuv, cumulative)
            partial.append(cumulative)
            if all_frames or n in PICKS:
                pixels = rgba(p)
                images.append(zlib.crc32(pixels))
                if all_frames:
                    rgb_prefix.append(zlib.crc32(pixels, rgb_prefix[-1]))
                    lengths.append(encoded_length(pixels))
        if cumulative != fixture["all_crc32"]:
            raise ValueError("Unexpected clip digest")
        if prefixes is not None:
            prefixes.append(tuple(partial))
        result.append((tuple(images), tuple(rgb_prefix), tuple(lengths)) if all_frames else tuple(images))
    return tuple(result)


if __name__ == "__main__":
    print(generate())
