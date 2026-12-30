# SPDX-License-Identifier: BSD-2-Clause-Patent
"""SYS1 wire format, anonymous SUM4 binding and one-boot interval coverage."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import tb321fu_ipados27_startup_stats as startup

FIELDS = ('faults pageins cow_faults messages_sent messages_received syscalls_mach syscalls_unix csw '
          'root_reads root_read_us data_reads data_read_us data_writes data_write_us data_syncs '
          'data_sync_us ufs_irqs ufs_irq_sleeps vm_faults vm_pageins vm_pageouts vm_cow_faults '
          'vm_zero_fill vm_compressions vm_decompressions').split()
STARTS = (5, 13, 15, 21, 23, 30)
NAMES = ('launchd', 'root', 'data', 'ufs', 'vm')


def update(block, fields):
    raw = bytearray(block)
    for i, v in fields.items():
        struct.pack_into('<I', raw, i * 4, v)
    struct.pack_into('<I', raw, len(raw)-4, zlib.crc32(raw[:-4]))
    return bytes(raw)


def triple(t, ms=None, launchd=1, marker=0):
    def record(tag, fields):
        header = {2: t, 3: t*1000 if ms is None else ms}
        return update(tag + bytes(248), {**header, **fields})

    primary = record(b'TBG2SUM4', {4: 0x41, 5: (5000 << 16) | (t // 5), 7: marker})
    link = int.from_bytes(primary[252:], 'little')
    aux = record(b'TBG2AUX5', {62: link})
    radio = record(b'TBG2RAD1', {4: launchd, 5: 901234567, 15: 901234568, 62: link})
    return primary + aux + radio


def packet(snapshot, mask=31, fields=None):
    t, ms = struct.unpack_from('<II', snapshot, 8)
    values = {2: t, 3: ms, 4: mask, 30: int.from_bytes(snapshot[252:256], 'little')}
    for bit in range(5):
        if mask & (1 << bit):
            for j in range(STARTS[bit], STARTS[bit+1]):
                values[j] = j * ms
    return update(b'TBG2SYS1' + bytes(120), {**values, **(fields or {})})


class StartupStats(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def history(self, *entries):
        raw = bytearray(18*128)
        for snapshot, row in entries:
            t = int.from_bytes(snapshot[8:12], 'little')
            (self.folder / f't{t:03}.bin').write_bytes(snapshot)
            pos = (t // 5 - 1) * 128
            raw[pos:pos+128] = row
        return bytes(raw)

    def test_complete_binding_and_anonymity(self):
        snaps = [triple(t) for t in range(5, 91, 5)]
        raw = self.history(*((s, packet(s)) for s in snaps))
        self.assertEqual(startup.HISTORY_BYTES, 2304)
        self.assertEqual(startup.EMPTY, bytes(2304))
        got = startup.summarize(raw, self.folder, 95)
        self.assertEqual(got.keys(), {'complete', 'samples_s', 'observations', 'intervals', 'unbound_s'})
        self.assertTrue(got['complete'])
        self.assertEqual(got['samples_s'], list(range(5, 91, 5)))
        self.assertEqual(got['unbound_s'], [])
        self.assertEqual(len(got['intervals']), 17)
        counters = {name: i * 5000 for i, name in enumerate(FIELDS, 5)}
        self.assertEqual(got['observations'][0],
                         dict(t=5, elapsed_ms=5000, group_mask=31, counters=counters))
        for item in got['intervals']:
            self.assertTrue(item['comparable'])
            self.assertEqual(item['delta'], counters)
            self.assertEqual(item['group_issues'], {})
        text = json.dumps(got)
        self.assertEqual(got, json.loads(text))
        for private in ('90123456', 'pid', 'address', 'path', 'cpu_', str(self.folder)):
            self.assertNotIn(private, text.lower())
        self.assertFalse(startup.summarize(raw, self.folder, 90)['complete'])
        for duration in (0, True, -1, 95.0):
            with self.assertRaises(ValueError):
                startup.summarize(raw, self.folder, duration)

    def test_anchors_task_identity_and_crcs(self):
        s = triple(5)
        row = packet(s)
        for bad in (s[:-1], s + b'x', bytearray(s), triple(10), triple(5, 5001),
                    triple(5, marker=1), triple(5, launchd=0), triple(5, launchd=7)):
            with self.assertRaises(ValueError):
                startup.decode(row, bad)
        for off in (0, 256, 512):
            broken = bytearray(s)
            broken[off+100] ^= 1
            with self.assertRaises(ValueError):
                startup.decode(row, bytes(broken))
        for off in (256, 512):
            for changes in ({2: 10}, {3: 4999}, {62: 0}):
                changed = update(s[off:off+256], changes)
                with self.assertRaises(ValueError):
                    startup.decode(row, s[:off] + changed + s[off+256:])
        absent = triple(5, launchd=7)
        self.assertNotIn('faults', startup.decode(packet(absent, 30), absent)['counters'])

    def test_masks_saturation_and_wire_shape(self):
        s = triple(5)
        row = packet(s)
        for bad in (row[:-1], row + b'x', bytearray(row), row[:-1] + bytes([row[-1] ^ 1]),
                    update(row, {0: 0}), update(row, {1: 0}), update(row, {2: 0}),
                    update(row, {3: 0}), update(row, {4: 32}), update(row, {30: 0})):
            with self.assertRaises(ValueError):
                startup.decode(bad, s)
        for bit in range(5):
            missing = packet(s, 31 ^ (1 << bit))
            counters = startup.decode(missing, s)['counters']
            for i in range(STARTS[bit], STARTS[bit+1]):
                self.assertNotIn(FIELDS[i-5], counters)
                with self.assertRaises(ValueError):
                    startup.decode(update(missing, {i: 1}), s)
                ceiling = 0x7ffffffe if bit == 0 else 0xffffffff
                self.assertEqual(startup.decode(update(row, {i: ceiling}), s)['counters'][FIELDS[i-5]],
                                 ceiling)
                if not bit:
                    for invalid in (0x7fffffff, 0x80000000, 0xffffffff):
                        with self.assertRaises(ValueError):
                            startup.decode(update(row, {i: invalid}), s)
        zero = startup.decode(update(row, {i: 0 for i in range(5, 30)}), s)
        self.assertEqual(zero['counters'], dict.fromkeys(FIELDS, 0))
        self.assertEqual(startup.decode(packet(s, 0), s)['counters'], {})

    def test_missing_or_regressed_group_has_no_delta(self):
        a, b = triple(5), triple(10)
        for bit, group in enumerate(NAMES):
            for reason, row in (('missing_group', packet(b, 31 ^ (1 << bit))),
                                ('counter_regression', packet(b, fields={STARTS[bit+1]-1: 1}))):
                raw = self.history((a, packet(a)), (b, row))
                report = startup.summarize(raw, self.folder, 95)
                self.assertFalse(report['complete'])
                item, = report['intervals']
                self.assertFalse(item['comparable'])
                self.assertEqual(item['issues'], [reason])
                self.assertEqual(item['group_issues'], {group: reason})
                lost = FIELDS[STARTS[bit]-5:STARTS[bit+1]-5]
                self.assertEqual(set(item['delta']), set(FIELDS)-set(lost))
        # A single unavailable or regressed counter also disqualifies a full prefix.
        snaps = [triple(t) for t in range(5, 91, 5)]
        for bad in (packet(snaps[-1], 30), packet(snaps[-1], fields={29: 0})):
            raw = self.history(*((s, packet(s)) for s in snaps))[:-128] + bad
            self.assertFalse(startup.summarize(raw, self.folder, 95)['complete'])

    def test_elapsed_boundaries_gaps_and_concurrent_io(self):
        a = triple(5)
        for ms in (1, 5000, 8999, 9000, 11000, 11001):
            b = triple(10, ms)
            # Concurrent I/O timers can legitimately exceed the elapsed interval.
            fixed = {i: i * 10000 for i in range(5, 30)}
            fixed[14] = 70000000
            raw = self.history((a, packet(a)), (b, packet(b, fields=fixed)))
            item, = startup.summarize(raw, self.folder, 95)['intervals']
            if ms in (9000, 11000):
                self.assertTrue(item['comparable'])
                self.assertEqual(item['delta']['root_read_us'], 70000000 - 14 * 5000)
            else:
                self.assertEqual(item['issues'], ['elapsed_outlier'])
                self.assertFalse(item['comparable'])
                self.assertEqual(item['delta'], {})
        b, c = triple(10), triple(15)
        raw = self.history((a, packet(a)), (b, packet(b)), (c, packet(c)))
        (self.folder/'t010.bin').unlink()
        report = startup.summarize(raw, self.folder, 95)
        self.assertEqual(report['unbound_s'], [10])
        self.assertEqual(report['samples_s'], [5, 15])
        item, = report['intervals']
        self.assertEqual(item['issues'], ['gap'])
        self.assertFalse(item['comparable'])
        self.assertEqual(item['delta'], {})
        (self.folder/'t010.bin').write_bytes(triple(10, marker=8))
        with self.assertRaises(ValueError):
            startup.summarize(raw, self.folder, 95)

    def test_prefix_merge_and_atomic_checkpoint(self):
        a, b = triple(85), triple(90)
        raw = bytes(16*128) + packet(a) + packet(b)
        first = startup.merge(startup.EMPTY, raw, 85)
        self.assertEqual(first, raw[:-128] + bytes(128))
        self.assertEqual(startup.merge(first, startup.EMPTY, 90), first)
        self.assertEqual(startup.merge(first, raw, 90), raw)
        self.assertEqual(startup.merge(startup.EMPTY, raw, 0), startup.EMPTY)
        for bad in (raw[:-1], raw + b'x', bytearray(raw), raw[:-128] + packet(a),
                    raw[:-128] + packet(b, 0, {29: 1}), raw[:-128] + packet(b, fields={4: 32}),
                    raw[:-128] + packet(b, fields={5: 0x7fffffff}), raw[:-1]+bytes([raw[-1] ^ 1])):
            with self.assertRaises(ValueError):
                startup.merge(startup.EMPTY, bad, 85)
            with self.assertRaises(ValueError):
                startup.merge(bad, startup.EMPTY, 85)
            with self.assertRaises(ValueError):
                startup.checkpoint(self.folder, bad)
        collision = bytes(16*128) + packet(a, fields={6: 0}) + packet(b)
        with self.assertRaises(ValueError):
            startup.merge(first, collision, 90)
        dest = self.folder / 'startup_history.bin'
        startup.checkpoint(self.folder, first)
        with mock.patch.object(Path, 'replace', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                startup.checkpoint(self.folder, raw)
        self.assertEqual(dest.read_bytes(), first)
        self.assertEqual(list(self.folder.glob('*.part')), [])
        startup.checkpoint(self.folder, raw)
        self.assertEqual(dest.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
