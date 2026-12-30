# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Validate a v1 result, v2 interleaved progress or v3 to v18 deferred drawing."""
import json

PICKS = (0, 15, 29)
LENGTH = 640 * 360 * 4
EXPECTED = ((0x447e51f5, 0xc003e79d, 0x6b9c33e1), (0xcb888be5, 0x8a32ed0a, 0x69388fc7))
# Independent references from reference.generate(), including incomplete NV12 prefixes.
PREFIX = (
    (0, 1114536317, 268094484, 3576707012, 4279227315, 2774634559, 1698744900,
     3459574465, 2002309936, 225407301, 17941267, 4168733808, 1327335527, 271998465,
     3107068309, 557007809, 411324313, 972961122, 961754469, 1644191532, 985403101,
     3717374810, 949071028, 1679471113, 1147104642, 747788292, 787366274, 1414598205,
     391784038, 4039893937, 2143915236),
    (0, 2272461229, 2182260018, 3442652041, 92628966, 4235728731, 2824848611,
     1008135985, 2480293747, 561924275, 1360139960, 1077899891, 1315986955, 449399471,
     3373089090, 1681909867, 2250663090, 49013483, 4253742975, 3799439793, 2850987926,
     1106819316, 66324013, 3814096127, 1300127233, 902536049, 3050184453, 838707815,
     2394826165, 923006220, 3469756933),
)
# Independent v5 references from reference.generate(all_frames=True).
RGBA_FRAME = (
    (1149129205, 1578735249, 1278171128, 774410374, 3522588891, 883136459, 3477393871, 377682541,
     1237933052, 929909142, 1131562768, 3542992487, 3820785585, 2046494001, 1520516970, 3221481373,
     4129298188, 2177593728, 2873788143, 2153057285, 758612536, 404689916, 1623473280, 2664524270,
     3695122204, 762387442, 3677272799, 2176893019, 2719340059, 1805399009),
    (3414723557, 2736624654, 3828738824, 1572643684, 3062356273, 3045227925, 1536245432, 1897911504,
     3365431483, 784545081, 2168522947, 1506905272, 1229882401, 1045923867, 1191177984, 2318593290,
     128486240, 237620981, 2810759900, 1986212061, 896798881, 2036215644, 3163557731, 3692180462,
     688535023, 1089247960, 1482357529, 1991807386, 130158966, 1765314503),
)
RGBA_PREFIX = (
    (0, 1149129205, 2411154843, 1069285661, 1423570512, 3991787299, 486756194, 3832334234,
     2054482071, 544509465, 2730965080, 2152539759, 812722287, 458914249, 2150212774, 587684441,
     2902767161, 280061848, 180064943, 561375369, 2726562136, 3792097751, 4292449183, 1463180850,
     2107752701, 1012540755, 587383896, 2579412314, 2599601392, 4136668590, 3941338445),
    (0, 3414723557, 90874621, 1539912027, 162040195, 2449571807, 854152985, 2915783264,
     2283108571, 1324154332, 1069278669, 1696133924, 1093901122, 2904937678, 3708422426, 527042516,
     1012267450, 325676662, 2488552644, 3541936151, 322171218, 1451951905, 811557274, 3642671132,
     2749426029, 2745635180, 2710635542, 1713526170, 44693458, 410603591, 3152952757),
)
PACKED_SIZES = ((40,) + (52,)*29, (3184, 2906, 3026) + (3076,)*25 + (1702,)*2)
PACKED_PREFIX = tuple(tuple(sum(lengths[:i]) for i in range(31)) for lengths in PACKED_SIZES)
# v11 compares the original 1280 x 720 image. The NV12 checks above are unchanged.
FULL_LENGTH = 1280 * 720 * 4
STRIPES = 4
STRIPE_LENGTH = FULL_LENGTH // STRIPES
FULL_RGBA_FRAME = (
    (2232353399, 2868442753, 262935365, 1128545728, 1156942982, 176663298, 3053960312, 2161023382,
     1101184215, 2311211568, 481752733, 3506031396, 4146319503, 344421932, 2051360836, 3829680720,
     2971588164, 4017698688, 2966325300, 2204499480, 2527766536, 243777218, 654687521, 1635697051,
     744161627, 1382345509, 3145755370, 1129507275, 3455765793, 183988239),
    (2997874583, 3084249609, 2632786080, 2425076953, 3111988949, 831053915, 4266427440, 1779256363,
     2502586206, 2463409347, 2451751735, 680652053, 1686430266, 1196477536, 409378826, 932526980,
     3206165658, 4039735581, 489950978, 1067123251, 692925786, 4248258325, 409300108, 210860734,
     2488189833, 1432532203, 3685773517, 1828373771, 4227168879, 2214680442),
)
FULL_RGBA_PREFIX = (
    (0, 2232353399, 708159897, 918946787, 928059790, 1752912841, 2510258690, 2844232913,
     2622798718, 1979640719, 2396628654, 843845685, 2916098701, 3046299941, 2676923158, 1370113648,
     3178038895, 2968728934, 3405080435, 1971576052, 395426904, 3308135845, 2404341672, 3627615048,
     2980864309, 2166214384, 2439179651, 2163437268, 3854701567, 1055863243, 1272492683),
    (0, 2997874583, 4010379458, 587599514, 800189614, 966317323, 3378337956, 223879701,
     877819444, 583490368, 2092934667, 2694212424, 1708613136, 4013654711, 3096000277, 2845516110,
     2501203078, 3366193458, 588517527, 1081828875, 1206031713, 1468665518, 251629147, 2388055190,
     1511424203, 2929447480, 2315585989, 2054982597, 3880431323, 3362714371, 1524451111),
)
FULL_PACKED_SIZES = ((40,) + (52,)*29, (6532, 6980, 6262) + (6268,)*25 + (3024,)*2)
FULL_PACKED_PREFIX = tuple(tuple(sum(lengths[:i]) for i in range(31)) for lengths in FULL_PACKED_SIZES)
# Additional v16/v17 upload data. Each frame stores Y and interleaved UV in four strips.
NV12_PACKED_SIZES = ((92,) + (120,)*29, (3341, 3598, 3326) + (3305,)*25 + (1676,)*2)
NV12_PACKED_PREFIX = tuple(tuple(sum(lengths[:i]) for i in range(31)) for lengths in NV12_PACKED_SIZES)
PAIRED = (7, 8, 9, 10, 11, 12, 14)
SINGLE = (13, 15, 16, 17, 18)
# The first AVC sample contains two parameter sets. HEVC supplies its
# parameter sets out-of-band, adding 82 bytes to the first Annex B unit.
LOCAL_VERIFIED = (3559, 2735)
LOCAL_SIZES = ((343, 109) + (78,)*28, (660, 98, 45, 38) + (35,)*26)
LOCAL_PAYLOAD = tuple(tuple(sum(s[:i]) for i in range(31)) for s in LOCAL_SIZES)
NV12_UPLOAD = (16, 17)
COLOR_TIMING = (10, 14, 15)
# Only listed versions may use the paced protocol. Timing fields accumulate.
PACED = (19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
DEADLINES = tuple(v for v in PACED if v >= 20)
LEAD_TIMING = tuple(v for v in PACED if v >= 23)
READER_TIMING = tuple(v for v in PACED if v >= 24)
HALT = {"thermal", "snapshot", "timeout"}
STOP = HALT | {"metal", "readback", "convert"}
DECODE = {"alloc", "decoder", "open", "packet", "send", "receive", "order", "layout", "crc", "count"}
GPU = set(("idle gate framework symbol device library vertex fragment pipeline queue target "
           "upload command render draw blit commit status driver timeout readback exception ok").split())


def _unique(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("Repeated frame field")
    return data


def _draw(draw, index, j, frames, stage, deferred=False, compact=False):
    if (type(draw) is not dict or set(draw) != {"frame", "source_crc32", "readback_crc32", "checked", "mismatches"}
            or any(type(v) is not int or not 0 <= v < 2**32 for v in draw.values())
            or draw["frame"] != PICKS[j] or draw["checked"] not in {0, LENGTH}
            or draw["mismatches"] > draw["checked"]):
        raise ValueError("Malformed frame readback")
    empty = not any(draw[k] for k in ("checked", "mismatches", "source_crc32", "readback_crc32"))
    if frames <= PICKS[j]:
        if not empty:
            raise ValueError("Readback before decoded frame")
        return
    final = frames == PICKS[j] + 1
    if final and stage == "convert":
        if draw["checked"] or draw["readback_crc32"] or draw["source_crc32"] == EXPECTED[index][j]:
            raise ValueError("False conversion failure")
        return
    if final and stage in HALT and empty:
        return
    if compact and final and stage == "pack":
        if not empty:
            raise ValueError("Row overflow cannot complete a source image")
        return
    if draw["source_crc32"] != EXPECTED[index][j]:
        raise ValueError("Unexpected source image")
    if deferred and stage != "ok":
        # During a deferred failure, the last progress line identifies which
        # images have already been uploaded. Source-only images are expected.
        if not draw["checked"]:
            if draw["readback_crc32"]:
                raise ValueError("Deferred readback without comparison")
        elif (stage not in HALT | {"readback", "metal", "unpack"} or
              not draw["mismatches"] and draw["readback_crc32"] != draw["source_crc32"]):
            raise ValueError("Invalid deferred readback")
        return
    if final and (stage == "metal" or stage in HALT and not draw["checked"]):
        if draw["checked"] or draw["readback_crc32"]:
            raise ValueError("Unexpected result before Metal completion")
        return
    if (draw["checked"] != LENGTH or
            bool(draw["mismatches"]) != (final and stage == "readback") or
            (not draw["mismatches"] and draw["source_crc32"] != draw["readback_crc32"])):
        raise ValueError("Contradictory readback")


def _clip(row, index, deferred=False, compact=False):
    extra = {"pack", "prepared", "unpack"} if deferred else set()
    if (type(row) is not dict or set(row) != {"codec", "stage", "error", "frames", "crc32", "draws"}
            or any(type(row[k]) is not int for k in ("codec", "error", "frames", "crc32"))
            or row["codec"] != 264 + index or not -(2**31) <= row["error"] <= 0
            or not 0 <= row["frames"] <= 30 or not 0 <= row["crc32"] < 2**32
            or type(row["stage"]) is not str or row["stage"] not in STOP | DECODE | {"ok", "skipped"} | extra
            or type(row["draws"]) is not list or len(row["draws"]) != 3):
        raise ValueError("Invalid movie information")
    stage, frames = row["stage"], row["frames"]
    if (row["crc32"] != PREFIX[index][frames] or stage == "ok" and frames != 30
            or stage in {"skipped", "alloc", "decoder", "open"} and frames
            or stage in {"convert", "pack"} and frames-1 not in PICKS
            or not deferred and stage in {"metal", "readback"} and frames-1 not in PICKS
            or deferred and stage in {"prepared", "unpack", "metal", "readback"} and frames != 30
            or stage in {"open", "send", "receive"} and not row["error"]
            or stage not in {"open", "send", "receive", "packet"} and row["error"]):
        raise ValueError("Invalid movie progress")
    for j, draw in enumerate(row["draws"]):
        _draw(draw, index, j, frames, stage, deferred, compact)
    return stage


def _clip_v5(row, index, *, paired=False, full720=False, striped=False, local=False):
    fields = set(("codec stage error frames crc32 packed packed_bytes source_crc32 drawn "
                  "readback_crc32 checked mismatches failed_frame decode_us draw_us max_draw_us slow_frames").split())
    stages = STOP | DECODE | {"skipped", "pack", "prepared", "unpack", "ok"}
    if paired:
        stages.add("partial")
    if local:
        stages.add("demux")
    if (type(row) is not dict or set(row) != fields or type(row["stage"]) is not str
            or any(type(row[k]) is not int for k in fields - {"stage"})
            or row["stage"] not in stages
            or row["codec"] != 264+index or not -(2**31) <= row["error"] <= 0):
        raise ValueError("Invalid full movie")
    length, sizes, rgba = ((FULL_LENGTH, FULL_PACKED_PREFIX, FULL_RGBA_PREFIX) if full720 else
                           (LENGTH, PACKED_PREFIX, RGBA_PREFIX))
    stage, n, packed, drawn = (row[k] for k in ("stage", "frames", "packed", "drawn"))
    if (not 0 <= drawn <= packed <= n <= 30 or n-packed > 1
            or row["crc32"] != PREFIX[index][n] or row["packed_bytes"] != sizes[index][packed]
            or row["source_crc32"] != rgba[index][packed]
            or row["readback_crc32"] != rgba[index][drawn]
            or stage in {"skipped", "alloc", "decoder", "open", "demux"} and n
            or stage in {"open", "send", "receive"} and not row["error"]
            or stage not in {"open", "send", "receive", "packet"} and row["error"]
            or (stage == "ok") != (drawn == 30)):
        raise ValueError("Invalid decoded or restored prefix")
    failed = -1
    drawing_failure = (stage in {"metal", "unpack", "readback"} or
                       stage in HALT and packed == 30 and row["failed_frame"] >= 0)
    if drawing_failure:
        if packed != 30:
            raise ValueError("Drawing before both decoders closed")
        failed = drawn
    elif stage == "ok":
        pass
    elif stage == "partial":
        if packed != 30 or drawn != 15:
            raise ValueError("Expected one complete 15-frame block")
    elif stage in {"convert", "pack"} or (stage in HALT and packed < n):
        if packed+1 != n or drawn or row["draw_us"]:
            raise ValueError("Invalid row failure")
        failed = packed
    else:
        if packed != n or drawn or row["draw_us"] or (stage == "prepared" and n != 30):
            raise ValueError("Unexpected drawing on a CPU-only record")
        if n < 30 and stage in {"crc", "layout", "order", "packet", "send", "receive"}:
            failed = n
    # v12 may stop between stripes. Only checked bytes include an unfinished
    # frame. Its readback CRC, profile and notifications do not advance.
    extra = row["checked"] - length*drawn
    mismatch = stage == "readback"
    if striped and drawing_failure:
        limit = STRIPE_LENGTH
        first = STRIPE_LENGTH if mismatch else 0
        valid = extra in range(first, first + FULL_LENGTH, STRIPE_LENGTH)
    else:
        limit = length
        valid = extra == (length if mismatch else 0)
    if (row["failed_frame"] != failed or not valid or
            not 0 <= row["mismatches"] <= limit or bool(row["mismatches"]) != mismatch):
        raise ValueError("Incorrect first failing frame or readback size")
    decode, draw, maximum, slow = (row[k] for k in ("decode_us", "draw_us", "max_draw_us", "slow_frames"))
    if (not 0 <= decode < 38000000 or n and not decode or stage == "skipped" and decode
            or not 0 <= maximum <= draw < 38000000 or bool(drawn) != bool(maximum)
            or not 0 <= slow <= drawn or bool(slow) != (maximum > 33333)
            or draw < maximum + max(0, slow-1)*33334):
        raise ValueError("Invalid movie timing")
    return stage


PROFILE_FIELDS = frozenset(("prep_us submit_us wait_us verify_us prefetch_us prefetched "
                            "max_metal_us slow_metal_frames").split())


def _clip_v6(row, index, *, paired=False, full720=False, striped=False, nv12_prefetch=False, local=False):
    if type(row) is not dict or any(type(row.get(k)) is not int or row[k] < 0 for k in PROFILE_FIELDS):
        raise ValueError("Invalid frame profile")
    stage = _clip_v5({k: v for k, v in row.items() if k not in PROFILE_FIELDS}, index,
                     paired=paired, full720=full720, striped=striped, local=local)
    n, peak, slow = row["drawn"], row["max_metal_us"], row["slow_metal_frames"]
    metal = row["submit_us"] + row["wait_us"]
    # v17 prepares the next strip only within a frame. Earlier profiles may
    # instead prepare a subsequent frame, with no crossing of a paired block.
    limit = (STRIPES-1)*n if nv12_prefetch else max(0, n-1) - int(paired and n > 15)
    if (row["prep_us"] + metal + row["verify_us"] > row["draw_us"]
            or row["prefetch_us"] > row["wait_us"] or row["prefetched"] > limit
            or row["prefetched"] and not row["prefetch_us"]
            or (nv12_prefetch or n == 30) and not row["prefetched"] and row["prefetch_us"]
            or not n and any(row[k] for k in PROFILE_FIELDS)
            or n and not all(row[k] for k in ("prep_us", "submit_us", "verify_us", "max_metal_us"))
            or peak >= 1000000 or peak > row["max_draw_us"] or not peak <= metal <= peak*n
            or slow > row["slow_frames"] or bool(slow) != (peak > 33333)
            or metal < peak + max(0, slow-1)*33334
            or metal > slow*peak + (n-slow)*33333):
        raise ValueError("Inconsistent full-frame phase timing")
    return stage


SLEEP_FIELDS = ("sleep_us", "sleep_calls", "max_sleep_us", "sleep_over_5ms")


def _poll_row(row, index, *, full720=False, striped=False):
    if type(row) is not dict or any(type(row.get(k)) is not int or row[k] < 0 for k in SLEEP_FIELDS):
        raise ValueError("Invalid frame sleep timing")
    stage = _clip_v6({k: v for k, v in row.items() if k not in SLEEP_FIELDS}, index,
                     paired=True, full720=full720, striped=striped)
    total, calls, peak, long = (row[k] for k in SLEEP_FIELDS)
    # Do not assume that the scheduler observed the requested interval exactly.
    # Each duration is bounded by its enclosing completed Metal wait.
    if (row["prefetched"] or row["prefetch_us"] or total > row["wait_us"]
            or peak > row["max_metal_us"] or calls > total or long > calls
            or bool(calls) != bool(peak) or bool(long) != (peak > 5000)
            or total < peak + max(0, long-1)*5001 + max(0, calls-max(1, long))
            or total > long*peak + (calls-long)*min(5000, peak)):
        raise ValueError("Inconsistent polling times or unexpected prefetch")
    return stage


NOTIFY_FIELDS = ("notify_us", "notify_calls", "max_notify_us", "notify_timeouts",
                 "notify_immediate", "notify_fallback")


def _notify_row(row, index, *, full720=False, striped=False, paired=True, nv12_prefetch=False, local=False):
    if type(row) is not dict or any(type(row.get(k)) is not int or row[k] < 0 for k in NOTIFY_FIELDS):
        raise ValueError("Invalid command completion accounting")
    stage = _clip_v6({k: v for k, v in row.items() if k not in NOTIFY_FIELDS}, index,
                     paired=paired, full720=full720, striped=striped, nv12_prefetch=nv12_prefetch, local=local)
    total, calls, peak, expired, first, fallback = (row[k] for k in NOTIFY_FIELDS)
    waiting = row["drawn"] * (STRIPES if striped else 1) - first
    # Immediate semaphore acquisition can legitimately measure zero us. A
    # signal observed while the command is still pending is not a completion.
    if (not nv12_prefetch and (row["prefetched"] or row["prefetch_us"])
            or total + row["prefetch_us"] > row["wait_us"]
            or not 0 <= fallback <= waiting or not waiting <= calls <= 64*waiting
            or not fallback <= expired <= min(calls, total) or calls-expired < waiting-fallback
            or peak > row["max_metal_us"] or not peak <= total <= calls*peak):
        raise ValueError("Contradictory command completion times or outcomes")
    return stage


def _pair_rows(report):
    if type(report["baseline"]) is not list or len(report["baseline"]) != 2:
        raise ValueError("Missing baseline movies")
    stages, elapsed = [], 0
    for i, (direct, copy) in enumerate(zip(report["clips"], report["baseline"])):
        if report["version"] in (9, 10, 11, 12, 14):
            full720, striped = report["version"] in (11, 12), report["version"] == 12
            stages += [_notify_row(direct, i, full720=full720, striped=striped),
                       _poll_row(copy, i, full720=full720, striped=striped)]
        elif report["version"] == 8:
            stages += [_poll_row(direct, i), _poll_row(copy, i)]
        else:
            stages += [_clip_v6(direct, i, paired=True), _clip_v6(copy, i, paired=True)]
        shared = ("codec", "frames", "crc32", "packed", "packed_bytes", "source_crc32", "decode_us")
        if any(direct[k] != copy[k] for k in shared) or copy["prefetch_us"] or copy["prefetched"]:
            raise ValueError("Inconsistent shared movie or baseline prefetch")
        elapsed += direct["decode_us"] + direct["draw_us"] + copy["draw_us"]
    if elapsed > report["elapsed_us"]:
        raise ValueError("Paired work exceeds process time")
    return stages


def _color_times(r):
    rows = r["color_us"]
    if type(rows) is not list or len(rows) != 2:
        raise ValueError("Expected two color timing groups")
    for i, (times, clip) in enumerate(zip(rows, r["clips"])):
        if (type(times) is not list or len(times) != 5 or
                any(type(t) is not int or t < 0 for t in times)):
            raise ValueError("Malformed color timings")
        # Old first / new second / old second / new first. H.264 starts with old, HEVC with new.
        # v10 compares C and NEON. v14 compares 32-bit and 16-bit NEON.
        # v15 compares one-row and two-row conversion at the original size.
        n = clip["packed"]
        first = (n + 1 - i) // 2
        if (any((not count and t) or t < count
                for t, count in zip(times[:4], (first, first, n-first, n-first)))
                or bool(times[4]) != bool(n) or not sum(times[:4]) <= times[4] <= clip["decode_us"]):
            raise ValueError("Color timing does not match verified pairs or decode duration")


def _local_sources(r):
    """Only verified, complete demux results may supply the CPU decoder."""
    if type(r["local"]) is not list or len(r["local"]) != 2:
        raise ValueError("Expected two local MP4 source reports")
    for i, (values, clip) in enumerate(zip(r["local"], r["clips"], strict=True)):
        if type(values) is not list or len(values) != 5 or any(type(n) is not int or n < 0 for n in values):
            raise ValueError("Invalid local source counters")
        verified, samples, payload, annexb, elapsed = values
        stage = clip["stage"]
        if stage == "skipped":
            if any(values):
                raise ValueError("Source work on a skipped clip")
            continue
        if (verified not in (0, LOCAL_VERIFIED[i]) or not verified and samples or
                samples > 30 or payload != LOCAL_PAYLOAD[i][samples] or
                annexb != payload + (82 if i and samples else 0) or
                elapsed > clip["decode_us"] or verified and not elapsed):
            raise ValueError("Invalid local MP4 prefix or elapsed time")
        if samples != 30 and (stage not in HALT | {"demux"} or clip["frames"]):
            raise ValueError("Decoder used an incomplete MP4 source")


# QP32 AVC and HEVC fixture references, in that order.

MOTION_YUV_PREFIX = (
    (
        0, 4291439211, 2898050269, 2038328708, 1698677226, 3433258907,
        1280698978, 787232736, 880916073, 2368831377, 3775042879, 3931596940,
        893779078, 1396030319, 3093974021, 183483912, 95912065, 1023270067,
        383644981, 1514826299, 2059411243, 709638456, 209608034, 397908071,
        3243812244, 2625076644, 172846487, 2747683366, 732722315, 4184883451,
        3212802486,
    ),
    (
        0, 352979028, 3030222802, 1998087419, 3724098977, 2651172220,
        2716859077, 2256661863, 420945737, 1061410587, 2357732093, 3654601166,
        1679076037, 2374519849, 964278898, 552940570, 737272937, 4275045948,
        3467076918, 4051852207, 1812822990, 114383919, 710217882, 137432848,
        2425905030, 1658453560, 1977269950, 2502248125, 3271174314, 1500656322,
        3665006121,
    ),
)

MOTION_RGBA_PREFIX = (
    (
        0, 1226152367, 2212253662, 92247391, 3867039597, 3396669044,
        2835880087, 3986713417, 3445613109, 3876051182, 2694812790, 3904389262,
        1599091097, 2146129089, 2214025061, 3375654383, 365911865, 4178446461,
        947236755, 1331928868, 221493579, 2055971126, 110193125, 2552646219,
        318505576, 3862544540, 1379921445, 3048744523, 2325872541, 3045231209,
        69337728,
    ),
    (
        0, 3484026306, 1439078386, 1072419131, 1851522935, 2969149905,
        738569591, 4240664799, 3750324139, 905869613, 4225354643, 2180226293,
        181150708, 3463389014, 542270317, 2574666377, 3146632835, 4161260231,
        1229269741, 2427455577, 2775420711, 156623257, 2006734422, 1169782215,
        3065366196, 1259942756, 2663985647, 3363977846, 802832316, 338174610,
        2912003173,
    ),
)

MOTION_RGBA_FRAME = (
    (
        1226152367, 2399976854, 2824606592, 1414132114, 2677096550, 707684531,
        3872626855, 1539964876, 3415169640, 2682884111, 1969074089, 3741671974,
        1087760081, 3843957392, 535184721, 1185928143, 4189241606, 4283396926,
        2333671226, 1687183114, 880528824, 1607636912, 3984282083, 88220962,
        337802468, 2115539829, 2138655391, 2548653984, 1193912514, 2292757952,
    ),
    (
        3484026306, 2705944909, 762755539, 2907951128, 1685774815, 2814280871,
        1812729647, 1673053519, 3156720387, 95221880, 3709564764, 3685781466,
        1711612552, 1002620926, 4033187354, 3234458805, 318384084, 297476972,
        2880337886, 2772487543, 24308552, 2838104035, 3484283533, 2034257119,
        88330686, 581187341, 3436204691, 2326283386, 3397528755, 4060077585,
    ),
)

MOTION_VERIFIED = (123661, 101798)

MOTION_PAYLOAD = (
    (
        0, 14469, 19176, 23676, 27697, 30948,
        34330, 37600, 41026, 44394, 47923, 51424,
        55541, 59277, 63544, 67784, 72457, 78257,
        82576, 86191, 89921, 93590, 97487, 101121,
        104649, 107830, 111107, 114307, 117185, 120174,
        122713,
    ),
    (
        0, 14326, 18513, 23153, 27975, 31286,
        33587, 35810, 38344, 40663, 43145, 45396,
        48170, 51090, 54274, 57460, 60926, 66545,
        71724, 75103, 77731, 80020, 82637, 85337,
        87605, 89924, 92363, 94722, 96881, 99069,
        100782,
    ),
)

MOTION_ANNEXB = (
    (
        0, 14469, 19176, 23676, 27697, 30948,
        34330, 37600, 41026, 44394, 47923, 51424,
        55541, 59277, 63544, 67784, 72457, 78257,
        82576, 86191, 89921, 93590, 97487, 101121,
        104649, 107830, 111107, 114307, 117185, 120174,
        122713,
    ),
    (
        0, 14411, 18598, 23238, 28060, 31371,
        33672, 35895, 38429, 40748, 43230, 45481,
        48255, 51175, 54359, 57545, 61011, 66630,
        71809, 75188, 77816, 80105, 82722, 85422,
        87690, 90009, 92448, 94807, 96966, 99154,
        100867,
    ),
)


# v25 and v26 use packet order for compressed prefixes and display order for pixels.
REORDER_VERIFIED = (64164, 62636)
REORDER_PAYLOAD = (
    (
        0, 6297, 9905, 11315, 14334, 15997,
        18393, 19483, 22010, 23142, 25407, 26728,
        29238, 30514, 33254, 34673, 37604, 39188,
        42729, 44065, 46394, 47697, 50326, 51439,
        53943, 54953, 57468, 58552, 60718, 61719,
        62960,
    ),
    (
        0, 5669, 8466, 9328, 12294, 13669,
        16554, 17945, 20613, 21924, 24255, 25667,
        28083, 29629, 32220, 33729, 36353, 37565,
        40562, 41342, 44481, 45888, 49080, 49976,
        53218, 53951, 56589, 57356, 59241, 60245,
        61320,
    ),
)
REORDER_ANNEXB = (
    (
        0, 6297, 9905, 11315, 14334, 15997,
        18393, 19483, 22010, 23142, 25407, 26728,
        29238, 30514, 33254, 34673, 37604, 39188,
        42729, 44065, 46394, 47697, 50326, 51439,
        53943, 54953, 57468, 58552, 60718, 61719,
        62960,
    ),
    (
        0, 5756, 8553, 9415, 12381, 13756,
        16641, 18032, 20700, 22011, 24342, 25754,
        28170, 29716, 32307, 33816, 36440, 37652,
        40649, 41429, 44568, 45975, 49167, 50063,
        53305, 54038, 56676, 57443, 59328, 60332,
        61407,
    ),
)
REORDER_YUV_PREFIX = (
    (
        0, 2835141700, 2111318687, 600445434, 3302795123, 2770157350,
        3539915593, 3897631583, 4174528473, 239515726, 762524870, 3914872941,
        57706693, 1402727990, 2878192246, 1424971146, 535184988, 1524775312,
        2541798957, 3342605194, 340242998, 1236494698, 410594422, 3983233320,
        2497704300, 4278754416, 1292781848, 2269998961, 2285719076, 3255457215,
        2103855560,
    ),
    (
        0, 3236766200, 3623092365, 2997668588, 4173820314, 1774914424,
        3409779239, 3261016186, 1107943223, 2440313349, 756913346, 1973189958,
        1209511470, 3802762495, 4023520020, 3897735714, 324603900, 2696699106,
        3827389539, 2309175705, 1793539153, 1768687338, 4171919880, 1083230454,
        1396336714, 3432492176, 781097641, 3114532859, 1558994522, 388190491,
        872298535,
    ),
)
REORDER_RGBA_PREFIX = (
    (
        0, 3134463527, 1615276376, 921813435, 4109649606, 1177893326,
        1026746394, 1743833586, 961078887, 2874483306, 1632926219, 4178928865,
        1248947738, 4038408171, 3146124474, 720925867, 3429831022, 4280034248,
        323000049, 3254987053, 698180244, 3492407292, 2347707010, 516978544,
        2478503849, 2515443320, 3636816814, 3327058682, 2473967197, 1685800827,
        2683370870,
    ),
    (
        0, 2930713073, 2861881180, 72703117, 2084822352, 1742233423,
        3448954041, 3689453305, 1114571090, 161912340, 1567983345, 205290091,
        4067948754, 1382203253, 1701301117, 1441095546, 1855323524, 3078820188,
        4110395926, 1980813017, 1299972827, 3952085602, 3517877125, 1610955578,
        3794137337, 1382112985, 2075141372, 4043495028, 2083696298, 3716228638,
        1166443701,
    ),
)
REORDER_RGBA_FRAME = (
    (
        3134463527, 4217755759, 2710722067, 657241745, 3531132701, 887967980,
        4184050418, 607218387, 719138351, 3485434774, 2660626776, 1088654468,
        1989258222, 35999298, 3976613019, 2246231416, 598866850, 686703677,
        2533043897, 1643724436, 4129910108, 2888812411, 3354972936, 2694041207,
        2937328233, 3495014096, 129833344, 3756602627, 1369782367, 1948270894,
    ),
    (
        2930713073, 3796329122, 606473441, 479249925, 803218645, 499227951,
        237568772, 4091184077, 4242453843, 1642385182, 409983828, 1370979988,
        600840019, 3492819754, 1485792442, 2250014615, 3556583612, 1483959457,
        469599209, 1037010296, 2743298105, 2028426134, 3355739941, 82511822,
        401017072, 3497434376, 2779483486, 2307048504, 3163062703, 3045764618,
    ),
)

def _reordered(row, samples):
    # A single delayed frame. Only accepted submissions count, including the
    # one terminal null packet. An error can leave the next packet in flight.
    n, drawn, stage = row["frames"], row["drawn"], row["stage"]
    sent, b, eof = row["submitted"], row["b_frames"], row["eof"]
    if (type(eof) is not bool or not 0 <= n <= 30 or
            not (n+1 if n else 0) <= sent <= min(31, n+2) or
            b != min(n//2, 14) or
            sent and (samples != 30 or stage in {"skipped", "demux", "alloc", "decoder", "open"}) or
            drawn < n and sent != n+1 or
            stage == "packet" and sent >= 30 or stage == "send" and sent >= 31 or
            stage in {"layout", "crc", "order"} and sent != min(31, n+2) or
            eof and (n != 30 or drawn != 30 or stage != "ok") or
            stage == "ok" and not eof):
        raise ValueError("Invalid B-frame packet, output or drain counters")


SWITCH_LEAD_US = 12000


def _timer_rows(r, slots):
    """Validate one-shot waits separately from the four post-playback controls."""
    stats, pairs = r["timer_us"], r["pairs_us"]
    if (type(stats) is not list or len(stats) != 8 or
            any(type(x) is not int or not 0 <= x < 2**32 for x in stats) or
            type(pairs) is not list or len(pairs) > 4):
        raise ValueError("Invalid deadline counters")
    calls, requested, fired, resumed, longest, late, lag, early = stats
    lead = r["version"] in LEAD_TIMING
    verified, draw = r["switch_us"] if lead else (0, 0)
    # Only the in-slot hold is eligible for timer waits within a packet.
    work = sum(end - start for start, end in slots) - (draw - verified)
    if (not calls and any(stats) or calls and len(slots) < 2 or
            not calls <= requested <= calls * 10000 or
            not fired <= resumed <= r["elapsed_us"] - r["base_us"] - work or
            not longest <= resumed <= calls * longest or
            not lag <= resumed - fired <= calls * lag or lag > longest or
            late > fired or late and late >= longest or longest > 10000 + late + lag or
            fired > requested + (calls - early) * late - early or
            fired < requested + late - early * 10000 or
            requested - fired > early * 10000 or early > calls or
            early == calls and late or
            calls == 1 and (late != max(0, fired-requested) or early != int(fired < requested))):
        raise ValueError("Inconsistent one-shot wait totals")
    if len(slots) == 60:
        # A wait is possible only before a frame with positive time left.
        gaps, budget = [], []
        for i in range(2, 60):
            due = slots[0][1] + (i-1)*1000000//30
            release = due - SWITCH_LEAD_US if lead and i == 30 else due
            if slots[i-1][1] < release:
                gaps.append(slots[i][0] - slots[i-1][1])
                budget.append(release - slots[i-1][1])
            if lead and i == 30 and verified < due:
                gaps.append(draw - verified)
                budget.append(due - verified)
        # Only the final non-early call in each window can be shorter.
        full = max(0, calls - early - len(gaps))
        if (full and longest < 10000 or requested < calls + 9999 * full or
                longest > max(gaps, default=0) or resumed > sum(gaps) or
                calls and not gaps or calls - early > sum((n+9999)//10000 for n in budget) or
                requested - early * 10000 > sum(budget)):
            raise ValueError("Observed waits exceed the gaps between completed images")
    elapsed = 0
    for group in pairs:
        if (type(group) is not list or len(group) != 3 or
                any(type(n) is not int or not 0 <= n < 6000000 for n in group) or
                not group[0] or group[1] > group[2]):
            raise ValueError("Invalid 10 ms timer comparison")
        elapsed += group[0] + group[2]
    if (pairs and (len(slots) != 60 or
                   r["base_us"] + slots[-1][1] + elapsed + sum(r.get("audit_us", ())) > min(5999999, r["elapsed_us"])) or
            r["ok"] and len(pairs) != 4):
        raise ValueError("Timer comparison precedes playback or is incomplete")


def _audit_rows(r, slots):
    # The initial local reads are already charged to the pre-playback
    # clock. Check both later, serial AV reads separately, exactly once.
    a, b = r["audit_us"]
    first, second = map(any, r["reader_us"])
    if ((b or second) and not first or
            (r["ok"] or r["pairs_us"]) and not (first and second) or
            r["status"] == "audit" and (second or r["pairs_us"]) or
            (a or b or r["status"] == "audit") and
            (r["stage"] != "ok" or len(slots) != 60 or
             any(c["stage"] != "ok" for c in r["clips"]) or
             r["status"] not in HALT | {"ok", "audit", "clock"} or
             r["base_us"] + slots[-1][1] + a + b > r["elapsed_us"])):
        raise ValueError("Inconsistent post-playback reader audit")


def _paced_rows(r):
    """Paced mode commits image counters and timings only for fully checked images."""
    base, elapsed = r["base_us"], r["elapsed_us"]
    lead = r["version"] in LEAD_TIMING
    first_timings = r["version"] in (22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
    if lead:
        switch = r["switch_us"]
        if (type(switch) is not list or len(switch) != 2 or
                any(type(v) is not int or not 0 <= v < 6000000 for v in switch)):
            raise ValueError("Invalid HEVC handoff timestamps")
    if r["version"] in READER_TIMING and (type(r["reader_us"]) is not list or len(r["reader_us"]) != 2):
        raise ValueError("Invalid reader timing groups")
    if r["version"] in (29, 30, 31, 32) and (type(r["asset_us"]) is not list or len(r["asset_us"]) != 2):
        raise ValueError("Invalid asset timing groups")
    audited = r["version"] in (30, 31, 32)
    if audited and (type(r["audit_us"]) is not list or len(r["audit_us"]) != 2 or
                    any(type(us) is not int or not 0 <= us <= elapsed for us in r["audit_us"])):
        raise ValueError("Invalid AVAssetReader audit durations")
    stripes = 3 if r["version"] in (28, 29, 30, 31, 32) else 4 if first_timings else 8
    if (type(r["stripes"]) is not int or r["stripes"] != stripes or type(base) is not int or
            not 0 <= base <= elapsed or type(r["local"]) is not list or len(r["local"]) != 2):
        raise ValueError("Invalid pacing clock or stripe count")
    if r["status"] in {"pack", "unpack"}:
        raise ValueError("Paced output never uses deferred frame storage")
    integers = {"codec", "error", "frames", "crc32", "drawn", "source_crc32", "output_crc32",
                "checked", "commands"}
    reorder = r["version"] in (25, 26, 27, 28, 29, 30, 31, 32)
    if reorder:
        integers.update(("submitted", "b_frames"))
    fields = integers | {"stage", "phase_us", "slots"}
    if reorder:
        fields.add("eof")
    deadlines = r["version"] in DEADLINES
    motion = r["version"] in (21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)
    if first_timings:
        fields.add("first_us")
    file_bytes, samples_prefix = (MOTION_VERIFIED, MOTION_PAYLOAD) if motion else (LOCAL_VERIFIED, LOCAL_PAYLOAD)
    raw_crc, rgba_crc = (MOTION_YUV_PREFIX, MOTION_RGBA_PREFIX) if motion else (PREFIX, FULL_RGBA_PREFIX)
    annex = MOTION_ANNEXB
    if reorder:
        file_bytes, samples_prefix, annex = REORDER_VERIFIED, REORDER_PAYLOAD, REORDER_ANNEXB
        raw_crc, rgba_crc = REORDER_YUV_PREFIX, REORDER_RGBA_PREFIX
    finished = []

    def release(index):
        if deadlines and index:
            if not finished:
                raise ValueError("Deadline before first verified image")
            due = finished[0][1] + (index - 1) * 1000000 // 30
            return due - SWITCH_LEAD_US if lead and index == 30 else due
        return index * 1000000 // 30

    previous = demux = 0
    for i, (row, source) in enumerate(zip(r["clips"], r["local"], strict=True)):
        if (type(row) is not dict or set(row) != fields or type(row["stage"]) is not str or
                any(type(row[k]) is not int for k in integers) or row["codec"] != 264 + i or
                type(source) is not list or len(source) != 5 or
                any(type(x) is not int or x < 0 for x in source)):
            raise ValueError("Invalid paced clip fields")
        verified, samples, payload, length, duration = source
        if i == 0 and r["version"] == 32:
            early = r["early_asset_us"]
            if (type(early) is not int or not 0 <= early <= duration or
                    bool(early) != (samples == 30)):
                raise ValueError("Inconsistent first MP4 asset construction time")
        stage, frames, drawn = row["stage"], row["frames"], row["drawn"]
        if (verified not in (0, file_bytes[i]) or not verified and samples or
                samples > 30 or payload != samples_prefix[i][samples] or
                length != (annex[i][samples] if motion else payload + (82 if i and samples else 0)) or verified and not duration):
            raise ValueError("Invalid paced MP4 prefix")
        # Verified reads are all-or-nothing. No prefix is usable before
        # both MP4s have matched their contents and complete packet maps.
        if audited and ((samples not in (0, 30)) or bool(verified) != bool(samples) or
                        samples and stage == "demux" or not samples and
                        (frames or stage not in HALT | {"demux", "skipped"})):
            raise ValueError("Partial verified file input")
        if r["version"] in READER_TIMING:
            segments = r["reader_us"][i]
            # A cancelled or failed read may return before a worker finishes.
            # Only a fully handed-off track can publish its internal timestamps.
            reader_total = r["audit_us"][i] if audited else duration
            if (type(segments) is not list or len(segments) != 8 or
                    any(type(v) is not int or v < 0 for v in segments) or
                    any(segments) and (sum(segments) != reader_total or samples != 30 or stage == "demux") or
                    not audited and not any(segments) and (frames or stage not in HALT | {"demux", "skipped"})):
                raise ValueError("Inconsistent local reader timing")
            if r["version"] in (29, 30, 31, 32):
                # Adjacent marks reuse the original bounds. A non-published
                # reader must therefore have six zeros in the matching row.
                parts = r["asset_us"][i]
                if (type(parts) is not list or len(parts) != 6 or
                        any(type(v) is not int or v < 0 for v in parts) or
                        sum(parts[:3]) != segments[2] or sum(parts[3:]) != segments[3]):
                    raise ValueError("Inconsistent asset timing breakdown")
        if reorder:
            _reordered(row, samples)
        demux += duration
        clock_after_decode = lead and stage == "clock" and i == 1 and frames == 1 and drawn == 0
        if (stage not in STOP | DECODE | {"ok", "skipped", "demux", "clock"} or
                stage == "clock" and (not deadlines or (frames != drawn and not clock_after_decode) or
                                      30*i+drawn < 2 or drawn == 30) or
                not -(2**31) <= row["error"] <= 0 or
                stage in {"open", "send", "receive"} and not row["error"] or
                row["error"] and stage not in {"open", "packet", "send", "receive"} or
                not 0 <= drawn <= frames <= 30 or frames - drawn > 1 or
                row["crc32"] != raw_crc[i][frames] or
                row["source_crc32"] != rgba_crc[i][drawn] or
                row["output_crc32"] != rgba_crc[i][drawn] or
                row["checked"] != FULL_LENGTH * drawn or row["commands"] != stripes * drawn or
                stage == "ok" and (drawn != 30 or frames != 30) or
                stage in {"skipped", "demux", "alloc", "decoder", "open"} and frames or
                stage in DECODE and frames != drawn or
                drawn == 30 and stage in {"packet", "layout", "crc", "count"} or
                stage in {"metal", "readback", "convert"} and frames != drawn + 1):
            raise ValueError("Inconsistent paced frame prefix")
        phases, slots = row["phase_us"], row["slots"]
        if (type(phases) is not list or len(phases) != 5 or
                any(type(n) is not int or n < 0 for n in phases) or
                type(slots) is not list or len(slots) != drawn or bool(sum(phases)) != bool(drawn)):
            raise ValueError("Invalid paced frame timings")
        active = minimum_decode = 0
        for j, times in enumerate(slots):
            if (type(times) is not list or len(times) != 2 or any(type(n) is not int for n in times)):
                raise ValueError("Invalid frame interval")
            start, end = times
            if (not base or start < release(30 * i + j) or
                    not previous <= start < end or base + end >= 6000000 or base + end > elapsed):
                raise ValueError("Frame outside the common clock or probe deadline")
            finished.append(times)
            previous = end
            active += end - start
            minimum_decode += max(0, end - start - 999999)
        if (drawn < 30 and (frames > drawn or stage in {"layout", "crc", "packet", "count", "send"})
                and base + release(30*i + drawn) > elapsed):
            raise ValueError("Failure before the packet's release time")
        if stage == "clock" and previous >= release(30*i + drawn) + (SWITCH_LEAD_US if clock_after_decode else 0):
            raise ValueError("No timer wait possible at this frame boundary")
        # The one-second drawing deadline starts after the raw frame check.
        if sum(phases) > active or phases[0] < minimum_decode:
            raise ValueError("Disjoint phases exceed active frame time")
        if first_timings:
            first = row["first_us"]
            duration = slots[0][1] - slots[0][0] if drawn else 0
            if lead and i:
                verified, draw = switch
                if not drawn:
                    if verified or draw:
                        raise ValueError("Handoff without a committed HEVC image")
                else:
                    start, end = slots[0]
                    due = release(30) + SWITCH_LEAD_US
                    if (type(first) is not list or len(first) != 5 or type(first[0]) is not int or
                            verified != start + first[0] or not max(due, verified) <= draw < end or
                            verified >= due and draw != verified):
                        raise ValueError("HEVC image timing does not match its decode and draw slots")
                    # Exclude the intentional hold. The drawing deadline still
                    # starts at raw verification, so retain the original lower bound.
                    active -= draw - verified
                    duration -= draw - verified
            minimum = max(0, (slots[0][1] - slots[0][0] if drawn else 0) - 999999)
            if (type(first) is not list or len(first) != 5 or
                    any(type(n) is not int or not 0 <= n <= cap for n, cap in zip(first, phases)) or
                    bool(sum(first)) != bool(drawn) or sum(first) > duration or first[0] < minimum or
                    bool(sum(phases) - sum(first)) != (drawn > 1) or
                    sum(phases) - sum(first) > active - duration or
                    phases[0] - first[0] < minimum_decode - minimum):
                raise ValueError("Invalid first-frame phase split")
    if audited:
        _audit_rows(r, finished)
    if deadlines:
        _timer_rows(r, finished)
    if demux > (base or elapsed):
        raise ValueError("MP4 work exceeds time before pacing")
    return [row["stage"] for row in r["clips"]]


def _validate(line, *, host=False, version=1):
    extra = {"pack", "unpack"} if version >= 3 else set()
    if (type(line) is not bytes or len(line) > 4096 or not line.endswith(b"\n") or
            any(b < 32 or b > 126 for b in line[:-1])):
        raise ValueError("Expected a single bounded frame result")
    try:
        r = json.loads(line, object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("Nested frame input") from exc
    fields = {"platform", "version", "ok", "t", "cpu_mc", "gpu_mc", "status", "stage", "elapsed_us", "clips"}
    if version in PAIRED:
        fields.add("baseline")
    if version in COLOR_TIMING:
        fields.add("color_us")
    if version == 14:
        fields.add("neon_pair")
    if version == 15:
        fields.add("row_pair")
    if version in NV12_UPLOAD:
        fields.update(("yuv_gpu", "nv12_bytes"))
    if version == 17:
        fields.add("nv12_prefetch")
    if version in (18, *PACED):
        fields.add("local")
    if version in PACED:
        fields.update(("stripes", "base_us"))
    if version in LEAD_TIMING:
        fields.add("switch_us")
    if version in READER_TIMING:
        fields.add("reader_us")
    if version in (29, 30, 31, 32):
        fields.add("asset_us")
    if version in (30, 31, 32):
        fields.add("audit_us")
        extra.add("audit")
    if version == 32:
        fields.add("early_asset_us")
    if version in DEADLINES:
        fields.update(("timer_us", "pairs_us"))
        extra.add("clock")
    if (type(r) is not dict or set(r) != fields
            or r["platform"] != ("macos" if host else "ipados")
            or any(type(r[k]) is not int for k in ("version", "t", "cpu_mc", "gpu_mc", "elapsed_us"))
            or r["version"] != version or type(r["status"]) is not str or type(r["stage"]) is not str
            or version in (26, 27, 28, 29, 30, 31, 32) and r["stage"] == "blit"
            or version == 14 and r["neon_pair"] is not True
            or version == 15 and r["row_pair"] is not True
            or version in NV12_UPLOAD and r["yuv_gpu"] is not True
            or version == 17 and r["nv12_prefetch"] is not True
            or r["status"] not in STOP | {"ok", "library", "alloc", "decode"} | extra or r["stage"] not in GPU
            or type(r["ok"]) is not bool or r["ok"] != (r["status"] == "ok")
            or not 0 <= r["elapsed_us"] < 38000000 or type(r["clips"]) is not list or len(r["clips"]) != 2):
        raise ValueError("Unexpected frame report")
    status, gpu = r["status"], r["stage"]
    if version in PACED:
        stages = _paced_rows(r)
    elif version in PAIRED:
        stages = _pair_rows(r)
    elif version >= 5:
        if version in SINGLE:
            stages = [_notify_row(row, i, full720=True, striped=True, paired=False,
                                  nv12_prefetch=version == 17, local=version == 18)
                      for i, row in enumerate(r["clips"])]
        else:
            validate_clip = _clip_v6 if version == 6 else _clip_v5
            stages = [validate_clip(row, i) for i, row in enumerate(r["clips"])]
        if sum(row["decode_us"]+row["draw_us"] for row in r["clips"]) > r["elapsed_us"]:
            raise ValueError("Work periods exceed process time")
    else:
        stages = [_clip(row, i, version in (3, 4), version == 4) for i, row in enumerate(r["clips"])]
    if version in COLOR_TIMING:
        _color_times(r)
    if version == 18:
        _local_sources(r)
    if version in NV12_UPLOAD:
        sizes = r["nv12_bytes"]
        if (type(sizes) is not list or len(sizes) != 2 or
                any(type(n) is not int or n != NV12_PACKED_PREFIX[i][r["clips"][i]["packed"]]
                    for i, n in enumerate(sizes))):
            raise ValueError("NV12 storage does not match complete packed frames")
    untouched = all(s == "skipped" for s in stages)
    failed = next((s for s in stages if s not in {"ok", "skipped"}), None)
    if version >= 3:
        if (status == "ok" and (gpu != "ok" or any(s != "ok" for s in stages) or not 0 < r["elapsed_us"] < 6000000)
                or status in HALT and gpu not in {"gate", "idle", "ok"}
                or status == "metal" and gpu in {"ok", "idle", "gate"}):
            raise ValueError("Invalid deferred status")
    elif (stages[0] != "ok" and stages[1] != "skipped" or
            failed and status != ("decode" if failed in DECODE else failed) or
            not failed and status in {"decode", "convert", "readback"} or
            status == "ok" and (gpu != "ok" or stages != ["ok", "ok"] or not 0 < r["elapsed_us"] < 6000000) or
            status == "metal" and (gpu in {"ok", "idle", "gate"} or (not untouched and failed != "metal")) or
            status in {"decode", "convert", "readback"} and gpu != "ok" or
            status in {"library", "alloc"} and (not untouched or gpu != "idle") or
            status in HALT and gpu not in {"gate", "idle", "ok"}):
        raise ValueError("Inconsistent frame status")
    t, cpu, temperature = r["t"], r["cpu_mc"], r["gpu_mc"]
    if host:
        if t or cpu or temperature or status in {"snapshot", "thermal"}:
            raise ValueError("Unexpected Mac thermal sample")
    elif not t:
        if cpu or temperature or status != "snapshot" or not untouched or gpu != "idle" or r["elapsed_us"]:
            raise ValueError("Missing frame thermal sample")
    elif (t not in {45, 50, 55} or not 0 <= cpu <= 150000 or not -40000 <= temperature <= 150000 or
          (not (0 < cpu < 80000 and 0 < temperature < 80000) and
           not (t == 55 and status == "thermal" and untouched and gpu == "idle" and not r["elapsed_us"]))):
        raise ValueError("Unsafe frame start")
    return r


def parse_frame(line):
    return _validate(line)


STEPS = tuple(("main qualify sample allocate metal device library pipeline target "
               "h264 h264-0 upload draw commit status readback h264-15 h264-29 "
               "hevc hevc-0 hevc-15 hevc-29 done").split())
STEPS_V3 = tuple(("main qualify sample allocate h264 find context open packet send receive verify "
                  "h264-0 pack h264-15 h264-29 hevc hevc-0 hevc-15 hevc-29 closed "
                  "metal device library pipeline target rgba264-0 upload draw commit status readback "
                  "rgba264-15 rgba264-29 rgba265-0 rgba265-15 rgba265-29 done").split())
_AFTER_PACK = STEPS_V3.index("pack") + 1
STEPS_V4 = STEPS_V3[:_AFTER_PACK] + ("packed", "frame2") + STEPS_V3[_AFTER_PACK:]
STEPS_V5 = STEPS_V4
STEPS_V6 = STEPS_V5
PAIR_STEPS = ("copy264-0", "direct264-0", "direct264-15", "copy264-15",
              "direct265-0", "copy265-0", "copy265-15", "direct265-15")
STEPS_V7 = (tuple(("main qualify sample allocate h264 h264-0 h264-15 h264-29 hevc hevc-0 "
                   "hevc-15 hevc-29 closed metal target").split()) + PAIR_STEPS + ("done",))
POLL_STEPS = tuple(s.replace("copy", "fixed").replace("direct", "adaptive") for s in PAIR_STEPS)
STEPS_V8 = STEPS_V7[:STEPS_V7.index(PAIR_STEPS[0])] + POLL_STEPS + ("done",)
NOTIFY_STEPS = tuple(s.replace("copy", "adaptive").replace("direct", "notify") for s in PAIR_STEPS)
STEPS_V9 = STEPS_V7[:STEPS_V7.index(PAIR_STEPS[0])] + NOTIFY_STEPS + ("done",)
SINGLE_PICKS = (0, 5, 10, 15, 20, 25, 29)
SINGLE_STEPS = tuple(f"notify{codec}-{n}" for codec in (264, 265) for n in SINGLE_PICKS)
STEPS_V13 = STEPS_V9[:STEPS_V9.index(NOTIFY_STEPS[0])] + SINGLE_STEPS + ("done",)
PACE_PICKS = (0, 1, 5, 10, 15, 20, 25, 29)
STEPS_V19 = (tuple("main qualify sample mp264 mp265 allocate metal target h264".split())
             + tuple(f"pace264-{n}" for n in PACE_PICKS) + ("hevc",)
             + tuple(f"pace265-{n}" for n in PACE_PICKS) + ("done",))


STEPS_V20 = STEPS_V19[:-1] + ("timers", "done")
STEPS_V30 = STEPS_V20[:-2] + ("av264", "av265", "timers", "done")
FIRST_STEPS = ("p0", "s0", "pic", "raw", "drawn")
STEPS_V31 = STEPS_V30[:10] + FIRST_STEPS + STEPS_V30[10:]


def _first_step_failure(clip, last):
    """The first output requires two accepted packets and one startup EAGAIN."""
    stage = clip["stage"]
    counts = (clip["submitted"], clip["frames"], clip["drawn"])
    if last == "pace264-0":
        return counts == (0, 0, 0) and stage in HALT | {"packet"}
    if last == "p0":
        return counts == (0, 0, 0) and stage in HALT | {"send"}
    if last == "s0":
        return (counts in ((1, 0, 0), (2, 0, 0)) and stage in HALT | {"count", "receive"} or
                counts == (1, 0, 0) and stage in {"packet", "send"})
    if last == "pic":
        return counts == (2, 0, 0) and stage in {"order", "layout", "crc"}
    if last == "raw":
        return counts == (2, 1, 0) and stage in STOP
    return last == "drawn" and counts == (2, 1, 1) and stage in HALT | {"order", "count", "receive"}


def _consistent_paced(r, last):
    """Bind a paced terminal result to verified inputs and the last pre-frame marker."""
    status, gpu = r["status"], r["stage"]
    a, b = r["clips"]
    sa, sb = a["stage"], b["stage"]
    steps = _STREAM_STEPS[r["version"]]
    ordinal = steps.index(last)
    if r["version"] in (30, 31, 32):
        for i, name in enumerate(("av264", "av265")):
            reached = steps.index(name)
            accepted = any(r["reader_us"][i])
            if (ordinal < reached and (r["audit_us"][i] or accepted) or
                    ordinal > reached and not accepted or
                    ordinal == reached and status == "audit" and accepted):
                return False
        if status == "audit" and last not in ("av264", "av265"):
            return False
    elif r["version"] in READER_TIMING:
        for i, parts in enumerate(r["reader_us"]):
            # A later marker proves the caller accepted this complete track,
            # even if it never drew a single image.
            if not any(parts) and (ordinal > 3 + i or
                                   r["clips"][i]["stage"] == "skipped" and r["local"][i][4]):
                return False
    if r["version"] in DEADLINES:
        pairs = len(r["pairs_us"])
        if last == "timers":
            return (sa == sb == gpu == "ok" and status in HALT | {"clock"} and pairs < 4
                    and all(source[1] == 30 for source in r["local"]))
        if pairs != (4 if last == "done" else 0):
            return False
    if bool(r["base_us"]) != (ordinal >= steps.index("pace264-0")):
        return False
    for i, source in enumerate(r["local"]):
        if ordinal < 3 + i and any(source) or ordinal > 3 + i and source[1] != 30:
            return False
    if last in ("av264", "av265"):
        return sa == sb == gpu == "ok" and status in HALT | {"audit"}
    if last == "sample":
        return sa == sb == "skipped" and status in HALT | {"library"} and gpu == "idle"
    if last in {"mp264", "mp265"}:
        i = int(last == "mp265")
        if (sa if i else sb) != "skipped" or gpu != "idle":
            return False
        stage = r["clips"][i]["stage"]
        if stage == "demux":
            return status == "decode"
        return status in HALT and (stage == status or stage == "skipped" and r["local"][i][1] == 30)
    if last == "allocate":
        return sa == sb == "skipped" and status in HALT | {"alloc"} and gpu == "idle"
    if last in {"metal", "target"}:
        if last == "metal" and gpu not in {"framework", "symbol", "device", "library", "vertex", "fragment",
                                           "pipeline", "queue", "timeout", "exception", "gate"}:
            return False
        if last == "target" and gpu not in {"target", "timeout", "exception", "gate", "ok"}:
            return False
        return sa == sb == "skipped" and status in HALT | {"metal"}
    if last == "done":
        return (sa == sb == gpu == "ok" and status in {"ok", "timeout"} and
                (r["platform"] != "macos" or status != "timeout" or r["elapsed_us"] >= 6000000))
    if last in {"h264", "hevc"} or last.startswith("pace") or last in FIRST_STEPS:
        i = int(last == "hevc" or last.startswith("pace265-"))
        if (i and sa != "ok") or (not i and sb != "skipped"):
            return False
        clip = r["clips"][i]
        stage, drawn = clip["stage"], clip["drawn"]
        if gpu == "idle" or stage == "skipped" or status == "ok":
            return False
        if stage == "ok":
            return (last == f"pace{clip['codec']}-29" and (not i or r["version"] in DEADLINES) and
                    status in HALT and gpu == "ok")
        if status != ("decode" if stage in DECODE else stage):
            return False
        if status not in HALT | {"metal"} and gpu != "ok":
            return False
        if r["version"] in (31, 32) and (last in FIRST_STEPS or last == "pace264-0"):
            return _first_step_failure(clip, last)
        if last in {"h264", "hevc"}:
            return not clip["frames"] and stage in HALT | {"alloc", "decoder", "open"}
        if stage in {"alloc", "decoder", "open"}:
            return False
        # Before entering a new slot the gate or the previous packet drain
        # can fail, leaving the previous frame's progress marker in place.
        picks = {max(n for n in PACE_PICKS if n <= drawn)}
        if drawn and clip["frames"] == drawn and stage in HALT | {"order", "receive"}:
            picks.add(max(n for n in PACE_PICKS if n < drawn))
        return last in {f"pace{clip['codec']}-{n}" for n in picks}
    return False


def _pace_clock(r, marks):
    """Find a possible origin of the work clock on the process clock."""
    # Each origin and each sample is integral microseconds from the same
    # monotonic clock. Progress is sampled *before* the marked operation.
    if "mp264" not in marks:
        return True
    base = r["base_us"]
    elapsed = r["elapsed_us"]
    # sample <= work_origin <= mp264 and the whole job includes every mark.
    lower = max(marks["sample"], max(marks.values()) - elapsed)
    upper = marks["mp264"]
    for i, name in enumerate(("mp264", "mp265")):
        if name not in marks:
            break
        finish = marks[name] + r["local"][i][4]
        after = ("mp265", "allocate")[i]
        if after in marks and finish > marks[after]:
            return False
        lower = max(lower, finish - elapsed)
    for i, name in enumerate(("av264", "av265")):
        if name not in marks:
            break
        finish = marks[name] + r["audit_us"][i]
        after = ("av265", "timers")[i]
        if after in marks and finish > marks[after]:
            return False
        lower = max(lower, finish - elapsed)
    if "timers" in marks:
        pair_time = sum(p[0] + p[2] for p in r["pairs_us"])
        if "done" in marks and marks["timers"] + pair_time > marks["done"]:
            return False
        lower = max(lower, marks["timers"] + pair_time - elapsed)
    if base:
        # The first packet marker precedes the common clock, not its sleep.
        lower = max(lower, marks["pace264-0"] - base)
        times = r["clips"][0]["slots"] + r["clips"][1]["slots"]
        if "p0" in marks:
            # p0 follows the slot start. The raw marker is inside the
            # existing one-second draw budget, just after the raw check.
            upper = min(upper, marks["p0"] - base)
            if times:
                start, finish = times[0]
                ready = start + r["clips"][0]["first_us"][0]
                lower = max(lower, marks["pic"] - base - ready, marks["raw"] - base - finish)
                upper = min(upper, marks["p0"] - base - start, marks["raw"] - base - ready,
                            marks["drawn"] - base - finish)
        for i in range(2):
            for n in PACE_PICKS:
                name = f"pace{264+i}-{n}"
                if name not in marks:
                    break
                index = i * 30 + n
                if index > len(times):
                    return False
                if index:
                    upper = min(upper, marks[name] - base - times[index-1][1])
                if index < len(times):
                    lower = max(lower, marks[name] - base - times[index][0])
        if "hevc" in marks:
            upper = min(upper, marks["hevc"] - base - times[29][1])
        if "av264" in marks:
            upper = min(upper, marks["av264"] - base - times[-1][1])
        if "timers" in marks:
            upper = min(upper, marks["timers"] - base - times[-1][1])
        if "done" in marks:
            upper = min(upper, marks["done"] - base - times[-1][1])
    return lower <= upper


_STREAM_STEPS = {2: STEPS, 3: STEPS_V3, 4: STEPS_V4, 5: STEPS_V5, 6: STEPS_V6,
                 7: STEPS_V7, 8: STEPS_V8, 9: STEPS_V9, 10: STEPS_V9, 11: STEPS_V9, 12: STEPS_V9,
                 13: STEPS_V13, 14: STEPS_V9, 15: STEPS_V13, 16: STEPS_V13, 17: STEPS_V13, 18: STEPS_V13,
                 19: STEPS_V19, 20: STEPS_V20, 21: STEPS_V20, 22: STEPS_V20, 23: STEPS_V20,
                 24: STEPS_V20, 25: STEPS_V20, 26: STEPS_V20, 27: STEPS_V20, 28: STEPS_V20, 29: STEPS_V20,
                 30: STEPS_V30, 31: STEPS_V31, 32: STEPS_V31}
SAMPLE = ("t", "cpu_mc", "gpu_mc")


def _consistent(report, last):
    """A terminal result cannot claim work beyond its last progress marker."""
    a, b = report["clips"]
    status = report["status"]
    if b["stage"] == "ok":
        return last == "done" and status in {"ok", "timeout"}
    if a["stage"] == "skipped":
        if last == "sample":
            return status in HALT | {"library"} and report["stage"] == "idle"
        if last == "allocate":
            return status in HALT | {"alloc"} and report["stage"] == "idle"
        return last in STEPS[4:9] and status in HALT | {"metal"} and report["stage"] != "idle"
    if b["stage"] != "skipped":
        movie, row = "hevc", b
    else:
        movie, row = "h264", a
    frames = row["frames"]
    if not frames:
        return last == movie
    pick = max(n for n in PICKS if frames > n)
    if movie == "h264" and pick == 0:
        if frames == 1 and not row["draws"][0]["checked"]:
            return last == "h264-0" or (last in STEPS[11:16] and status in HALT | {"metal"})
        return last == "readback"
    return last == f"{movie}-{pick}"


def _deferred_decode(report, last):
    a, b = report["clips"]
    status = report["status"]
    full = report["version"] >= 5
    if report["stage"] != "idle":
        return False
    if full:
        if any(c["checked"] or c["draw_us"] or (c["failed_frame"] >= 0 and c["packed"] == 30)
               for c in (a, b)):
            return False
    elif any(d["checked"] for c in (a, b) for d in c["draws"]):
        return False
    if last in {"sample", "allocate"}:
        return (a["stage"] == b["stage"] == "skipped" and
                status in HALT | ({"library"} if last == "sample" else {"alloc"}))
    if last == "closed":
        return a["stage"] == b["stage"] == "prepared" and status in HALT | {"alloc"}
    if last.startswith("hevc"):
        if a["stage"] != "prepared":
            return False
        row, movie = b, "hevc"
    else:
        if b["stage"] != "skipped":
            return False
        if a["stage"] == "prepared":
            return status in HALT and last == "h264-29"
        row, movie = a, "h264"
    stage, frames = row["stage"], row["frames"]
    if report["version"] == 18 and stage == "demux":
        return status == "decode" and last == movie and not frames
    if (stage not in DECODE | HALT | {"pack", "convert"} or
            status != ("decode" if stage in DECODE else stage)):
        return False
    if report["version"] in PAIRED or report["version"] in SINGLE:
        if not frames:
            return last == movie
        return last == f"{movie}-{max(n for n in PICKS if frames > n)}"
    if not frames:
        if movie == "hevc":
            return last == "hevc"
        if stage in {"alloc", "decoder"}:
            return last == "context"
        if stage in {"open", "packet", "send", "receive"}:
            return last == stage or (last == "receive" and stage != "open")
        if stage in HALT:
            return last in {"open", "receive"}
        return last == ("receive" if stage == "count" else "verify")
    pick = max(n for n in PICKS if frames > n)
    if movie == "h264" and pick == 0:
        if report["version"] >= 4:
            if last == "h264-0":
                return frames == 1 and stage in HALT
            if last == "pack":
                return frames == 1 and stage in HALT | {"convert", "pack"}
            if full and not row["packed"]:
                return False
            if not full and row["draws"][0]["source_crc32"] != EXPECTED[0][0]:
                return False
            if last == "packed":
                return frames == 1 and stage in HALT | {"send", "receive", "packet", "count"}
            if last == "frame2":
                if frames == 1:
                    return stage in {"order", "layout", "crc"}
                return stage in HALT | DECODE | ({"pack", "convert"} if full else set())
            return False
        if frames == 1 and last == "h264-0":
            return stage in HALT | {"convert"}
        return last == "pack" and stage != "convert"
    return last == f"{movie}-{pick}"


def _consistent_v3(report, last):
    a, b = report["clips"]
    status, gpu = report["status"], report["stage"]
    if last == "done":
        return status in {"ok", "timeout"} and gpu == a["stage"] == b["stage"] == "ok"
    steps = _STREAM_STEPS[report["version"]]
    if last in steps[:steps.index("metal")]:
        return _deferred_decode(report, last)
    if last in {"metal", "device", "library", "pipeline", "target"}:
        return (a["stage"] == b["stage"] == "prepared" and status in HALT | {"metal"} and gpu != "idle")
    if report["version"] >= 5:
        # Markers are sparse even though all consecutive frames are checked.
        active = b if a["stage"] == "ok" else a
        if (status not in HALT | {"metal", "readback", "unpack"} or gpu == "idle"
                or status in {"unpack", "readback"} and gpu != "ok"
                or active["failed_frame"] != active["drawn"] or active["packed"] != 30
                or active["stage"] != status or active is a and b["stage"] != "prepared"):
            return False
        j = active["drawn"]
        if report["version"] in SINGLE:
            # The marker precedes the indexed frame. At 25 only 25..28
            # can fail here, since frame 29 has its own marker.
            return last == f"notify{active['codec']}-{max(n for n in SINGLE_PICKS if n <= j)}"
        if active is a and j < 15:
            if j or status == "readback":
                return last == "readback"
            if status == "unpack":
                return last == "rgba264-0"
            return last in {"rgba264-0", "upload", "draw", "commit", "status", "readback"}
        return last == f"rgba{active['codec']}-{max(n for n in PICKS if n <= j)}"
    # Once the first restoration starts, all six sources must already exist.
    labels = [f"rgba{codec}-{frame}" for codec in (264, 265) for frame in PICKS]
    active = labels.index(last) if last in labels else 0
    if (status not in HALT | {"metal", "readback", "unpack"} or gpu == "idle"
            or status in {"unpack", "readback"} and gpu != "ok"
            or status == "unpack" and last not in labels
            or status == "readback" and not active and last != "readback"
            or [a["stage"], b["stage"]] != ([status, "prepared"] if active < 3 else ["ok", status])):
        return False
    for i, d in enumerate(a["draws"]+b["draws"]):
        mismatch = i == active and status == "readback"
        if (d["source_crc32"] != EXPECTED[i//3][i%3] or bool(d["mismatches"]) != mismatch or
                bool(d["checked"]) != (i < active or mismatch)):
            return False
    return True


def _consistent_pair(report, last):
    status, gpu = report["status"], report["stage"]
    steps, names = {7: (PAIR_STEPS, ("copy", "direct")),
                    8: (POLL_STEPS, ("fixed", "adaptive")),
                    9: (NOTIFY_STEPS, ("adaptive", "notify")),
                    10: (NOTIFY_STEPS, ("adaptive", "notify")),
                    11: (NOTIFY_STEPS, ("adaptive", "notify")),
                    12: (NOTIFY_STEPS, ("adaptive", "notify")),
                    14: (NOTIFY_STEPS, ("adaptive", "notify"))}[report["version"]]
    rows = {f"{name}{row['codec']}": row for name, group in zip(names, ("baseline", "clips"))
            for row in report[group]}
    if last == "done":
        return status in {"ok", "timeout"} and gpu == "ok" and all(r["stage"] == "ok" for r in rows.values())
    if last not in steps:
        # Before the first drawing block both groups describe the same decode.
        # The v9 group-specific clocks have already been validated as zero.
        def shared(group, extra):
            return [{k: v for k, v in r.items() if k not in extra} for r in report[group]]
        return (shared("baseline", SLEEP_FIELDS) == shared("clips", NOTIFY_FIELDS + SLEEP_FIELDS)
                and _consistent_v3(report, last))
    if (status not in HALT | {"unpack", "metal", "readback"} or gpu == "idle"
            or status in {"unpack", "readback"} and gpu != "ok"):
        return False
    # The inactive rows must describe exactly the blocks completed before the stop.
    active, first = last.split("-")
    prior = steps[:steps.index(last)]
    for name, row in rows.items():
        if row["packed"] != 30:
            return False
        if name == active:
            if (row["stage"] != status or row["failed_frame"] != row["drawn"] or
                    not int(first) <= row["drawn"] < int(first)+15):
                return False
        else:
            count = sum(s.startswith(name+"-") for s in prior)
            if row["stage"] != ("prepared", "partial", "ok")[count] or row["drawn"] != count*15:
                return False
    return True


def _parse_stream(data, *, host=False, memory=None):
    if (type(data) is not bytes or not data.endswith(b"\n") or len(data) > 4096 or
            any(b != 10 and not 32 <= b <= 126 for b in data)):
        raise ValueError("Expected complete bounded frame lines")
    lines = data.splitlines(keepends=True)
    if len(lines) > len(STEPS_V4)+1:
        raise ValueError("Too many frame steps")
    platform = "macos" if host else "ipados"
    sample = (0, 0, 0)
    eligible = host
    last, elapsed = None, 0
    markers = {}
    for i, line in enumerate(lines):
        try:
            item = json.loads(line, object_pairs_hook=_unique)
        except RecursionError as exc:
            raise ValueError("Nested frame input") from exc
        if type(item) is not dict:
            raise ValueError("Malformed frame step")
        if i == 0:
            version = item.get("v")
            if type(version) is not int or version not in _STREAM_STEPS:
                raise ValueError("Unknown frame stream")
            steps = _STREAM_STEPS[version]
            consistent = (_consistent_paced if version in PACED else _consistent_pair if version in PAIRED
                          else _consistent if version == 2 else _consistent_v3)
        if "version" in item:
            result = _validate(line, host=host, version=version)
            if (i != len(lines)-1 or i < 3 or sample != tuple(result[k] for k in SAMPLE)
                    or not consistent(result, last)
                    or version in PACED and not _pace_clock(result, markers)):
                raise ValueError("Frame progress contradicts result")
            return result
        if version in (31, 32) and i >= 3:
            values = item.get("s")
            if (i >= len(steps) or set(item) != {"v", "s"} or type(values) is not list or
                    len(values) != 3 or type(values[0]) is not int or values[0] != i):
                raise ValueError("Invalid first-image progress ordinal")
            item = {"v": item["v"], "step": steps[i], "us": values[1], "kb": values[2]}
        keys = {"v", "step", "us"}
        if version >= 4:
            keys.add("kb")
            if type(item.get("kb")) is not int or not 0 <= item["kb"] < 2**32:
                raise ValueError("Invalid process footprint")
        if i == 0:
            keys.add("p")
            if item.get("p") != platform:
                raise ValueError("Unexpected frame platform")
        if i == 2:
            keys.update(SAMPLE)
            sample = tuple(item.get(k) for k in SAMPLE)
            t, cpu, gpu = sample
            if any(type(n) is not int for n in sample):
                raise ValueError("Malformed frame sample")
            eligible = host or t in (45, 50, 55) and 0 < cpu < 80000 and 0 < gpu < 80000
            hot = t == 55 and 0 <= cpu <= 150000 and -40000 <= gpu <= 150000
            if any(sample) and (host or not (eligible or hot)):
                raise ValueError("Unsafe frame progress")
        elif i > 2 and not eligible:
            raise ValueError("Frame work after rejected sample")
        if (i >= len(steps) or set(item) != keys or item["step"] != steps[i]
                or type(item["v"]) is not int or item["v"] != version or type(item["us"]) is not int
                or not elapsed <= item["us"] < (8000000 if host else 38000000)):
            raise ValueError("Invalid frame progress")
        last, elapsed = item["step"], item["us"]
        if version in PACED:
            markers[last] = elapsed
        if memory is not None and version >= 4:
            memory[last] = item["kb"]
    return dict(platform=platform, version=version, status="interrupted", ok=False,
                t=sample[0], cpu_mc=sample[1], gpu_mc=sample[2], stage=last, elapsed_us=elapsed)


def parse_frame_stream(data):
    """Only a complete report can pass. A complete prefix is diagnostic."""
    return _parse_stream(data)


def parse_frame_memory(data):
    """Validate the stream and extract stage footprints in KiB. Zero is unavailable."""
    samples = {}
    _parse_stream(data, memory=samples)
    return samples
