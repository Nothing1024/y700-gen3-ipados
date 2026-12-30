# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic GOV2 configuration, fixed-size capture and independent replay."""
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
F = runpy.run_path(str(HERE / 'test_ipados27_gpu_fences_capture51.py'))
I = runpy.run_path(str(HERE / 'test_ipados27_idle_pairs_capture48.py'))
D = runpy.run_path(str(HERE / 'test_ipados27_governor_votes99.py'))
live, summarize = F['live'], F['summarize']
CHAIN = [*F['ARGS'], '--idle-pairs']
MODE = '--ddr-votes'
KERNEL = b' tb-gi\0 tb-th\0 tb-bm\0 TBG2BTT2\0 TBG2BTT3\0 TBG2IDL2\0 tb-fn\0 TBG2FNS1\0'


class VotePack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = F['T']['TimingPack']()
        cls.case.setUpClass()
        cls.gate = cls.case.gate

    def simulate(self, enable=True, marker=b' TBG2GOV2\0'):
        reader = Mock(side_effect=lambda path, **kw: dict(binary=path/'bin/tb321fu-telemetry27'))
        args = [*CHAIN, MODE] if enable else CHAIN
        with patch.object(self.gate, 'SILENT_KERNEL', self.gate.SILENT_KERNEL + KERNEL + marker):
            _, report, opts = self.case.harness.simulate(self.case, args, reader=reader, peaks_kernel=True)
        reader.assert_called_once()
        return reader.call_args.kwargs, report, opts

    def verify(self, report):
        # Only in-memory bytes. Include the required fixed prefix omitted by the pack mock.
        image = Path('tb321fu_ipados27_gate2_live.img')
        payload = b'fixture'
        report = deepcopy(report)
        variant = report['variants']['live']
        line = ' '.join(f'{k}={v}' for k,v in self.gate.REQUIRED.items()) + ' ' + variant['kernel_args']
        variant.update(image=image.name, image_bytes=len(payload), image_sha256=hashlib.sha256(payload).hexdigest(),
                       kernel_args=line, kernel_args_len=len(line))
        with (patch.object(Path, 'read_text', return_value=json.dumps(report)),
              patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=len(payload))),
              patch.object(Path, 'open', return_value=BytesIO(payload))):
            return self.gate.verify_live_image(image)

    def reject(self, report):
        with self.assertRaises(ValueError):
            self.verify(report)
        # Exercise the live-side checks independently of the pack sidecar verifier.
        with (patch.object(self.case.live, 'verify_live_image', return_value='a'*64),
              patch.object(Path, 'read_bytes', return_value=json.dumps(report).encode()), self.assertRaises(ValueError)):
            self.case.live.config(Path('mock_live.img'))

    def test_explicit_full_chain_and_correct_kernel_marker(self):
        base = F['T']['PACK']['HARNESS']['BASE']
        for key in (*base[:4], *CHAIN):
            self.case.reject([k for k in [*base, *CHAIN, MODE] if k != key])
        for missing in (b'', b' TBG2GOV1\0', b' TBG2GOV2bad\0'):
            with self.assertRaisesRegex(SystemExit, 'DDR vote history'):
                self.simulate(marker=missing)
        for bad in ('tb-go', 'tb-go=1', 'tb-go=2', 'tb-go=02'):
            with self.assertRaises(ValueError):
                self.gate.validate_extra([bad], allow_audio=True)
        for bad in (True, 1, None, 0, '1'):
            with self.assertRaises(ValueError):
                self.case.pack['stage_live_tools']([], None, video=False, ddr_votes=bad)

    def test_no_new_reader_or_default_and_no_sidecar_downgrade(self):
        reader, report, opts = self.simulate()
        old_reader, old_report, old_opts = self.simulate(False)
        self.assertNotIn('ddr_votes', self.simulate(False, marker=b'')[1])
        self.assertEqual(reader, old_reader)
        self.assertNotIn('ddr_votes', reader)
        self.assertNotIn('ddr_votes', old_report)
        self.assertNotIn('ddr_votes', old_opts)
        self.assertEqual(report['addon_files'], old_report['addon_files'])
        self.assertEqual(opts, old_opts | dict(ddr_votes=True))
        self.assertIs(live.selected_histories(opts)['governor'], live.gov_stats.DDR)
        self.assertIs(live.selected_histories(old_opts)['governor'], live.gov_stats)
        self.verify(report)
        self.verify(old_report)
        line = report['variants']['live']['kernel_args']
        self.assertEqual(line.count('tb-go=2'), 1)
        self.assertEqual(line.replace('tb-go=2', 'tb-go=1'), old_report['variants']['live']['kernel_args'])
        self.reject(old_report | dict(ddr_votes=True))
        self.reject({k:v for k,v in report.items() if k != 'ddr_votes'})
        for bad in (False, 0, 1, None, 'true'):
            self.reject(report | dict(ddr_votes=bad))
        for key in (*CHAIN, '--host-sched-on-tick', '--early-telemetry', '--muted-adsp'):
            self.reject(report | {key[2:].replace('-', '_'): False})
        for token, changes in (('tb-go=2', ('', 'tb-go', 'tb-go=1', 'tb-go=02', 'tb-go=2 tb-go=2')),
                               ('tb-gi=2', ('', 'tb-gi=1')), ('tb-fn=1', ('', 'tb-fn=0')),
                               ('tb-bm=3', ('tb-bm=2',)), ('autoreset=95', ('autoreset=90',))):
            for change in changes:
                wrong = deepcopy(report)
                wrong['variants']['live']['kernel_args'] = line.replace(token, change)
                self.reject(wrong)


