# SPDX-License-Identifier: BSD-2-Clause-Patent
"""24A446 Gate 2 boot policy. Check the final payload as well as CLI overrides."""

import argparse
import contextlib
import hashlib
import io
import json
from pathlib import Path
import re
import runpy

DISALLOWED = {"adsp", "audio", "serial", "log-reserve"}
ALWAYS_DISALLOWED = {"serial", "log-reserve"}
REQUIRED = {"data-persist": "2", "touch-hid": "1", "touch-split": "1",
            "nt01-auto-swipe": "0", "vm_compression_limit": "262144", "ramoops_reset": "1",
            "ramoops": "0xa2000000", "tb321fu-wdt-pet": "1"}
FEATURE_KEYS = {"wifi", "wifi-hw-csum", "bluetooth", "tb321fu-iris33", "vt-paravirt"}
FULL_FEATURE_KEYS = {"adsp", "battery", "audio"}
SILENT_KERNEL = b"[TB321FU-IPADOS27] audio workers disabled"


# Fixed silent 1080p clips. The software decoder asset control uses AVC only.
HD_ASSET_SHA = "9bed7293171efea720514a0499ac910b85ffe62d65f123c9b79911754f265bf3"
HD_ASSET_NAME = f"tb321fu-av27-264-{HD_ASSET_SHA[:16]}.mp4"
HD_ASSET_BYTES = 116251
HD_HEVC_SHA = "0be1a3eda669e1e8b745f3b35537b031e889aa2e8a33d8b761401e2038e0482f"
HD_HEVC_NAME = f"tb321fu-av27-265-{HD_HEVC_SHA[:16]}.mp4"
HD_HEVC_BYTES = 92580
MAIN720_SHA = "60aebc80a64f2d8bcdcb4d9492adc4ad56bab1d3b86719d1f8d8b9b4fd5b6742"
MAIN720_NAME = f"tb321fu-av27-265-{MAIN720_SHA[:16]}.mp4"
MAIN720_BYTES = 2735
PLAIN377_SHA = "1df419a16f26679a866a69f40e227493a3da3a38df2a8cc3069711cd2443c182"
PLAIN377_NAME = f"tb321fu-av27-2vuy-{PLAIN377_SHA[:16]}.mov"
PLAIN377_BYTES = 1_843_941


def plain377_asset():
    """Use the fixed synthetic control only when the dual reader is selected."""
    source = Path(__file__).resolve().parents[1] / "tools/tb321fu-av27/plain377.py"
    fixed = runpy.run_path(str(source))
    if (fixed["PLAIN377_NAME"], fixed["PLAIN377_BYTES"], fixed["PLAIN377_SHA"]) != (
            PLAIN377_NAME, PLAIN377_BYTES, PLAIN377_SHA):
        raise ValueError("Unexpected uncompressed control manifest")
    return fixed["plain377_asset"]()


def main720_asset():
    """Build only the original single-track HEVC fixture, with its 30 reference checks."""
    fixed = runpy.run_path(str(Path(__file__).with_name("make-tb321fu-video-mp4.py")))
    raw = fixed["CLIPS"].read_bytes()
    expected = MAIN720_BYTES, MAIN720_SHA
    if (hashlib.sha256(raw).hexdigest() != "2314e1f3ad6e7ff3a0e0ea40331fc7ff38fdc12bffb44c0446583fc8d5382b4b"
            or len(fixed["EXPECTED"]) < 2 or fixed["EXPECTED"][1] != expected):
        raise ValueError("Unexpected HEVC Main 720p fixture inputs")
    entry = json.loads(raw)[1]
    if (entry["codec"], entry["width"], entry["height"]) != (265, 1280, 720):
        raise ValueError("Unexpected HEVC Main 720p geometry")
    with contextlib.redirect_stdout(io.StringIO()):
        data = fixed["make"](entry, expected)
    if type(data) is not bytes or (len(data), hashlib.sha256(data).hexdigest()) != expected:
        raise ValueError("Unexpected HEVC Main 720p asset")
    return data


