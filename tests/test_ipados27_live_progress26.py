# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reassemble frame progress locally without influencing the final receipt."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import tb321fu_ipados27_live as live

CASE = runpy.run_path(str(Path(__file__).with_name('test_ipados27_frame_single720_26.py')))
OPTIONS = dict(seconds=95, frame=True, frame_progress=True, frame_single=True)


class LiveProgress(unittest.TestCase):
    def test_chunks_preserve_authoritative_bytes(self):
        first = CASE['prefix']('qualify')
        full = CASE['prefix']()+CASE['line'](CASE['report']())
        progress = live.FrameProgress(OPTIONS)
        output = StringIO()
        def chunks(*_):
            for part in (first[:-2], first[-2:], full[len(first):len(first)+9],
                         full[len(first)+9:-5], full[-5:], b''):
                progress.flush()
                yield part
        stream = Mock()
        stream.recv.side_effect = chunks()
        receipt = {}
        with redirect_stdout(output):
            actual = live.read_probe(stream, 'frame', receipt, progress)
            progress.flush()
            progress.flush()
        self.assertEqual(receipt['end'], 'eof')
        self.assertEqual(actual, full)
        self.assertTrue(live.parse_probe('frame', actual, OPTIONS)['ok'])
        self.assertEqual([line.split()[3] for line in output.getvalue().splitlines()], list(CASE['STEPS']))
        self.assertNotIn('ok', output.getvalue())
        self.assertNotIn('readback_crc32',output.getvalue())

    def test_output_before_eof(self):
        progress = live.FrameProgress(OPTIONS)
        raw = CASE['prefix']('target')
        output = StringIO()
        def chunks(*_):
            yield raw
            progress.flush()
            self.assertIn('v13 target ', output.getvalue())
            yield b'{"half"'
            raise ConnectionResetError()
        stream, receipt = Mock(), {}
        stream.recv.side_effect = chunks()
        with redirect_stdout(output):
            self.assertEqual(live.read_probe(stream, 'frame', receipt, progress), raw)
        self.assertEqual(receipt['end'], 'reset')
        self.assertEqual(CASE['PARSE'](raw)['status'],'interrupted')

    def test_malformed_data_and_other_versions_are_not_echoed(self):
        for raw in (b'not-json\n', CASE['prefix']('main',host=True), CASE['prefix']('main').replace(b'13',b'12',1),
                    CASE['prefix']('main').replace(b'main', b'private-contents')):
            progress = live.FrameProgress(OPTIONS)
            stream = Mock()
            stream.recv.side_effect = [raw, b'']
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(live.read_probe(stream, 'frame', {}, progress),raw)
                progress.flush()
            self.assertEqual(output.getvalue(),'')
            with self.assertRaises(ValueError):
                live.check_probe_mode('frame',live.parse_probe('frame',raw,OPTIONS),OPTIONS)

    def test_no_extra_read_or_unbounded_copy(self):
        progress = live.FrameProgress(OPTIONS)
        stream = Mock()
        stream.recv.side_effect = [b'x'*4096+b'\n']
        with self.assertRaises(ValueError):
            live.read_probe(stream, 'frame', {}, progress)
        self.assertEqual(stream.recv.call_count,1)
        self.assertTrue(progress.queue.empty())
        stream.recv.side_effect = [b'other\n',b'']
        self.assertEqual(live.read_probe(stream, 'gpu', {}, progress), b'other\n')
        self.assertTrue(progress.queue.empty())

    def test_summary_separates_video_workloads(self):
        self.assertEqual(live.probe_receipts(dict(OPTIONS,video=False),None,{}),{'frame':'missing'})
        self.assertEqual(live.probe_receipts(dict(OPTIONS,video=False),None,
                         {'frame':{'status':'interrupted'}}),{'frame':'interrupted'})
        self.assertEqual(live.probe_receipts(dict(OPTIONS,video=False),None,
                         {'frame':{'status':'ok'}}),{'frame':'ok'})
        self.assertEqual(live.probe_receipts(dict(video=True),None,{}),{'video':'missing'})
        self.assertEqual(live.probe_receipts(dict(video=False),None,{}),{})


if __name__ == '__main__':
    unittest.main()
