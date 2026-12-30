# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Emit the frame probe's two C fixture headers from fixed silent MP4s, offline."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "reorder"
CHECKS = "901cc2076bb9b3be9aab58b47ab97031113ad4b7421fc2667f597e1d1c1e8030"
# Packet order to frame indices. Time bases are 1/30 second. This permutation
# is its own inverse. Checksums are in output order, offsets in input order.
PTS = (0, *(n for pair in range(1, 29, 2) for n in (pair+1, pair)), 29)
DTS = tuple(range(-1, 29))
ORDER = tuple(PTS.index(i) for i in range(30))
INPUTS = (
    (64164, "42de452ba3a5090fc9421c4631ba3a569ac70a2476845ae041becffb966ddae2",
     "4bcad5a432b10c6b312da82f1ca92a15e1b4016bcdef860ac8998011dd4d12cf", ((559, 28), (590, 6))),
    (62636, "bff510f8948b8489f7a1e00f212f9b8c79a985840e292148ba7bda3778c215a5",
     "255cef7f884ae26c12e0d243c2bf5da2b8fddbc5a85cbb052de2154df9fe8a76", ((575, 24), (604, 45), (654, 6))),
)
START = b"\0\0\0\1"


def _annex(index, data, positions):
    """Validate each pinned access unit and reproduce the independent stream."""
    params = []
    for offset, length in INPUTS[index][3]:
        if data[offset - 2:offset] != length.to_bytes(2, "big"):
            raise ValueError("Invalid reorder parameter-set length")
        params.append(data[offset:offset + length])
    if (len(positions) != 31 or positions[0] != (1204, 1316)[index] or positions[-1] != len(data)
            or data[positions[0] - 4:positions[0]] != b"mdat"):
        raise ValueError("Invalid reorder media offsets")
    stream, offsets = bytearray(), [0]
    for frame, (start, end) in enumerate(zip(positions, positions[1:])):
        if not 0 < start < end <= len(data) or end - start > 16384:
            raise ValueError("Invalid reorder packet size")
        units = []
        while start < end:
            length = int.from_bytes(data[start:start + 4], "big")
            start += 4
            if not 2 <= length <= end - start:
                raise ValueError("Invalid reorder NAL length")
            units.append(data[start:start + length])
            start += length
        if frame == 0:
            if index:
                units = params + units
            elif units[:2] != params:
                raise ValueError("AVC parameter sets differ from avcC")
        # Exact NAL header bytes distinguish non-reference AVC slices
        # (nal_ref_idc=0) and HEVC TRAIL_N from reference P packets.
        if not frame:
            heads = [0x40, 0x42, 0x44, 0x28] if index else [0x67, 0x68, 0x65]
        else:
            heads = [0x02 if frame % 2 else 0x00] if index else [0x41 if frame % 2 else 0x01]
        if [u[0] for u in units] != heads or index and any(u[1] != 1 for u in units):
            raise ValueError("Expected IDR followed by alternating P and non-reference B packets")
        for unit in units:
            stream.extend(START)
            stream.extend(unit)
        if len(stream) - offsets[-1] > 16384:
            raise ValueError("Reorder access unit exceeds 16 KiB")
        offsets.append(len(stream))
    if len(stream) > 128 * 1024 or sha256(stream).hexdigest() != INPUTS[index][2]:
        raise ValueError("Unexpected reorder Annex B stream")
    return bytes(stream), offsets


def _movies():
    raw = (HERE / "checks.json").read_bytes()
    if sha256(raw).hexdigest() != CHECKS:
        raise ValueError("Unexpected reorder frame references")
    for i, (row, spec) in enumerate(zip(json.loads(raw), INPUTS, strict=True)):
        size, digest = spec[:2]
        name = f"tb321fu-av27-{264+i}-{digest[:16]}.mp4"
        data = (HERE / name).read_bytes()
        if len(data) != size or sha256(data).hexdigest() != digest:
            raise ValueError("Unexpected reorder movie")
        if (row["codec"] != 264+i or len(row["nv12"]) != 30 or len(set(row["nv12"])) != 30
                or len(row["rgba"]) != 30 or len(set(row["rgba"])) != 30
                or any(len(row[k]) != 31 or row[k][0] != 0 for k in ("nvPrefix", "rgbPrefix"))):
            raise ValueError("Invalid reorder frame references")
        stream, offsets = _annex(i, data, row["offsets"])
        yield name, data, stream, offsets, row


def timing_header():
    """Annex B input timing indices. A signed type is required for DTS -1."""
    lines = ["static const int8_t reorder" + name + "[30] = {" + ",".join(map(str, values)) + "};"
             for name, values in (("PTS", PTS), ("DTS", DTS))]
    return "\n".join(lines) + "\n"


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