def hd_asset(*, hevc=False):
    if type(hevc) is not bool:
        raise ValueError("Invalid HD asset selection")
    name, size, digest, codec = ((HD_HEVC_NAME, HD_HEVC_BYTES, HD_HEVC_SHA, "HEVC") if hevc else
                                 (HD_ASSET_NAME, HD_ASSET_BYTES, HD_ASSET_SHA, "AVC"))
    path = Path(__file__).resolve().parents[1] / "tools/tb321fu-swdecode27/hd" / name
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"Unexpected 1080p {codec} asset path")
    data = path.read_bytes()
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected 1080p {codec} asset")
    return data


def av_fixtures():
    """The two silent 720p MP4s pinned independently of the application."""
    fixed = runpy.run_path(str(Path(__file__).with_name("make-tb321fu-video-mp4.py")))["EXPECTED"]
    return {f"tb321fu-av27-{codec}-{digest[:16]}.mp4": (size, digest)
            for codec, (size, digest) in enumerate(fixed[:2], start=264)}


def feature_args(*, wifi, bluetooth, iris, adsp=0, battery=0, audio=0):
    # These board drivers all default to enabled if their argument is absent.
    args = [f"wifi={int(wifi)}"]
    if wifi:
        args.append("wifi-hw-csum=0")
    args.extend([f"bluetooth={int(bluetooth)}", f"tb321fu-iris33={int(iris)}",
                 f"vt-paravirt={int(iris)}"])
    if adsp or battery or audio:
        args.extend([f"adsp={int(adsp)}", f"battery={int(battery)}", f"audio={int(audio)}"])
    return args


def forbidden(key, *, allow_audio=False):
    if not allow_audio:
        return key in DISALLOWED or key == "battery" or key.startswith(("audio-", "adsp-", "battery-"))
    if key in ALWAYS_DISALLOWED:
        return True
    if key.startswith(("audio-", "adsp-", "battery-")) and key != "audio-vol":
        return True
    return False


def live_extras(args):
    """Enable direct presentation on ordinary live images, preserving diagnostic controls."""
    args = list(args)
    if "tb-g2=1" not in args and not any(a.partition("=")[0] == "tb-fb" for a in args):
        args.append("tb-fb=3")
    return args


def _valid_audio_vol(val):
    return val.isdecimal() and 0 <= int(val) <= 100 and str(int(val)) == val


HEVC_MAIN_MARKER = b"tb-hc143\0"
VT_SYNC271_KERNEL = b"vtsync27\0S,tb321fu_vtsync27\0"
VT_FORMAT305_KERNEL = b" TB321FU_VT_FORMAT305\0"
HEVC_MAIN_REQUIRED = ("tb-hc143=1", "tb-live=1", "tb-g2=2", "tb-fb=3", "autoreset=95",
                      "tb321fu-iris33=1", "vt-paravirt=1", "audio=0", "adsp=2", "battery=1")
HEVC_MAIN_EXCLUDE = {"data-reset", "tb-vf", "vt-direct", "vt-hevc", "tb-sf"}


def check_av_format305_kernel(body, enabled):
    """An extended read requires exactly the corresponding kernel interface."""
    return (body.count(VT_FORMAT305_KERNEL) == int(enabled) and
            body.count(b"TB321FU_VT_FORMAT305") == int(enabled))


