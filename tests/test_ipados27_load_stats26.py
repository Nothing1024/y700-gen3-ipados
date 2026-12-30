# SPDX-License-Identifier: BSD-2-Clause-Patent
"""CPU1 masks, real SUM4+AUX5+RAD1 binding, coverage and discontinuity handling."""
import json
from pathlib import Path
import runpy
import struct
import sys
import unittest
import zlib

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / 'scripts'))
from tb321fu_ipados27_load_stats import CORES, SERVICES, decode, summarize_load

snapshot = runpy.run_path(str(TESTS / 'test_ipados27_results25.py'))['snapshot']


def update(data, fields):
    block = bytearray(data)
    for i, value in fields.items():
        struct.pack_into('<I', block, i * 4, value)
    struct.pack_into('<I', block, len(block) - 4, zlib.crc32(block[:-4]))
    return bytes(block)


def triple(t, ms=None):
    # Nonzero synthetic radio service fields must never reach the CPU1 report.
    raw = snapshot(t, radio={i: 901000000 + i for i in range(4, 16)})
    if ms is None:
        return raw
    primary = update(raw[:256], {3: ms})
    anchor = struct.unpack_from('<I', primary, 252)[0]
    return primary + b''.join(update(raw[i:i+256], {3: ms, 62: anchor}) for i in (256, 512))


def packet(s, cores=0xff, precise=1, services=0x3f):
    t, ms = struct.unpack_from('<II', s, 8)
    words = [0] * 48
    words[:2] = struct.unpack('<2I', b'TBG2CPU1')
    words[2:7] = (t, ms, cores, precise, services)
    for i in range(8):
        if cores & (1 << i):
            words[8 + 3*i:11 + 3*i] = [ms * 200, ms * 100, ms * 700]
            words[32 + i] = ms * (i + 1)
    for i in range(6):
        if services & (1 << i):
            words[40 + i] = (i + 1) * ms
    words[46] = struct.unpack_from('<I', s, 252)[0]
    return update(struct.pack('<48I', *words), {})


def row(t, ms=None, fields=None, **kwargs):
    s = triple(t, ms)
    return decode(update(packet(s, **kwargs), fields or {}), s)


class Cpu1Packet(unittest.TestCase):
    def test_layout_and_anonymity(self):
        r = row(5, fields={8: 0, 9: 1500000, 31: 3500001, 40: 0})
        self.assertEqual((r['t'], r['elapsed_ms'], r['core_mask'], r['precise'], r['service_mask']),
                         (5, 5000, 255, True, 63))
        self.assertEqual(tuple(r['cores']), CORES)
        self.assertEqual(r['cores']['cpu0'], dict(active_us=1500000, user_us=0, system_us=1500000,
                                                idle_us=3500000, idle_count=5000))
        self.assertEqual(r['cores']['cpu7'], dict(active_us=1500000, user_us=1000000, system_us=500000,
                                                idle_us=3500001, idle_count=40000))
        self.assertEqual(r['services_us'], dict(launchd=0, backboardd=10000, SpringBoard=15000,
                                                lockdownd=20000, wifid=25000, bluetoothd=30000))
        self.assertEqual(tuple(r['services_us']), SERVICES)
        encoded = json.dumps(summarize_load([r, row(10)], 20))
        self.assertNotIn('9010000', encoded)
        self.assertNotIn('pid', encoded.lower())

    def test_mask_absence_and_nonzero_payload(self):
        s = triple(85)
        for i in range(8):
            raw = packet(s, cores=255 ^ (1 << i))
            self.assertNotIn('cpu'+str(i), decode(raw, s)['cores'])
            for j in (8 + i*3, 9 + i*3, 10 + i*3, 32 + i):
                with self.assertRaises(ValueError):
                    decode(update(raw, {j: 1}), s)
        for i in range(6):
            raw = packet(s, services=63 ^ (1 << i))
            self.assertNotIn(SERVICES[i], decode(raw, s)['services_us'])
            with self.assertRaises(ValueError):
                decode(update(raw, {40 + i: 1}), s)
        empty = row(10, cores=0, services=0, precise=0)
        self.assertEqual(empty['cores'], {})
        self.assertEqual(empty['services_us'], {})
        self.assertFalse(empty['precise'])

    def test_crc_sizes_anchors_and_reserved_words(self):
        s = triple(85)
        raw = packet(s)
        for bad in (raw[:-1], raw+b'\0', None, bytearray(raw)):
            with self.assertRaises(ValueError):
                decode(bad, s)
        for bad in (s[:-1], s+b'\0', triple(90), None, bytearray(s)):
            with self.assertRaises(ValueError):
                decode(raw, bad)
        for i in range(192):
            bad = bytearray(raw)
            bad[i] ^= 1
            with self.assertRaises(ValueError):
                decode(bytes(bad), s)
        for i, value in ((0, 0), (1, 0), (2, 90), (3, 85001), (4, 256), (5, 2),
                         (6, 64), (7, 1), (46, 0)):
            with self.subTest(index=i), self.assertRaises(ValueError):
                decode(update(raw, {i: value}), s)
        for t in (0, 1, 6, 89, 95):
            with self.assertRaises(ValueError):
                row(t)
        with self.assertRaises(ValueError):
            row(5, ms=0)

    def test_real_triple_crc_and_cross_binding(self):
        s = triple(45)
        raw = packet(s)
        for offset in (0, 256, 512):
            for at in (0, 7, 9, 12, 30, 249, 255):
                broken = bytearray(s)
                broken[offset + at] ^= 1
                with self.assertRaises(ValueError):
                    decode(raw, bytes(broken))
        for start in (256, 512):
            for ix in (0, 2, 3, 62):
                other = update(s[start:start+256], {ix: 1})
                with self.assertRaises(ValueError):
                    decode(raw, s[:start]+other+s[start+256:])
        # Both triples pass their own CRC checks, with equal t and elapsed time.
        other = snapshot(45, transfer=1, status=0)
        with self.assertRaises(ValueError):
            decode(raw, other)
        with self.assertRaises(ValueError):
            decode(packet(other), s)


