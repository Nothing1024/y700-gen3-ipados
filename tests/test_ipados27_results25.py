# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Re-verify the original triples, including stale and unsuccessful trials."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from tb321fu_ipados27_results import DECODER, summarize
from tb321fu_ipados27_live import snapshot_line, startup_records


def snapshot(t, transfer=0, status=-1, audio=0, failed_scans=0, radio=None, aux=None):
    def build(tag, updates):
        words = [0] * 64
        words[2:4] = [t, t * 1000]
        for index, v in updates.items():
            words[index] = v & 0xffffffff
        data = tag + struct.pack('<61I', *words[2:63])
        return data + struct.pack('<I', zlib.crc32(data))

    fields = DECODER['SUMMARY_FIELDS_V4']
    primary = build(b'TBG2SUM4', {5: (5000 << 16) | t // 5, 34: 3, 35: 55000, 36: 45000,
                                 fields.index('transfer') + 3: transfer,
                                 fields.index('transferStatus') + 3: status})
    link = int.from_bytes(primary[252:], 'little')
    auxiliary = {DECODER['TERMINAL_AUX_FIELDS'].index(k) + 4: v for k, v in (aux or {}).items()}
    return primary + build(b'TBG2AUX5', {62: link, **auxiliary}) + build(b'TBG2RAD1', {
        17: failed_scans, 60: audio, 62: link, **(radio or {})})