def check_av_sync271_worker(body, enabled, format305=False, reader329=False, player349=False,
                            plain377=False, native389=False, error399=False):
    """Check read-only counter markers independently of the selected image."""
    if type(format305) is not bool or type(enabled) is not bool or (format305 and not enabled):
        raise ValueError("AV format counters require synchronization counts")
    if (type(reader329) is not bool or type(player349) is not bool or (reader329 and player349)
            or ((reader329 or player349) and (enabled or format305))):
        raise ValueError("Select one decoded output without explicit VT submission")
    if type(plain377) is not bool or (plain377 and not reader329):
        raise ValueError("The uncompressed control requires the decoded reader")
    if type(native389) is not bool or (native389 and not plain377):
        raise ValueError("Native output requires the uncompressed control")
    if type(error399) is not bool or (error399 and not native389):
        raise ValueError("Reader error chains require the native control")
    for marker, selected in ((b"TB321FU_AV_READER_329", reader329), (b"TB321FU_AV_PLAYER_349", player349),
                             (b"TB321FU_AV_PLAIN_377", plain377), (b"TB321FU_AV_NATIVE_389", native389),
                             (b"TB321FU_AV_ERROR_399", error399)):
        if body.count(marker) != int(selected) or (b"\0" + marker + b"\0" in body) is not selected:
            raise ValueError("Unexpected AV decoded output binary")
    control = (PLAIN377_NAME.encode(), PLAIN377_SHA.encode(), b"video/quicktime", b"byte_match",
               b"plain377", b"plain_us")
    for token in control + ((b"color",) if plain377 else ()):
        if body.count(token) != int(plain377) or (b"\0" + token + b"\0" in body) is not plain377:
            raise ValueError("Unexpected AV uncompressed control binary")
    if reader329 or player349:
        enabled = format305 = True
        route = (b"player_us",) if player349 else (b"reader_us", b"has_surface")
        for token in (b"handoff", b"counters", b"kern.tb321fu.vtdelivery27", b"kern.tb321fu.vtraster27",
                      b"pixel_status", *route):
            if body.count(token) != 1 or b"\0" + token + b"\0" not in body:
                raise ValueError("Unexpected AV decoded output observations")
        other = (b"TB321FU_AV_SURFACE_185", b"TB321FU_AV_WAIT_215", b"TB321FU_AV_ASYNC_215",
                 b"TB321FU_AV_PORT_227", b"TB321FU_AV_RECORD_227", b"surface_requested", b"vt_us",
                 b"hardware_status", b"luma_verified", b"marker_info", b"delivery", b"shared_status",
                 b"eligibility", b"decodable", HD_ASSET_NAME.encode(), HD_ASSET_SHA.encode(),
                 HD_HEVC_NAME.encode(), HD_HEVC_SHA.encode())
        if player349:
            # Selector suffixes also occur in symbols. Require exactly one complete
            # literal, including duplicates that share their separating NUL.
            for selector in (b"pause", b"isMuted", b"volume", b"rate", b"timeControlStatus",
                             b"allowsExternalPlayback", b"isExternalPlaybackActive", b"suppressesPlayerRendering",
                             b"setMuted:", b"setVolume:", b"setSuppressesPlayerRendering:", b"setAllowsExternalPlayback:",
                             b"seekToTime:toleranceBefore:toleranceAfter:completionHandler:",
                             b"hasNewPixelBufferForItemTime:", b"copyPixelBufferForItemTime:itemTimeForDisplay:"):
                token = b"\0" + selector + b"\0"
                at = body.find(token)
                if at < 0 or body.find(token, at + 1) >= 0:
                    raise ValueError("Unexpected paused player selector")
            other += (b"reader_us", b"has_surface")
            if any(b"\0" + k + b"\0" in body for k in
                   (b"play", b"setRate:", b"prerollAtRate:completionHandler:", b"playImmediatelyAtRate:")):
                raise ValueError("Unexpected playback control in the paused player")
        if any(k + b"\0" in body for k in other):
            raise ValueError("Mixed AV decoded output paths")
    for token in (b"TB321FU_AV_FORMAT_305", b"format305"):
        if body.count(token) != int(format305) or (b"\0" + token + b"\0" in body) is not format305:
            raise ValueError("Unexpected AV format counter binary")
    for token in (b"TB321FU_AV_SYNC_271", b"sync271", b"kern.tb321fu.vtsync27"):
        if body.count(token) != int(enabled) or (b"\0" + token + b"\0" in body) is not enabled:
            raise ValueError("Unexpected AV direct-sync observation binary")


def check_hevc_main_args(args):
    """Check the lab subset even on an offline sidecar without a device."""
    selected = {arg.partition("=")[0] for arg in HEVC_MAIN_REQUIRED} | HEVC_MAIN_EXCLUDE
    wanted = sorted(arg for arg in args if arg.partition("=")[0] in selected)
    if wanted != sorted(HEVC_MAIN_REQUIRED):
        raise ValueError("HEVC Main lab needs unmodified muted 95s Iris settings")