class Cpu1Intervals(unittest.TestCase):
    def test_rates_use_elapsed_and_cpu_accounting(self):
        a, b = row(55), row(60, ms=60335, fields={40: 1})
        result = summarize_load(json.loads(json.dumps([a, b])), 70)
        self.assertTrue(result['complete'])
        self.assertEqual(result['samples_s'], [55, 60])
        span, = result['intervals']
        self.assertTrue(span['comparable'])
        self.assertIs(span['precise'], True)
        self.assertEqual(span['elapsed_ms'], 5335)
        self.assertEqual(span['cores']['cpu2'], dict(active_us=1600500, user_us=1067000, system_us=533500,
                                                    idle_us=3734500, idle_count=16005, busy_pct=30.0,
                                                    idle_entries_per_s=3000.0))
        self.assertEqual(span['total']['busy_pct'], 30.0)
        self.assertEqual(span['total']['user_us'], 8536000)
        self.assertEqual(span['total']['active_us'], 12804000)
        self.assertEqual(span['total']['idle_entries_per_s'], 36000.0)
        self.assertNotIn('services_us', span)
        self.assertEqual(result['observations'][1]['services_us']['launchd'], 1)

    def test_combined_accounting_never_publishes_a_split(self):
        # CPU0 uses XNU's all-active-in-one-word encoding. The other CPUs
        # carry a nonzero second word too, which must still contribute.
        a = row(85, precise=0, fields={8: 25500000, 9: 0})
        b = row(90, precise=0, fields={8: 27000000, 9: 0})
        result = summarize_load(json.loads(json.dumps([a, b])), 95)
        self.assertTrue(result['complete'])
        self.assertEqual(result['samples_s'], [85, 90])
        self.assertEqual(a['cores']['cpu0'], dict(active_us=25500000, idle_us=59500000, idle_count=85000))
        span, = result['intervals']
        self.assertIs(span['precise'], False)
        self.assertTrue(span['comparable'])
        self.assertEqual(span['total'], dict(active_us=12000000, idle_us=28000000,
                                            idle_count=180000, busy_pct=30.0))
        for i, name in enumerate(CORES):
            self.assertEqual(span['cores'][name], dict(active_us=1500000, idle_us=3500000,
                                                      idle_count=(i+1)*5000, busy_pct=30.0))
        for key in ('user_us', 'system_us'):
            self.assertNotIn(key, json.dumps(result))
            a['cores']['cpu0'][key] = 0
            with self.assertRaises(ValueError):
                summarize_load([a, b], 95)
            del a['cores']['cpu0'][key]

    def test_precision_transition_is_a_boundary(self):
        for initial in (0, 1):
            a = row(80, precise=initial)
            b = row(85, precise=1-initial)
            c = row(90, precise=1-initial)
            first = summarize_load([a, b], 95)
            self.assertFalse(first['complete'])
            self.assertEqual(first['intervals'][0]['issues'], ['precision_change'])
            self.assertNotIn('total', first['intervals'][0])
            result = summarize_load([a, b, c], 95)
            self.assertTrue(result['complete'])
            self.assertEqual([i['comparable'] for i in result['intervals']], [False, True])
            self.assertIs(result['intervals'][1]['precise'], bool(1-initial))

    def test_combined_counter_bounds_and_consistency(self):
        maximum = row(85, precise=0, fields={8: 0xffffffff, 9: 0xffffffff})
        self.assertEqual(maximum['cores']['cpu0']['active_us'], 2 * 0xffffffff)
        self.assertFalse(summarize_load([maximum, row(90, precise=0)], 95)['complete'])
        for fields, issue in (({8: 0, 9: 0}, 'counter_regression'), ({10: 0}, 'counter_regression'),
                              ({32: 0}, 'counter_regression'), ({10: 0xffffffff}, 'time_outlier'),
                              ({32: 0xffffffff}, 'idle_count_outlier')):
            bad = row(90, precise=0, fields=fields)
            result = summarize_load([row(85, precise=0), bad], 95)
            self.assertFalse(result['complete'])
            self.assertEqual(result['intervals'][0]['core_issues']['cpu0'], [issue])
        forged = row(90)
        forged['cores']['cpu0']['active_us'] += 1
        with self.assertRaises(ValueError):
            summarize_load([row(85), forged], 95)

    def test_incomparable_intervals_keep_evidence(self):
        cases = [
            ('missing_core', row(90, cores=0xfb)),
            ('precision_change', row(90, precise=0)),
            ('elapsed_outlier', row(90, ms=92500)),
            ('idle_count_outlier', row(90, fields={39: 0xffffffff})),
            ('time_outlier', row(90, fields={29: 0xffffffff})),
            ('time_outlier', row(90, fields={8: 17000000, 9: 8500000, 10: 59500000})),
        ]
        for field in (8, 12, 31, 32):
            cases.append(('counter_regression', row(90, fields={field: 1})))
        for reason, current in cases:
            with self.subTest(reason=reason):
                result = summarize_load([row(85), current], 95)
                self.assertFalse(result['complete'])
                self.assertEqual(result['observations'][-1], current)
                span, = result['intervals']
                self.assertIn(reason, span['issues'])
                self.assertNotIn('total', span)
                self.assertNotIn('cores', span)

    def test_no_bridge_after_bad_point_or_gap(self):
        for middle in ([row(85, cores=0xfe)], []):
            result = summarize_load([row(80), *middle, row(90)], 95)
            self.assertFalse(result['complete'])
            self.assertEqual(result['samples_s'], [80, 90])
            self.assertTrue(all(not s['comparable'] for s in result['intervals']))
        result = summarize_load([row(65), row(75), row(80), row(85)], 95)
        self.assertTrue(result['complete'])
        self.assertEqual([s['comparable'] for s in result['intervals']], [False, True, True])
        self.assertEqual(result['intervals'][0]['issues'], ['gap'])

    def test_coverage_and_strict_time_order(self):
        for rows in ([], [row(90)], [row(75), row(80)], [row(75), row(80), row(85, cores=0xfe)]):
            self.assertFalse(summarize_load(rows, 95)['complete'])
        for rows in ([row(90), row(85)], [row(80), row(80)],
                     [row(80), row(85, ms=80000)], [row(80), row(85, ms=79999)]):
            with self.assertRaises(ValueError):
                summarize_load(rows, 95)
        self.assertTrue(summarize_load([row(80, services=0), row(85, services=0)], 95)['complete'])

    def test_unexpected_fields_not_forwarded(self):
        for path in ((), ('cores',), ('cores', 'cpu0'), ('services_us',)):
            r = row(80)
            obj = r
            for key in path:
                obj = obj[key]
            obj['unexpected'] = 1
            with self.assertRaises(ValueError):
                summarize_load([r, row(85)], 95)


if __name__ == '__main__':
    unittest.main()
