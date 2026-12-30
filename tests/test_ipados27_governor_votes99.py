# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Synthetic GOV2 windows. Use original GOV1 primary and companion fixtures."""
from pathlib import Path
import runpy
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'scripts'))
import tb321fu_ipados27_governor_stats as gov
from tb321fu_ipados27_idle_detail import IDL2

OLD = runpy.run_path(str(HERE / 'test_ipados27_governor_stats26.py'))
triple, slots, update = (OLD[k] for k in ('triple', 'slots', 'update'))
DDR = gov.DDR
INDEXES = (7, 9, 10, 13)


def packet(snapshot, seq, *, age=0, fields=None, votes=(0, 0, 0, 0)):
    raw = OLD['packet'](snapshot, seq, age=age, fields=fields)
    words = struct.unpack('<16I', raw)
    if words[7] > 65535:
        return raw
    high = (65535,) * 4 if votes is None else votes
    return update(b'TBG2GOV2' + raw[8:],
                  {i: words[i] | v << 16 for i, v in zip(INDEXES, high, strict=True)})


class GovernorVotes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snap = {t:triple(t) for t in DDR.TIMES}
        for t, raw in self.snap.items():
            (self.root / f't{t:03}.bin').write_bytes(raw)

    def test_complete_keeps_original_fields_and_duplicate_windows(self):
        old, new, expected = {}, {}, []
        for i, (t, s) in enumerate(self.snap.items()):
            seq, age = i // 2, (i % 2) * 5_000_000
            old[t] = OLD['packet'](s, seq, age=age)
            new[t] = packet(s, seq, age=age, votes=(seq*25,seq*3,seq,seq))
            if seq:
                expected.append(dict(t=t, seq=seq, ok=seq*25, fail=seq*3, busy=seq, timeout=seq))
        plain = gov.summarize(slots(old), self.root, 95)
        ddr = dict(complete=True, observations=expected, missing_s=[])
        for codec in (DDR, gov):
            self.assertEqual((codec.ROW_BYTES, codec.HISTORY_BYTES, codec.EMPTY), (64,1152,bytes(1152)))
        self.assertEqual(DDR.summarize(slots(new), self.root, 95), dict(plain, ddr=ddr))
        decoded = [DDR.decode(row, self.snap[t]) for t, row in new.items()]
        self.assertEqual(DDR.summarize_rows(decoded, 95), dict(plain, ddr=ddr))
        self.assertEqual(DDR.summarize_rows(plain['observations'], 95, ddr_rows=expected),
                         dict(plain, ddr=ddr))
        self.assertFalse(DDR.summarize_rows(decoded, 90)['ddr']['complete'])
        self.assertIn('ddr', decoded[0])
        with self.assertRaises(ValueError):
            gov.summarize_rows(decoded, 95)
        with self.assertRaises(ValueError):
            gov.summarize(slots(new), self.root, 95)

    def test_zero_unpublished_sentinel_wide_missing_and_unbound(self):
        rows = {t:packet(s, t//5-1) for t,s in self.snap.items()}
        rows[15] = packet(self.snap[15], 2, votes=None)
        rows[20] = packet(self.snap[20], 3, fields={7:65536,9:65536,10:65535,13:65536})
        summary = DDR.summarize(slots(rows), self.root, 95)
        self.assertTrue(summary['complete'])
        self.assertFalse(summary['ddr']['complete'])
        self.assertEqual(summary['unpublished_s'], [5])
        self.assertEqual(summary['ddr']['missing_s'], [15,20])
        self.assertEqual(summary['ddr']['observations'][0],
                         dict(t=10, seq=1, ok=0, fail=0, busy=0, timeout=0))
        self.assertEqual(summary['observations'][3], gov.decode(rows[20], self.snap[20]))
        self.assertEqual(summary, DDR.summarize_rows(summary['observations'], 95,
                                                   ddr_rows=summary['ddr']['observations']))
        del rows[25]
        (self.root / 't015.bin').unlink()
        (self.root / 't030.bin').unlink()
        partial = DDR.summarize(slots(rows), self.root, 95)
        self.assertEqual((partial['missing_s'], partial['unbound_s']), ([25], [15,30]))
        self.assertEqual(partial['ddr']['missing_s'], [20])
        self.assertNotIn(30, [v['t'] for v in partial['ddr']['observations']])
        self.assertEqual(DDR.summarize(DDR.EMPTY, self.root, 95)['ddr'],
                         dict(complete=False, observations=[], missing_s=[]))

    def test_magic_width_crc_and_anchor(self):
        s = self.snap[5]
        v = packet(s, 1, votes=(65534,65534,1,65533), fields={7:65535,9:65535,10:65534,13:65535})
        d = DDR.decode(v, s)
        self.assertEqual(d['ddr'], dict(ok=65534, fail=65534, busy=1, timeout=65533))
        self.assertEqual((d['ticks'], d['excess_ticks'], d['paired_ticks'], d['incomplete_ticks']),
                         (65535,65535,65534,65535))
        self.assertIsNone(DDR.decode(packet(s, 1, votes=None), s)['ddr'])
        with self.assertRaises(ValueError):
            gov.decode(v, s)
        for row in (OLD['packet'](s, 0), OLD['packet'](s, 1, fields={7:65535}),
                    packet(s, 0, votes=None), packet(s, 1, votes=(5,4,3,2)),
                    update(v, {1:0}), update(v, {14:0}), v[:-1], bytearray(v),
                    v[:30]+bytes([v[30]^1])+v[31:], update(v, {7:1<<16})):
            with self.assertRaises(ValueError):
                DDR.decode(row, s)
        for i in INDEXES:
            with self.assertRaises(ValueError):
                DDR.decode(update(packet(s,0), {i:1<<16}), s)
        for mask in range(1,15):
            counters = tuple(65535 if mask & (1<<i) else 0 for i in range(4))
            with self.assertRaises(ValueError):
                DDR.decode(packet(s,1,votes=counters), s)
        changed = triple(5,marker=3)
        for wrong in (s[:-1],bytearray(s),changed,triple(5,ms=5001),
                      s[:256]+changed[256:],s[:512]+changed[512:]):
            with self.assertRaises(ValueError):
                DDR.decode(v, wrong)

    def test_cumulative_failure_partition_and_replay(self):
        a = packet(self.snap[5], 1, votes=(40,15,4,3))
        gap = packet(self.snap[10], 2, votes=None)
        for invalid in ((39,15,4,3),(40,14,4,3),(40,15,3,3),(40,15,4,2),
                        (41,16,5,4),(41,15,5,3)):
            b = packet(self.snap[15], 3, votes=invalid)
            # Both endpoints are individually valid. The last two violate only
            # the partition of the failure increment across the unavailable slot.
            DDR.decode(b, self.snap[15])
            with self.assertRaises(ValueError):
                DDR.merge(slots({5:a,10:gap}), slots({15:b}), 15)
            with self.assertRaises(ValueError):
                DDR.summarize(slots({5:a,10:gap,15:b}), self.root, 95)
        b = packet(self.snap[15], 4, votes=(40,17,5,4))
        raw = slots({5:a,10:gap,15:b})
        self.assertEqual(DDR.merge(slots({5:a,10:gap}), slots({15:b}), 15), raw)

    def test_same_generation_cannot_change_or_disappear(self):
        for first, second in (((1,2,1,0), (2,2,1,0)), ((0,0,0,0),None), (None,(0,0,0,0))):
            rows = slots({5:packet(self.snap[5],1,votes=first),
                          10:packet(self.snap[10],1,age=50,votes=second)})
            with self.assertRaises(ValueError):
                DDR._slots(rows)
        absent = slots({5:packet(self.snap[5],1,votes=None),
                        10:packet(self.snap[10],1,age=50,votes=None)})
        self.assertEqual(DDR.summarize(absent, self.root, 95)['ddr']['missing_s'], [5,10])

    def test_explicit_summary_rejects_unrelated_counts(self):
        rows = [gov.decode(OLD['packet'](s, i),s) for i,s in enumerate(list(self.snap.values())[:3])]
        v = dict(t=10,seq=1,ok=3,fail=4,busy=1,timeout=2)
        for values in (None, (v,), [v,v], [v,dict(v,t=5,seq=0)], [dict(v,t=5,seq=0)],
                       [dict(v,t=20)], [dict(v,t=10.0)], [dict(v,seq=2)], [dict(v,seq=True)],
                       [dict(v,fail=True)], [dict(v,ok=65535)], [dict(v,kind=0)],
                       [dict(v,timeout=-1)], [dict(v,fail=2)]):
            with self.assertRaises(ValueError):
                DDR.summarize_rows(rows,95,ddr_rows=values)
        with self.assertRaises(ValueError):
            DDR.summarize_rows([dict(rows[1],ticks=65536)],95,ddr_rows=[v])
        with self.assertRaises(ValueError):
            DDR.summarize_rows(rows,95)
        with self.assertRaises(ValueError):
            DDR.summarize_rows(rows,95,ddr_rows=[v],unbound_s=[10])

    def test_idle_pairs_use_only_the_original_low_fields(self):
        s = self.snap[5]
        row = packet(s, 1, votes=(60000, 50000, 40000, 9000))
        main = DDR.summarize_rows([DDR.decode(row, s)], 95)
        fields = {2:5, 3:5000, 4:1, 5:2, 7:1, 9:1, 10:5000,
                  14:int.from_bytes(s[252:256], 'little')}
        raw = update(b'TBG2IDL2' + bytes(56), fields)
        detail = IDL2.summarize_rows([IDL2.decode(raw, s)], 95)
        IDL2.validate_governor(detail, main)
        changed = update(raw, {4:2})
        with self.assertRaises(ValueError):
            IDL2.validate_governor(IDL2.summarize_rows([IDL2.decode(changed, s)], 95), main)

    def test_join_and_checkpoint(self):
        full = slots({t:packet(s,t//5, votes=(t,0,0,0)) for t,s in self.snap.items()})
        prefix = DDR.merge(DDR.EMPTY, full, 10)
        self.assertEqual(prefix, full[:128]+bytes(1024))
        self.assertEqual(DDR.merge(prefix,full,90),full)
        self.assertEqual(DDR.merge(prefix,DDR.EMPTY,15),prefix)
        with self.assertRaises(ValueError):
            DDR.merge(prefix,slots({10:packet(self.snap[10],2,votes=(11,0,0,0))}),10)
        DDR.checkpoint(self.root,prefix)
        target = self.root/'governor_history.bin'
        with mock.patch.object(Path,'replace',side_effect=OSError('interrupted')), self.assertRaises(OSError):
            DDR.checkpoint(self.root,full)
        self.assertEqual(target.read_bytes(),prefix)
        self.assertFalse(list(self.root.glob('*.part')))
        for bad in (bytearray(full),full[:-1],full+b'x',full[64:]+bytes(64)):
            with self.assertRaises(ValueError):
                DDR.checkpoint(self.root,bad)
        self.assertEqual(target.read_bytes(),prefix)


if __name__ == '__main__':
    unittest.main()