def av_reader329_mode(options):
    """v25 through v27 add one uncompressed control to the v23 reader."""
    if "av_error399" in options and (options["av_error399"] is not True or options.get("av_native389") is not True):
        raise ValueError("Reader error chains require the native control")
    if "av_native389" in options and (options["av_native389"] is not True or options.get("av_plain377") is not True):
        raise ValueError("Native output requires the uncompressed control")
    if "av_plain377" in options:
        allowed = {"av_plain377", "av_reader329", "av_local", "av_hd", "av_hd_hevc", "av_hevc_main_lab",
                   "av_probe", "av_marker_stats", "av_native389", "av_error399"}
        if (options["av_plain377"] is not True or options.get("av_reader329") is not True
                or ("av_probe" in options) == ("av" in options) or options.get("av_marker_stats", False) is not False
                or any(type(k) is not str or (k.startswith("av_") and k not in allowed) for k in options)):
            raise ValueError("The uncompressed control requires only the decoded reader")
    if "av_reader329" not in options:
        return False
    required = ("av_reader329", "av_local", "av_hd", "av_hd_hevc", "av_hevc_main_lab")
    other = ("av_delivery", "av_idr", "av_handoff", "av_shared", "av_eligibility", "av_main720",
             "av_surface185", "av_wait215", "av_async215", "av_port227", "av_record227",
             "av_sync271", "av_format305", "av_player349")
    probes = tuple(k for k in ("av_probe", "av") if k in options)
    if not probes or not all(options.get(k) is True for k in required + probes) or any(k in options for k in other):
        raise ValueError("AV decoded reader requires only the local HD HEVC Main lab")
    return True


def av_decoded_output_mode(options):
    """Select the decoded reader or the independent v24 paused player."""
    if "av_player349" not in options:
        return av_reader329_mode(options)
    required = {"av_player349", "av_local", "av_hd", "av_hd_hevc", "av_hevc_main_lab"}
    allowed = required | {"av_probe", "av_marker_stats"}
    probes = {"av_probe", "av"}.intersection(options)
    if (len(probes) != 1 or not all(options.get(k) is True for k in required | probes)
            or options.get("av_marker_stats", False) is not False
            or any(type(k) is not str or (k.startswith("av_") and k not in allowed) for k in options)):
        raise ValueError("AV paused player requires only the local HD HEVC Main lab")
    return True


