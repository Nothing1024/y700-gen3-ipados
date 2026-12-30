#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Optional authoring check. Rebuild both silent clips in temporary storage only."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(work, codec):
    hevc = codec == 265
    name = "x265" if hevc else "x264"
    params = ("keyint=60:min-keyint=60:scenecut=0:ipratio=1.25:bframes=0:ref=1:aud=0:"
              f"repeat-headers={int(not hevc)}:colorprim=bt709:transfer=bt709:colormatrix=bt709:")
    params += ("pools=none:frame-threads=1:info=0:wpp=0:open-gop=0:b-adapt=0:b-pyramid=0"
               if hevc else "threads=1:open-gop=0:b-adapt=0:b-pyramid=none")
    movie = work / f"{codec}.mp4"
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "pipe",
           "-f", "rawvideo", "-pixel_format", "yuv420p", "-video_size", "1280x720", "-framerate", "30",
           "-i", "pipe:0", "-an", "-sn", "-dn", "-map", "0:v:0", "-vf",
           "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
           "-frames:v", "30", "-c:v", "lib" + name, "-preset", "medium", "-qp", "32",
           "-threads:v", "1", "-refs:v", "1", "-bf", "0", "-" + name + "-params", params,
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-bsf:v", "filter_units=remove_types=" + ("39|40" if hevc else "6"),
           "-tag:v", "hvc1" if hevc else "avc1", "-map_metadata", "-1", "-movflags", "+faststart",
           "-fflags", "+bitexact", "-video_track_timescale", "30000", "-f", "mp4", movie]
    with subprocess.Popen([work / "scene"], stdout=subprocess.PIPE) as source:
        try:
            subprocess.run(cmd, stdin=source.stdout, check=True, timeout=60)
        finally:
            source.stdout.close()
        require(source.wait(timeout=5) == 0, "scene generation failed")
    return movie


def verify(work, codec):
    movie = encode(work, codec)
    data = movie.read_bytes()
    digest = sha256(data).hexdigest()
    pinned = HERE / f"tb321fu-av27-{codec}-{digest[:16]}.mp4"
    require(pinned.is_file() and pinned.read_bytes() == data, f"changed {codec} output: {digest}")
    fields = ("packet=pos,size,pts,dts,duration:stream=codec_name,codec_type,codec_tag_string,width,height,"
              "pix_fmt,color_range,color_primaries,color_transfer,color_space,has_b_frames,time_base,nb_frames")
    facts = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", fields, "-of", "json", movie
    ], timeout=15))
    expected = dict(codec_name="h264" if codec == 264 else "hevc", codec_type="video",
                    codec_tag_string="avc1" if codec == 264 else "hvc1", width=1280, height=720,
                    pix_fmt="yuv420p", color_range="tv", color_primaries="bt709", color_transfer="bt709",
                    color_space="bt709", has_b_frames=0, time_base="1/30000", nb_frames="30")
    require(facts["streams"] == [expected], "expected one BT.709 limited-range video track")
    packets = facts["packets"]
    offsets = [int(p["pos"]) for p in packets] + [len(data)]
    require(len(packets) == 30 and all(
        p["pts"] == p["dts"] == i*1000 and p["duration"] == 1000 and
        offsets[i+1] - offsets[i] == int(p["size"]) for i, p in enumerate(packets)), "packet mismatch")
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
           "-threads", "1", "-hwaccel", "none", "-i", movie, "-an", "-map", "0:v:0",
           "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as decode:
        try:
            crcs = subprocess.check_output([work / "reference"], stdin=decode.stdout, timeout=30)
        finally:
            decode.stdout.close()
        require(decode.wait(timeout=5) == 0, "decoder failed")
    rows = [list(map(int, row.split())) for row in crcs.splitlines()]
    require(len(rows) == 30, "wrong decoded frame count")
    nv, rgb, nv_prefix, rgb_prefix = zip(*rows, strict=True)
    print(pinned.name, len(data), digest)
    return dict(codec=codec, offsets=offsets, nv12=list(nv), rgba=list(rgb),
                nvPrefix=[0, *nv_prefix], rgbPrefix=[0, *rgb_prefix])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        for source in ("scene", "reference"):
            subprocess.run(["cc", "-std=c17", "-O3", "-Wall", "-Wextra", "-Werror", HERE / (source + ".c"),
                            "-o", work / source, *(["-lz"] if source == "reference" else [])],
                           check=True, timeout=30)
        rows = [verify(work, codec) for codec in (264, 265)]
        require(rows == json.loads((HERE / "checks.json").read_bytes()), "frame checksum mismatch")
        print("Verified both movies, 60 packet positions, NV12/RGBA frames and cumulative CRCs.")
