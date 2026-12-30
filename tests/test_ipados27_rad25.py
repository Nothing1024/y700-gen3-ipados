# SPDX-License-Identifier: BSD-2-Clause-Patent
import runpy
import struct
import sys
import tomllib
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import tb321fu_ipados27_gate2 as gate

decoder = runpy.run_path(str(ROOT / "scripts/decode-tb321fu-ipados27.py"))


def block(tag, fields):
    buf = bytearray(256)
    buf[:8] = tag
    for k, v in {2: 10, 3: 10020, **fields}.items():
        struct.pack_into("<I", buf, 4 * k, v)
    struct.pack_into("<I", buf, 252, zlib.crc32(buf[:252]))
    return bytes(buf)


def sample():
    primary = block(b"TBG2SUM4", {5: 5000 << 16 | 2})
    crc = int.from_bytes(primary[-4:], 'little')
    aux = block(b"TBG2AUX5", {62: crc})
    radio = block(b"TBG2RAD1", {4: 1, 8: 50, 10: 412, 23: 5, 32: 2, 44: 7, 52: 3, 62: crc})
    return primary, aux, radio


class TestRound25(unittest.TestCase):
    def test_scan_errno_in_unused_length_bits(self):
        for err, kind in ((0, 0), (16, 86), (255, 10)):
            record = block(b"TBG2RAD1", {28: (err << 24) | (kind << 16) | 2280})
            wifi = decoder['decode_radio'](record)['wifi']
            self.assertEqual((wifi['len'], wifi.get('lastErr'), wifi.get('lastReqType')),
                             (2280, err or None, kind or None))

    def test_snapshot(self):
        p, a, r = sample()
        row = decoder['decode_live'](p + a + r)['radio_samples'][0]
        self.assertEqual((row['launchd'], row['wifid'], row['Preferences']), (1, 50, 412))
        self.assertEqual((row['wifi']['wifid'], row['bt']['inquiry'], row['bt']['leConn'],
                          row['display']['vsyncArms']), (5, 2, 7, 3))
        self.assertEqual(decoder['decode_radio_timeline'](b'[TB-G2-R4] ' + r.hex().encode() + b'\n'), [row])

    def test_wrong_version_crc_length_or_mixed_sample(self):
        p, a, r = sample()
        for data in (p + r + a, p + a, p + a + r + b'0', p + a + r[:-1] + bytes([r[-1] ^ 128]),
                     p + a + block(b'TBG2RAD1', {62: 42}),
                     p + block(b'TBG2AUX5', {2: 15, 62: int.from_bytes(p[-4:], 'little')}) + r):
            with self.assertRaises(ValueError):
                decoder['decode_live'](data)
        for raw in (a, p, block(b'TBG2RAD1', {2: 181}), r[:-1] + bytes([r[-1] ^ 1])):
            self.assertEqual(decoder['decode_radio_timeline'](b'[TB-G2-R4] ' + raw.hex().encode() + b'\n'), [])

    def test_timed_gate(self):
        features = gate.feature_args(wifi=True, bluetooth=True, iris=True)
        base = tomllib.loads((ROOT / 'board.toml').read_text())['os_overrides']['ipados-27.0.1-24A446']['payload']['kernel_args']
        line = ' '.join([x for x in base if not x.startswith('autoreset=')] + features)
        for option in ('tb-live=1', 'tb-vb=1', 'tb-mc-cool=1', 'tb-rssi=1', 'tb-wc=1'):
            gate.validate_args(line + ' tb-fb=3 tb-g2=2 autoreset=95 ' + option, init=False, features=features)
            for suffix in ('autoreset=0', 'autoreset=95 tb-fb=3 tb-g2=1', 'autoreset=95 tb-g2=2 tb-fb=3 ' + option):
                with self.assertRaises(ValueError):
                    gate.validate_args(line + ' ' + suffix + ' ' + option, init=False, features=features)
        retry = line + ' tb-fb=3 tb-g2=2 autoreset=95 tb-rp=1 tb-live=1 tb-rr=1'
        gate.validate_args(retry, init=False, features=features)
        gate.validate_extra(['tb-rr=1'])
        for bad in (retry.replace('tb-rp=1', 'tb-rp=0'), retry.replace('tb-live=1', ''),
                    retry + ' tb-vb=1', retry + ' tb-rr=1', retry.replace('95', '105')):
            with self.assertRaises(ValueError):
                gate.validate_args(bad, init=False, features=features)
        phase = retry.replace('tb-rr=1', 'tb-ep=1')
        gate.validate_extra(['tb-ep=1'])
        for seconds in (75, 80, 85, 90, 95):
            gate.validate_args(phase.replace('autoreset=95', f'autoreset={seconds}'), init=False, features=features)
        for bad in (phase + ' tb-rr=1', phase + ' tb-vb=1', phase + ' tb-ep=1',
                    phase.replace('tb-rp=1', ''), phase.replace('tb-live=1', ''),
                    phase.replace('autoreset=95', 'autoreset=70')):
            with self.assertRaises(ValueError):
                gate.validate_args(bad, init=False, features=features)
        for flag in ('tb-live=1', 'tb-vb=3', 'tb-mc-cool=2', 'tb-rssi=2', 'tb-wc=2', 'tb-rr=2', 'tb-ep=2'):
            with self.assertRaises(ValueError):
                gate.validate_extra([flag])
        gate.validate_extra(['tb-vb=1', 'tb-mc-cool=1'])
        with self.assertRaises(ValueError):
            gate.validate_extra(['tb-mc-cool=0', 'tb-mc-cool=1'])

    def test_real_producer_gating_and_audio(self):
        import subprocess
        import tempfile
        code = (ROOT / "package/Tb321fuIpados27Progress.c").read_text()
        begin = code.index("static __attribute__((noinline)) void checksum")
        end = code.index("\n}", code.index("static __attribute__((noinline)) void publish_radio")) + 2
        source = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "Tb321fuLoad27.h"
