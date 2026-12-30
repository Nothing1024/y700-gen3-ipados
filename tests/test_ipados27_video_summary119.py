# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure Python synthetic VideoMenu119 replay. No UI, clipboard or media."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27/video_summary119.py"
API = runpy.run_path(str(TOOL))
summary, main = API["summarize"], API["main"]


def line(slot, order, attempts, status, answer, values):
    fields = [119, slot, order, attempts, status, answer, *values] + [None]*(18-len(values))
    return ",".join("" if n is None else str(n) for n in fields)


# Same eight writer shapes as the host ledger replay, with timing and CRC values for the real media contract.
A = [0, 2, 1] + [None]*8 + [1, 1, 1, 2, 51, 60, 250083]
B = [0, 2, 1, 0, 0, 0, 1, 1, 2, 0, 1, 1, 1, 1, 4, 51, 60, 250083]
HD = [0, 1, 30, 1, 30, 0xC23D2372, 30, 0, 30, 0, 30, 0, 11, 22, 33, 116251, 1, 1]
PART = [0, 1, 30, 1, 30, 0x77217939, 30, 0, 0, 30, 0, 30, 11, 22, 33, 92580, 1, 0]
PLAY = [30, 30, 30, 125000, 62500, 2]
LEDGER = "\n".join((line(1, 41, 1, 2, 4, A), line(2, 42, 1, 1, 0, B), line(3, 40, 1, 1, 0, HD),
                    line(4, 43, 1, 2, 0, PART), line(5, 44, 1, 3, 0, [-12911, 0, 0]),
                    line(6, 46, 2, 0, 0, []), line(7, 47, 1, 1, 3, PLAY),
                    line(8, 48, 1, 0, 2, [2, 1, 1, 125000]))) + "\n"


def change(values, i, n):
    a = values.copy()
    a[i] = n
    return a


