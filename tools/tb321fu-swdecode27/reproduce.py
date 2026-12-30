#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Offline, serial creator and verifier, based on tb321fu-frame27/motion/reproduce.py."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
from zlib import crc32
import hd


HERE = Path(__file__).resolve().parent
VIDEO = ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-cpucount', '1',
         '-filter_threads', '1', '-filter_complex_threads', '1', '-protocol_whitelist', 'file',
         '-threads:v', '1']
PROBE = ['ffprobe', '-v', 'error', '-cpucount', '1', '-threads', '1',
         '-protocol_whitelist', 'file', '-of', 'json']


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(cmd, **kw):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, check=True, timeout=120, **kw)


def output(cmd):
    return run(cmd, stdout=subprocess.PIPE).stdout


def encode(work, raw, codec, w, h, count, qp):
    hevc = codec == 265
    name = 'x265' if hevc else 'x264'
    params = ('keyint=60:min-keyint=60:scenecut=0:ipratio=1.25:bframes=0:ref=1:aud=0:'
              f'repeat-headers={int(not hevc)}:colorprim=bt709:transfer=bt709:colormatrix=bt709:')
    params += ('pools=none:frame-threads=1:info=0:wpp=0:open-gop=0:b-adapt=0:b-pyramid=0'
               if hevc else 'threads=1:lookahead-threads=1:open-gop=0:b-adapt=0:b-pyramid=none')
    movie = work / f'{codec}.mp4'
    run([*VIDEO, '-f', 'rawvideo', '-pixel_format', 'yuv420p', '-video_size', f'{w}x{h}',
         '-framerate', '30', '-i', raw, '-an', '-sn', '-dn', '-map', '0:v:0', '-vf',
         'setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709',
         '-frames:v', str(count), '-c:v', 'lib'+name, '-preset', 'medium', '-qp', str(qp),
         '-threads:v', '1', '-refs:v', '1', '-bf', '0', '-'+name+'-params', params,
         '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
         '-bsf:v', 'filter_units=remove_types=' + ('39|40' if hevc else '6'),
         '-tag:v', 'hvc1' if hevc else 'avc1', '-map_metadata', '-1', '-movflags', '+faststart',
         '-fflags', '+bitexact', '-video_track_timescale', '30000', '-f', 'mp4', movie])
    return movie


def avcc_or_hvcc(data, first, hevc):
    """Read the single pinned-format configuration preceding mdat."""
    box = b'hvcC' if hevc else b'avcC'
    require(data[:first].count(box) == 1, 'configuration count')
    pos = data.index(box)
    end = pos - 4 + int.from_bytes(data[pos-4:pos], 'big')
    head = pos + 4
    require(head < end <= first-8 and data[head] == 1, 'configuration bounds')
    require(data[head+(21 if hevc else 4)] & 3 == 3, 'four-byte NAL lengths')
    if hevc:
        require(data[head+22] == 3, 'VPS/SPS/PPS arrays')
    else:
        require(data[head+5] & 31 == 1, 'one SPS')
    i = head + (23 if hevc else 6)
    params = []
    for kind in ([32, 33, 34] if hevc else [7, 8]):
        if hevc:
            require(data[i] & 63 == kind and data[i+1:i+3] == b'\x00\x01', 'one HEVC parameter')
            i += 3
        elif kind == 8:
            require(data[i] == 1, 'one PPS')
            i += 1
        length = int.from_bytes(data[i:i+2], 'big')
        i += 2
        require(length >= 2 and i + length <= end, 'parameter length')
        require(((data[i] >> 1) & 63 if hevc else data[i] & 31) == kind, 'parameter type')
        params.append((i, length))
        i += length
    require(i == end or (not hevc and data[i:end] == b'\xfd\xf8\xf8\x00'), 'unexpected extra parameters')
    return params


