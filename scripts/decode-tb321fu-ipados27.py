#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Decode a local 24A446 pmsg-ramoops capture. No device access or file writes."""
import argparse
import json
import math
from pathlib import Path
import re
import struct
import zlib

FRAME, COPIES, QUORUM = 32768, 31, 16
MAGIC = b"T3BLOG01"
AUX_OFFSET = 17 * FRAME
SUMMARY_OFFSET = 19 * FRAME
SUMMARY_FIELDS = (
    "proc launchd backboardd SpringBoard lockdownd wifid bluetoothd dataState dataPresent dataErrors "
    "addonStage addonStatus addonFailed gpuStage opened closed submitted retired display accepted rejected "
    "direct mapFailure irq hits hid classSize hidStatus hidReady touch touchError touchFrames touchSent "
    "bl brightness blWrites usb usbIrqs adsp retire client clientStatus transfer transferStatus reject "
    "dpu prereq touch_rc wifi wifiDriver wifiError scans bss bt btError btTx btRx vsyncHz vsyncSent vsyncLate"
).split()
SUMMARY_FIELDS_V3 = (
    "procLaunch backSpring lockWifi btPidDataGpu dataErrors gpuClients submitted retired display "
    "accepted rejected retire transfer transferStatus direct mapFailure irq hits storm scanOverlap "
    "vsyncHz wifi bt wifiHidTouch wifiError scanBss btError btTx btRx deviceStages usbIrqs backlight "
    "touchFrames touch_rc touchError "
    "hidSubmitted hidFailed hidReleases hidMulti hidPeak edgeInstalled edgeStarts bottomStarts "
    "mode reasonMask cpuCount cpuAvgUs cpuMaxUs cpuWithin8ms cpuWithin16ms fp16Submit fp16Latch "
    "timeout latchAvgUs latchMaxUs hwMask stride allocation fenceWaits touchSent"
).split()
# SUM4 words 20..27 are disjoint intervals in milliseconds. Each upper
# endpoint is inclusive. The last bin contains only intervals over 100 ms.
INTERVAL_FIELDS = (
    "intervalLe9 interval9to12 interval12to17 interval17to25 interval25to34 "
    "interval34to50 interval50to100 intervalGt100"
).split()
SUMMARY_FIELDS_V4 = (
    "elapsedMs serviceMasks sampleWindow dataErrors submitted retired accepted retire rejected "
    "transfer fp16Submit fp16Latch cpuCount reasonMask cpuAvgUs latchAvgUs latchMaxUs"
).split() + INTERVAL_FIELDS + (
    "latchSpanMs maxIntervalUs fallbackSameSlot fallbackSameAddress fallbackPinned fallbackOther "
    "powerValid cpuMaxMC gpuMC batteryMC batteryMV batteryMA batteryMW pack domain0 domain1 domain2 domain3"
).split() + [SUMMARY_FIELDS_V3[i - 3] for i in (
    11, 18, 21, 22, 23, 24, 25, 27, 29, 32, 34, 35, 37, 55, 58, 61, 16
)]
SERVICE_BITS = ("launchd", "backboardd", "SpringBoard", "lockdownd", "wifid", "bluetoothd")
KNOWN = set(("proc launchd backboardd SpringBoard lockdownd wifid bluetoothd data addon gpu "
             "display direct irq hid touch bl usb adsp retire client transfer reject dpu prereq "
             "touch_rc usb_pm wifi bt vsync fc panel_mHz pm path formats net sk links scan_rc").split())