class Summary119(unittest.TestCase):
    def reject(self, data):
        with self.assertRaises(ValueError):
            summary(data)

    def test_eight_writers(self):
        s = summary(LEDGER)
        self.assertEqual(s, summary(LEDGER.rstrip().encode("ascii")))
        self.assertEqual(s, summary(LEDGER.replace("\n", "\r\n")))
        for word in ("A 直接送层 · 启动次序 41", "B 先解码 · 启动次序 42", "证据不完整 · 目视 未确认",
                     "回读 返回空", "解码器报告 硬件", "采信回读 250083", "逐帧像素与严格时序通过", "0xC23D2372",
                     "DTS 0/30", "DTS 或时长缺测", "创建缩略图 否", "读取错误码 -12911", "可读图 0/4",
                     "累计 CRC32 缺测", "第 2 次", "没有采信的分项数值", "软件核验与交接完成 · 目视 卡顿或无图",
                     "≥50 ms 次数 2", "目视 只见静图", "不能证明屏幕可见", "不能换算成实际丢帧数"):
            self.assertIn(word, s)
        self.assertEqual(s.count("技术记录 "), 8)
        self.assertNotIn("总体通过", s)

    def test_header_grammar_and_sequence(self):
        row = line(3, 9, 2, 0, 0, [])
        for bad in ("", "\n", row+"\n\n", row+",", row[:-1], row+"\r", " "*4097, b"\xff",
                    "119", row+"\n"+row, row+"\n"+line(1, 10, 1, 0, 0, []), row+"\n"+line(4, 9, 1, 0, 0, []),
                    line(1, 1, 1, 0, 0, [])+"\n"+line(3, 2, 2, 0, 0, []), LEDGER+row):
            self.reject(bad)
        for t in ("", "119 ", "１１９", "0119", "+119", "1e2", "118", "119\x00", '"119"', "119\t"):
            self.reject(t+row[3:])
        for i, n in ((1, 9), (1, 0), (2, 0), (2, 2**64), (3, 0), (3, 10), (4, -1), (4, 4),
                     (5, 5), (5, 1), (5, "-0"), (5, "1"*3000), (6, -(2**63)), (6, 2**63)):
            self.reject(",".join(change(row.split(","), i, str(n))))
        self.assertIn(str(2**64-1), summary(line(4, 2**64-1, 2**64-1, 0, 0, [])))
        self.reject(line(8, 2, 2, 0, 0, []))
        self.reject(line(1, 9, 1, 1, 0, []))

    def test_delivery_interruption_no_simultaneous_inference(self):
        for value, label in ((0, "未知"), (1, "软件"), (2, "硬件")):
            text = summary(line(2, 2, 1, 1, 3, change(B, 8, value)))
            self.assertIn("回读像素通过 · 目视 未见目标", text)
            self.assertIn("解码器报告 "+label, text)
        text = summary(line(1, 1, 1, 2, 1, A[:14]+[0, 0]))
        self.assertIn("首次同时观察到渲染和就绪 缺测", text)
        self.assertIn("入层返回 0", text)
        self.assertIn("回读 未申请", text)
        text = summary(line(1, 1, 1, 0, 0, A[:11]+[2, None, None, 0]))
        self.assertIn("已派发，返回未确认", text)
        self.assertNotIn("正在调用", text)
        self.assertIn("回读 未采信", summary(line(1, 1, 1, 0, 0, A[:14]+[1, 51, 60])))
        self.assertIn("有图但未核准", summary(line(1, 1, 1, 3, 2, change(A, 14, 3))))
        failed = [0, 0, 0, -12911, -12911, None, 0, 0, 0, -1, None, 0, None, None, 0]
        self.assertIn("VT 错误码 -12911", summary(line(2, 2, 1, 3, 0, failed)))
        for i, bad in ((2, 0), (6, 2), (7, 0), (8, 3), (10, 0), (11, 2), (12, 0), (13, None),
                       (14, 3), (15, 4500000), (16, 42), (17, 55), (17, 1500052)):
            self.reject(line(2, 1, 1, 1, 0, change(B, i, bad)))
        self.reject(line(1, 1, 1, 1, 2, B))
        self.reject(line(1, 1, 1, 0, 3, A[:14]+[1, 51, 60]))

    def test_reader_inputs_match_fixed_table_and_empty_pixels(self):
        header = (TOOL.parent / "HDMedia82.h").read_text()
        for i, (size, crc) in enumerate(API["READER_INPUTS"]):
            self.assertRegex(header, rf", {size}, [^\n]+0x{crc:08x}u, HDMedia82CRC{i}\}}")
        for bad in (0, 131073, 92580):
            self.reject(line(3, 1, 1, 1, 0, change(HD, 15, bad)))
        for crc in (0, 2**32-1, HD[5] ^ 1):
            self.reject(line(3, 1, 1, 1, 0, change(HD, 5, crc)))
            failed = change(change(HD, 5, crc), 17, None)
            self.assertIn(f"0x{crc:08X}", summary(line(3, 1, 1, 3, 0, failed)))
        empty = [0, 1, 0, 30, 0, None, 0, 0, 0, 0, 0, 0, 1, None, 52, 116251, 1, None]
        text = summary(line(3, 1, 1, 3, 0, empty))
        for word in ("空标记 30", "可读图 0/30", "逐帧 CRC 命中 缺测", "PTS 缺测", "DTS 缺测", "时长 缺测"):
            self.assertIn(word, text)
        self.assertNotIn("0/0/0", text)

    def test_first_frame_observation_boundaries(self):
        self.reject(line(1, 1, 1, 2, 3, change(A, 1, 9)))
        self.assertIn("空标记 8", summary(line(1, 1, 1, 2, 3, change(A, 1, 8))))
        for value in (0, -12911):
            unknown = change(change(B, 8, 0), 9, value)
            self.assertIn("解码器报告 未知", summary(line(2, 1, 1, 1, 1, unknown)))
            self.reject(line(2, 1, 1, 1, 1, change(unknown, 9, None)))
        for delta in (1, 249999):
            self.reject(line(2, 1, 1, 1, 3, change(B, 17, B[16]+delta)))
        for ready in (51, 1250051):
            self.assertIn("回读像素通过", summary(line(2, 1, 1, 1, 3, B[:16]+[ready, ready+250000])))
        self.reject(line(1, 1, 1, 0, 0, A[:14]+[1, 51, 1250052]))

    def test_details_require_their_original_observations(self):
        empty = [0, 1, 0, 30, 0, None, 0, 0, 0, 0, 0, 0, 1, None, 52, 116251, 1, None]
        self.reject(line(3, 1, 1, 3, 0, change(empty, 13, 22)))
        no_track = [-80, 0, 0, 0, 0, None, 0, 0, 0, 0, 0, 0, None, None, None, 0, 0, None]
        self.assertIn("读取错误码 -80", summary(line(3, 1, 1, 3, 0, no_track)))
        for column in (3, 12, 13, 14):
            self.reject(line(3, 1, 1, 3, 0, change(no_track, column, 1)))
        failed = [0, 1, 0, -12911, 0, -12911, 1, 0, 2, 0, None, 0, None, None, 0]
        self.assertIn("回调码 -12911", summary(line(2, 1, 1, 3, 0, failed)))
        for i, value in ((6, 0), (10, 1), (10, 0)):
            self.reject(line(2, 1, 1, 3, 0, change(failed, i, value)))
        # Valid pixels with a later packaging failure do not imply preparation succeeded.
        late = B[:11] + [0, None, None, 0]
        late[2] = 0
        self.assertIn("VT 像素匹配 是", summary(line(2, 1, 1, 3, 0, late)))

    def test_preview_last_ack_and_long_gaps_share_deadline(self):
        self.reject(line(7, 1, 1, 1, 1, [30, 30, 30, 5990000, 1000, 0]))
        for ack, last, end in ((29, 5999999, 0), (30, 5966666, 1)):
            values = [30, 30, ack, last-120000, 70000, 2]
            self.assertIn(f"交接确认 {ack}/30", summary(line(7, 1, 1, end, 0, values)))
            self.reject(line(7, 1, 1, end, 0, change(values, 3, values[3]+1)))
            self.reject(line(7, 1, 1, end, 0, change(values, 5, 3)))

    def test_reader_clocks_crc_and_thumbnail(self):
        valid = [0, 1, 4, 0, 4, 0x8BF3E6DC, 4, 0, 4, 0, 4, 0, None, None, None, 37728, 1, 0]
        text = summary(line(6, 1, 1, 1, 0, valid))
        for hint in ("可读图 4/4", "0x8BF3E6DC", "准备 缺测", "创建缩略图 否"):
            self.assertIn(hint, text)
        failed = change(change(HD, 17, None), 6, 27)
        self.assertIn("PTS 27/0/3", summary(line(3, 1, 1, 3, 0, failed)))
        self.reject(line(3, 1, 1, 1, 1, HD))
        self.reject(line(3, 1, 1, 2, 0, HD))
        self.reject(line(4, 1, 1, 1, 0, PART))
        self.reject(line(6, 1, 1, 1, 0, HD))
        for i, n in ((0, -1), (1, 0), (2, 31), (3, 39), (4, 29), (5, None), (5, 2**32),
                     (7, 1), (9, -1), (10, 29), (11, 1), (12, 0), (13, 34), (14, 6000000),
                     (15, 0), (16, 0), (17, None)):
            self.reject(line(3, 1, 1, 1, 0, change(HD, i, n)))

    def test_preview_hold_and_visual_are_independent(self):
        late = change(PLAY, 2, 29)
        self.assertIn("交接确认 29/30", summary(line(7, 7, 1, 3, 2, late)))
        self.assertIn("技术记录 未通过 · 目视 全段连续", summary(line(7, 7, 1, 3, 1, PLAY)))
        self.assertIn("目视 未见画面", summary(line(8, 8, 1, 0, 3, [1, 1, 1, 0])))
        self.assertIn("目视 未记录", summary(line(7, 1, 1, 0, 0, [0, 0, 0])))
        self.assertIn("5999999 µs", summary(line(7, 1, 1, 0, 0, [1, 1, 1, 5999999])))
        self.reject(line(7, 1, 1, 0, 0, [1, 1, 1, 6000000]))
        self.reject(line(7, 1, 1, 1, 0, [30, 30, 30, 5900000, 100000, 1]))
        for end, answer, values in ((3, 1, late), (1, 0, late), (2, 0, PLAY), (1, 0, PLAY+[0]),
                                    (0, 1, [1, 1, 1, 20]), (0, 2, [0, 0, 0]), (3, 0, [1, 2, 2, 1, 1, 0])):
            self.reject(line(7, 1, 1, end, answer, values))
        for i, bad in ((0, 31), (1, 31), (2, 28), (3, -1), (4, 49999), (5, 0), (5, 30)):
            self.reject(line(8, 1, 1, 1, 0, change(PLAY, i, bad)))

    def test_cli_explicit_file_only_no_partial_output(self):
        def invoke(*args):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(list(args))
            return code, out.getvalue(), err.getvalue()
        self.assertEqual(invoke("--help")[0], 0)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            p = root/"fixture"
            p.write_bytes(LEDGER.encode())
            self.assertEqual(invoke(str(p)), (0, summary(LEDGER)+"\n", ""))
            link = root/"link"
            link.symlink_to(p)
            fifo = root/"fifo"
            os.mkfifo(fifo)
            for args in ((), ("-",), ("bad-value", "-"), ("//bad-value",), ("https://bad-value",),
                         (str(root/"bad-value"),), (str(root),), (str(link),), (str(fifo),)):
                code, out, err = invoke(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("bad-value", err)
            for content in (b"", b"0"*4097, LEDGER.splitlines()[0].encode()+b"\ninvalid-line",
                            b"\xffinvalid-line", b"119,\x1binvalid-line,\x00"):
                p.write_bytes(content)
                code, out, err = invoke(str(p))
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("invalid-line", err)


if __name__ == "__main__":
    unittest.main()