def timeline(movie, data, codec, w, h, count):
    hevc = codec == 265
    fields = ('packet=pos,size,pts,dts,duration,flags:stream=codec_name,codec_type,codec_tag_string,width,'
              'height,profile,level,field_order,pix_fmt,color_range,color_primaries,color_transfer,color_space,'
              'has_b_frames,time_base,nb_frames,start_pts,duration_ts,avg_frame_rate,r_frame_rate')
    facts = json.loads(output([*PROBE, '-show_entries', fields, movie]))
    expect = dict(codec_name='hevc' if hevc else 'h264', codec_type='video',
                  codec_tag_string='hvc1' if hevc else 'avc1', profile='Main' if hevc else 'High',
                  level=((120 if hevc else 40) if w == 1920 else (150 if hevc else 51)),
                  width=w, height=h, pix_fmt='yuv420p', color_range='tv', field_order='progressive',
                  color_primaries='bt709', color_transfer='bt709', color_space='bt709',
                  has_b_frames=0, time_base='1/30000', nb_frames=str(count), start_pts=0,
                  duration_ts=count*1000, avg_frame_rate='30/1', r_frame_rate='30/1')
    require(facts['streams'] == [expect], f'expected one silent limited BT.709 track: {facts["streams"]}')
    packets = facts['packets']
    offsets = [int(p['pos']) for p in packets] + [len(data)]
    require(len(packets) == count and all(
        p['pts'] == p['dts'] == i*1000 and p['duration'] == 1000 and
        ('K' in p['flags']) == (i == 0) and offsets[i+1]-offsets[i] == int(p['size'])
        for i, p in enumerate(packets)), 'packet positions or timestamps')
    frames = json.loads(output([*PROBE, '-show_entries',
        'frame=key_frame,pict_type,pts,pkt_dts,duration,pkt_pos,width,height,interlaced_frame', movie]))['frames']
    require(len(frames) == count and all(f == dict(key_frame=int(not i), pts=1000*i, pkt_dts=1000*i,
        duration=1000, pkt_pos=str(offsets[i]), width=w, height=h,
        pict_type='P' if i else 'I', interlaced_frame=0) for i,f in enumerate(frames)), 'decoded frame order')
    params = avcc_or_hvcc(data, offsets[0], hevc)
    stream, annex = hd.unpack(int(hevc), data, offsets, params)
    require(max(len(stream), len(data)) < 128*1024, 'compressed file exceeds motion storage')
    config = sum(n+4 for _, n in params)
    require(config <= 256 and len(stream) == len(data)-offsets[0]+(config if hevc else 0), 'configuration length')
    metadata = dict(track=expect, types='I'+'P'*(count-1), pts=[p['pts'] for p in packets],
        dts=[p['dts'] for p in packets], duration=[p['duration'] for p in packets],
        mp4Positions=offsets, mp4Bytes=len(data), payloadBytes=len(data)-offsets[0],
        parameterOffsetsLengths=params, parameterPrefixBytes=config, annexOffsets=annex,
        annexBytes=len(stream), annexSha256=sha256(stream).hexdigest(),
        maxSampleBytes=max(int(p['size']) for p in packets),
        maxAccessUnitBytes=max(b-a for a,b in zip(annex,annex[1:])),
        firstAccessUnitSha256=sha256(stream[:annex[1]]).hexdigest())
    return stream, offsets, metadata