class VoteCapture(unittest.TestCase):
    def fixture(self, *, missing=None, wide=None, enabled=True):
        c = F['FenceWire']()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.runs.opts['idle_pairs'] = True
        if enabled:
            c.runs.opts['ddr_votes'] = True
        c.runs.save('image', c.runs.opts)
        c.runs.idle.detail = b''.join(D['update'](I['pairs'](s), {4:t//5}) for t,s in c.shots.items())

        def row(t, s):
            fields = {7:65536 if t == wide else 4, 8:10, 9:2, 10:0, 11:0, 12:0, 13:1}
            if not enabled:
                return D['OLD']['packet'](s, t//5, fields=fields)
            return D['packet'](s, t//5, fields=fields, votes=None if t == missing else (t, 3, 1, 2))

        c.runs.base.gov = b''.join(row(t, s) for t,s in c.shots.items())
        return c

    def test_exact_wire_anchors_and_unchanged_gov1_summary(self):
        c = self.fixture()
        observed, summary = c.capture(start=25)
        live._require_histories(c.runs.opts, observed)
        self.assertTrue(summary['capture_and_probes_ok'])
        self.assertEqual(c.runs.base.path.read_bytes(), c.runs.base.gov)
        gov = summary['governor']
        self.assertEqual(gov, observed['governor'])
        self.assertEqual(gov['ddr'], dict(complete=True, missing_s=[], observations=[
            dict(t=t, seq=t//5, ok=t, fail=3, busy=1, timeout=2) for t in c.shots]))
        old = self.fixture(enabled=False)
        before, archived = old.capture(start=25)
        live._require_histories(old.runs.opts, before)
        self.assertTrue(archived['capture_and_probes_ok'])
        self.assertEqual(archived['governor'], {k:v for k,v in gov.items() if k != 'ddr'})
        for case, vote in ((c, False), (old, True), (c, 1), (c, None)):
            case.runs.save('image', case.runs.opts | dict(ddr_votes=vote))
            with self.assertRaises(ValueError):
                summarize(case.root)
        c.runs.save('image', c.runs.opts)
        for key, bad in (('complete', 1), ('observations', []), ('missing_s', [5])):
            changed = deepcopy(observed)
            changed['governor']['ddr'][key] = bad
            c.runs.save('live', changed)
            with self.assertRaises(ValueError):
                summarize(c.root)

    def test_missing_vote_is_not_zero_and_cannot_pass(self):
        c = self.fixture(missing=35, wide=75)
        observed, summary = c.capture()
        gov = summary['governor']
        self.assertTrue(gov['complete'])
        self.assertFalse(gov['ddr']['complete'])
        self.assertEqual(gov['ddr']['missing_s'], [35, 75])
        self.assertEqual(len(gov['ddr']['observations']), 16)
        self.assertEqual(gov['observations'][14]['ticks'], 65536)
        self.assertFalse(summary['capture_and_probes_ok'])
        self.assertNotIn('governor_history_invalid', summary['diagnostics'])
        with self.assertRaisesRegex(ValueError, 'DDR'):
            live._require_histories(c.runs.opts, observed)

    def test_wrong_format_read_veto_even_after_retry(self):
        c = self.fixture()
        old = self.fixture(enabled=False).runs.base.gov

        def swap(i, t, data):
            self.assertEqual(len(data), 12284)
            if t == 40:
                self.assertEqual(data[6784:7936], c.runs.base.gov)
                return data[:6784] + old + data[7936:]
            return data

        observed, result = c.capture(swap)
        self.assertTrue(result['governor']['ddr']['complete'])
        self.assertTrue(result['idle_detail']['complete'] and result['gpu_fences']['complete'])
        self.assertEqual(result['diagnostics']['governor_history_invalid'], 1)
        self.assertFalse(result['capture_and_probes_ok'])
        self.assertEqual(c.runs.base.path.read_bytes(), c.runs.base.gov)
        with self.assertRaisesRegex(ValueError, 'governor'):
            live._require_histories(c.runs.opts, observed)


if __name__ == '__main__':
    unittest.main()