class Results(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.meta = dict(build='24A446', ok=True, sda17_header_matches_backup=True,
                         data=dict(generation=1, seed_identity_sha256='stub', pages=1000, present_pages=20))
        self.save('image', dict(seconds=95))
        for name in ['before', 'after']:
            self.save(name, self.meta)

    def save(self, name, data):
        (self.folder / (name + '.json')).write_text(json.dumps(data))

    def capture(self, *frames):
        rows = [DECODER['decode_live'](frame) for frame in frames]
        for row, frame in zip(rows, frames):
            (self.folder / f"t{row['compact']['t']:03}.bin").write_bytes(frame)
        self.save('live', dict(snapshots=rows, read_diagnostics={}))
        return summarize(self.folder)

    def test_uninitialized_transfer_status_and_identity(self):
        report = self.capture(snapshot(80), snapshot(90, 1, 0))
        self.assertTrue(report['capture_and_probes_ok'])
        self.meta['data']['generation'] = 2
        self.save('after', self.meta)
        self.assertFalse(summarize(self.folder)['metadata_ok'])

    def test_startup_history(self):
        frames = [snapshot(t) for t in (5, 15, 20, 25, 30, 90)]
        startup = b''.join([frames[0], bytes(768), *frames[1:4]])
        self.capture(*frames)
        rows = [DECODER['decode_live'](f) for f in frames]
        self.assertEqual(sorted(startup_records(startup, self.folder, rows[3:])), [5, 15, 20, 25])
        self.save('image', dict(seconds=95, early=True))
        self.assertFalse(summarize(self.folder)['capture_and_probes_ok'])
        self.save('live', dict(snapshots=rows, early=[5, 15, 20, 25], read_diagnostics={}))
        with self.assertRaises(ValueError):
            summarize(self.folder)
        old = self.folder / 'early.bin'
        old.write_bytes(startup)
        result = summarize(self.folder)
        self.assertTrue(result['capture_and_probes_ok'])
        self.assertEqual(result['missing_early_s'], [10])
        for bad in (bytes(3840), startup[:-1], snapshot(10) + startup[768:],
                    b'X' + startup[1:], startup[:-768] + snapshot(25, 5, 0)):
            old.write_bytes(bad)
            with self.assertRaises(ValueError):
                summarize(self.folder)
        with self.assertRaises(ValueError):
            startup_records(startup, self.folder, rows[:4])
        rows[-2]['compact']['elapsedMs'] = 25000
        with self.assertRaises(ValueError):
            startup_records(startup, self.folder, rows[3:])

    def test_negative_transient_and_audio(self):
        report = self.capture(snapshot(80, 1, -1, 1), snapshot(90, 2, 0))
        self.assertFalse(report['silent'])
        self.assertEqual(report['faults'], {'transferStatus': {80: -1}})

    def test_intermediate_media_faults_without_video_job(self):
        observed = dict(irisObserved=1, irisError=-3, irisFirmware=-1, irisSmmuFault=5, vtHostErrors=1,
                        mediaDrops=2, mediaFailedSessions=3, vtDrops=4, decodeError=6, encodeError=7)
        clean = snapshot(90, aux=dict(irisObserved=1))
        report = self.capture(snapshot(80, aux=observed), clean)
        self.assertFalse(report['capture_and_probes_ok'])
        self.assertEqual(report['faults'], {'aux.' + k: {80: v}
                                           for k, v in observed.items() if k != 'irisObserved'})
        report = self.capture(snapshot(80, aux=dict(observed, irisObserved=0)), clean)
        self.assertEqual(report['faults'], {})
        self.assertTrue(report['capture_and_probes_ok'])

    def test_console_does_not_expose_identifiers_or_invent_measurements(self):
        old = DECODER['decode_live'](snapshot(25))
        text = snapshot_line(old)
        for item in ('power=-', 'batt_mC=-', 'hid=-', 'VT=-', 'rx_reclaimed=-', 'settings_seen=0'):
            self.assertIn(item, text)
        record = DECODER['decode_live'](snapshot(80, radio={31: 0x39300000, 26: 0x147f0000},
                                            aux=dict(hidSubmitted=9, hidReleases=4, hidFailed=1)))
        record['radio_samples'][0]['Preferences'] = 123456789
        text = snapshot_line(record)
        self.assertIn('hid=1 sent=9 up=4 failed=1 settings_seen=1', text)
        self.assertNotIn('123456789', text)

    def test_repeat_counter_layout(self):
        base = {31: 0x39200000, 52: 90 << 16, 53: 79 << 16 | 1, 54: 75 << 16 | 2, 55: 74 << 16 | 9}
        report = self.capture(snapshot(80, radio=base), snapshot(90, radio=base))
        self.assertTrue(report['capture_and_probes_ok'])
        self.assertEqual(report['display']['repeatRetryOk'], 74)
        self.assertEqual(report['display']['irqRelocks'], 9)
        self.assertEqual(report['wifi']['late'], 0)
        bad = {**base, 55: 76 << 16, 31: 0x39240000}
        report = self.capture(snapshot(80, radio=base), snapshot(90, radio=bad))
        self.assertEqual(report['faults'], {'display.repeatInconsistent': True, 'display.repeatClipped': True})

    def test_phase_recovery_is_a_subset_of_successful_retries(self):
        self.save('image', dict(seconds=95, edge_phase=True))
        counter = {31: 0x39300000, 52: 14 << 16, 53: 12 << 16, 54: 10 << 16, 55: 8 << 16 | 8}
        def check(data):
            return self.capture(snapshot(80, radio=data), snapshot(90, radio=data))['faults']
        self.assertFalse(check(counter))
        bad = {'display.phaseInconsistent': True}
        self.assertEqual(check({**counter, 55: 8 << 16 | 9}), bad)
        for switch in ('vb', 'repeat_retry'):
            self.save('image', dict(seconds=95, edge_phase=True, **{switch: True}))
            self.assertEqual(check(counter), bad)

    def test_hid_receipts_and_authorized_retry(self):
        state = {31: 0x39300000, 26: 0x147f0000, 32: 7 << 16, 36: 8 << 16 | 3,
                 52: 10 << 16, 53: 9 << 16, 54: 8 << 16, 55: 8 << 16}
        frames = snapshot(80, radio=state), snapshot(90, radio=state)
        self.assertIn('display.repeatInconsistent', self.capture(*frames)['faults'])
        self.save('image', dict(seconds=95, repeat_retry=True))
        report = self.capture(*frames)
        self.assertTrue(report['capture_and_probes_ok'])
        self.assertEqual(report['display']['shortRetries'], 7)
        self.assertTrue(report['touch']['registered'])
        self.assertEqual(report['bt']['extScanEnableCompleteOK'], 8)
        bad = {**state, 31: 0x39380000, 26: 0x94ff0000, 25: 3 << 16, 32: 9 << 16}
        faults = self.capture(snapshot(80, radio=bad), frames[1])['faults']
        self.assertEqual(faults, {'display.repeatInconsistent': True, 'bt.receiptsClipped': True,
                                  'touch.clipped': True, 'touch.irqStage': 9, 'touch.badIrqs': 3})

    def test_frame_readback_matches_both_temperatures(self):
        import runpy
        wire = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27/protocol.py'))
        self.save('image', dict(seconds=95, frame=True))
        clips = []
        for i in range(2):
            draws = [dict(frame=f, checked=wire['LENGTH'], source_crc32=c, readback_crc32=c, mismatches=0)
                     for f, c in zip(wire['PICKS'], wire['EXPECTED'][i])]
            clips.append(dict(codec=264 + i, stage='ok', frames=30, error=0, draws=draws,
                              crc32=wire['PREFIX'][i][-1]))
        frame = dict(platform='ipados', version=1, t=45, cpu_mc=55000, gpu_mc=45000, status='ok',
                     ok=True, stage='ok', elapsed_us=1000, clips=clips)
        report = self.capture(snapshot(45), snapshot(90))
        self.assertFalse(report['capture_and_probes_ok'])
        record = json.loads((self.folder / 'live.json').read_bytes())
        for update, passed in (({}, True), ({'cpu_mc': 55001}, False), ({'gpu_mc': 45001}, False),
                               ({'t': 50}, False)):
            value = dict(frame, **update)
            self.save('live', dict(record, probes={'frame': value}))
            (self.folder / 'frame.jsonl').write_text(json.dumps(value) + '\n')
            report = summarize(self.folder)
            self.assertEqual(report['frame']['temperature_matches'], passed)
            self.assertEqual(report['capture_and_probes_ok'], passed)

    def test_reject_torn_or_substituted_records(self):
        self.capture(snapshot(80), snapshot(90))
        for raw in [snapshot(90)[:-1], snapshot(80), snapshot(90, 1, 0)]:
            (self.folder / 't090.bin').write_bytes(raw)
            with self.assertRaises(ValueError):
                summarize(self.folder)

    def test_wifi_errors_block_success_even_if_others_appear_normal(self):
        report = self.capture(snapshot(80), snapshot(90, failed_scans=15))
        self.assertEqual(report['faults'], {'wifi.reqErr': 15})
        self.assertFalse(report['capture_and_probes_ok'])

    def test_beacon_counters_do_not_pollute_ordinary_scan_or_hide_errors(self):
        fields = {20: 11 << 16, 24: 10 << 16, 27: 1 << 16, 31: 0x39000000}
        report = self.capture(snapshot(80), snapshot(90, radio=fields))
        self.assertTrue(report['capture_and_probes_ok'])
        self.assertEqual(report['wifi']['beaconCopied'], 10)
        self.assertEqual(report['wifi']['failed'], 0)
        fields.update({29: 3 << 16, 31: 0x39010000})
        report = self.capture(snapshot(80, radio=fields), snapshot(90))
        self.assertEqual(report['faults'], {'wifi.beaconErrors': 3, 'wifi.beaconClipped': True})
        self.assertFalse(report['capture_and_probes_ok'])

    def test_missing_sample_and_substituted_cpu_report(self):
        report = self.capture(snapshot(80), snapshot(90))
        self.assertEqual(report['missing_from_25_s'], [*range(25, 80, 5), 85])
        self.save('image', dict(seconds=95, perf=True))
        data = json.loads((self.folder / 'live.json').read_bytes())
        cpu = dict(platform='ipados', status='ok', t=80, cpu_mc=70100,
                   int_us=20000, copy_us=5000, check=57099291, ok=True)
        data['probes'] = dict(cpu=cpu)
        self.save('live', data)
        with self.assertRaisesRegex(ValueError, 'Missing or unexpected'):
            summarize(self.folder)
        (self.folder / 'cpu.jsonl').write_text(json.dumps(dict(cpu, copy_us=5120)) + '\n')
        with self.assertRaisesRegex(ValueError, 'Raw cpu report differs'):
            summarize(self.folder)

    def test_early_and_missing_probe(self):
        self.assertFalse(self.capture(snapshot(55), snapshot(60))['fresh'])
        self.save('image', dict(seconds=95, perf=True))
        self.assertFalse(self.capture(snapshot(55), snapshot(60), snapshot(90))['capture_and_probes_ok'])


if __name__ == '__main__':
    unittest.main()