def expand_summary_v2(row):
    display, wifi, bt = row["display"], row["wifi"], row["bt"]
    row["display"], row["wifi"], row["bt"] = display & 255, wifi & 255, bt & 255
    if "vsyncLate" in row:
        row["panel_mHz"] = row.pop("vsyncLate")
    row["formatMask"] = (display >> 11) & 1023
    if bt & (1 << 11):
        row["link1_mHz"] = row["vsyncHz"] >> 12
        row["vsyncHz"] &= 4095
        row["link2_mHz"] = bt >> 12
        row["linkMask"] = (wifi >> 28) & 3
        row["linkStatus"] = (((wifi >> 20) & 255) ^ 128) - 128
        row["scan_rc"] = (((wifi >> 12) & 255) ^ 128) - 128
    for bits, first, labels in (
            (display, 8, "panelOff irqEnabled surfaceFence"),
            (display, 21, "sampled nonBlack varied changed asleep"),
            (wifi, 8, "en0 wifiControlOpened wifiSession wifiDispatched"),
            (bt, 8, "btControl btChannel btActive")):
        for bit, key in enumerate(labels.split(), first):
            row[key] = (bits >> bit) & 1


def expand_shared_fields(row):
    # SUM3 and SUM4 retain SUM2's display, radio, and dual-link bit fields.
    row["pairClipped"] = (row["display"] >> 26) & 1
    for i, key in enumerate(("fpSampled", "fpNonBlack", "fpVaried", "fpChanged", "fpNonOpaque"), 27):
        row[key] = (row["display"] >> i) & 1
    row["best32DeciHz"] = row["reasonMask"] >> 16
    row["reasonMask"] &= 65535
    row["pipeCheck"] = row["timeout"] >> 16
    row["timeout"] &= 65535
    expand_summary_v2(row)
    backlight = row.pop("backlight")
    row["brightness"], row["blWrites"] = backlight & 65535, backlight >> 16
    stages = row.pop("deviceStages")
    for i, key in enumerate(("usb", "bl", "adsp")):
        row[key] = (((stages >> (8 * i)) & 255) ^ 128) - 128
    row["hidReady"] = (stages >> 24) & 1
    row["usbHalt"] = (stages >> 25) & 127


def expand_summary_v3(row):
    expand_shared_fields(row)
    for key, low, high in (
            ("procLaunch", "proc", "launchd"), ("backSpring", "backboardd", "SpringBoard"),
            ("lockWifi", "lockdownd", "wifid"), ("gpuClients", "opened", "closed"),
            ("scanBss", "scans", "bss")):
        value = row.pop(key)
        row[low], row[high] = value & 65535, value >> 16
    services = row.pop("btPidDataGpu")
    row["bluetoothd"] = services & 65535
    row["dataState"] = (services >> 16) & 255
    row["gpuStage"] = services >> 24
    drivers = row.pop("wifiHidTouch")
    row["wifiDriver"] = drivers & 65535
    row["hid"] = (drivers >> 16) & 255
    row["touch"] = drivers >> 24


def expand_summary_v4(row):
    expand_shared_fields(row)
    row["repeatConfirmed"] = (row["reasonMask"] >> 15) & 1
    row["reasonMask"] &= 0x7fff
    masks = row.pop("serviceMasks")
    for i, key in enumerate(("presentMask", "everMask", "missedMask", "changedMask")):
        row[key] = (masks >> (i * 8)) & 255  # bits 0..5 in SERVICE_BITS order
    window = row.pop("sampleWindow")
    row["sampleCount"], row["maxGapMs"] = window & 65535, window >> 16
    # Keep a measured zero distinct from missing data. Preserve current and
    # power signs as supplied by the battery firmware, even on external power.
    valid = row["powerValid"]
    if (valid & 0x80000000) and not (valid & 0x7c):
        row["repeatCount"] = (valid >> 11) & 0xfffff
        row["recentWindows"] = []
        for key in ("batteryMC", "batteryMV", "batteryMA", "batteryMW", "pack"):
            word = row[key]
            row["recentWindows"].append([word >> 16, word & 65535] if word >> 16 else None)
        valid = row["powerValid"] = valid & 0x7ff
    for bit, key in enumerate(("cpuMaxMC", "gpuMC", "batteryMC", "batteryMV", "batteryMA", "batteryMW")):
        if not valid & (1 << bit):
            del row[key]
        elif key != "batteryMV" and row[key] >= 1 << 31:
            row[key] -= 1 << 32
    pack = row.pop("pack")
    if valid & (1 << 6):
        row["batteryPercent"] = pack & 255
        row["online"] = (pack >> 8) & 1
        row["fwStatus"] = (pack >> 9) & 7
    for i in range(4):
        domain = row.pop(f"domain{i}")
        if valid & (1 << (i + 7)):
            row[f"d{i}MHz"], row[f"d{i}Busy"] = domain >> 16, domain & 65535


