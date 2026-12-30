# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Merge immutable, boot-local 5 s CPU history and bind it to the original SUM4 files."""
from __future__ import annotations

import json
import struct
import tempfile
import zlib
from pathlib import Path

from tb321fu_ipados27_load_stats import decode, summarize_load


ROW_BYTES = 192
HISTORY_BYTES = 18 * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)


def _slots(history, kernel_time):
    if type(kernel_time) is not bool or not isinstance(history, bytes) or len(history) != HISTORY_BYTES:
        raise ValueError('Invalid CPU history size')
    magic = b'TBG2CPU2' if kernel_time else b'TBG2CPU1'
    for pos in range(0, HISTORY_BYTES, ROW_BYTES):
        row = history[pos:pos + ROW_BYTES]
        if not any(row):
            continue
        t = (pos // ROW_BYTES + 1) * 5
        if (row[:8] != magic or struct.unpack_from('<I', row, 8)[0] != t or
                zlib.crc32(row[:188]) != struct.unpack_from('<I', row, 188)[0]):
            raise ValueError('Invalid CPU history slot')
        yield pos, t, row


def merge(previous, history, through, *, kernel_time=False):
    """Ignore future rows if the separate kernel reads straddle a sample."""
    for _ in _slots(previous, kernel_time):
        pass
    merged = bytearray(previous)
    for pos, t, row in _slots(history, kernel_time):
        if t > through:
            continue
        old = previous[pos:pos + ROW_BYTES]
        if any(old) and old != row:
            raise ValueError('The CPU history changed within a boot')
        merged[pos:pos + ROW_BYTES] = row
    return bytes(merged)


def summarize(history, folder, seconds, *, kernel_time=False):
    rows, missing = [], []
    for _, t, row in _slots(history, kernel_time):
        anchor = folder / f't{t:03}.bin'
        if not anchor.is_file():
            missing.append(t)
            continue
        rows.append(decode(row, anchor.read_bytes(), kernel_time=kernel_time))
    summary = summarize_load(rows, seconds)
    summary['unbound_s'] = missing
    return summary


def checkpoint(folder, history, *, kernel_time=False):
    """Replace a boot's last consistent CPU prefix without truncating it on error."""
    for _ in _slots(history, kernel_time):
        pass
    stream = tempfile.NamedTemporaryFile(dir=folder, prefix='.cpu-', suffix='.part', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(history)
        temp.replace(folder / 'load_history.bin')
    finally:
        temp.unlink(missing_ok=True)


def inspect_prefix(folder):
    """Recover bound counters for diagnosis only, never qualify an unfinished run."""
    image = folder / 'image.json'
    opts = json.loads(image.read_bytes()) if image.exists() else {}
    summary = summarize((folder / 'load_history.bin').read_bytes(), folder, 95,
                        kernel_time=opts.get('kernel_time', False))
    summary['complete'] = False
    summary['prefix_only'] = True
    summary['missing_s'] = sorted(set(range(5, 95, 5)) - set(summary['samples_s']))
    return summary


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description='Read only the CPU prefix of a muted 95s capture. No device access.')
    cli.add_argument('folder', type=Path)
    print(json.dumps(inspect_prefix(cli.parse_args().folder), indent=2))