def hevc_main_report(report):
    """Validate AV v15-v27 options. Both counter sets require the lab kernel."""
    variants = report.get("variants", {})
    live = variants.get("live") if isinstance(variants, dict) else None
    line = live.get("kernel_args") if isinstance(live, dict) else None
    args = line.split() if isinstance(line, str) else []
    lab = "av_hevc_main_lab" in report
    decoded_output = av_decoded_output_mode(report)
    main720 = decoded_output or "av_main720" in report
    if "av_format305" in report and (report["av_format305"] is not True or report.get("av_sync271") is not True):
        raise ValueError("AV format counters require synchronization counts")
    if "av_sync271" in report and (report["av_sync271"] is not True or
            report.get("av_record227") is not True or report.get("av_hevc_main_lab") is not True):
        raise ValueError("AV direct-sync observation requires the callback record and HEVC Main lab")
    if "av_record227" in report and (report["av_record227"] is not True or report.get("av_port227") is not True):
        raise ValueError("AV callback record requires the callback port")
    if "av_port227" in report and (report["av_port227"] is not True or report.get("av_async215") is not True):
        raise ValueError("AV callback port requires asynchronous submission")
    if "av_async215" in report and (report["av_async215"] is not True or report.get("av_wait215") is not True):
        raise ValueError("AV asynchronous submission requires the explicit wait")
    if "av_wait215" in report and (report["av_wait215"] is not True or report.get("av_surface185") is not True):
        raise ValueError("AV wait requires the surface request")
    if "av_surface185" in report and (report["av_surface185"] is not True or report.get("av_main720") is not True):
        raise ValueError("AV surface observation requires Main 720p")
    if not lab and any(arg.partition("=")[0] == "tb-hc143" for arg in args):
        raise ValueError("Missing HEVC Main lab declaration")
    files = report.get("addon_files")
    plain = report.get("av_plain377", False)
    control = "wifi-bin/" + PLAIN377_NAME
    if not plain and isinstance(files, list) and control in files:
        raise ValueError("Unexpected uncompressed control")
    # Older local AV jobs carry both 720p clips, without the HD reader.
    if (not main720 and report.get("av_hd") is True and isinstance(files, list)
            and "wifi-bin/" + MAIN720_NAME in files):
        raise ValueError("Missing HEVC Main 720p declaration")
    if not (lab or main720):
        return False
    if ((lab and report["av_hevc_main_lab"] is not True) or
            ("av_main720" in report and report["av_main720"] is not True)):
        raise ValueError("HEVC input and lab switches must be explicit")
    keys = ("muted_adsp", "audio_workers_disabled", "av_probe", "av_local",
            "av_hd", "av_hd_hevc")
    if not decoded_output:
        keys += ("av_idr", "av_handoff", "av_shared", "av_eligibility")
    conflicts = ("av_delivery", "av_marker_stats", "vt_sequence", "vt_fixture", "video_probe",
                 "perf_probe", "app_probe", "cv_probe", "draw_probe", "swdecode_probe", "frame_probe")
    clip = "wifi-bin/" + (MAIN720_NAME if main720 else HD_HEVC_NAME)
    selected = ["wifi-bin/tb321fu-telemetry27", "wifi-bin/tb321fu-av27", clip]
    if plain:
        selected.append(control)
    if (not all(report.get(k) is True for k in keys)
            or not isinstance(files, list) or not all(isinstance(f, str) for f in files)
            or sorted(f for f in files if f.startswith("wifi-bin/tb321fu-")) != sorted(selected)
            or (main720 and [f for f in files if f.lower().endswith(".mp4")] != [clip])
            or (plain and [f for f in files if f.lower().endswith(".mov")] != [control])
            or not all(report.get(k, False) is False for k in conflicts)
            or not isinstance(variants, dict) or set(variants) != {"live"}):
        raise ValueError("HEVC Main requires one muted AV eligibility or decoded output run")
    if lab:
        check_hevc_main_args(args)
    else:
        required = [arg for arg in HEVC_MAIN_REQUIRED if arg != "tb-hc143=1"]
        keys = {arg.partition("=")[0] for arg in required} | {"data-reset", "tb-vf", "vt-direct"}
        if sorted(arg for arg in args if arg.partition("=")[0] in keys) != sorted(required):
            raise ValueError("Main 720p requires the muted 95s live Iris configuration")
    return lab


def validate_extra(args, *, allow_audio=False):
    reserved = (set(REQUIRED) | FEATURE_KEYS | FULL_FEATURE_KEYS
                | {"autoreset", "data-reset", "tb321fu-capture-sec", "touch-native", "tb-live", "tb-vf", "tb-hc143",
                   "tb-sf", "tb-sn", "tb-ld", "tb-kt", "tb-su", "tb-go", "tb-tp", "tb-gi", "tb-th", "tb-bm", "tb-fn"})
    seen_display = False
    seen_repeat = False
    seen_vol = False
    seen_dp = False
    seen_switches = set()
    for arg in args:
        key, sep, val = arg.partition("=")
        if key == "tb-fb":
            if seen_display or arg not in {"tb-fb=0", "tb-fb=1", "tb-fb=2", "tb-fb=3"}:
                raise ValueError("Choose one tb-fb mode from 0 to 3")
            seen_display = True
        elif key == "tb-rp":
            if seen_repeat or arg not in {"tb-rp=0", "tb-rp=1"}:
                raise ValueError("Choose one tb-rp mode from 0 to 1")
            seen_repeat = True
        elif allow_audio and key == "audio-vol":
            if seen_vol or not sep or not _valid_audio_vol(val):
                raise ValueError("Choose one audio-vol from 0 to 100")
            seen_vol = True
        elif key in {"tb-vb", "tb-rr", "tb-ep", "tb-mc-cool", "tb-rssi", "tb-wc"}:
            if key in seen_switches or val not in {"0", "1"}:
                raise ValueError(f"Expected one {key}=0 or {key}=1")
            seen_switches.add(key)
        elif key == "dp-altmode":
            if seen_dp or arg not in {"dp-altmode=0", "dp-altmode=1"}:
                raise ValueError("Choose one dp-altmode mode from 0 to 1")
            seen_dp = True
        if (not key or not arg.isascii() or not arg.isprintable() or " " in arg
                or forbidden(key, allow_audio=allow_audio) or key in reserved):
            raise ValueError(f"Unsafe or managed Gate 2 boot argument: {arg!r}")