static uint32_t sample[64];
static struct { uint32_t extra[6]; } observed;
static volatile uint32_t tb321fu_autoreset_deadline_sec=95;
static char last[550];
static void tb321fu_ramoops_append(const char *s) { strcpy(last,s); }
static void tb321fu_ipados27_wifi_stats(uint32_t *p) {
    memset(p,0,16*sizeof(*p));
    p[7]=9; p[4]=1; p[8]=2; p[11]=3; p[13]=4; p[15]=5;
    p[5]=321; p[9]=24; p[10]=12;
}
static void tb321fu_ipados27_beacon_stats(uint32_t *p) {
    p[0]=31; p[1]=26; p[2]=3; p[3]=2;
}
static void tb321fu_ipados27_wifi_filter_stats(uint32_t *p) {
    p[0]=7; p[1]=8; p[2]=6; p[3]=1;
}
static void tb321fu_ipados27_bt_discovery(uint32_t *p) { p[12]=300; p[4]=9; p[5]=8; p[6]=5; p[7]=4; }
static void tb321fu_ipados27_bt_receipts(uint32_t *p) {
    p[0]=9; p[1]=17; p[2]=2410; p[3]=2411;
}
static void tb321fu_ipados27_display25_stats(uint32_t *p) { p[3]=52; }
static uint32_t tb321fu_ipados27_short_retries(void) { return 60; }
static uint32_t native_touch_stage_done=4, native_touch_irq_stats[4]={1, 13, 2, 0}, native_touch_split_spi=1;
static uint32_t tb321fu_ipados27_hid_checkpoint(void) { return 127; }
static void tb321fu_ipados27_repeat_stats(uint32_t *p) {
    p[0]=95; p[1]=92; p[2]=91; p[3]=90;
}
static void tb321fu_ipados27_audio_stats(uint32_t *p) {
  p[0]=60; p[1]=(uint32_t)-60; p[2]=123; p[3]=122; p[4]=2; p[5]=1;
}
""" + code[begin:end] + r"""
int main(void) {
    uint32_t p[64]={0x32474254,0x344d5553,10,10002,0,(5001u<<16)|2},a[64]={0},s[192];
    checksum(p);
    memcpy(a,p,16);
    a[1]=0x35585541u;
    a[62]=p[63];
    checksum(a);
    sample[8]=40; observed.extra[1]=123; sample[54]=2; sample[55]=37;
    assert(!tb321fu_ipados27_snapshot(s));
    publish_radio(p,a);
    assert(!tb321fu_ipados27_snapshot(s));
    stream_enabled=1;
    publish_radio(p,NULL);
    assert(!tb321fu_ipados27_snapshot(s));
    publish_radio(p,a);
    assert(tb321fu_ipados27_snapshot(s));
    assert(fwrite(s,1,sizeof(s),stdout)==sizeof(s));
    fputs(last,stdout);
    tb321fu_autoreset_deadline_sec=0;
    assert(!tb321fu_ipados27_snapshot(s));
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test"
            subprocess.run(["clang", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", ROOT / "package", "-x", "c",
                            "-", "-o", exe], input=source.encode(), check=True)
            raw = subprocess.check_output([exe], timeout=10)
        live = decoder["decode_live"](raw[:768])
        self.assertEqual(decoder["decode_radio_timeline"](raw[768:]), live["radio_samples"])
        row = live["radio_samples"][0]
        self.assertEqual((row["wifid"], row["audiomxd"], row["wifi"]["bss"], row["wifi"]["wifid"],
                          row["bt"]["leConn"], row["display"]["irqRelocks"]), (40,123,37,9,300,52))
        self.assertEqual(row["audio"], dict(stage=60,status16=-60,sent=123,done=122,starts=2,stops=1))
        fields = ('doneErr','failed','short','zeroTs','late','beaconGet','beaconCopied',
                  'beaconEnd','beaconErrors','beaconClipped')
        self.assertEqual([row["wifi"][k] for k in fields], [1,2,3,4,5,31,26,3,2,False])
        fields = ('req','reqErr','allband','done','rssiInRange','ssidPresent',
                  'eligibleRows','flaggedRequests','filterClipped')
        self.assertEqual([row["wifi"][k] for k in fields], [0,0,0,0,7,8,6,1,False])
        fields = ('repeatIrqChecks', 'repeatFrameWaits', 'repeatIrqWaits', 'repeatRetryOk', 'repeatClipped')
        self.assertEqual([row['display'][k] for k in fields], [95, 92, 91, 90, False])
        self.assertEqual((row['bt']['inquiry'],row['display']['shortRetries']), (0,60))
        self.assertEqual([row['wifi'][k] for k in ('get', 'end', 'stale')], [321, 24, 12])
        fields = ('leOn','leOff','extOn','extOff','extScanEnableCompleteOK',
                  'leScanEnableCompleteOK','rxSlotsReclaimed','rxSlotsAdvanced','receiptsClipped')
        self.assertEqual([row['bt'][k] for k in fields], [9,8,5,4,9,17,2410,2411,False])
        self.assertEqual(row['touch'], dict(checkpoint=True, eventDriver=True, registered=True,
                         digitizer=True, builtIn=True, displayIntegrated=True, deviceBuiltIn=True,
                         stage=4, splitSPI=True, irqStage=1, irqs=13, badIrqs=2, clipped=False))

    def test_touch_extension(self):
        for tag in (0x39000000, 0x39100000, 0x39200000):
            old = decoder['decode_radio'](block(b'TBG2RAD1', {31: tag, 26: 0x10002}))
            self.assertNotIn('touch', old)
            self.assertNotIn('rxSlotsReclaimed', old['bt'])
            self.assertEqual(old['wifi']['stale'], 65538)
        row = decoder['decode_radio'](block(b'TBG2RAD1', {31: 0x39380007, 26: 0x94010002,
                                                         21: 0xffff0000, 25: 0x10000}))
        self.assertEqual(row['touch'], dict(checkpoint=True, eventDriver=False, registered=False,
                         digitizer=False, builtIn=False, displayIntegrated=False, deviceBuiltIn=False,
                         stage=4, splitSPI=False, irqStage=9, irqs=65535, badIrqs=1, clipped=True))
        self.assertFalse(row['display']['repeatClipped'])
        self.assertFalse(row['bt']['receiptsClipped'])
        clipped = decoder['decode_radio'](block(b'TBG2RAD1', {31: 0x39300000, 26: 0x800002,
                                                             39: 0xffff0005}))
        self.assertTrue(clipped['bt']['receiptsClipped'])
        self.assertEqual(clipped['bt']['extOff'], 5)
        self.assertEqual(clipped['bt']['rxSlotsAdvanced'], 65535)
        self.assertFalse(any(clipped['touch'].values()))
        self.assertEqual(row['wifi']['stale'], 2)

    def test_legacy_and_saturated_beacon_counts(self):
        old = decoder['decode_radio'](block(b'TBG2RAD1', {20: 0x10002, 31: 5}))['wifi']
        self.assertEqual(old['doneErr'], 0x10002)
        self.assertNotIn('beaconGet', old)
        new = decoder['decode_radio'](block(b'TBG2RAD1', {20: 0xffff0002, 31: 0x39010005}))['wifi']
        self.assertEqual((new['late'], new['doneErr'], new['beaconGet']), (5, 2, 65535))
        self.assertTrue(new['beaconClipped'])
        self.assertNotIn('eligibleRows', new)
        stats = decoder['decode_radio'](block(b'TBG2RAD1', {18: 0xffff0003, 31: 0x39120007}))['wifi']
        self.assertEqual((stats['late'], stats['allband'], stats['eligibleRows']), (7, 3, 65535))
        self.assertTrue(stats['filterClipped'])
        self.assertFalse(stats['beaconClipped'])
