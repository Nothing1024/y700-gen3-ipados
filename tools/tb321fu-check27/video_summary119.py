#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Read one manually saved Check27Video v119 numeric summary. No clipboard or discovery."""
import os
import stat
import sys


LIMIT = 4096
U32 = 2**32 - 1
# Fixed reader input lengths and expected final NV12 CRCs from HDMedia82.h.
# The aggregate must agree on a positive result. There are no raw pixels here.
READER_INPUTS = ((116251, 0xC23D2372), (92580, 0x77217939),
                 (29650, 0xD978FAA9), (37728, 0x8BF3E6DC))
NAMES = ("HEVC 首帧 A 直接送层", "HEVC 首帧 B 先解码", "系统读取 1080p H.264", "系统读取 1080p HEVC",
         "系统读取 4K H.264", "系统读取 4K HEVC", "软件预览 H.264", "软件预览 HEVC")
HELP = """用法  python3 -B video_summary119.py 本地文件
只读取手动保存的 119 版纯数值摘要，最多 8 行，每行 24 列，保留尾部逗号。
仅使用普通本地文件，最多 4096 字节。请勿使用网络路径、链接或管道。"""


def require(ok):
    if not ok:
        raise ValueError("数值或状态不一致")


def bounded(n, high=U32, low=0):
    return n is not None and low <= n <= high


def delivery(slot, end, answer, v):
    (error, markers, prepared, vt, submit, callback, calls, images, hw, query, matched,
     enqueue, rendering, ready, read, sent_us, both_us, copy_us) = v
    require(markers is None or bounded(markers, 8))
    require(all(x in (None, 0, 1) for x in (prepared, matched, rendering, ready)))
    require(bounded(enqueue, 2) and bounded(read, 4))
    if slot == 1 or prepared is None:
        require(all(x is None for x in v[3:11]))
    else:
        require(hw in (None, 0, 1, 2))
        if hw is None:
            require(all(x is None for x in v[3:11]))
        elif hw:
            require(query == 0)
        require(all(x is None or bounded(x, 2**31-1, -2**31) for x in (submit, callback, query)))
        require(all(x is None or bounded(x) for x in (calls, images)))
        require(images is None or calls is not None and images <= calls)
        if callback is not None:
            require(calls is not None and calls > 0)
        if matched is not None:
            require(submit == callback == 0 and calls == images == 1)
        if prepared:
            require(query is not None)
            require(vt == submit == callback == 0 and calls == images == matched == 1 and hw is not None)
    if prepared is None:
        require(error is None and markers is None)
    if prepared or hw is not None:
        require(error == 0 and markers is not None)
    if not prepared:
        require(enqueue == 0)
    require((rendering is None) == (ready is None))
    if sent_us is None:
        # The call may have returned too late to open an observation window.
        require(rendering is None and both_us is None and read == 0 and not answer)
        require(end == (3 if prepared == 0 else 0))
    else:
        require(enqueue == 1 and bounded(sent_us, 4499999))
        if both_us is not None:
            require(rendering == ready == 1 and bounded(both_us, sent_us+1500000, sent_us))
        # D97Step samples a half-open interval and needs >=250 ms of stability.
        # Subtracting separately truncated tap times can reach the upper edge.
        if read:
            require(both_us is not None and both_us <= sent_us+1250000)
        if end == 0:
            require(read <= 1 and not answer)
        else:
            require(end == (1 if read == 4 else 3 if read == 3 else 2))
    require((copy_us is not None) == (read >= 2))
    if copy_us is not None:
        require(bounded(copy_us, sent_us+1500000, both_us+250000))


def reader(slot, end, answer, v):
    target = 30 if slot < 5 else 4
    (error, eof, n, markers, hits, crc, pts, no_pts, dts, no_dts, duration, no_duration,
     setup, first, last, size, tracks, still) = v
    require(end and not answer and eof in (0, 1) and bounded(n, target))
    # A failed read with no image can carry only the error, EOF and count.
    sparse = end == 3 and not n
    for x, high in ((markers, target+8), (hits, n), (size, U32), (tracks, 1)):
        require(bounded(x, high) or sparse and x is None)
    require(bounded(crc) if n else crc is None)
    expected_size, expected_crc = READER_INPUTS[slot-3]
    require(not size or size == expected_size)
    require(not tracks or size)
    require(not (n or eof or markers or setup or first or last) or tracks == 1)
    require(n or first is None)
    for a, b in ((pts, no_pts), (dts, no_dts), (duration, no_duration)):
        require(sparse and a is b is None or bounded(a, n) and bounded(b, n-a))
    require(all(x is None or bounded(x, 6000000, 1) for x in (setup, first, last)))
    if end == 3:
        require(still is None)
        return
    require(crc == expected_crc and size == expected_size)
    require(error == 0 and eof and n == hits == pts == target and markers is not None)
    require(dts + no_dts == duration + no_duration == n and bool(no_dts or no_duration) == (end == 2))
    require(still in (0, 1))
    # The writer omits zero-valued reader times. Never print them as observations.
    require((first or 0) <= (last or 0) and (setup or 0)+(last or 0) <= 6000000)


