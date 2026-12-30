# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read TSENS high-water marks since publication began, never interval or current temperatures."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import zlib

from tb321fu_ipados27_daily import DECODER


TIMES = range(5, 91, 5)
ROW_BYTES = 60
HISTORY_BYTES = len(TIMES) * ROW_BYTES
EMPTY = bytes(HISTORY_BYTES)
FIELDS = ('cpu_d0', 'cpu_d1', 'cpu_d2', 'cpu_d3', 'cpuss', 'gpu', 'modem', 'other')
MISSING = -(1 << 31)


def _cpu(peaks):
    # Same CPU domain set as Tb321fuDailyPower27.cpp readThermal, including CPUSS.
    return max((peaks[k] for k in FIELDS[:5] if k in peaks), default=None)


def _validate(row):
    keys = {'t', 'elapsed_ms', 'thermal_samples'}
    if (type(row) is not dict or
            any(type(row.get(k)) is not int or not 0 <= row[k] <= 0xffffffff for k in keys)
            or row['t'] not in TIMES or not row['elapsed_ms']):
        raise ValueError('Invalid TMP1 header')
    if row['thermal_samples']:
        keys.add('peaks_mc')
        peaks = row.get('peaks_mc')
        if (type(peaks) is not dict or not peaks.keys() <= set(FIELDS) or
                any(type(v) is not int or not -40000 <= v <= 150000 or v % 100 for v in peaks.values())):
            raise ValueError('Invalid TMP1 group peak')
    if row.keys() != keys:
        raise ValueError('Unexpected TMP1 fields')


def _check_order(rows):
    last = published = None
    repeated = []
    for r in rows:
        _validate(r)
        if last and (r['t'] <= last['t'] or r['elapsed_ms'] <= last['elapsed_ms']):
            raise ValueError('Invalid TMP1 timing')
        last = r
        if not r['thermal_samples']:
            continue  # A missed read cannot reset the previous generation.
        if published:
            old, new = published['peaks_mc'], r['peaks_mc']
            if (r['thermal_samples'] < published['thermal_samples'] or
                    any(k not in new or new[k] < v for k, v in old.items())):
                raise ValueError('TMP1 generation or peak regressed')
            if r['thermal_samples'] == published['thermal_samples']:
                if new != old:
                    raise ValueError('Inconsistent repeated TMP1 generation')
                repeated.append(r['t'])
        published = r
    return repeated, dict(published['peaks_mc']) if published else {}


def _row(raw):
    if not isinstance(raw, bytes) or len(raw) != ROW_BYTES or raw[:8] != b'TBG2TMP1':
        raise ValueError('Invalid TMP1 size or magic')
    words = struct.unpack('<5I8i2I', raw)
    if words[14] != zlib.crc32(raw[:56]):
        raise ValueError('Invalid TMP1 checksum')
    row = dict(t=words[2], elapsed_ms=words[3], thermal_samples=words[4])
    if words[4]:
        row['peaks_mc'] = {k: v for k, v in zip(FIELDS, words[5:13], strict=True) if v != MISSING}
    elif any(words[5:13]):
        raise ValueError('Peaks on an unavailable TMP1 read')
    _validate(row)
    return row


def decode(raw: bytes, snapshot: bytes) -> dict:
    row = _row(raw)
    if (not isinstance(snapshot, bytes) or len(snapshot) != 768 or snapshot[:8] != b'TBG2SUM4'
            or raw[8:16] != snapshot[8:16] or raw[52:56] != snapshot[252:256]):
        raise ValueError('Unrelated TMP1 snapshot')
    report = DECODER['decode_live'](snapshot)
    if row['thermal_samples']:
        aux, current = report['auxiliaryTerminal'], report['compact']
        if aux['thermalStage'] != 2 or aux['thermalSamples'] != row['thermal_samples']:
            raise ValueError('Unrelated TMP1 generation')
        p = row['peaks_mc']
        for key, peak in (('cpuMaxMC', _cpu(p)), ('gpuMC', p.get('gpu'))):
            if key in current and (peak is None or peak < current[key]):
                raise ValueError('TMP1 peak is missing or below the current reading')
    return row


def _slots(history):
    if not isinstance(history, bytes) or len(history) != HISTORY_BYTES:
        raise ValueError('Invalid TMP1 history size')
    slots, rows = [], []
    for i, t in enumerate(TIMES):
        pos = i * ROW_BYTES
        raw = history[pos:pos + ROW_BYTES]
        if not any(raw):
            continue
        row = _row(raw)
        if row['t'] != t:
            raise ValueError('Invalid TMP1 history slot')
        rows.append(row)
        slots.append((pos, t, raw))
    _check_order(rows)
    return slots


def merge(previous, history, through):
    """Merge immutable slots through the independently observed primary tick."""
    if type(through) is not int or through < 0:
        raise ValueError('Invalid TMP1 snapshot time')
    _slots(previous)
    merged = bytearray(previous)
    for pos, t, raw in _slots(history):
        if t > through:
            continue
        old = previous[pos:pos + ROW_BYTES]
        if any(old) and old != raw:
            raise ValueError('The TMP1 history changed within a boot')
        merged[pos:pos + ROW_BYTES] = raw
    result = bytes(merged)
    _slots(result)
    return result


def checkpoint(out, history):
    """Atomically publish a complete fixed-size buffer, including empty slots."""
    _slots(history)
    stream = tempfile.NamedTemporaryFile(dir=out, prefix='.thermal-peaks-', suffix='.part', delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(history)
        temp.replace(Path(out) / 'thermal_peaks_history.bin')
    finally:
        temp.unlink(missing_ok=True)


def summarize_rows(rows, seconds, *, unbound_s=()):
    """Keep all bound times. A missed generation leaves the previous peak intact."""
    if type(seconds) is not int or seconds <= 0 or type(rows) is not list:
        raise ValueError('Invalid TMP1 duration or observations')
    if (type(unbound_s) not in (list, tuple) or
            any(type(t) is not int or t not in TIMES for t in unbound_s) or
            list(unbound_s) != sorted(set(unbound_s))):
        raise ValueError('Invalid unbound TMP1 times')
    repeated, peaks = _check_order(rows)
    cpu, gpu = _cpu(peaks), peaks.get('gpu')
    samples = [r['t'] for r in rows]
    if set(samples).intersection(unbound_s):
        raise ValueError('TMP1 slot cannot be both bound and unbound')
    missing = sorted(set(TIMES).difference(samples, unbound_s))
    return dict(complete=seconds == 95 and samples == list(TIMES) and cpu is not None and gpu is not None,
                samples_s=samples, observations=rows, missing_s=missing, unbound_s=list(unbound_s),
                unpublished_s=[r['t'] for r in rows if not r['thermal_samples']], repeated_s=repeated,
                peaks_mc=peaks, cpu_peak_mc=cpu, gpu_peak_mc=gpu)


def summarize(history, folder, seconds):
    rows, unbound = [], []
    for _, t, raw in _slots(history):
        anchor = Path(folder) / f't{t:03}.bin'
        if not anchor.is_file():
            unbound.append(t)
            continue
        rows.append(decode(raw, anchor.read_bytes()))
    return summarize_rows(rows, seconds, unbound_s=unbound)