def markers(frame, w, h, i):
    """Read frame IDs from decoded luma, independently of media metadata."""
    s = w//960
    def y(x, row):
        return frame[row*s*w+x*s]
    marker = [y(44+30*k, 18) for k in range(30)]
    gray = sum((y(40+20*k, 40) > 128) << k for k in range(5))
    require([n for n,v in enumerate(marker) if v>180] == [i] and gray == (i^(i>>1)), 'frame ID')
    levels = [y(75+90*k, 520) for k in range(10)]
    require(all(abs(a-b)<=5 for a,b in zip(levels, [16,48,96,104,160,235,122,122,122,122]))
            and levels[3]-levels[2]>=4, 'contrast patches')
    uv = [tuple(frame[w*h+260*s*w+x*s:w*h+260*s*w+x*s+2]) for x in (615,705,795,885)]
    require(all(abs(a-c)<=6 and abs(b-d)<=6 for (a,b),(c,d) in zip(uv,[(72,128),(184,128),(128,72),(128,184)])),
            'chroma reference or interleaving')
    edge = [frame[w*(h-1)+x] for x in (w//4,3*w//4)]
    require(edge[0] > 175 and edge[1] < 65, 'last visible line')
    return dict(pulseIndex=marker.index(max(marker)), gray=gray, luma=levels, chroma=uv, lastLuma=edge)


def verify(work, movie, codec, w, h, count, dest):
    data = movie.read_bytes()
    digest = sha256(data).hexdigest()
    filename = f'tb321fu-av27-{codec}-{digest[:16]}.mp4'
    stream, positions, info = timeline(movie, data, codec, w, h, count)
    bitstream = work / ('sample.h264' if codec == 264 else 'sample.hevc')
    bitstream.write_bytes(stream)
    raw = work/'output.raw'
    common = [*VIDEO, '-xerror', '-hwaccel', 'none', '-c:v', 'h264' if codec==264 else 'hevc']
    def decode(src, fmt):
        run([*common, '-i', src, '-an', '-sn', '-dn', '-map', '0:v:0', '-fps_mode', 'passthrough',
             '-threads:v', '1', '-pix_fmt', fmt, '-f', 'rawvideo', raw])
        require(raw.stat().st_size == count*w*h*3//2, 'unexpected decoded length')
    decode(movie, 'yuv420p')
    with raw.open('rb') as feed:
        result = subprocess.check_output([work/'reference'], stdin=feed, timeout=60)
    raw.unlink()
    rows = [list(map(int, row.split())) for row in result.splitlines()]
    require(len(rows) == count, 'wrong frame count')
    nv, rgb, nv_prefix, rgb_prefix = zip(*rows, strict=True)
    require(len(set(nv)) == len(set(rgb)) == count, 'frame repetition')
    checks = dict(codec=codec, offsets=positions, nv12=list(nv), rgba=list(rgb),
                  nvPrefix=[0,*nv_prefix], rgbPrefix=[0,*rgb_prefix])
    info.update(codec=codec, file=filename, mp4Sha256=digest, nv12BytesPerFrame=w*h*3//2,
                rgbaBytesPerFrame=w*h*4, nv12Sha256=[])
    # Independently decode the reconstructed stream with FFmpeg's NV12 converter.
    decode(bitstream, 'nv12')
    prefix = 0
    with raw.open('rb') as fp:
        for i in range(count):
            pixels = fp.read(w*h*3//2)
            prefix = crc32(pixels, prefix)
            require(crc32(pixels)==nv[i] and prefix==nv_prefix[i], 'Annex B vs MP4 pixel mismatch')
            info['nv12Sha256'].append(sha256(pixels).hexdigest())
            marker = markers(pixels, w, h, i)
            if not i:
                info['first'] = dict(marker, yCRC32=crc32(pixels[:w*h]), uvCRC32=crc32(pixels[w*h:]),
                                     nv12CRC32=nv[0], rgbaCRC32=rgb[0])
    raw.unlink()
    (dest / filename).write_bytes(data)
    print(filename, len(data), 'Annex B', len(stream), 'max AU', info['maxAccessUnitBytes'],
          'first NV12', hex(nv[0]), 'prefix', hex(prefix), flush=True)
    return checks, info


def generate(root, scale, count, qp):
    w,h=960*scale,540*scale
    work, dest = root/'build', root/'clips'
    work.mkdir()
    dest.mkdir()
    for src in ('scene','reference'):
        run(['cc','-std=c17','-Wall','-Wextra','-Werror','-O2',f'-DSCALE={scale}',f'-DFRAMES={count}',
             HERE/(src+'.c'),'-o',work/src,*(['-lz'] if src=='reference' else [])])
    raw=work/'input.yuv'
    with raw.open('wb') as out:
        run([work/'scene'],stdout=out)
    require(raw.stat().st_size==count*w*h*3//2,'wrong raw length')
    movies=[encode(work,raw,codec,w,h,count,qp) for codec in (264,265)]
    with raw.open('rb') as f:
        digest=sha256()
        for block in iter(lambda:f.read(1048576),b''):
            digest.update(block)
    raw.unlink()
    checks,info=[],[]
    for codec,movie in zip((264,265),movies,strict=True):
        row, entry=verify(work,movie,codec,w,h,count,dest)
        checks.append(row)
        info.append(entry)
    metadata=dict(width=w,height=h,count=count,qp=qp,sourceI420Sha256=digest.hexdigest(),clips=info)
    for name,value in (('checks.json',checks),('inventory.json',metadata)):
        payload=(json.dumps(value,indent=2)+'\n').encode()
        print(name,sha256(payload).hexdigest(),flush=True)
        (dest/name).write_bytes(payload)
    return dest


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uhd',action='store_true',help='short 4K control')
    parser.add_argument('--create',action='store_true',help='create only if the fixed folder is absent')
    opt=parser.parse_args()
    target=HERE/('uhd' if opt.uhd else 'hd')
    os.environ.pop('SDKROOT',None)
    os.nice(max(0,14-os.nice(0)))
    require(not opt.create or not target.exists(), 'refusing to overwrite originals')
    print(output(['ffmpeg','-version']).splitlines()[0].decode(),flush=True)
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        os.environ.update(TMPDIR=temp,HOME=temp,CLANG_MODULE_CACHE_PATH=temp)
        fresh=generate(Path(temp), *((4,4,33) if opt.uhd else (2,30,33)))
        if opt.create:
            fresh.rename(target)
        else:
            require(sorted(p.name for p in fresh.iterdir())==sorted(p.name for p in target.iterdir()),'inputs')
            for p in fresh.iterdir():
                require(p.read_bytes()==(target/p.name).read_bytes(), f'changed {p.name}, originals untouched')
            print('All encoded and reference files identical.')