def preview(end, answer, v):
    received, assigned, confirmed, first, longest, gaps = v[:6]
    require(end != 2 and all(x is None for x in v[6:]))
    require(all(bounded(x, 30) for x in v[:3]))
    require(assigned <= received <= assigned+1)
    require(confirmed == assigned or (assigned == 30 and confirmed == 29))
    require(not answer or assigned)
    if answer == 1 or end == 1:
        require(confirmed == 30)
    # within108 checks assignedAt before recording it, even on a later stop.
    # The fields do not time the stop or the worker's eventual return.
    require(bounded(first, 5999999) if assigned else first is None)
    if assigned < 2:
        require(longest is gaps is None)
    else:
        require(bounded(longest, 5999999-first) and bounded(gaps, assigned-1))
        require(bool(gaps) == (longest >= 50000))
        # Each additional long gap costs >=50 ms. The last ACK also requires
        # a full 1/30 s hold before the six-second foreground deadline.
        earliest_last = first + longest + max(0, gaps-1)*50000
        require(earliest_last <= (5966666 if confirmed == 30 else 5999999))


def integer(token):
    if not token:
        return None
    digits = token[1:] if token.startswith("-") else token
    require(1 <= len(digits) <= 20 and digits.isascii() and digits.isdecimal())
    value = int(token)
    require(str(value) == token)
    return value


def parse_summary(data):
    """Validate every field before allowing any output. Values119 emits rows in slot order."""
    require(type(data) in (bytes, str) and 0 < len(data) <= LIMIT)
    if type(data) is bytes:
        require(data.isascii())
        data = data.decode("ascii")
    lines = data.replace("\r\n", "\n").removesuffix("\n").split("\n")
    require(1 <= len(lines) <= 8)
    rows = []
    for i, line in enumerate(lines, 1):
        try:
            require(line.count(",") == 23)
            version, slot, order, attempts, end, answer, *v = map(integer, line.split(","))
            require(version == 119 and bounded(slot, 8, 1) and (not rows or slot > rows[-1][0]))
            require(bounded(order, 2**64-1, 1) and bounded(attempts, order, 1))
            require(3 <= slot <= 6 or attempts == 1)
            require(bounded(end, 3) and bounded(answer, 4))
            require(all(x is None or -2**63 < x < 2**63 for x in v))
            if all(x is None for x in v):
                require(end == answer == 0)
            elif slot <= 2:
                delivery(slot, end, answer, v)
            elif slot <= 6:
                reader(slot, end, answer, v)
            else:
                preview(end, answer, v)
            rows.append((slot, order, attempts, end, answer, v))
        except ValueError:
            raise ValueError(f"第 {i} 行的列、数值或状态不符") from None
    # A clear resets attempts but preserves the process-wide sequence.
    previous = total = 0
    for _, order, attempts, *_ in sorted(rows, key=lambda row: row[1]):
        total += attempts
        require(order > previous and order >= total)
        previous = order
    return rows


def num(x, unit=""):
    return "缺测" if x is None else str(x)+unit


def flag(x):
    return "缺测" if x is None else ("否", "是")[x]


