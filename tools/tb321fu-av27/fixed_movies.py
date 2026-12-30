# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pinned MP4s and C headers shared by AV, frame and preview builds."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "tb321fu-av27"
SELECTION = (0, 13, 29)
DIGEST = "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"


def references(movie, matrix):
    select = "+".join(f"eq(n,{frame})" for frame in SELECTION)
    raw = subprocess.check_output([
        "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-hwaccel", "none", "-threads", "1",
        "-protocol_whitelist", "pipe", "-i", "pipe:0", "-an", "-vf",
        f"select='{select}',scale=in_range=tv:out_range=full:in_color_matrix={matrix}",
        "-fps_mode", "passthrough", "-pix_fmt", "bgra", "-f", "rawvideo", "pipe:1"], input=movie, timeout=25)
    w, h = 1280, 720
    if len(raw) != len(SELECTION) * w * h * 4:
        raise ValueError("Wrong thumbnail reference count")
    samples = bytearray()
    for i, frame in enumerate(SELECTION):
        points = [(x, y) for y in (h//4, 3*h//4) for x in (w//2-16, 3*w//4)] + [(16*frame+64, h//4)]
        points.extend((x, y) for y in range(9, h, 32) for x in range(9, w, 32))
        if len(points) != 925:
            raise ValueError("Unexpected pixel grid")
        for x, y in points:
            off = 4 * (i*w*h + y*w + x)
            samples.extend(raw[off:off+3])
    return samples


def _movies():
    fixed = runpy.run_path(str(ROOT / "scripts/make-tb321fu-video-mp4.py"))
    raw = fixed["CLIPS"].read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Review changed fixture inputs")
    clips = json.loads(raw)[:2]
    if len(clips) != 2:
        raise ValueError("Missing movie fixtures")
    for i, entry in enumerate(clips):
        expected = fixed["EXPECTED"][i]
        if (entry["codec"], entry["width"], entry["height"]) != (264+i, 1280, 720):
            raise ValueError("Unexpected movie geometry")
        # Existing helper validates the MP4 digest, track inventory and all 30 raw NV12 frames.
        with contextlib.redirect_stdout(io.StringIO()):
            movie = fixed["make"](entry, expected)
        name = f"{NAME}-{264+i}-{hashlib.sha256(movie).hexdigest()[:16]}.mp4"
        yield name, movie, entry


def fixtures():
    """Two pinned, single-video-track MP4s for the optional local URL run."""
    return {name: movie for name, movie, _ in _movies()}


def header(*, sequence=False):
    return _header(_movies(), sequence=sequence)


def sequence_inputs():
    """Use the same validated movies for the preview resources and their C header."""
    movies = tuple(_movies())
    return {name: data for name, data, _ in movies}, _header(movies, sequence=True)


def _header(movies, *, sequence):
    declarations = [] if sequence else ["static const unsigned selection[] = {0,13,29};"]
    entries = []
    names = []
    for i, (filename, movie, entry) in enumerate(movies):
        names.append(json.dumps(filename))
        packets = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-protocol_whitelist", "pipe", "-show_entries",
            "packet=pos,size,pts,dts", "-of", "json", "-i", "pipe:0"], input=movie, timeout=10))["packets"]
        offsets = [int(p["pos"]) for p in packets] + [len(movie)]
        if len(packets) != 30 or any(not 0 < offsets[k] < offsets[k+1] or
                                    offsets[k+1] - offsets[k] != int(p["size"]) or
                                    p["pts"] != k*1000 or p["dts"] != k*1000
                                    for k, p in enumerate(packets)):
            raise ValueError("Unexpected movie timestamps or samples")
        arrays = [("mp4", movie)]
        if not sequence:
            arrays.extend([("rgb", references(movie, "bt709")), ("alt", references(movie, "bt601"))])
        for name, data in arrays:
            declarations.append(f"static const uint8_t {name}{i}[] = {{")
            declarations.extend(",".join(map(str, data[j:j+32])) + "," for j in range(0, len(data), 32))
            declarations.append("};")
        table = ",".join(str(v) + "u" for v in entry["frame_crc32"])
        positions = ",".join(map(str, offsets))
        colors = "NULL,NULL" if sequence else f"rgb{i},alt{i}"
        entries.append(f"{{mp4{i},{colors},sizeof mp4{i},"
                       f"{{{positions}}},{{{table}}},{entry['all_crc32']}u}},")
    return "\n".join(declarations + ["static const struct Movie movies[] = {", *entries, "};",
                                     "#if TB_AV_LOCAL", "static const char *const filenames[] = {",
                                     ", ".join(names), "};", "#endif", ""])
