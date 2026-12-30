# SPDX-License-Identifier: BSD-2-Clause-Patent
"""TMP1 signed high-water marks, primary/companion binding and late history merges."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_thermal_peaks as thermal


ABSENT = -(1 << 31)
TIMES = list(range(5, 91, 5))
GROUPS = ('cpu_d0', 'cpu_d1', 'cpu_d2', 'cpu_d3', 'cpuss', 'gpu', 'modem', 'other')


def update(block, fields):
    raw = bytearray(block)
    for index, value in fields.items():
        struct.pack_into('<I', raw, index*4, value & 0xffffffff)
    struct.pack_into('<I', raw, len(raw)-4, zlib.crc32(raw[:-4]))
    return bytes(raw)


def triple(t, count, *, ms=None, stage=2, cpu=50000, gpu=40000, marker=0):
    clock = {2: t, 3: t*1000 if ms is None else ms}
    mask = int(cpu is not None) | (int(gpu is not None) << 1)
    primary = update(b'TBG2SUM4' + bytes(248), {**clock, 4: 65, 5: 5000 << 16 | (t//5), 7: marker,
                     34: mask, 35: cpu if cpu is not None else 140000, 36: gpu if gpu is not None else 140000})
    common = {**clock, 62: int.from_bytes(primary[252:], 'little')}
    aux = update(b'TBG2AUX5' + bytes(248), {**common, 48: stage, 49: count})
    radio = update(b'TBG2RAD1' + bytes(248), {**common, 4: 1, 5: 901234567})
    return primary + aux + radio


def packet(anchor, count, peaks=None):
    t, ms = struct.unpack_from('<2I', anchor, 8)
    fields = {2: t, 3: ms, 4: count, 13: int.from_bytes(anchor[252:256], 'little')}
    if count:
        values = peaks if peaks is not None else dict(cpu_d0=50000, gpu=40000)
        fields.update((i, values.get(k, ABSENT)) for i, k in enumerate(GROUPS, 5))
    return update(b'TBG2TMP1' + bytes(52), fields)


def slots(rows):
    return b''.join(rows.get(t, bytes(60)) for t in TIMES)


class ThermalPeaks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.anchors = {t: triple(t,t) for t in TIMES}
        self.rows = {t: packet(s,t) for t,s in self.anchors.items()}

    def publish(self, skip=()):
        for t, sample in self.anchors.items():
            if t not in skip:
                (self.folder / f't{t:03}.bin').write_bytes(sample)

    def test_signed_units_and_order(self):
        self.assertEqual(thermal.FIELDS, GROUPS)
        self.assertEqual((thermal.ROW_BYTES,thermal.HISTORY_BYTES,thermal.EMPTY), (60,1080,bytes(1080)))
        s = triple(5,1,cpu=-20000,gpu=0)
        peaks = dict(zip(GROUPS,(-40000,-39900,-35000,-32000,-20000,0,149900,150000)))
        self.assertEqual(thermal.decode(packet(s,1,peaks),s),
                         dict(t=5,elapsed_ms=5000,thermal_samples=1,peaks_mc=peaks))
        for field in GROUPS:
            for value in (-40100,-40001,-5001,1,149999,150100,2**31-1):
                with self.subTest(field=field,v=value), self.assertRaises(ValueError):
                    thermal.decode(packet(s,1,{**peaks,field:value}),s)

    def test_current_temperatures_and_missing_groups(self):
        s = triple(5,1)
        for peaks in ({}, {'gpu':40000}, {'cpu_d3':50000}, {'cpuss':49900,'gpu':40000},
                      {'cpu_d2':150000,'gpu':39900}, {'modem':150000,'gpu':40000}):
            with self.assertRaises(ValueError):
                thermal.decode(packet(s,1,peaks),s)
        for key in GROUPS[:5]:
            peaks = {key:50000,'gpu':40000}
            self.assertEqual(thermal.decode(packet(s,1,peaks),s)['peaks_mc'],peaks)
        empty = triple(5,1,cpu=None,gpu=None)
        self.assertEqual(thermal.decode(packet(empty,1,{}),empty)['peaks_mc'],{})
        self.assertEqual(thermal.decode(packet(empty,1,{'gpu':-100}),empty)['peaks_mc'],{'gpu':-100})
        negative = triple(5,1,cpu=-100,gpu=-200)
        with self.assertRaises(ValueError):
            thermal.decode(packet(negative,1,{'cpu_d0':-200,'gpu':-100}),negative)

    def test_full_binding_stage_and_generation(self):
        s = self.anchors[5]
        raw = self.rows[5]
        other = triple(5,5,marker=991)
        for bad in (bytearray(s),s[:-1],s+b'x',other,triple(5,5,ms=5001),triple(10,5),
                    s[:256]+other[256:],s[:512]+other[512:],triple(5,6),triple(5,5,stage=1)):
            with self.assertRaises(ValueError):
                thermal.decode(raw,bad)
        for block in range(3):
            damaged = bytearray(s)
            damaged[block*256+40] ^= 1
            with self.assertRaises(ValueError):
                thermal.decode(raw,bytes(damaged))
        for damaged in (raw[:-1],raw+b'x',bytearray(raw),update(raw,{1:0}),update(raw,{13:0}),
                        update(raw,{3:0}),update(raw,{2:95}),update(raw,{4:4}),raw[:-1]+bytes([raw[-1]^1])):
            with self.assertRaises(ValueError):
                thermal.decode(damaged,s)
        self.publish()
        (self.folder/'t005.bin').write_bytes(other)
        with self.assertRaises(ValueError):
            thermal.summarize(slots(self.rows),self.folder,95)

    def test_no_generation_and_recovery(self):
        for s in (triple(5,0,stage=0),triple(5,1,stage=1),triple(5,8)):
            raw = packet(s,0)
            self.assertEqual(thermal.decode(raw,s),dict(t=5,elapsed_ms=5000,thermal_samples=0))
            for word in range(5,13):
                with self.assertRaises(ValueError):
                    thermal.decode(update(raw,{word:ABSENT}),s)
        self.anchors[20] = triple(20,10)
        self.rows[20] = packet(self.anchors[20],10)
        for t in (5,15,90):
            self.rows[t] = packet(self.anchors[t],0)
        self.publish()
        got = thermal.summarize(slots(self.rows),self.folder,95)
        self.assertTrue(got['complete'])
        self.assertEqual(got['samples_s'],TIMES)
        self.assertEqual(got['unpublished_s'],[5,15,90])
        self.assertEqual(got['repeated_s'],[20])
        self.assertEqual(got['peaks_mc'],dict(cpu_d0=50000,gpu=40000))
        self.assertEqual((got['cpu_peak_mc'],got['gpu_peak_mc']),(50000,40000))
        self.assertEqual(got,thermal.summarize_rows(got['observations'],95))
        self.assertFalse(thermal.summarize(slots(self.rows),self.folder,90)['complete'])
        self.assertEqual(got,json.loads(json.dumps(got)))
        for private in ('901234567','pid','address','path',str(self.folder)):
            self.assertNotIn(private,json.dumps(got).lower())

    def test_high_water_across_skips_and_conflicts(self):
        p = dict(cpu_d0=60000,gpu=70000,modem=-200)
        first = packet(self.anchors[5],5,p)
        before = slots({5:first,10:packet(self.anchors[10],0)})
        last = self.anchors[15]
        for bad in (packet(last,4,p),packet(last,5,{**p,'other':0}),packet(last,5,{**p,'gpu':70100}),
                    packet(last,6,{**p,'gpu':69900}),packet(last,6,{**p,'modem':-300}),
                    packet(last,6,{**p,'modem':ABSENT}),packet(last,6,{**p,'cpu_d0':ABSENT,'cpuss':80000}),
                    update(packet(last,15,p),{3:9999})):
            with self.assertRaises(ValueError):
                thermal.merge(before,slots({15:bad}),15)
        self.publish()
        after = slots({15:packet(last,15,{**p,'other':0,'cpuss':80000})})
        got = thermal.summarize(thermal.merge(before,after,15),self.folder,95)
        self.assertEqual((got['cpu_peak_mc'],got['gpu_peak_mc']),(80000,70000))
        self.assertEqual(got['peaks_mc']['other'],0)
        self.assertFalse(got['complete'])

    def test_coverage_and_missing_peaks(self):
        self.publish(skip=(15,))
        del self.rows[10]
        got = thermal.summarize(slots(self.rows),self.folder,95)
        self.assertEqual(got['missing_s'],[10])
        self.assertEqual(got['unbound_s'],[15])
        self.assertFalse(got['complete'])
        self.assertEqual(got,thermal.summarize_rows(got['observations'],95,unbound_s=[15]))
        for peaks in ({},{'cpu_d3':0},{'gpu':100},{'other':100},{'cpuss':0,'gpu':-40000}):
            rows = [dict(t=t,elapsed_ms=t*1000,thermal_samples=t,peaks_mc=peaks) for t in TIMES]
            result = thermal.summarize_rows(rows,95)
            self.assertEqual(result['complete'],'cpuss' in peaks and 'gpu' in peaks)
        empty = [dict(t=t,elapsed_ms=t*1000,thermal_samples=0) for t in TIMES]
        result = thermal.summarize_rows(empty,95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['peaks_mc'],{})
        self.assertIsNone(result['cpu_peak_mc'])
        self.assertIsNone(result['gpu_peak_mc'])

    def test_immutable_late_slots_and_atomic_checkpoint(self):
        history = slots(self.rows)
        seed = thermal.merge(thermal.EMPTY,history,10)
        self.assertEqual(seed,history[:120]+bytes(960))
        self.assertEqual(thermal.merge(seed,thermal.EMPTY,20),seed)
        self.assertEqual(thermal.merge(history,seed,5),history)
        self.assertEqual(thermal.merge(seed,history,90),history)
        changed = slots({5:packet(self.anchors[5],5,dict(cpu_d0=50100,gpu=40000))})
        with self.assertRaises(ValueError):
            thermal.merge(seed,changed,10)
        dest = self.folder/'thermal_peaks_history.bin'
        thermal.checkpoint(self.folder,seed)
        with mock.patch.object(Path,'replace',side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                thermal.checkpoint(self.folder,history)
        self.assertEqual(dest.read_bytes(),seed)
        self.assertEqual(list(self.folder.iterdir()),[dest])
        for bad in (history[:-1],history+b'x',bytearray(history),history[:-60]+self.rows[85],
                    history[:-1]+bytes([history[-1]^1]),bytes(1152),bytes(3456+2304+1152)+history):
            for action in (lambda:thermal.merge(seed,bad,5),lambda:thermal.merge(bad,seed,5),
                           lambda:thermal.checkpoint(self.folder,bad),lambda:thermal.summarize(bad,self.folder,95)):
                with self.assertRaises(ValueError):
                    action()
        self.assertEqual(dest.read_bytes(),seed)

    def test_report_schema(self):
        a = thermal.decode(self.rows[5],self.anchors[5])
        for bad in (dict(a,t=True),dict(a,elapsed_ms=5000.0),dict(a,thermal_samples=-1),
                    dict(a,thermal_samples=0),dict(a,thermal_samples=2**32),dict(a,extra=1),
                    dict(a,peaks_mc={'cpu_d0':False}),dict(a,peaks_mc={'unknown':100}),
                    dict(a,peaks_mc={'gpu':ABSENT}),dict(a,peaks_mc=None)):
            with self.assertRaises(ValueError):
                thermal.summarize_rows([bad],95)
        for bad in ([5],[10,10],[15,10],[95],[False],None):
            with self.assertRaises(ValueError):
                thermal.summarize_rows([a],95,unbound_s=bad)
        for bad in (False,0,-1,1.0):
            with self.assertRaises(ValueError):
                thermal.summarize_rows([a],bad)
        with self.assertRaises(ValueError):
            thermal.summarize_rows([a,a],95)


if __name__ == '__main__':
    unittest.main()