def validate_args(line, *, init, features, allow_audio=False):
    if not isinstance(line, str) or not line.isascii() or not line.isprintable() or len(line) > 1000:
        raise ValueError("Expected at most 1000 printable ASCII bytes")
    values = {}
    for token in line.split():
        key, _, value = token.partition("=")
        if not key or key in values or forbidden(key, allow_audio=allow_audio):
            raise ValueError(f"Invalid, repeated or forbidden argument: {token!r}")
        values[key] = value
    if not values.get("autoreset", "").isdecimal() or {"tb321fu-capture-sec", "touch-native"} & values.keys():
        raise ValueError("Invalid Gate 2 timer or touch override")
    # The watchdog advances in five-second steps using a uint32_t counter.
    timer = int(values["autoreset"])
    if timer > 0xffffffff or str(timer) != values["autoreset"] or (init and not timer):
        raise ValueError("Gate 2 timer must fit a decimal uint32 and be nonzero during initialization")
    trace = values.get("tb-g2", "0")
    if trace not in {"0", "1", "2"} or (trace != "0" and not timer):
        raise ValueError("Gate 2 sampling requires a timed boot")
    if trace == "2" and (init or timer < 20 or timer > 180 or timer % 5 or values.get("tb-fb") != "3"):
        raise ValueError("Daily measurements require a 20–180 s live boot in 5 s steps and tb-fb=3")
    for key in ("tb-vb", "tb-live", "tb-rr", "tb-ep", "tb-mc-cool", "tb-rssi", "tb-wc"):
        if values.get(key, "0") not in {"0", "1"} or (values.get(key) == "1" and trace != "2"):
            raise ValueError(f"{key} requires a timed daily measurement")
    if values.get("tb-live") == "1" and not 75 <= timer <= 95:
        raise ValueError("Live USB snapshots require a 75–95 second test")
    if "tb-sn" in values and (init or timer != 95 or any(values.get(k) != v for k, v in {
            "tb-sn": "1", "tb-live": "1", "tb-g2": "2", "tb-fb": "3",
            "audio": "0", "adsp": "2", "battery": "1"}.items())):
        raise ValueError("Sensor counts require a 95s muted live capture")
    if "tb-ld" in values and (values["tb-ld"] != "1" or values.get("tb-sn") != "1"):
        raise ValueError("CPU history requires the 95s muted sensor capture")
    if "tb-kt" in values and (values["tb-kt"] != "1" or values.get("tb-ld") != "1"):
        raise ValueError("Kernel task accounting requires the 95s muted CPU history")
    if "tb-su" in values and (values["tb-su"] != "1" or values.get("tb-kt") != "1"):
        raise ValueError("Startup counters require kernel task accounting")
    if "tb-go" in values and (values["tb-go"] not in ("1", "2") or values.get("tb-su") != "1"):
        raise ValueError("Governor observations require the 95s muted startup capture")
    if values.get("tb-go") == "2" and (values.get("tb-gi") != "2" or values.get("tb-fn") != "1"):
        raise ValueError("DDR votes require adjacent idle and GPU fence observations")
    if "tb-tp" in values and (values["tb-tp"] != "1" or values.get("tb-go") not in ("1", "2")):
        raise ValueError("TSENS peaks require the 95s muted governor capture")
    if "tb-gi" in values and (values["tb-gi"] not in ("1", "2") or values.get("tb-tp") != "1"):
        raise ValueError("Idle detail requires the 95s muted TSENS peak capture")
    if "tb-fn" in values and (values["tb-fn"] != "1" or values.get("tb-bm") != "3"):
        raise ValueError("GPU progress status requires the 95s muted Bluetooth batch capture")
    if "tb-bm" in values and (values["tb-bm"] not in ("1", "2", "3") or values.get("tb-th") != "1"):
        raise ValueError("Bluetooth timing requires the 95s muted thermal runs capture")
    if "tb-th" in values and (values["tb-th"] != "1" or values.get("tb-gi") not in ("1", "2")):
        raise ValueError("Thermal runs require the 95s muted idle detail capture")
    if "tb-sf" in values and (init or timer != 95 or "tb-vf" in values
                              or any(values.get(k) != v for k, v in {
            "tb-sf": "1", "tb-live": "1", "tb-g2": "2", "tb-fb": "3",
            "audio": "0", "adsp": "2", "battery": "1"}.items())):
        raise ValueError("The CV self-observation probe requires a dedicated muted 95s live capture")
    if "tb-hc143" in values:
        if init:
            raise ValueError("The HEVC Main lab is live only")
        check_hevc_main_args(line.split())
    if "tb-vf" in values and (init or timer != 95 or values["tb-vf"] not in {"1", "2"}
                             or any(values.get(k) != v for k, v in {
            "tb-live": "1", "vt-direct": "2", "tb321fu-iris33": "1",
            "vt-paravirt": "1", "audio": "0", "adsp": "2", "battery": "1"}.items())):
        raise ValueError("The Iris fixture requires a muted 95s live capture and vt-direct=2")
    repeat_modes = sum(values.get(key) == "1" for key in ("tb-rr", "tb-ep"))
    if repeat_modes and (repeat_modes > 1 or values.get("tb-rp") != "1" or
                         values.get("tb-live") != "1" or values.get("tb-vb") == "1" or
                         values.get("audio") == "1" or init):
        raise ValueError("Choose one repeat experiment on live muted repeat scanout with default vblank timing")
    if values.get("tb-rp", "0") not in {"0", "1"} or (
            values.get("tb-rp") == "1" and (
                init or values.get("tb-fb") != "3" or
                not (trace == "2" or (trace == "0" and timer == 0)))):
        raise ValueError("Repeated-surface scanout requires tb-fb=3 on timed daily or untimed live boots")
    if values.get("tb-fb", "1") not in {"0", "1", "2", "3"}:
        raise ValueError("Invalid display mode")
    if values.get("tb-fb") == "2" and (not timer or values.get("tb-g2") != "1"):
        raise ValueError("The forced GOP return test requires a timed Gate 2 sample")
    if values.get("tb-ws", "0") not in {"0", "1"} or (values.get("tb-ws") == "1" and
            (values.get("tb-g2") != "1" or values.get("wifi") != "1")):
        raise ValueError("The optional scan requires timed Gate 2 sampling and Wi-Fi")
    if values.get("dp-altmode", "0") not in {"0", "1"}:
        raise ValueError("Invalid DisplayPort Alt-Mode option")
    if allow_audio:
        if (values.get("adsp", "0") not in {"0", "1", "2"}
                or values.get("battery", "0") not in {"0", "1"}
                or values.get("audio", "0") not in {"0", "1"}):
            raise ValueError("Invalid ADSP/battery/audio mode")
        adsp_v = int(values.get("adsp", "0"))
        batt_v = int(values.get("battery", "0"))
        aud_v = int(values.get("audio", "0"))
        if (batt_v and adsp_v < 2) or (aud_v and adsp_v < 2):
            raise ValueError("Battery and audio require adsp=2")
        if "audio-vol" in values and (not aud_v or not _valid_audio_vol(values["audio-vol"])):
            raise ValueError("Invalid audio-vol argument")
        actual = feature_args(wifi=values.get("wifi") == "1", bluetooth=values.get("bluetooth") == "1",
                              iris=values.get("tb321fu-iris33") == "1",
                              adsp=adsp_v, battery=batt_v, audio=aud_v)
        managed_keys = FEATURE_KEYS | (FULL_FEATURE_KEYS if (adsp_v or batt_v or aud_v) else set())
    else:
        if FULL_FEATURE_KEYS & values.keys():
            raise ValueError("Quiet Gate 2 profile forbids ADSP/battery/audio arguments")
        actual = feature_args(wifi=values.get("wifi") == "1", bluetooth=values.get("bluetooth") == "1",
                              iris=values.get("tb321fu-iris33") == "1")
        managed_keys = FEATURE_KEYS
    # Only accept the feature sets emitted by the packer. A sidecar must never
    # be able to override REQUIRED by adding arbitrary key/value pairs here.
    if features != actual or {f"{k}={values[k]}" for k in managed_keys & values.keys()} != set(actual):
        raise ValueError("Gate 2 feature flags do not match the effective kernel arguments")
    expected = dict(REQUIRED)
    if init:
        expected["data-reset"] = "1"
    elif "data-reset" in values:
        raise ValueError("live payload must preserve Data")
    for key, value in expected.items():
        if values.get(key) != value:
            raise ValueError(f"Expected {key}={value}, got {values.get(key)!r}")


