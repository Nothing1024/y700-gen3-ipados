# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Emit the 1080p pair using the same structs as tb321fu-frame27/motion.py."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "hd"
CHECKS = "0e15ffcdee972096fecbc041006d85e7d8a141931b5d5610faea64d2a66354da"
WIDTH, HEIGHT, COUNT, RATE = 1920, 1080, 30, 30
# File size, file digest, Annex B digest, parameter-set positions and lengths
# inside the fixed avcC or hvcC. These offsets are specific to the pinned bytes.
INPUTS = (
    (116251, "9bed7293171efea720514a0499ac910b85ffe62d65f123c9b79911754f265bf3",
     "f8e3384f3835ac2b75ac99425908778421c8eb1d2828ea3c8a600ffe2018d175", ((559, 29), (591, 6))),
    (92580, "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f",
     "4d8d68331c1c9a73ce20e95caa8d2f07fd7832a066d5f87c616e9d2a720095b2", ((575, 24), (604, 44), (653, 6))),
)
START = b"\0\0\0\1"


def unpack(index, data, positions, parameter_sets, *, limit=16384):
    """Validate each pinned access unit and reproduce the independent stream."""
    params = []
    for offset, length in parameter_sets:
        if data[offset - 2:offset] != length.to_bytes(2, "big"):
            raise ValueError("Invalid motion parameter-set length")
        params.append(data[offset:offset + length])
    if (positions[-1] != len(data)
            or data[positions[0] - 4:positions[0]] != b"mdat"):
        raise ValueError("Invalid motion media offsets")
    stream, offsets = bytearray(), [0]
    for frame, (start, end) in enumerate(zip(positions, positions[1:])):
        if not 0 < start < end <= len(data) or end - start >= limit:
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
            raise ValueError("Expected one IDR followed by P slices")
        for unit in units:
            stream.extend(START)
            stream.extend(unit)
        if len(stream) - offsets[-1] >= limit:
            raise ValueError("Access unit too large")
        offsets.append(len(stream))
    return bytes(stream), offsets


def _annex(index, data, positions):
    if len(positions) != 31 or positions[0] != (949, 1017)[index]:
        raise ValueError("Invalid 1080p packet table")
    stream, offsets = unpack(index, data, positions, INPUTS[index][3])
    if len(stream) >= 128 * 1024 or sha256(stream).hexdigest() != INPUTS[index][2]:
        raise ValueError("Unexpected motion Annex B stream")
    return stream, offsets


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


def clips():
    """Pinned 1080p Annex B streams, 31 boundaries, 30 NV12 CRC32s and cumulative CRC32."""
    return tuple(dict(codec=row["codec"], data=stream, length=len(stream), offsets=offsets,
                      crc=row["nv12"], all=row["nvPrefix"][-1])
                 for _, _, stream, offsets, row in _movies())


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


def sw_header():
    """tb321fu-swdecode27 struct Clip, same layout as motion.py's Fixtures.h."""
    return header()


def movie_header():
    """MovieFixtures.h for the local compressed AVAssetReader."""
    return _header(True)