def decode_record(raw):
    """Parse exactly one CRC-protected record. Never infer a missing version."""
    tag, sec, *fields, checksum = struct.unpack("<8s62I", raw)
    if (tag not in (b"TBG2SUM1", b"TBG2SUM2", b"TBG2SUM3", b"TBG2SUM4")
            or not 5 <= sec <= 180 or zlib.crc32(raw[:252]) != checksum):
        return None
    record = {"t": sec}
    names = {b"TBG2SUM3": SUMMARY_FIELDS_V3, b"TBG2SUM4": SUMMARY_FIELDS_V4}.get(tag, SUMMARY_FIELDS)
    if tag == b"TBG2SUM4":
        record["version"] = 4
    for key, value in zip(names, fields):
        if (key.endswith(("Status", "Error")) or key == "touch_rc") and value >= 1 << 31:
            value -= 1 << 32
        record[key] = value
    if tag == b"TBG2SUM2":
        expand_summary_v2(record)
    elif tag == b"TBG2SUM3":
        expand_summary_v3(record)
    elif tag == b"TBG2SUM4":
        expand_summary_v4(record)
    return record


def _record_votes(region, copies, diagnostics=None):
    """Return the two global tie rules, deduplicated if no bit was tied."""
    if len(region) != copies * 256:
        return set()
    # Undo the paired rotation and inversion, then count the ones in
    # all 2048 positions in parallel. Include the unanimous count itself.
    planes = [0] * copies.bit_length()
    mask = (1 << 2048) - 1
    for i in range(copies):
        block = int.from_bytes(region[i * 256:(i + 1) * 256], "little")
        shift = (13 * (i // 2) % 64) * 32
        carry = ((block >> shift) | (block << (2048 - shift))) & mask
        if i & 1:
            carry ^= mask
        for k, plane in enumerate(planes):
            planes[k], carry = plane ^ carry, plane & carry
            if not carry:
                break

    # Compare all counts with 768 (SUM) or 128 (AUX) from the high bit
    # down. A tied position gets the same treatment as every other tie.
    majority, tied = 0, mask
    for k in reversed(range(len(planes))):
        if (copies // 2) & (1 << k):
            tied &= planes[k]
        else:
            majority |= tied & planes[k]
            tied &= ~planes[k]
    if diagnostics is not None:
        # Only the primary region supplies these diagnostics.
        diagnostics["summary_region_tied_bits"] = tied.bit_count()
        diagnostics["summary_region_set_bits"] = int.from_bytes(region, "little").bit_count()
    return {vote.to_bytes(256, "little") for vote in (majority, majority | tied)}


def _recover_summary(blob, diagnostics):
    # Retain the exact validated bytes for the optional AUX5 association.
    records = []
    for raw in _record_votes(memoryview(blob)[SUMMARY_OFFSET:], 1536, diagnostics):
        record = decode_record(raw)
        if record is not None:
            records.append((record, raw))
    return records[0] if len(records) == 1 else (None, None)


def decode_summary(blob, diagnostics=None):
    """Recover one independent TBG2SUM1/2/3/4 record, or nothing."""
    return _recover_summary(blob, diagnostics)[0]


def decode_daily_timeline(body):
    """Return only complete, CRC-valid SUM4 records in text-ring order."""
    rows = []
    for match in re.finditer(rb"\[TB-G2-V4\] ([0-9a-f]{512})\n", body):
        raw = bytes.fromhex(match[1].decode("ascii"))
        if raw.startswith(b"TBG2SUM4"):
            row = decode_record(raw)
            if row is not None:
                rows.append(row)
    return rows


GPU_WAKE_FIELDS = ("wakeArmed wakeByGpu wakeByRecheck wakeReplaced wakeCanceled wakeUnknown "
                   "wakeIgnored wakePending wakeDelivered").split()
IRIS_FIELDS = ("irisStage irisError irisFirmware irisSmmuFault irisAttach vtStage vtSessions "
               "vtHostErrors mediaDrops mediaFailedSessions mediaLastIoctl vtDrops").split()
IRIS_FIELDS += [side + name for side in ("decode", "encode") for name in (
    "InputQueued", "OutputQueued", "Payload", "Empty", "Error", "EmptyLast")]
AUX_FIELDS = (["repeatCount"] + GPU_WAKE_FIELDS + ["irisObserved"] + IRIS_FIELDS +
              SUMMARY_FIELDS_V3[35:43] + ("cpusOnline thermalStage thermalSamples thermalOverCrit "
              "thermalCritActive speedLimitPct touchIrqStage touchIrqs touchBad touchAttachRc "
              "dpuIrqs dpuHits usbIrqs vsyncSent panel_mHz").split())
TERMINAL_AUX_FIELDS = AUX_FIELDS.copy()
# The payload starts at word 4. AUX5 uses words 53..56 for latch counters.
TERMINAL_AUX_FIELDS[53 - 4:57 - 4] = ["latchMerged", "latchCallbacks", "latchCoarse", "latchFine"]


def _aux_crc_ok(raw):
    return zlib.crc32(raw[:252]) == int.from_bytes(raw[252:], "little")


def _aux_row(raw, names):
    _, t, elapsed, *fields, _, _ = struct.unpack("<8s62I", raw)
    row = dict(zip(names, fields, strict=True), t=t, elapsedMs=elapsed)
    if row["irisObserved"] not in (0, 1):
        return None
    if not row["irisObserved"]:
        for key in IRIS_FIELDS:
            del row[key]
    for key in ("irisStage", "irisError", "irisFirmware", "irisAttach", "touchAttachRc"):
        if row.get(key, 0) >= 1 << 31:
            row[key] -= 1 << 32
    return row


def _terminal_aux(blob, primary):
    """AUX5 cannot select, repair or replace a terminal SUM4 vote."""
    if primary is None or not primary.startswith(b"TBG2SUM4"):
        return None
    region = memoryview(blob)[AUX_OFFSET:SUMMARY_OFFSET]
    valid = [raw for raw in _record_votes(region, 256) if _aux_crc_ok(raw)]
    if len(valid) != 1:
        return None
    raw = valid[0]
    if (not raw.startswith(b"TBG2AUX5") or raw[8:16] != primary[8:16]
            or raw[248:252] != primary[252:]):
        return None
    return _aux_row(raw, TERMINAL_AUX_FIELDS)


def decode_aux_timeline(body):
    """Require both records in the same log, each with its own valid CRC."""
    primary = set()
    for match in re.finditer(rb"\[TB-G2-V4\] ([0-9a-f]{512})\n", body):
        raw = bytes.fromhex(match[1].decode("ascii"))
        if raw.startswith(b"TBG2SUM4") and decode_record(raw) is not None:
            primary.add((raw[8:16], raw[252:]))
    rows = []
    for match in re.finditer(rb"\[TB-G2-A4\] ([0-9a-f]{512})\n", body):
        raw = bytes.fromhex(match[1].decode("ascii"))
        if (not raw.startswith(b"TBG2AUX4") or (raw[8:16], raw[248:252]) not in primary
                or not _aux_crc_ok(raw)):
            continue
        row = _aux_row(raw, AUX_FIELDS)
        if row is not None:
            rows.append(row)
    return rows


RADIO_SERVICES = (*SERVICE_BITS, "Preferences", "audiomxd", "mediaserverd", "thermalmonitord",
                  "runningboardd", "ReportCrash")
WIFI_FIELDS = ("req reqErr allband done doneErr get copied wifid failed end stale short "
               "len zeroTs lastMs late").split()
BT_FIELDS = ("inquiry cancel writeScan scanMode leOn leOff extOn extOff inquiryDone result02 "
             "result22 result2f leConn leOther extConn extOther errors lastError malformed droppedBytes").split()
DISPLAY_FIELDS = "vsyncArms refreshQueries queuePeak irqRelocks coarseOvershoots fenceWaitUs".split()


def decode_radio(raw):
    if len(raw) != 256 or not raw.startswith(b"TBG2RAD1") or not _aux_crc_ok(raw):
        return None
    words = struct.unpack("<64I", raw)
    if not 5 <= words[2] <= 180 or words[2] % 5:
        return None
    wifi = dict(zip(WIFI_FIELDS, words[16:32], strict=True), scans=words[58]&65535, bss=words[58]>>16)
    display = dict(zip(DISPLAY_FIELDS, words[52:58], strict=True))
    bt = dict(zip(BT_FIELDS, words[32:52], strict=True))
    touch = {}
    checkpoint = words[31] & 0xfff00000 == 0x39300000
    if checkpoint:
        bits = words[26] >> 16
        fields = ('checkpoint', 'eventDriver', 'registered', 'digitizer', 'builtIn',
                  'displayIntegrated', 'deviceBuiltIn')
        state = {k: bool(bits & (1 << i)) for i, k in enumerate(fields)}
        state.update(stage=(bits >> 8) & 7, splitSPI=bool(bits & 0x800), irqStage=bits >> 12,
                     irqs=words[21] >> 16, badIrqs=words[25] >> 16, clipped=bool(words[31] & 0x80000))
        for k in ('get', 'end', 'stale'):
            wifi[k] &= 65535
        touch['touch'] = state
        display['shortRetries'] = bt['inquiry'] >> 16
        bt['inquiry'] &= 65535
        bt['receiptsClipped'] = bool(bits & 0x80)
        receipts = ('extScanEnableCompleteOK', 'leScanEnableCompleteOK', 'rxSlotsReclaimed', 'rxSlotsAdvanced')
        for low, high in zip(BT_FIELDS[4:8], receipts, strict=True):
            bt[high] = bt[low] >> 16
            bt[low] &= 65535
    repeated = checkpoint or words[31] & 0xfff80000 == 0x39200000
    if repeated:
        display['repeatClipped'] = bool(words[31] & 0x40000)
        for i, key in enumerate(('repeatIrqChecks', 'repeatFrameWaits', 'repeatIrqWaits', 'repeatRetryOk')):
            low = DISPLAY_FIELDS[i]
            display[key] = display[low] >> 16
            display[low] &= 65535
    filtered = repeated or words[31] & 0xfffc0000 == 0x39100000
    if filtered:
        wifi['filterClipped'] = bool(words[31] & 0x20000)
        for i, key in enumerate(('rssiInRange', 'ssidPresent', 'eligibleRows', 'flaggedRequests')):
            low = WIFI_FIELDS[i]
            wifi[key] = wifi[low] >> 16
            wifi[low] &= 65535
    if filtered or words[31] & 0xfffe0000 == 0x39000000:
        wifi['beaconClipped'] = bool(words[31] & 0x10000)
        wifi['late'] &= 65535
        for low, high in (('doneErr', 'beaconGet'), ('failed', 'beaconCopied'),
                          ('short', 'beaconEnd'), ('zeroTs', 'beaconErrors')):
            wifi[high] = wifi[low] >> 16
            wifi[low] &= 65535
    # Retain the older JSON schema unless the driver reported a scan error
    # in the unused upper half of the uint16 Apple80211 buffer length.
    if wifi['len'] >> 24:
        wifi.update(lastErr=wifi['len'] >> 24, lastReqType=(wifi['len'] >> 16) & 255)
        wifi['len'] &= 65535
    return dict(zip(RADIO_SERVICES, words[4:16], strict=True), t=words[2], elapsedMs=words[3],
                wifi=wifi,
                bt=bt,
                audio=dict(zip(("stage", "status16", "sent", "done", "starts", "stops"),
                               struct.unpack_from("<hh4H", raw, 236), strict=True)),
                display=display, primaryCRC=words[62], **touch)


def decode_radio_timeline(body):
    """Keep standalone RAD1 records separate even when a text SUM4 was lost."""
    results = []
    for match in re.finditer(rb"\[TB-G2-R4\] ([0-9a-f]{512})\n", body):
        row = decode_radio(bytes.fromhex(match[1].decode("ascii")))
        if row is not None:
            results.append(row)
    return results


def decode_live(blob):
    """Only accept a coherent complete triple, never infer a missing sample."""
    if len(blob) != 768:
        raise ValueError("Expected a 768-byte snapshot")
    p, a, r = blob[:256], blob[256:512], blob[512:]
    primary = decode_record(p)
    radio = decode_radio(r)
    if (not primary or primary.get("version") != 4 or not radio or not primary["elapsedMs"]
            or primary["sampleCount"] * 5 != primary["t"]
            or not a.startswith(b"TBG2AUX5") or not _aux_crc_ok(a)
            or any(x[8:16] != p[8:16] or x[248:252] != p[252:] for x in (a, r))):
        raise ValueError("Invalid or unrelated snapshot records")
    aux = _aux_row(a, TERMINAL_AUX_FIELDS)
    if aux is None:
        raise ValueError("Invalid AUX5 payload")
    return dict(compact=primary, auxiliaryTerminal=aux, radio_samples=[radio])


def decode_text(blob):
    # Android may overwrite the first copy. Estimate loss and gain independently
    # on the remaining copies of the known 64-bit magic, with one pseudocount.
    magic = int.from_bytes(MAGIC, "little")
    frames = [blob[i:i + FRAME] for i in range(0, len(blob), FRAME)
              if (int.from_bytes(blob[i:i + 8], "little") ^ magic).bit_count() <= 12]
    n = len(frames)
    if n < QUORUM:
        raise ValueError(f"No T3BLOG01 quorum ({n}/{len(blob) // FRAME} candidate frames)")
    heads = [int.from_bytes(f[:8], "little") for f in frames]
    loss = (1 + sum((magic & ~h).bit_count() for h in heads)) / (2 + n * magic.bit_count())
    gain = (1 + sum((h & ~magic).bit_count() for h in heads)) / (2 + n * (64 - magic.bit_count()))
    if loss > 0.35 or gain > 0.10:
        raise ValueError("Excessive decay in frame headers")
    threshold = n // 2 + 1
    if loss > 3 * gain:
        # Smallest one count whose likelihood favors an original one.
        a, b = math.log((1 - loss) / gain), math.log((1 - gain) / loss)
        threshold = max(math.ceil(n / 4), math.ceil(n * b / (a + b)))

    def vote(start, stop):
        out = bytearray()
        uncertain = set()
        for column in zip(*(f[start:stop] for f in frames)):
            byte = 0
            for bit in range(8):
                ones = sum((v >> bit) & 1 for v in column)
                if ones in (threshold - 1, threshold):
                    uncertain.add(len(out))
                if ones >= threshold:
                    byte |= 1 << bit
            out.append(byte)
        return bytes(out), uncertain

    header, weak = vote(0, 16)
    tag, size, inverse = struct.unpack("<8sII", header)
    if weak or tag != MAGIC or not 0 < size <= FRAME - 16 or size ^ inverse != 0xFFFFFFFF:
        raise ValueError("Unreliable T3BLOG01 header or invalid length/complement")
    if sum(bool(f[16:16 + size].strip(b"\0 \t\r\n")) for f in frames) < QUORUM:
        raise ValueError("Insufficient nonempty payload copies")
    body, weak = vote(16, 16 + size)
    printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in body)
    if not body.strip() or printable < 0.95 * size or len(weak) > 0.05 * size:
        raise ValueError("Blank or unreliable text payload")

    rows, panic, skipped = [], [], 0
    # Keep separate lines even at the same timestamp. Preserve tuples, signs,
    # and unprefixed hex as strings. Omit doubtful lines from the evidence.
    for match in re.finditer(rb"\[(TB-G2|TB321FU_PANIC)\] ([^\n]*)", body):
        line = match[2].decode("ascii", errors="replace").strip()
        if not weak.isdisjoint(range(*match.span())):
            skipped += 1
        elif match[1] == b"TB321FU_PANIC":
            panic.append(line)
        else:
            tokens = line.split()
            pairs = dict(t.split("=", 1) for t in tokens
                         if re.fullmatch(r"[A-Za-z_]\w*=[A-Za-z0-9./_:+-]+", t))
            if len(tokens) < 2 or len(tokens) != len(pairs) or not re.fullmatch(r"\d{1,9}", pairs.get("t", "")):
                skipped += 1
                continue
            pairs["t"] = int(pairs["t"])
            rows.append(pairs)
    seen = {k for row in rows for k in row if k != "t"}
    report = dict(decoded=True, frames=n, one_threshold=threshold, loss=round(loss, 4),
                  gain=round(gain, 4), log_bytes=size, uncertain_bytes=len(weak),
                  panic_lines=panic, samples=rows, skipped_lines=skipped,
                  observed=sorted(seen), unobserved=sorted(KNOWN - seen),
                  limits="No payload checksum. Missing data is unknown. Counters alone cannot verify a usable desktop.")
    # A sole optional final text copy provides SUM2's extra fields. Keep it
    # separate so a different timestamp cannot be mistaken for the SUM3 sample.
    extras = re.findall(rb"\[TB-G2-V2\] ([\da-f]{512})\n", body)
    if len(extras) == 1:
        raw = bytes.fromhex(extras[0].decode("ascii"))
        if raw.startswith(b"TBG2SUM2"):
            report["supplemental_v2"] = decode_record(raw)
    return body, report


def decode(blob, diagnostics=None):
    if len(blob) != FRAME * COPIES:
        raise ValueError("Expected exactly 31 aligned 32768-byte pmsg frames")
    compact, primary = _recover_summary(blob, diagnostics)
    auxiliary = _terminal_aux(blob, primary)
    text_end = AUX_OFFSET if auxiliary is not None else SUMMARY_OFFSET
    try:
        body, report = decode_text(blob if compact is None else blob[:text_end])
    except ValueError as exc:
        if compact is None:
            raise
        body = b""
        report = dict(decoded=False, text_error=str(exc), log_bytes=0, samples=[], panic_lines=[],
                      observed=[], unobserved=sorted(KNOWN),
                      limits="Only the CRC-checked summary survived. The kernel text is unavailable.")
    report.update(text_ok=report["decoded"], compact_ok=compact is not None, compact=compact,
                  auxiliaryTerminal=auxiliary, radio_samples=decode_radio_timeline(body),
                  dailyTimeline=decode_daily_timeline(body), auxiliaryTimeline=decode_aux_timeline(body))
    return body, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--text", action="store_true", help="Print recovered kernel text and any verified summary")
    args = parser.parse_args(argv)
    diagnostics = {}
    try:
        with args.capture.open("rb") as stream:
            body, report = decode(stream.read(FRAME * COPIES + 1), diagnostics)
    except (OSError, ValueError) as exc:
        print(json.dumps(dict(decoded=False, text_ok=False, compact_ok=False, compact=None,
                              error=str(exc) if isinstance(exc, ValueError) else type(exc).__name__,
                              **diagnostics)))
        return 1
    if not args.text:
        print(json.dumps({**report, **diagnostics}))
    else:
        print(body.decode("utf-8", "replace"), end="")
        if report["compact_ok"]:
            if body and not body.endswith(b"\n"):
                print()
            print("[TB-G2-SUM]", " ".join(f"{k}={v}" for k, v in report["compact"].items()),
                  "text_ok=" + str(int(report["text_ok"])))
        if report["auxiliaryTerminal"] is not None:
            print("[TB-G2-AUX5]", " ".join(f"{k}={v}" for k, v in report["auxiliaryTerminal"].items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
