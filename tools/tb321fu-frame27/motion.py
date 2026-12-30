# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Emit the frame probe's two C fixture headers from fixed silent MP4s, offline."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "motion"
CHECKS = "a1c65f872ff738ccf4acdcbdd461497594775cc3e5d8409e3be1fd34c1868015"
# File size, file digest, Annex B digest, parameter-set positions and lengths
# inside the fixed avcC or hvcC. These offsets are specific to the pinned bytes.
INPUTS = (
    (123661, "01786fcb48bac490a08a3b561e767faa5261416f74dfd96f21303715f0df75dc",
     "5eedccf50dfc8c3ef4cc82bbae07791ee21bd7a03994decbd52e04f8f181fd46", ((559, 28), (590, 6))),
    (101798, "9d83781d2f6a02361a072e6e159b189714ea1a9f1a25d14e045363c053ecc76d",
     "77ea6887f9cd99d024d91e52768c9483cc8b7b0619a9eb1e6eb0495af741d0c5", ((575, 24), (604, 43), (652, 6))),
)
START = b"\0\0\0\1"


def _annex(index, data, positions):
    """Validate each pinned access unit and reproduce the independent stream."""
    params = []
    for offset, length in INPUTS[index][3]:
        if data[offset - 2:offset] != length.to_bytes(2, "big"):
            raise ValueError("Invalid motion parameter-set length")
        params.append(data[offset:offset + length])
    if (len(positions) != 31 or positions[0] != (948, 1016)[index] or positions[-1] != len(data)
            or data[positions[0] - 4:positions[0]] != b"mdat"):
        raise ValueError("Invalid motion media offsets")
    stream, offsets = bytearray(), [0]
    for frame, (start, end) in enumerate(zip(positions, positions[1:])):
        if not 0 < start < end <= len(data) or end - start > 16384:
            raise ValueError("Invalid motion packet size")
        units = []
        while start < end:
            length = int.from_bytes(data[start:start + 4], "big")
            start += 4
            if not 2 <= length <= end - start:
                raise ValueError("Invalid motion NAL length")
            units.append(data[start:start + length])
            start += length
        if frame == 0:
            if index:
                units = params + units
            elif units[:2] != params:
                raise ValueError("AVC parameter sets differ from avcC")
        kinds = [((u[0] >> 1) & 63) if index else (u[0] & 31) for u in units]
        if kinds != ([1] if frame else [32, 33, 34, 20] if index else [7, 8, 5]):
            raise ValueError("Expected one IDR followed by 29 P slices")
        for unit in units:
            stream.extend(START)
            stream.extend(unit)
        if len(stream) - offsets[-1] > 16384:
            raise ValueError("Motion access unit exceeds 16 KiB")
        offsets.append(len(stream))
    if len(stream) > 128 * 1024 or sha256(stream).hexdigest() != INPUTS[index][2]:
        raise ValueError("Unexpected motion Annex B stream")
    return bytes(stream), offsets


def _movies():
    raw = (HERE / "checks.json").read_bytes()
    if sha256(raw).hexdigest() != CHECKS:
        raise ValueError("Unexpected motion frame references")
    for i, (row, spec) in enumerate(zip(json.loads(raw), INPUTS, strict=True)):
        size, digest = spec[:2]
        name = f"tb321fu-av27-{264+i}-{digest[:16]}.mp4"
        data = (HERE / name).read_bytes()
        if len(data) != size or sha256(data).hexdigest() != digest:
            raise ValueError("Unexpected motion movie")
        if (row["codec"] != 264+i or len(row["nv12"]) != 30 or len(set(row["nv12"])) != 30
                or len(row["nvPrefix"]) != 31 or row["nvPrefix"][0] != 0):
            raise ValueError("Invalid motion frame references")
        stream, offsets = _annex(i, data, row["offsets"])
        yield name, data, stream, offsets, row


def fixtures():
    """Return the same two pinned files used for the generated reader header."""
    return {name: data for name, data, _, _, _ in _movies()}


def _header(movie):
    body, entries, names = [], [], []
    for i, (name, data, stream, offsets, row) in enumerate(_movies()):
        symbol = ("mp4" if movie else "data") + str(i)
        blob = data if movie else stream
        body.append(f"static const uint8_t {symbol}[] = {{")
        body.extend(",".join(map(str, blob[j:j+32])) + "," for j in range(0, len(blob), 32))
        body.append("};")
        positions = ",".join(map(str, row["offsets"] if movie else offsets))
        crcs = ",".join(f"{v}u" for v in row["nv12"])
        colors = "NULL,NULL," if movie else ""
        entries.append(f"{{{symbol},{colors}sizeof {symbol},"
                       f"{{{positions}}},{{{crcs}}},{row['nvPrefix'][-1]}u}},")
        names.append(json.dumps(name))
    table = "Movie movies" if movie else "Clip clips"
    body.extend([f"static const struct {table}[] = {{", *entries, "};"])
    if movie:
        body.extend(["#if TB_AV_LOCAL", "static const char *const filenames[] = {",
                     ", ".join(names), "};", "#endif"])
    return "\n".join(body) + "\n"


def header():
    """Fixtures.h for the independent Annex B and decoded NV12 checks."""
    return _header(False)


def movie_header():
    """MovieFixtures.h for the local compressed AVAssetReader."""
    return _header(True)