def describe(slot, order, attempts, end, answer, v):
    checked = "回读像素通过" if slot <= 2 else "逐帧像素与严格时序通过" if slot <= 6 else "软件核验与交接完成"
    partial = "证据不完整" if slot <= 2 else "像素与 PTS 符合，DTS 或时长缺测"
    status = ("中断或未采信", checked, partial, "未通过")[end]
    title = f"{slot} · {NAMES[slot-1]} · 启动次序 {order} · 第 {attempts} 次\n  技术记录 {status}"
    if slot <= 2 or slot >= 7:
        choices = (("未记录", "看见目标", "色偏或裁切", "未见目标", "未确认") if slot <= 2 else
                   ("未记录", "全段连续", "只见静图", "未见画面", "无法确认") if v[1] == 1 else
                   ("未记录", "全段连续", "片段变化", "卡顿或无图", "无法确认"))
        title += " · 目视 " + choices[answer]
    if all(x is None for x in v):
        return title + "\n  没有采信的分项数值"
    lines = [title]
    if slot <= 2:
        enqueue = ("未确认调用", "已调用返回", "已派发，返回未确认")[v[11]]
        read = ("未申请", "未采信", "返回空", "有图但未核准", "像素核准")[v[14]]
        lines.append(f"  读包错误码 {num(v[0])} · 空标记 {num(v[1])} · 准备成功 {flag(v[2])}")
        if slot == 2:
            hw = ("未知", "软件", "硬件")[v[8]] if v[8] is not None else "缺测"
            lines += [f"  VT 错误码 {num(v[3])} · 提交码 {num(v[4])} · 回调码 {num(v[5])} · 回调 {num(v[6])} · 图像 {num(v[7])}",
                      f"  解码器报告 {hw} · 属性查询码 {num(v[9])} · VT 像素匹配 {flag(v[10])}"]
        lines += [f"  入层 {enqueue} · 曾见渲染 {flag(v[12])} · 曾就绪 {flag(v[13])} · 回读 {read}",
                  f"  点按起算（µs） 入层返回 {num(v[15])} · 首次同时观察到渲染和就绪 {num(v[16])} · 采信回读 {num(v[17])}"]
    elif slot <= 6:
        target = 30 if slot < 5 else 4
        crc = "缺测" if v[5] is None else f"0x{v[5]:08X}"

        def counts(i):
            hit, absent = v[i:i+2]
            if hit is None or not v[2]:
                return "缺测"
            return f"{hit}/{absent}/{v[2]-hit-absent}"

        lines += [f"  读取错误码 {num(v[0])} · 读到结尾 {flag(v[1])} · 可读图 {v[2]}/{target} · 空标记 {num(v[3])}",
                  f"  逐帧 CRC 命中 {num(v[4] if v[2] else None)} · 累计 CRC32 {crc} · 文件核对 {num(v[15], ' B')} · 单视频无音轨 {flag(v[16])}",
                  f"  匹配/缺测/不符  PTS {counts(6)} · DTS {counts(8)} · 时长 {counts(10)}",
                  f"  时间（µs） 准备 {num(v[12])} · 读取启动至首图 {num(v[13])} · 至读取终点 {num(v[14])} · 创建缩略图 {flag(v[17])}"]
    else:
        lines += [f"  接收 {v[0]}/30 · 赋图 {v[1]}/30 · 交接确认 {v[2]}/30",
                  f"  点按至首次赋图 {num(v[3], ' µs')} · 最长赋图间隔 {num(v[4], ' µs')} · ≥50 ms 次数 {num(v[5])}"]
    return "\n".join(lines)


def summarize(data):
    rows = parse_summary(data)
    return "\n\n".join(["前台视频自检 · 119 · 仅列所给项目的最近一次",
                        *(describe(*row) for row in rows),
                        "技术记录沿用应用摘要，未重验媒体。渲染状态、就绪、回读、缩略图和交接确认均不能证明屏幕可见。\n"
                        "时间区间可能重叠，不能相加。赋图间隔不能换算成实际丢帧数。空栏为缺测。"])


def read_local(path):
    require(os.name == "posix" and path and not path.startswith(("-", "//")) and "://" not in path and "\\" not in path)
    before = os.lstat(path)
    require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= LIMIT)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        current = os.fstat(fd)
        require(stat.S_ISREG(current.st_mode) and os.path.samestat(before, current))
        data = os.read(fd, LIMIT+1)
        require(len(data) == current.st_size == before.st_size)
        return data
    finally:
        os.close(fd)


def main(args):
    if args in (["-h"], ["--help"]):
        print(HELP)
        return 0
    if len(args) != 1:
        print(HELP, file=sys.stderr)
        return 2
    try:
        data = read_local(args[0])
    except (OSError, ValueError):
        print("无法读取。请指定一个普通本地小文件。", file=sys.stderr)
        return 2
    try:
        text = summarize(data)
    except ValueError as exc:
        print(f"摘要无效。{exc}。", file=sys.stderr)
        return 2
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
