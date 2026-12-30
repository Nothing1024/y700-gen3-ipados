# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pure Python wire tests for v11. No toolchain, media files or device needed."""
import json
from pathlib import Path
import runpy
import struct
import unittest
import zlib


WIRE = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'tools/tb321fu-frame27/protocol.py'))
PARSE, MEMORY = WIRE['parse_frame_stream'], WIRE['parse_frame_memory']
BLOCKS = ('adaptive264-0', 'notify264-0', 'notify264-15', 'adaptive264-15',
          'notify265-0', 'adaptive265-0', 'adaptive265-15', 'notify265-15')
STEPS = tuple(('main qualify sample allocate h264 h264-0 h264-15 h264-29 '
               'hevc hevc-0 hevc-15 hevc-29 closed metal target').split()) + BLOCKS + ('done',)
SAMPLE = (45, 74200, 63100)
MAX = (1 << 32) - 1


def line(item):
    return json.dumps(item, separators=(',', ':')).encode('ascii') + b'\n'


def prefix(v=11, last='done', sample=SAMPLE, us=25000000, host=False):
    data = []
    for step in STEPS[:STEPS.index(last)+1]:
        row = dict(v=v, step=step, us=us, kb=MAX)
        if step == 'main':
            row['p'] = 'macos' if host else 'ipados'
        if step == 'sample':
            row.update(t=sample[0], cpu_mc=sample[1], gpu_mc=sample[2])
        data.append(line(row))
    return b''.join(data)


def movie(v, i, poll, drawn=0, fault=None, frames=30, packed=30):
    length = 3686400 if v == 11 else 921600
    table = 'FULL_' if v == 11 else ''
    rgba = WIRE[table + 'RGBA_PREFIX'][i]
    readback = fault == 'readback'
    stage = fault or {0: 'prepared', 15: 'partial', 30: 'ok'}[drawn]
    bad = drawn if readback else packed if fault in ('pack', 'convert') else -1
    row = dict(codec=264+i, stage=stage, error=0, frames=frames, crc32=WIRE['PREFIX'][i][frames],
               packed=packed, packed_bytes=WIRE[table + 'PACKED_PREFIX'][i][packed],
               source_crc32=rgba[packed], drawn=drawn, readback_crc32=rgba[drawn],
               checked=(drawn+readback)*length, mismatches=length if readback else 0, failed_frame=bad,
               decode_us=50000 if frames else 0, draw_us=22000*drawn + int(readback),
               max_draw_us=22000 if drawn else 0, slow_frames=0,
               prep_us=1200*drawn, submit_us=4000*drawn, wait_us=14000*drawn, verify_us=2000*drawn,
               prefetch_us=0, prefetched=0, max_metal_us=18000 if drawn else 0, slow_metal_frames=0)
    if poll:
        row.update(sleep_us=10000*drawn, sleep_calls=10*drawn, max_sleep_us=1000 if drawn else 0,
                   sleep_over_5ms=0)
    else:
        row.update(notify_us=10000*drawn, notify_calls=drawn, max_notify_us=10000 if drawn else 0,
                   notify_timeouts=0, notify_immediate=0, notify_fallback=0)
    return row


def report(v=11, stop=None, offset=0):
    r = dict(platform='ipados', version=v, ok=stop is None, t=SAMPLE[0], cpu_mc=SAMPLE[1], gpu_mc=SAMPLE[2],
             status='ok' if not stop else 'readback', stage='ok', elapsed_us=2740000, clips=[], baseline=[])
    before = BLOCKS if not stop else BLOCKS[:BLOCKS.index(stop)]
    for group, label in (('clips', 'notify'), ('baseline', 'adaptive')):
        for i in range(2):
            name = label + str(264+i) + '-'
            fault = 'readback' if stop and stop.startswith(name) else None
            count = sum(15 for s in before if s.startswith(name)) + (offset if fault else 0)
            r[group].append(movie(v, i, group == 'baseline', count, fault))
    if v == 10:
        r['color_us'] = [[800, 900, 810, 930, 4100], [880, 300, 850, 240, 3400]]
    return r


