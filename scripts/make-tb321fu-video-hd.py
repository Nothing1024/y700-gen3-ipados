#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Generate or replay four silent, moving colour-bar clips. No external media."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
import zlib

BOARD = Path(__file__).resolve().parents[1]
CLIPS = BOARD / 'patches/video/Tb321fuVideoClips.json'
SIZES = ((1280, 720), (1920, 1080))
CODECS = {264: 'h264', 265: 'hevc'}
N = 30
COLORS = ((48, 104, 160), (96, 160, 96), (144, 128, 80), (208, 96, 144))
BAR = (180, 140, 60)


def source(w, h):
    for frame in range(N):
        # Four quadrants with a moving bar whose edges lie on chroma boundaries.
        for plane in range(3):
            f = 1 if plane == 0 else 2
            half = w//(f*2)
            left = 16 * frame // f
            bar = 128 // f
            for side in (0, 2):
                row = b''.join(bytes([c[plane]])*half for c in COLORS[side:side+2])
                yield (row[:left] + bytes([BAR[plane]])*bar + row[left+bar:]) * (h//(f*2))


def ffmpeg(args, data):
    return subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin',
                           *args, 'pipe:1'], input=data, stdout=subprocess.PIPE,
                          check=True, timeout=90).stdout


def encode(codec, w, h):
    opts = 'keyint=60:min-keyint=60:scenecut=0:bframes=0:ref=1:repeat-headers=1'
    if codec == 265:
        opts += ':pools=none:frame-threads=1:info=0:wpp=0:log-level=error'
    args = ['-f', 'rawvideo', '-pixel_format', 'yuv420p', '-video_size', f'{w}x{h}',
            '-framerate', '30', '-i', 'pipe:0', '-an', '-c:v', f'libx{codec}',
            '-threads', '1', '-qp', '18', '-preset', 'veryfast', f'-x{codec}-params', opts,
            '-frames:v', str(N), '-f', CODECS[codec]]
    raw = ffmpeg(args, b''.join(source(w,h)))
    units = [nal for nal in re.split(b'\x00\x00+\x01', raw) if nal]
    return [unit for unit in units if kind(codec, unit) not in ((6, 9) if codec == 264 else (35, 39, 40))]


def kind(codec, unit):
    return (unit[0] & 31) if codec == 264 else ((unit[0] >> 1) & 63)


def reference(codec, w, h, units):
    if not all(1 < len(unit) < 65536 for unit in units):
        raise ValueError('invalid NAL length')
    expected = [7, 8, 5] if codec == 264 else [32, 33, 34, 20]
    if [kind(codec, unit) for unit in units] != expected + [1]*(N-1):
        raise ValueError('expected one IDR and 29 single-slice P pictures')
    annex_b = b''.join(b'\0\0\0\1' + unit for unit in units)
    nv12 = ffmpeg(['-hwaccel', 'none', '-threads', '1', '-f', CODECS[codec], '-i', 'pipe:0',
                   '-an', '-pix_fmt', 'nv12', '-f', 'rawvideo'], annex_b)
    stride = w*h*3//2
    if len(nv12) != stride*N:
        raise ValueError('unexpected reference frame count or dimensions')
    checksums = [zlib.crc32(nv12[i:i+stride]) for i in range(0, len(nv12), stride)]
    if len(set(checksums)) != N:
        raise ValueError('all 30 pictures should be distinct')
    print(f'{codec} {w}x{h} frames={N} annexb={len(annex_b)} crc32={zlib.crc32(nv12):08x}')
    return dict(annex_b_sha256=sha256(annex_b).hexdigest(), frame_crc32=checksums,
                all_crc32=zlib.crc32(nv12))


def generate():
    entries = []
    for w,h in SIZES:
        for codec in CODECS:
            units = encode(codec,w,h)
            entries.append(dict(codec=codec, width=w, height=h, **reference(codec,w,h,units),
                                units=[base64.b64encode(u).decode('ascii') for u in units]))
    return entries


def check(entries):
    if [(e['width'],e['height'],e['codec']) for e in entries] != [
            (w,h,codec) for w,h in SIZES for codec in CODECS]:
        raise ValueError('clip inventory changed')
    for entry in entries:
        codec, w, h = entry['codec'], entry['width'], entry['height']
        units = [base64.b64decode(b, validate=True) for b in entry['units']]
        if not all(entry[k] == value for k,value in reference(codec,w,h,units).items()):
            raise ValueError('fixture failed reference decode')


def header(entries):
    lines = ['// Generated for a private timed build from the checked 30-frame samples.',
             '#pragma once', '#include <stdint.h>', 'enum { TB_HD_COUNT = 30, TB_HD_CLIPS = 4 };',
             'struct tb_hd_clip {',
             '    unsigned codec, w, h;',
             '    const uint8_t *data;',
             '    uint32_t count, offset[34], frame_crc[TB_HD_COUNT], all_crc;',
             '};']
    clips = []
    for i, e in enumerate(entries):
        units = [base64.b64decode(b, validate=True) for b in e['units']]
        frames = len(e['frame_crc32'])
        if frames not in (3, N) or len(units) != frames + (2 if e['codec'] == 264 else 3):
            raise ValueError('expected a checked set of parameter sets and pictures')
        coded = bytearray()
        offsets = []
        for j, unit in enumerate(units):
            offsets.append(len(coded))
            if j >= len(units)-frames:
                coded.extend(struct.pack('>I',len(unit)))
            coded.extend(unit)
        offsets.append(len(coded))
        lines.append(f'static const uint8_t tb_hd_data_{i}[] = {{')
        for pos in range(0,len(coded),16):
            lines.append('    ' + ','.join(f'0x{x:02x}' for x in coded[pos:pos+16]) + ',')
        lines.append('};')
        clips.append(f"    {{{e['codec']},{e['width']},{e['height']},tb_hd_data_{i},sizeof tb_hd_data_{i},\n"
                     '     {' + ','.join(map(str,offsets)) + '},\n'
                     '     {' + ','.join(f'0x{v:08x}u' for v in e['frame_crc32']) + '},\n'
                     f"     0x{e['all_crc32']:08x}u}},")
    lines.append('static const struct tb_hd_clip tb_hd[TB_HD_CLIPS] = {')
    lines.extend(clips)
    lines.extend(['};',''])
    return '\n'.join(lines)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--output', type=Path, help='generate new fixtures, never overwrite')
    mode.add_argument('--header', type=Path, help='generate a C header from checked data')
    args = parser.parse_args()
    if args.output:
        samples = generate()
        with args.output.open('x') as f:
            json.dump(samples,f,indent=2)
            f.write('\n')
    else:
        samples = json.loads(CLIPS.read_bytes())
        check(samples)
        if args.header:
            with args.header.open('x') as f:
                f.write(header(samples))
