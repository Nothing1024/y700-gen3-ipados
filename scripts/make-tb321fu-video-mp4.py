#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Package the four pinned, silent elementary streams for an in-memory AVAssetReader."""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile
import zlib

CLIPS = Path(__file__).resolve().parents[1]/'patches/video/Tb321fuVideoClips.json'
EXPECTED = [
    (3559, '6e9a72a213c0100a549bdebdded400eb733d5a2f456b39f3076299aa768fed67'),
    (2735, '60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742'),
    (4767, '8d98f093d89975501c5fcbecda4de539e3c61c1dfafd505e84fffbb519c728c6'),
    (3735, '3346c75ec88ce50c5059e81c9674ca5437a1b53fd95ca9fbc745dfbf17f432fa'),
]


def make(entry, expected):
    tag = 'avc1' if entry['codec'] == 264 else 'hvc1'
    raw = b''.join(b'\0\0\0\1'+base64.b64decode(b, validate=True) for b in entry['units'])
    if sha256(raw).hexdigest() != entry['annex_b_sha256']:
        raise ValueError('wrong elementary stream')
    ffmpeg = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-nostdin']
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)/'clip.mp4'
        subprocess.run(ffmpeg + ['-r', '30', '-i', 'pipe:0', '-c', 'copy', '-an', '-map_metadata', '-1',
                      '-movflags', '+faststart', '-fflags', '+bitexact', '-video_track_timescale', '30000',
                      '-tag:v', tag, '-f', 'mp4', path], input=raw, check=True, timeout=30)
        data = path.read_bytes()
        if (len(data), sha256(data).hexdigest()) != expected:
            raise ValueError('container differs from pinned FFmpeg 9.0.2 output')
        fields = 'codec_tag_string,codec_type,width,height,nb_frames,time_base,duration_ts'
        info = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                          'stream='+fields, '-of', 'json', path], timeout=30))
        if info['streams'] != [dict(codec_type='video',codec_tag_string=tag,width=entry['width'],
                                    height=entry['height'],time_base='1/30000',duration_ts=30000,nb_frames='30')]:
            raise ValueError('expected a single one-second video track')
        nv12 = subprocess.check_output(ffmpeg + ['-hwaccel', 'none', '-threads', '1', '-i', path,
                                       '-an', '-pix_fmt', 'nv12', '-f', 'rawvideo', 'pipe:1'], timeout=30)
    frame = entry['width']*entry['height']*3//2
    if (len(nv12) != frame*30 or zlib.crc32(nv12) != entry['all_crc32'] or
        [zlib.crc32(nv12[i:i+frame]) for i in range(0,len(nv12),frame)] != entry['frame_crc32']):
        raise ValueError('MP4 output differs from elementary track')
    print(tag, entry['width'], len(data), expected[1], '30 verified frames')
    return data


def header():
    if sha256(CLIPS.read_bytes()).hexdigest() != '2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b':
        raise ValueError('review new clip inputs')
    entries = json.loads(CLIPS.read_bytes())
    lines = ['#pragma once', '#include <stdint.h>', '#include <stddef.h>',
             'struct tb_mp4_file { const uint8_t *bytes; size_t length; };']
    table = []
    for i, (entry, expected) in enumerate(zip(entries, EXPECTED, strict=True)):
        data = make(entry,expected)
        lines.append(f'static const uint8_t tb_mp4_clip{i}[] = {{')
        for off in range(0, len(data), 16):
            lines.append('    ' + ','.join(f'0x{x:02x}' for x in data[off:off+16]) + ',')
        lines.append('};')
        table.append(f'    {{ tb_mp4_clip{i}, sizeof tb_mp4_clip{i} }},')
    return '\n'.join(lines + ['static const struct tb_mp4_file tb_mp4_files[] = {'] + table + ['};',''])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--header', type=Path)
    args = ap.parse_args()
    code = header()
    if args.header:
        with args.header.open('x') as output:
            output.write(code)
