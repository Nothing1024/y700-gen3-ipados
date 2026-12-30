# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Independent GOV1 fixtures, immutable history, binding and window coverage."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_governor_stats as gov
import tb321fu_ipados27_load_stats as load
import tb321fu_ipados27_startup_stats as startup


TIMES = list(range(5, 91, 5))
LIMIT = (1 << 32) - 1


def update(raw, fields):
    data = bytearray(raw)
    for i, value in fields.items():
        struct.pack_into('<I', data, i*4, value)
    struct.pack_into('<I', data, len(data)-4, zlib.crc32(data[:-4]))
    return bytes(data)


def triple(t, *, ms=None, marker=0):
    clock = {2:t, 3:t*1000 if ms is None else ms}
    primary = update(b'TBG2SUM4' + bytes(248), {**clock, 4:65, 5:5000 << 16 | t//5, 7:marker})
    common = {**clock, 62:int.from_bytes(primary[252:], 'little')}
    aux = update(b'TBG2AUX5' + bytes(248), common)
    radio = update(b'TBG2RAD1' + bytes(248), {**common, 4:1, 5:901234567})
    return primary + aux + radio


def packet(snapshot, seq, *, age=0, fields=None):
    t, ms = struct.unpack_from('<2I', snapshot, 8)
    row = {2:t, 3:ms, 4:seq, 14:int.from_bytes(snapshot[252:256], 'little')}
    if seq:
        row.update(enumerate((age, 5_000_000, 9, 625_001, 6, 5, 4321, 230, 2), 5))
    return update(b'TBG2GOV1' + bytes(56), {**row, **(fields or {})})


def slots(rows):
    return b''.join(rows.get(t, bytes(64)) for t in TIMES)


class Governor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.anchors = {t:triple(t) for t in TIMES}
        self.rows = {t:packet(s, i//2, age=i%2*5_000_000) for i,(t,s) in enumerate(self.anchors.items())}

    def publish(self, skip=()):
        for t, sample in self.anchors.items():
            if t not in skip:
                (self.folder / f't{t:03}.bin').write_bytes(sample)

    def test_complete_and_anonymous(self):
        self.publish()
        result = gov.summarize(slots(self.rows), self.folder, 95)
        self.assertEqual((gov.ROW_BYTES, gov.HISTORY_BYTES, gov.EMPTY), (64,1152,bytes(1152)))
        self.assertTrue(result['complete'])
        self.assertEqual(result['samples_s'], TIMES)
        self.assertEqual(result['missing_s'], [])
        self.assertEqual(result['unbound_s'], [])
        self.assertEqual(result['unpublished_s'], [5,10])
        self.assertEqual(result['repeated_s'], TIMES[3::2])
        self.assertEqual(result['window_count'], 8)
        self.assertEqual(result['windows'], result['observations'][2::2])
        self.assertEqual(result['observations'][0], dict(t=5, elapsed_ms=5000, seq=0))
        self.assertEqual(result['observations'][3],
                         dict(t=20, elapsed_ms=20000, seq=1, age_us=5_000_000, window_us=5_000_000,
                              ticks=9, max_span_us=625_001, excess_ticks=6, paired_ticks=5,
                              max_lower_us=4321, max_lower_permille=230, incomplete_ticks=2))
        self.assertEqual(gov.summarize_rows(result['observations'],95),result)
        text = json.dumps(result)
        self.assertEqual(result, json.loads(text))
        for private in ('901234567', 'pid', 'address', 'path', str(self.folder)):
            self.assertNotIn(private, text.lower())

    def test_unbound_unpublished_missing_and_skipped_sequence(self):
        self.publish(skip=(15,))
        rows = dict(self.rows)
        del rows[5]
        result = gov.summarize(slots(rows), self.folder, 95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['missing_s'], [5])
        self.assertEqual(result['unbound_s'], [15])
        self.assertEqual(result['unpublished_s'], [10])
        self.assertEqual(result['windows'][0]['t'], 20)
        self.assertNotIn(20, result['repeated_s'])
        self.assertEqual(result, gov.summarize_rows(result['observations'],95,unbound_s=[15]))
        self.assertEqual(gov.summarize(gov.EMPTY,self.folder,95)['missing_s'],TIMES)
        self.publish()
        raw = slots({t:packet(s,0) for t,s in self.anchors.items()})
        result = gov.summarize(raw,self.folder,95)
        self.assertFalse(result['complete'])
        self.assertEqual(result['samples_s'], result['unpublished_s'])
        self.assertEqual(result['windows'], [])
        raw = raw[:-64] + packet(self.anchors[90],LIMIT,age=LIMIT)
        self.assertTrue(gov.summarize(raw,self.folder,95)['complete'])
        self.assertFalse(gov.summarize(raw,self.folder,90)['complete'])
        for invalid in (False,0,-1,95.0):
            with self.assertRaises(ValueError):
                gov.summarize(raw,self.folder,invalid)

    def test_boundaries_and_rounding(self):
        s = self.anchors[5]
        for valid in ({7:1,9:1,10:0,11:0,12:0,13:1}, {10:1,11:0,12:0},
                      {10:1,11:1,12:0}, {9:9,10:8,11:LIMIT,12:1000,13:9},
                      {5:LIMIT,6:LIMIT,7:LIMIT,8:LIMIT,9:LIMIT,10:LIMIT-1,13:LIMIT}):
            self.assertEqual(gov.decode(packet(s,1,fields=valid),s)['seq'],1)
        for invalid in ({2:0},{2:95},{3:0},{6:4999999},{7:0},{9:10},{9:4},{10:7},
                        {7:5,9:5,10:5},{13:10},{12:1001},{10:0,11:0},{10:0,12:0}):
            with self.subTest(fields=invalid), self.assertRaises(ValueError):
                gov.decode(packet(s,1,fields=invalid),s)
        for i in range(5,14):
            with self.assertRaises(ValueError):
                gov.decode(packet(s,0,fields={i:1}),s)

    def test_binds_full_triple_and_current_boot(self):
        s = self.anchors[15]
        raw = self.rows[15]
        other = triple(15,marker=99)
        for wrong in (s[:-1],s+b'x',bytearray(s),other,triple(15,ms=15001),self.anchors[20],
                      s[:256]+other[256:],s[:512]+other[512:]):
            with self.assertRaises(ValueError):
                gov.decode(raw,wrong)
        for i in range(3):
            bad=bytearray(s)
            bad[256*i+40] ^= 1
            with self.assertRaises(ValueError):
                gov.decode(raw,bytes(bad))
        for invalid in (bytearray(raw),raw[:-1],raw+b'x',raw[:-1]+bytes([raw[-1]^1]),
                        update(raw,{14:0}),update(raw,{3:15002}),update(raw,{2:20}),update(raw,{1:0})):
            with self.assertRaises(ValueError):
                gov.decode(invalid,s)
        self.publish()
        (self.folder/'t015.bin').write_bytes(other)
        with self.assertRaises(ValueError):
            gov.summarize(slots(self.rows),self.folder,95)

    def test_sequence_and_window_consistency(self):
        a,b = self.anchors[5],self.anchors[10]
        first = packet(a,3,age=100)
        for valid in (packet(b,3,age=100),packet(b,3,age=LIMIT),packet(b,7,age=0)):
            raw = slots({5:first,10:valid})
            self.assertEqual(gov.merge(gov.EMPTY,raw,10),raw)
        wrong = [packet(b,0),packet(b,2),packet(b,3,age=99),update(packet(b,7),{3:5000})]
        for i, v in enumerate((5_000_001,10,91,7,4,9,231,3),6):
            wrong.append(packet(b,3,age=101,fields={i:v}))
        for bad in wrong:
            with self.assertRaises(ValueError):
                gov.merge(slots({5:first}),slots({10:bad}),10)
            with self.assertRaises(ValueError):
                gov.summarize(slots({5:first,10:bad}),self.folder,95)

    def test_late_immutable_merge_and_checkpoint(self):
        raw = slots(self.rows)
        prefix = gov.merge(gov.EMPTY,raw,15)
        self.assertEqual(prefix,raw[:192]+bytes(960))
        self.assertEqual(gov.merge(prefix,gov.EMPTY,20),prefix)
        self.assertEqual(gov.merge(raw,prefix,10),raw)
        self.assertEqual(gov.merge(prefix,raw,90),raw)
        self.assertEqual(gov.merge(gov.EMPTY,raw,0),gov.EMPTY)
        with self.assertRaises(ValueError):
            gov.merge(prefix,slots({15:packet(self.anchors[15],1,age=50)}),15)
        for bad in (True,1.5,-1):
            with self.assertRaises(ValueError):
                gov.merge(gov.EMPTY,raw,bad)
        dest = self.folder/'governor_history.bin'
        gov.checkpoint(self.folder,prefix)
        with mock.patch.object(Path,'replace',side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                gov.checkpoint(self.folder,raw)
        self.assertEqual(dest.read_bytes(),prefix)
        self.assertEqual(list(self.folder.iterdir()),[dest])
        gov.checkpoint(self.folder,raw)
        self.assertEqual(dest.read_bytes(),raw)

    def test_invalid_slots_and_old_protocols(self):
        raw=slots(self.rows)
        wrong=raw[:-64]+self.rows[85]
        for bad in (raw[:-1],raw+b'x',bytearray(raw),wrong,raw[:-1]+bytes([raw[-1]^1]),
                    bytes(18*128),bytes(18*192),bytes(18*(192+128))+raw):
            for action in (lambda:gov.merge(gov.EMPTY,bad,5),lambda:gov.merge(bad,gov.EMPTY,5),
                           lambda:gov.checkpoint(self.folder,bad),lambda:gov.summarize(bad,self.folder,95)):
                with self.assertRaises(ValueError):
                    action()
        for tag,size in ((b'TBG2CPU2',192),(b'TBG2SYS1',128),(b'TBG2SNS3',256)):
            old=update(tag+bytes(size-8),{2:5,3:5000})
            with self.assertRaises(ValueError):
                gov.decode(old,self.anchors[5])
        with self.assertRaises(ValueError):
            startup.decode(self.rows[5],self.anchors[5])
        with self.assertRaises(ValueError):
            load.decode(self.rows[5],self.anchors[5],kernel_time=True)
        self.assertFalse(list(self.folder.iterdir()))

    def test_report_schema(self):
        a = gov.decode(self.rows[15],self.anchors[15])
        for bad in (dict(a,seq=True),dict(a,t=15.0),dict(a,extra=0),dict(a,ticks=-1),
                    dict(a,seq=0),dict(a,age_us=LIMIT+1),{'t':15,'elapsed_ms':15000,'seq':3}):
            with self.assertRaises(ValueError):
                gov.summarize_rows([bad],95)
        for times in ([15],[10,5],[5,5],[False],[95],None):
            with self.assertRaises(ValueError):
                gov.summarize_rows([a],95,unbound_s=times)
        with self.assertRaises(ValueError):
            gov.summarize_rows([a,a],95)


if __name__ == '__main__':
    unittest.main()