def during_decode(i, j, fault):
    r = report()
    r.update(ok=False, status=fault, stage='idle')
    for group in ('clips', 'baseline'):
        for k in range(2):
            packed = 30 if k < i else j if k == i else 0
            stage = 'prepared' if k < i else fault if k == i else 'skipped'
            r[group][k] = movie(11, k, group == 'baseline', fault=stage,
                                frames=packed+int(k == i), packed=packed)
    step = ('h264', 'hevc')[i] + '-' + str(29 if j == 29 else j//15*15)
    return step, r


def upper_bound():
    # Overestimate even mutually exclusive failure states. The payload is a
    # width budget, deliberately NOT a valid/attainable result.
    r = report()
    r.update(ok=False, status='readback', stage='framework', elapsed_us=37999999, cpu_mc=150000, gpu_mc=-40000)
    for c in r['clips'] + r['baseline']:
        c.update(stage='readback', error=-2147483648, crc32=MAX, source_crc32=MAX, readback_crc32=MAX,
                 packed_bytes=184070, mismatches=3686400, failed_frame=29, slow_frames=30,
                 max_metal_us=999999, slow_metal_frames=30)
        for k in ('decode_us', 'draw_us', 'max_draw_us', 'prep_us', 'submit_us', 'wait_us', 'verify_us'):
            c[k] = 37999999
        if 'notify_us' in c:
            c.update(notify_us=37999999, notify_calls=MAX, max_notify_us=999999,
                     notify_timeouts=MAX, notify_immediate=30, notify_fallback=30)
        else:
            c.update(sleep_us=37999999, sleep_calls=MAX, max_sleep_us=999999, sleep_over_5ms=MAX)
    return prefix(11, sample=(55, 150000, -40000), us=37999999) + line(r)


class Full720(unittest.TestCase):
    def test_reference_tables(self):
        # CRCs of the separate full-size reference generator's little-endian
        # uint32 vectors. This catches a wrong internal prefix, not just totals.
        for field, n, expected in (
                ('FULL_RGBA_FRAME', 30, (0x069a57f4, 0x35c46ed4)),
                ('FULL_RGBA_PREFIX', 31, (0x7271018d, 0x6520d8ac)),
                ('FULL_PACKED_SIZES', 30, (0xf3ebc879, 0x2ba9855a))):
            self.assertEqual(tuple(zlib.crc32(struct.pack(f'<{n}I', *row)) for row in WIRE[field]), expected)
        sizes = WIRE['FULL_PACKED_SIZES']
        self.assertEqual(WIRE['FULL_PACKED_PREFIX'],
                         tuple(tuple(sum(s[:n]) for n in range(31)) for s in sizes))
        self.assertEqual((sum(sizes[0]), sum(sizes[1]), max(map(max, sizes))), (1548, 182522, 6980))
        self.assertEqual((WIRE['LENGTH'], WIRE['FULL_LENGTH']), (921600, 3686400))

    def test_v9_v10_v11_are_distinct(self):
        for v in (9, 10, 11):
            r = report(v)
            raw = prefix(v) + line(r)
            self.assertEqual(PARSE(raw), r)
            self.assertEqual(tuple(MEMORY(raw)), STEPS)
            length = 110592000 if v == 11 else 27648000
            self.assertTrue(all(c['checked'] == length for c in r['clips']+r['baseline']))
            for foreign in ({9, 10, 11} - {v}):
                with self.assertRaises(ValueError):
                    PARSE(prefix(foreign) + line(r))
            if v == 10:
                del r['color_us']
            else:
                r['color_us'] = report(10)['color_us']
            with self.assertRaises(ValueError):
                PARSE(prefix(v) + line(r))
            for group in ('clips', 'baseline'):
                for field in ('checked', 'source_crc32', 'readback_crc32', 'packed_bytes'):
                    bad = report(v)
                    bad[group][1][field] = report(9 if v == 11 else 11)[group][1][field]
                    with self.assertRaises(ValueError):
                        PARSE(prefix(v) + line(bad))
            # Both groups are consistent with each other, but from the other resolution.
            low = report(9 if v == 11 else 11)
            with self.assertRaises(ValueError):
                PARSE(prefix(v) + line(dict(report(v), clips=low['clips'], baseline=low['baseline'])))

    def test_all_drawing_failures(self):
        for v in (9, 10, 11):
            for block, step in enumerate(BLOCKS):
                for j in range(15):
                    r = report(v, step, j)
                    raw = prefix(v, step) + line(r)
                    self.assertEqual(PARSE(raw), r)
                    with self.assertRaises(ValueError):
                        PARSE(prefix(v, BLOCKS[(block+1) % len(BLOCKS)]) + line(r))
                    failed = next(m for m in r['clips'] + r['baseline'] if m['failed_frame'] >= 0)
                    failed['mismatches'] += 1
                    with self.assertRaises(ValueError):
                        PARSE(prefix(v, step) + line(r))

    def test_decode_to_pack_boundaries(self):
        for fault in ('convert', 'pack'):
            for i in range(2):
                for j in range(30):
                    step, r = during_decode(i, j, fault)
                    self.assertEqual(PARSE(prefix(11, step) + line(r)), r)
                    # Even if both sides claim identical metadata, the
                    # unverified failing frame cannot be credited as packed.
                    for group in ('baseline', 'clips'):
                        c = r[group][i]
                        c.update(packed=j+1, packed_bytes=WIRE['FULL_PACKED_PREFIX'][i][j+1],
                                 source_crc32=WIRE['FULL_RGBA_PREFIX'][i][j+1])
                    with self.assertRaises(ValueError):
                        PARSE(prefix(11, step) + line(r))
                    step, r = during_decode(i, j, fault)
                    if j:
                        for group in ('baseline', 'clips'):
                            r[group][i]['source_crc32'] = WIRE['RGBA_PREFIX'][i][j]
                        with self.assertRaises(ValueError):
                            PARSE(prefix(11, step) + line(r))

    def test_prefix_only_gaps_and_duplicates(self):
        lines = prefix().splitlines(keepends=True)
        for i, step in enumerate(STEPS):
            partial = prefix(11, step)
            item = PARSE(partial)
            self.assertEqual((item['version'], item['ok'], item['stage'], item['status']),
                             (11, False, step, 'interrupted'))
            self.assertNotIn('clips', item)
            self.assertEqual(tuple(MEMORY(partial)), STEPS[:i+1])
            for replacement in ([], [lines[i], lines[i]], [lines[i].replace(b'"v":11', b'"v":9')]):
                with self.assertRaises(ValueError):
                    PARSE(b''.join(lines[:i]+replacement+lines[i+1:]) + line(report()))
        raw = prefix() + line(report())
        for data in (raw[:-1], raw+b'\n', raw+line(report()), raw.replace(b'"v":11', b'"v":12'),
                     raw.replace(b'"us":25000000', b'"us":38000000', 1),
                     raw.replace(b'"kb":4294967295', b'"kb":4294967296', 1),
                     raw.replace(b'"packed":30', b'"packed":30,"packed":30', 1)):
            with self.assertRaises(ValueError):
                PARSE(data)

    def test_integer_and_timing_bounds(self):
        for field, value in (('packed', 31), ('drawn', 31), ('frames', 31), ('checked', 1 << 32),
                             ('source_crc32', True), ('packed_bytes', 182522.0), ('crc32', 0),
                             ('notify_calls', 1921), ('notify_fallback', 31), ('prefetched', 1),
                             ('notify_us', 420001), ('draw_us', 660001)):
            r = report()
            r['clips'][1][field] = value
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(r))
        for elapsed in (2740000, 5999999):
            self.assertTrue(PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))['ok'])
        for elapsed in (2739999, 6000000, 38000000, True):
            with self.assertRaises(ValueError):
                PARSE(prefix() + line(dict(report(), elapsed_us=elapsed)))
        late = dict(report(), ok=False, status='timeout', elapsed_us=37999999)
        self.assertFalse(PARSE(prefix() + line(late))['ok'])
        with self.assertRaises(ValueError):
            PARSE(prefix() + line(dict(late, elapsed_us=38000000)))

    def test_eligibility_and_host_limits(self):
        for sample in ((45,1,1), (50,79999,79999), (55,70000,51200)):
            r = dict(report(), t=sample[0], cpu_mc=sample[1], gpu_mc=sample[2])
            self.assertTrue(PARSE(prefix(sample=sample, us=37999999) + line(r))['ok'])
        for sample in ((40,1,1), (60,1,1), (45,80000,1), (45,1,80000), (55,0,0), (0,0,0)):
            with self.assertRaises(ValueError):
                PARSE(prefix(sample=sample))
        for sample, reason in (((0,0,0), 'snapshot'), ((55,80000,-40000), 'thermal')):
            r = dict(report(), status=reason, stage='idle', ok=False, t=sample[0], cpu_mc=sample[1],
                     gpu_mc=sample[2], elapsed_us=0)
            for group in ('baseline', 'clips'):
                r[group] = [movie(11, i, group == 'baseline', fault='skipped', frames=0, packed=0)
                            for i in range(2)]
            self.assertEqual(PARSE(prefix(last='sample', sample=sample) + line(r)), r)
        host = line(dict(report(), platform='macos', t=0, cpu_mc=0, gpu_mc=0))
        host_stream = prefix(sample=(0,0,0), us=7999999, host=True) + host
        self.assertTrue(WIRE['_parse_stream'](host_stream, host=True)['ok'])
        with self.assertRaises(ValueError):
            WIRE['_parse_stream'](prefix(sample=(0,0,0), us=8000000, host=True)+host, host=True)
        with self.assertRaises(ValueError):
            PARSE(host_stream)

    def test_wire_size(self):
        raw = prefix() + line(report())
        self.assertLessEqual(len(upper_bound()), 4096)
        self.assertEqual(PARSE(raw.rjust(4096)), report())
        with self.assertRaises(ValueError):
            PARSE(raw.rjust(4097))


if __name__ == '__main__':
    unittest.main()
