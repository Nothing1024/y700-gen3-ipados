# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Stage the 4096-frame IOA2 clock with recovery after fallback or DMA reset."""
import hashlib
from pathlib import Path
import tempfile


# The C core and the C++ endpoint embed the same private clock state. Pin
# both sides and the public ring geometry before generating the local pair.
INPUTS = {
    "include/NativeIOA2Audio.h": "d8d4dc8c38e07aa33f8426df1f3f1b53c1788f041fbcc93402723b9a4ec42c18",
    "include/NativeIOA2Core.h": "9fd6ab8f47e972f86e2669efae05bd6a9b1fd4852505374d3f3f36390e35132c",
    "src/NativeIOA2Audio.cpp": "5373917801c50e31d6c735b7b0e4f4807cb2cf879a7128232bea73d05384cfdc",
    "src/NativeIOA2Core.c": "d1bea2e5b6ce21dbf0059ac16e978b1f91f0a8204150ae5df3ef425f0648c773",
}


def _once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unexpected IOA2 clock context near {old.splitlines()[0]!r}")
    return source.replace(old, new)


def _clock(source):
    source = _once(source, "    st->last_dma_host = 0u;", """    st->last_dma_host = 0u;
    st->dma_offset = 0u;""")
    source = _once(source, """    if (now_host < st->anchor_host) return false;
    if (!st->dma_active || dma_frames < st->prev_dma_frames || now_host < st->prev_dma_host) {""",
                   """    if (now_host < st->prev_dma_host || st->last_status_host == UINT64_MAX) return false;
    if (!st->dma_active && now_host < st->last_status_host) return false;
    // A fallback publication or counter reset begins a new raw DMA interval.
    // Anchor it at least at the last reported wrap. Never interpolate across
    // the gap, change the transport counter or move the public clock back.
    const bool rebase = !st->dma_active || dma_frames < st->prev_dma_frames - st->dma_offset;
    uint64_t offset = st->dma_offset;
    if (rebase) {
        const uint64_t floor_hw = native_ioa2_slew_target_hw_frames(st->wrap_count, slew);
        offset = floor_hw > dma_frames ? floor_hw - dma_frames : 0u;
    }
    if (dma_frames > UINT64_MAX - offset) return false;
    dma_frames += offset;
    if (rebase) {
        st->dma_offset = offset;""")
    # The endpoint holds its interrupt lock here. Use the existing inverse
    # slew mapping to count whole wraps in bounded time even after long gaps.
    source = _once(source, """        uint64_t wraps = next_wrap;
        while (wraps < max_wraps &&
               dma_frames >= native_ioa2_slew_target_hw_frames(wraps + 1u, slew)) {
            ++wraps;
        }""",
                   """        uint64_t wraps = native_ioa2_slew_hw_to_sample_frames(dma_frames, slew)
                         / NATIVE_IOA2_RING_FRAMES;
        if (wraps > max_wraps) wraps = max_wraps;""")
    source = _once(source, """    uint64_t wraps = st->wrap_count;
    while (wraps < max_wraps &&
           elapsed_frames >= native_ioa2_slew_target_hw_frames(wraps + 1u, slew)) {
        ++wraps;
    }""",
                   """    uint64_t wraps = native_ioa2_slew_hw_to_sample_frames(elapsed_frames, slew)
                     / NATIVE_IOA2_RING_FRAMES;
    if (wraps > max_wraps) wraps = max_wraps;""")
    source = _once(source, "    if (now_host <= st->anchor_host) return false;",
                   """    if (now_host <= st->anchor_host || now_host < st->prev_dma_host ||
        st->last_status_host == UINT64_MAX) return false;""")
    return _once(source, "    st->last_status_host = host_time;", """    st->last_status_host = host_time;
    st->dma_active = false;""")


def stage(source_root: Path, dest_dir: Path) -> Path:
    """Write the matched C/header pair. Put dest_dir before source_root/include for all consumers."""
    root = Path(source_root).resolve(strict=True)
    dest = Path(dest_dir).resolve()
    if root == dest or root in dest.parents:
        raise ValueError("IOA2 staging requires a separate output directory")
    files = {}
    for name, expected in INPUTS.items():
        data = (root / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unrecognized IOA2 input {name}")
        files[name] = data.decode("utf-8")
    header = _once(files["include/NativeIOA2Core.h"], "    bool dma_active;",
                   "    uint64_t dma_offset;\n    bool dma_active;")
    core = _clock(files["src/NativeIOA2Core.c"])
    dest.mkdir(parents=True, exist_ok=True)
    # Replace complete files, including on repeat builds. Never write through
    # an existing link or expose a partially written header to the compiler.
    pair = {"NativeIOA2Core.h": header, "NativeIOA2Core.c": core}
    with tempfile.TemporaryDirectory(dir=dest, prefix=".ioa2-") as temporary:
        temp = Path(temporary)
        for name, content in pair.items():
            (temp / name).write_text(content, encoding="utf-8")
        for name in pair:
            (temp / name).replace(dest / name)
    return dest / "NativeIOA2Core.c"