def verify_live_image(image: Path) -> str:
    """Match a live image against its local pack report before any device access."""
    match = re.fullmatch(r"tb321fu_ipados27_([a-zA-Z0-9_-]+)_live\.img", image.name)
    if not match:
        raise ValueError("Expected tb321fu_ipados27_<tag>_live.img")
    tag = match.group(1)
    sidecar = image.with_name(f"tb321fu_ipados27_{tag}_report.json")
    report = json.loads(sidecar.read_text(encoding="utf-8"))
    part_desc = str(report.get("partition", ""))
    valid_part = (
        (part_desc.startswith("sda18 ") and "macos" not in part_desc.lower())
        or (part_desc.startswith("sda17 ") and "ipados" in part_desc.lower() and "macos" not in part_desc.lower())
        or part_desc.startswith("dynamic GPT 'ipados'")
    )
    if (not isinstance(report, dict) or report.get("tag") != tag
            or report.get("os") != "ipados-27.0.1-24A446"
            or not valid_part):
        raise ValueError("Gate 2 report does not match image tag, OS or partition")
    disabled = report.get("audio_workers_disabled")
    if type(disabled) is not bool:
        raise ValueError("Missing Gate 2 audio shutdown declaration. Rebuild the live image")
    variants = report.get("variants")
    live = variants.get("live") if isinstance(variants, dict) else None
    if (not isinstance(live, dict) or not isinstance(live.get("image"), str)
            or Path(live["image"]).name != image.name or live.get("image_bytes") != image.stat().st_size):
        raise ValueError("Gate 2 live variant missing or wrong file name/size")
    args = live.get("kernel_args")
    muted = report.get("muted_adsp", False)
    if type(muted) is not bool or (muted and not disabled):
        raise ValueError("Inconsistent muted ADSP declaration")
    validate_args(args, init=False, features=report.get("features"), allow_audio=muted or not disabled)
    if muted and not {"adsp=2", "battery=1", "audio=0"} <= set(args.split()):
        raise ValueError("Muted ADSP requires adsp=2 battery=1 audio=0")
    hevc_main_report(report)
    votes = report.get("ddr_votes", False)
    if votes is not ("tb-go=2" in args.split()):
        raise ValueError("DDR vote mode does not match the kernel arguments")
    if votes and (set(variants) != {"live"} or not all(report.get(k) is True for k in (
            "early_telemetry", "muted_adsp", "sensor_stats", "load_stats", "kernel_time", "startup_stats",
            "host_vm", "host_sched", "host_sched_on_tick", "governor_stats", "thermal_peaks", "idle_detail",
            "idle_pairs", "thermal_runs", "bt_timing", "bt_accept", "bt_commit", "gpu_fences"))):
        raise ValueError("Incomplete DDR vote capture configuration")
    if len(args) != live.get("kernel_args_len"):
        raise ValueError("Gate 2 kernel argument length mismatch")
    with image.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != live.get("image_sha256"):
        raise ValueError("Gate 2 live SHA-256 mismatch")
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify a local 24A446 Gate 2 live image and report")
    parser.add_argument("--image", required=True, type=Path)
    options = parser.parse_args()
    try:
        print(verify_live_image(options.image))
    except (OSError, ValueError) as error:
        parser.error(str(error))
