# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the timed user-mode API probe, including the actual Apple frameworks on macOS."""
import errno
import json
import os
from pathlib import Path
import re
import runpy
import select
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

TOOL = Path(__file__).resolve().parents[1] / 'tools/tb321fu-app27'
ENV = {k: v for k, v in os.environ.items() if k != 'SDKROOT'}
parse = runpy.run_path(str(TOOL / 'protocol.py'))['parse_app']


def report(**changes):
    row = dict(platform='ipados', version=1, status='ok', ok=True, t=45, cpu_mc=73000,
               js_result=774368, js_ok=True, rgba_checked=8192, rgba_errors=0, png_bytes=276,
               png_checked=8192, png_errors=0, path='unsatisfied', callbacks=1,
               uses_wifi=False, ipv4=False, ipv6=False, dns=False)
    return (json.dumps({**row, **changes}) + '\n').encode()


def interface(**changes):
    return dict(en0='present', en0_up=True, en0_running=False,
                en0_ipv4=False, en0_ipv6=False) | changes


def later(**changes):
    return dict(t=75, cpu_mc=52000, path='satisfied', callbacks=1, uses_wifi=True,
                ipv4=True, ipv6=False, dns=True, **interface(en0_running=True, en0_ipv4=True)) | changes


def v2(**changes):
    return report(**(dict(version=2, late=None, **interface()) | changes))


def v3(**changes):
    return v2(**(dict(version=3, var_status='ok', var_total_mib=110000, var_available_mib=42000,
                      jpeg_checked=512, jpeg_errors=0, jpeg_max_error=1) | changes))


def media(status='ok', kind=128, flags=1, error=0):
    return dict(status=status, type=kind, flags=flags, errno=error)


def v4(**changes):
    return v3(**(dict(version=4, media=media()) | changes))


def synthetic_jpeg():
    # Baseline 4:4:4. Every 8x8 block is constant, all quantizers are 8.
    tiles = ((32, 128, 128), (90, 100, 184), (145, 168, 82), (222, 128, 128),
             (160, 48, 108), (115, 169, 177), (80, 142, 82), (180, 132, 150))

    def segment(marker, body):
        return bytes((255, marker)) + (len(body) + 2).to_bytes(2, 'big') + body

    dc = bytes((0, 0, 0, 0, 9)) + bytes(12) + bytes(range(9))
    ac = bytes((16, 1)) + bytes(16)
    data = (b'\xff\xd8' + segment(224, b'JFIF\0\x01\x01\0\0\x01\0\x01\0\0') +
            segment(219, bytes(1) + bytes([8] * 64)) +
            segment(192, bytes((8, 0, 16, 0, 32, 3, 1, 17, 0, 2, 17, 0, 3, 17, 0))) +
            segment(196, dc + ac) + segment(218, bytes((3, 1, 0, 2, 0, 3, 0, 0, 63, 0))))
    last = [128] * 3
    bits = ''
    rgb = []
    for tile in tiles:
        y, cb, cr = tile
        u, v = cb - 128, cr - 128
        rgb.append((round(y + 1.402 * v), round(y - .344136 * u - .714136 * v), round(y + 1.772 * u)))
        for i, value in enumerate(tile):
            delta = value - last[i]
            last[i] = value
            size = abs(delta).bit_length()
            bits += f'{size:04b}'
            if size:
                bits += format(delta if delta > 0 else (1 << size) - 1 + delta, f'0{size}b')
            bits += '0'
    bits += '1' * (-len(bits) % 8)
    payload = int(bits, 2).to_bytes(len(bits) // 8, 'big').replace(b'\xff', b'\xff\0')
    return data + payload + b'\xff\xd9', rgb


class AppProtocol(unittest.TestCase):
    def test_v4_media_does_not_override_the_api_verdict(self):
        for result in (media(), media('unfilled', 128, 0), media('mismatch', 128, 3),
                       media('other_type', 32, 1), media('not_single', None, None),
                       media('list_error', None, None, errno.EPERM)):
            row = parse(v4(media=result, late=later()))
            self.assertEqual(row['media'], result)
            self.assertTrue(row['ok'])
            self.assertNotIn('media', row['late'])
        unavailable = media('unavailable', None, None)
        self.assertTrue(parse(v4(en0='absent', en0_up=False, media=unavailable))['ok'])
        self.assertFalse(parse(v4(en0='unavailable', en0_up=False, media=unavailable,
                                  status='interface', ok=False))['ok'])
        self.assertFalse(parse(v4(status='jpeg', ok=False, jpeg_errors=1, jpeg_max_error=4))['ok'])
        for bad in (v3(version=4), v4(version=3), v4(version=5), v4(media=None),
                    v4(late=later(media=media())), v4(jpeg_errors=1, jpeg_max_error=4),
                    v4(var_available_mib=-1), v4(en0='absent', en0_up=False),
                    v4(status='media', ok=False), v4().replace(b'"type":', b'"type":128,"type":')):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_v4_media_rejects_unexpected_or_unmasked_fields(self):
        for bad in ([], {}, media(status=[]), media('skipped', None, None),
                    media('unavailable', None, None), media('unexpected', None, None),
                    media('query_error', None, None), media('list_error', None, None, -1),
                    media('socket_error', None, None, 1 << 31), media('list_error', 128, 1, 1),
                    media(error=errno.EIO), media(error=False), media('empty'), media('not_single', 128, None),
                    media('count_changed', None, 0), media('unfilled', None, None), media('other_type'),
                    media(kind=32), media('mismatch', -32), media('mismatch', 129),
                    media('mismatch', 256), media('mismatch', True), media(flags=-1),
                    media(flags=4), media(flags=True), media(flags=1.0),
                    dict(media(), current=128), dict(media(), ifm_ulist=0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(v4(media=bad))

    def test_synthetic_jpeg_is_reproducible(self):
        source = (TOOL / 'TbApp27.m').read_text()
        data = source.split('static const uint8_t synthetic_jpeg[] = {')[1].split('};')[0]
        colors = source.split('static const uint8_t jpeg_rgb[8][3] = {')[1].split('};')[0]
        expected, rgb = synthetic_jpeg()
        self.assertEqual(expected, bytes(int(n, 16) for n in re.findall(r'0x([0-9a-f]{2})', data)))
        self.assertEqual([int(x) for x in re.findall(r'\d+', colors)], [n for tile in rgb for n in tile])

    def test_v3_capacity_is_independent_of_api_outcome(self):
        self.assertTrue(parse(v3(var_available_mib=0))['ok'])
        self.assertTrue(parse(v3(var_total_mib=1 << 44, var_available_mib=1 << 44))['ok'])
        self.assertTrue(parse(v3(var_status='unavailable', var_total_mib=None, var_available_mib=None,
                                 late=later()))['ok'])
        for wrong in (v3(version=2), v2(version=3), v3(version=[]), v3(var_status='skipped'),
                      v3(var_status='unavailable'), v3(var_status='bad'), v3(var_total_mib=None),
                      v3(var_total_mib=0, var_available_mib=0), v3(var_total_mib=(1 << 44) + 1),
                      v3(var_available_mib=110001), v3(var_available_mib=-1), v3(var_available_mib=True),
                      v3(var_total_mib=500.0), v3(label='ignored'), v3(late=later(var_total_mib=1)),
                      v3().replace(b'"var_status":', b'"var_status":"ok","var_status":')):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                parse(wrong)

    def test_v3_pixel_thresholds_and_skip(self):
        self.assertTrue(parse(v3(jpeg_max_error=3))['ok'])
        self.assertFalse(parse(v3(status='jpeg', ok=False, jpeg_errors=1, jpeg_max_error=4))['ok'])
        self.assertFalse(parse(v3(status='jpeg', ok=False, jpeg_checked=0, jpeg_max_error=0))['ok'])
        self.assertFalse(parse(v3(status='png', ok=False, png_checked=0, png_bytes=0))['ok'])
        skip = dict(status='snapshot', ok=False, t=0, cpu_mc=0, js_ok=False, js_result=0,
                    path='skipped', callbacks=0, en0='skipped', en0_up=False, png_checked=0, png_bytes=0,
                    rgba_checked=0, jpeg_checked=0, jpeg_max_error=0, var_status='skipped',
                    var_total_mib=None, var_available_mib=None)
        self.assertFalse(parse(v3(**skip))['ok'])
        for wrong in (v3(jpeg_checked=511), v3(jpeg_checked=0), v3(jpeg_checked=False),
                      v3(jpeg_errors=1), v3(jpeg_errors=True), v3(jpeg_max_error=-1),
                      v3(jpeg_max_error=4), v3(jpeg_max_error=1.0),
                      v3(status='jpeg', ok=False, jpeg_max_error=4, jpeg_errors=513),
                      v3(status='jpeg', ok=False, jpeg_max_error=256, jpeg_errors=1),
                      v3(**(skip | dict(var_status='unavailable'))),
                      v3(**(skip | dict(jpeg_checked=512)))):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                parse(wrong)

    def test_v2_keeps_interface_and_path_distinct(self):
        self.assertNotIn('en0', parse(report()))
        self.assertIsNone(parse(v2())['late'])
        self.assertTrue(parse(v2(en0_running=True, en0_ipv4=True, late=later()))['ok'])
        self.assertTrue(parse(v2(en0='absent', en0_up=False))['ok'])
        self.assertFalse(parse(v2(en0='unavailable', en0_up=False, status='interface', ok=False))['ok'])
        for wrong in (v2(version=1), report(version=2), v2(en0_running=1),
                      v2(en0='absent'), v2(en0='unknown'), v2(en0='skipped', en0_up=False),
                      v2(en0='unavailable', en0_up=False), v2(late=[]),
                      v2(late=later(t=85)), v2(t=75, late=later(t=80)),
                      v2(late=later(cpu_mc=80000)), v2(late=later(cpu_mc=True)),
                      v2(late=later(callbacks=False)), v2(late=later(path='timeout')),
                      v2(late=later(path='skipped', callbacks=0)), v2(late=later(address='x')),
                      v2(late=later(en0='absent')), v2(late=later(en0_ipv6=1)),
                      v2(late=later()).replace(b'"en0":', b'"en0":"present","en0":')):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                parse(wrong)

    def test_route_independent_of_correct_api_work(self):
        self.assertTrue(parse(report())['ok'])
        self.assertTrue(parse(report(path='satisfied', uses_wifi=True, ipv6=True, dns=True))['ok'])
        for status, changes in [('js', dict(js_result=774369, js_ok=False)),
                                ('rgba', dict(rgba_errors=1)), ('png', dict(png_errors=3072)),
                                ('png', dict(png_bytes=0, png_checked=0)),
                                ('path', dict(path='timeout', callbacks=0))]:
            self.assertFalse(parse(report(status=status, ok=False, **changes))['ok'])

    def test_malformed_inconsistent_or_extra_data(self):
        for key, value in [('t', 30), ('t', 60), ('t', 44), ('cpu_mc', 80000), ('platform', 'macos'),
                           ('version', True), ('status', []), ('ok', 1), ('js_result', 42), ('js_ok', False),
                           ('png_bytes', 0), ('png_checked', 8191), ('rgba_errors', 1), ('png_errors', 8193),
                           ('callbacks', 0), ('path', 'timeout'), ('path', 'unknown'), ('ssid', 'ignored')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(report(**{key: value}))
        for data in (None, b'', b'\xff\n', b'[]\n', report()[:-1], report() * 2,
                     b' ' * 2048 + report(), report().replace(b'"ok":', b'"ok":true,"ok":'),
                     report(status='snapshot', ok=False), report(status='thermal', ok=False),
                     report(status='path', path='timeout', ok=False, callbacks=0, uses_wifi=True)):
            with self.assertRaises(ValueError):
                parse(data)


def sample(t, cpu=62000, *, gpu=51000, speed=100, battery=29000, link=0, delay=0):
    data = b''
    for i, tag in enumerate((b'TBG2SUM4', b'TBG2AUX5', b'TBG2RAD1')):
        row = bytearray(256)
        struct.pack_into('<8sII', row, 0, tag, t, t * 1000 + delay)
        if i == 0:
            struct.pack_into('<I', row, 5 * 4, t // 5)
            struct.pack_into('<Iiii', row, 34 * 4, 7, cpu, gpu, battery)
        else:
            if i == 1:
                struct.pack_into('<IIIII', row, 48 * 4, 2, t * 10, 0, 0, speed)
            struct.pack_into('<I', row, 62 * 4, int.from_bytes(data[252:256], 'little') ^ link)
        struct.pack_into('<I', row, 252, zlib.crc32(row[:252]))
        data += row
    return data


# Exercise the iPadOS main with simulated sysctl, a private host port and
# real JS/Quartz/ImageIO/Network code. The peer sends no requests.
HARNESS = r'''
#import <Foundation/Foundation.h>
#import <Network/Network.h>
#import <ImageIO/ImageIO.h>
#include <arpa/inet.h>
#include <assert.h>
#include <errno.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/sockio.h>
#include <sys/sysctl.h>

static unsigned capacities, jpegs;
static int mock_capacity(const char *path, struct statfs *s) {
    assert(!strcmp(path, "/private/var") && ++capacities == 1);
    const char *mode = getenv("TEST_VAR");
    if (mode && !strcmp(mode, "fail")) return -1;
    memset(s, 0, sizeof *s);
    s->f_bsize = 4096;
    s->f_blocks = 256 * 100 + 128;
    s->f_bfree = 256 * 90;
    s->f_bavail = 256 * 22 + 127;
    if (!mode) return 0;
    if (!strcmp(mode, "empty")) s->f_bavail = 0;
    if (!strcmp(mode, "badsize")) s->f_bsize = 0;
    if (!strcmp(mode, "invalid")) s->f_bavail = s->f_blocks + 1;
    if (!strcmp(mode, "overflow")) s->f_blocks = UINT64_MAX;
    if (!strcmp(mode, "maximum")) {
        s->f_bsize = 1;
        s->f_bavail = s->f_blocks = UINT64_MAX;
    }
    return 0;
}
static CGImageSourceRef mock_source(CFDataRef data, CFDictionaryRef options) {
    if (CFDataGetLength(data) > 2 && !memcmp(CFDataGetBytePtr(data), "\xff\xd8", 2)) {
        assert(++jpegs == 1);
        const char *mode = getenv("TEST_JPEG");
        if (mode && !strcmp(mode, "missing")) return NULL;
    }
    return CGImageSourceCreateWithData(data, options);
}
static void mock_draw(CGContextRef target, CGRect rect, CGImageRef image) {
    CGContextDrawImage(target, rect, image);
    const char *mode = getenv("TEST_JPEG");
    if (!mode || CGImageGetWidth(image) != 32) return;
    CGContextFlush(target);
    uint8_t *out = CGBitmapContextGetData(target);
    if (!strcmp(mode, "limit")) out[0] = 35;
    if (!strcmp(mode, "bad")) {
        out[0] = out[1] = 36;
        out[6] = 37;
    }
}
static unsigned reads;
static unsigned char frames[6][768];
static int mock_read(const char *name, void *dst, size_t *len, void *src, size_t count) {
    assert(!strcmp(name, "kern.tb321fu.snapshot27") && !src && !count && dst && *len==768);
    memcpy(dst, frames[reads < 5 ? reads : 5], 768);
    reads++;
    return 0;
}
static int fast_sleep(useconds_t us) { assert(us==250000); return 0; }
static struct ifaddrs rows[5];
static struct sockaddr_in v4 = {.sin_len=sizeof(v4), .sin_family=AF_INET};
static struct sockaddr_in6 v6 = {.sin6_len=sizeof(v6), .sin6_family=AF_INET6};
static unsigned calls, releases;
static int mock_get(struct ifaddrs **list) {
    assert(calls==releases);
    ++calls;
    const char *mode = getenv("TEST_EN0");
    if (mode && !strcmp(mode, "unavailable")) return -1;
    memset(rows, 0, sizeof rows);
    for (int i=0; i<5; ++i) {
        rows[i].ifa_name = (char *)(i==0 ? "en01" : "en0");
        rows[i].ifa_flags = IFF_UP;
        if (i!=4) rows[i].ifa_next = &rows[i+1];
    }
    static struct sockaddr_in other = {.sin_len=sizeof(other), .sin_family=AF_INET};
    other.sin_addr.s_addr = htonl(0x0a010203);
    rows[0].ifa_addr=(struct sockaddr *)&other;
    rows[0].ifa_flags |= IFF_RUNNING;
    rows[1].ifa_name = NULL;
    if (mode && !strcmp(mode, "absent")) rows[1].ifa_next=NULL;
    rows[3].ifa_addr=(struct sockaddr *)&v4;
    rows[4].ifa_addr=(struct sockaddr *)&v6;
    if (calls > 1)
        for (int i=2; i<5; ++i) rows[i].ifa_flags |= IFF_RUNNING;
    const char *a = getenv("TEST_V4"), *b = getenv("TEST_V6");
    assert(inet_pton(AF_INET, a ? a : calls==1 ? "169.254.42.1" : "192.168.1.23", &v4.sin_addr)==1);
    assert(inet_pton(AF_INET6, b ? b : calls==1 ? "fe80::1" : "fd00::42", &v6.sin6_addr)==1);
    if (mode && !strcmp(mode, "truncated")) v4.sin_len=v6.sin6_len=2;
    *list=rows;
    return 0;
}
static void mock_free(struct ifaddrs *list) { assert(list==rows); ++releases; }
enum { MediaFD = 31415 };
static unsigned mediaOpens, mediaReads, mediaCloses;
static bool mode_is(const char *name) {
    const char *mode = getenv("TEST_MEDIA");
    return mode && !strcmp(name, mode);
}
static int mock_socket(int family, int kind, int protocol) {
    assert(family == AF_INET && !protocol);
    if (kind == SOCK_STREAM) return socket(family, kind, protocol);
    assert(kind == SOCK_DGRAM && calls == 1 && releases == 1 && ++mediaOpens == 1);
    if (mode_is("socket_error")) { errno = EMFILE; return -1; }
    return MediaFD;
}
static int mock_close(int fd) {
    if (fd != MediaFD) return close(fd);
    assert(mediaOpens == 1 && ++mediaCloses == 1);
    errno = EBADF;  // Preserve any earlier ioctl error across close.
    return 0;
}
static int mock_ioctl(int fd, unsigned long cmd, struct ifmediareq *m) {
    const char name[IFNAMSIZ] = "en0";
    assert(fd == MediaFD && cmd == SIOCGIFMEDIA && !mediaCloses && ++mediaReads <= 2);
    assert(!memcmp(m->ifm_name, name, sizeof name));
    assert(!m->ifm_current && !m->ifm_active && !m->ifm_status && !m->ifm_mask);
    int current = mode_is("other_type") ? 32 : mode_is("collision") ? 0x40000080 : 128;
    m->ifm_current = current;
    m->ifm_status = 0x12345673;  // Only AVALID and ACTIVE may be reported.
    if (mediaReads == 1) {
        assert(!m->ifm_count && !m->ifm_ulist);
        if (mode_is("query_error")) { errno = EPERM; return -1; }
        m->ifm_count = mode_is("invalid_count") ? -1 : mode_is("empty") ? 0 :
                       mode_is("not_single") ? INT_MAX : 1;
        return 0;
    }
    assert(m->ifm_count == 1 && m->ifm_ulist && *m->ifm_ulist && *m->ifm_ulist != current);
    if (mode_is("list_error")) { errno = EIO; return -1; }
    if (mode_is("count_changed")) m->ifm_count = 2;
    if (mode_is("current_changed")) m->ifm_current |= 0x100;
    if (!mode_is("unfilled")) *m->ifm_ulist = m->ifm_current ^ mode_is("mismatch");
    return 0;
}
static int bind_local(int fd, const struct sockaddr *addr, socklen_t len) {
    assert(len==sizeof(struct sockaddr_in));
    struct sockaddr_in a = *(const struct sockaddr_in *)addr;
    assert(a.sin_family==AF_INET && a.sin_addr.s_addr==htonl(INADDR_LOOPBACK));
    assert(a.sin_port==htons(43275));
    a.sin_port=0;
    return bind(fd,(const struct sockaddr *)&a,len);
}
static int port_ready(int fd, int n) {
    struct sockaddr_in a;
    socklen_t len=sizeof a;
    assert(listen(fd,n)==0 && getsockname(fd,(struct sockaddr *)&a,&len)==0);
    printf("%u\n", ntohs(a.sin_port));
    fflush(stdout);
    return 0;
}

#undef TARGET_OS_IOS
#define TARGET_OS_IOS 1
#define sysctlbyname mock_read
#define usleep fast_sleep
#define getifaddrs mock_get
#define freeifaddrs mock_free
#define socket mock_socket
#define close mock_close
#define ioctl mock_ioctl
#define statfs(path, stats) mock_capacity(path, stats)
#define CGImageSourceCreateWithData mock_source
#define CGContextDrawImage mock_draw
#define bind bind_local
#define listen port_ready
#define main probe_main
#include "TbApp27.m"
#undef main
int main(int argc, char **argv) {
    assert(fread(frames,sizeof frames,1,stdin)==1);
    int rc=probe_main(argc,argv);
    assert(capacities == !!calls && jpegs == !!calls);
    if (!getenv("TEST_EN0")) assert(calls==releases);
    const char *en0 = getenv("TEST_EN0");
    bool queried = calls && (!en0 || (strcmp(en0, "absent") && strcmp(en0, "unavailable")));
    assert(mediaOpens == queried);
    assert(mediaCloses == (queried && !mode_is("socket_error")));
    bool once = mode_is("query_error") || mode_is("invalid_count") || mode_is("empty") || mode_is("not_single");
    assert(mediaReads == (mediaCloses ? (once ? 1u : 2u) : 0u));
    return rc;
}
'''


@unittest.skipUnless(sys.platform == 'darwin', 'requires Xcode and Apple frameworks')
class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.exe = cls.root / 'app-mock'
        build = runpy.run_path(str(TOOL / 'build.py'))
        subprocess.run(['xcrun', '--sdk', 'macosx', 'clang', '-Wall', '-Wextra', '-Werror',
                        '-fobjc-arc', '-I', TOOL, '-x', 'objective-c', '-', '-o', cls.exe,
                        *build['LIBS'], '-fsanitize=address,undefined', '-fno-sanitize-recover=all'],
                       input=HARNESS.encode(), env=ENV, check=True)

    def run_probe(self, frames, expected, **env):
        frames = tuple(frames)
        with subprocess.Popen([self.exe, '--timed-probe'], env=ENV | env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as process:
            try:
                process.stdin.write(b''.join(frames + (frames[-1],) * (6 - len(frames))))
                process.stdin.close()
                self.assertTrue(select.select([process.stdout], [], [], 10)[0])
                port = int(process.stdout.readline())
                with socket.create_connection(('127.0.0.1', port), timeout=3) as client:
                    with client.makefile('rb') as stream:
                        payload = stream.read(2049)
                        self.assertLessEqual(len(payload), 2048)
                        self.assertNotIn(b'/private/', payload)
                        self.assertNotIn(b'192.168.', payload)
                        self.assertNotIn(b'fd00:', payload)
                        row = parse(payload)
                self.assertEqual(row['version'], 4)
                self.assertEqual(row['status'], expected)
                self.assertEqual(process.wait(timeout=3), int(expected != 'ok'))
                return row
            finally:
                if process.poll() is None:
                    process.kill()

    def test_corrupt_stale_hot_and_idle(self):
        start, last = sample(80), sample(85)
        for bad in (start, sample(85, link=1), last[:-1] + bytes([last[-1] ^ 1])):
            self.assertEqual(self.run_probe((start, bad, bad), 'snapshot')['callbacks'], 0)
        for bad in (sample(85, 80000), sample(85, gpu=80000), sample(85, battery=43000),
                    sample(85, speed=76)):
            self.assertEqual(self.run_probe((start, bad, bad), 'thermal')['rgba_checked'], 0)
        row = self.run_probe((sample(30), sample(35, 94000), sample(40)), 'ok')
        self.assertEqual((row['t'], row['js_result'], row['rgba_checked'], row['png_checked']),
                         (40, 774368, 8192, 8192))

    def test_media_reads_are_bounded_and_independent(self):
        frames = (sample(70), sample(75))
        for mode, error in (('socket_error', errno.EMFILE), ('query_error', errno.EPERM),
                            ('list_error', errno.EIO), ('empty', 0), ('not_single', 0),
                            ('invalid_count', 0), ('count_changed', 0)):
            with self.subTest(mode=mode):
                result = self.run_probe(frames, 'ok', TEST_MEDIA=mode)
                self.assertEqual(result['media'], media(mode, None, None, error))
        for mode in ('ok', 'collision', 'current_changed', 'unfilled', 'mismatch', 'other_type'):
            with self.subTest(mode=mode):
                result = self.run_probe(frames, 'ok', TEST_MEDIA=mode)
                verdict = 'ok' if mode in ('collision', 'current_changed') else mode
                self.assertEqual(result['media'], media(verdict, 32 if mode == 'other_type' else 128, 3))
        row = self.run_probe((sample(45), sample(50), *frames), 'ok', TEST_MEDIA='unfilled')
        self.assertEqual(row['media']['status'], 'unfilled')
        self.assertNotIn('media', row['late'])
        row = self.run_probe((sample(80), sample(85, cpu=81000)), 'thermal')
        self.assertEqual(row['media'], media('skipped', None, None))

    def test_capacity_rounding_and_failures(self):
        frames = (sample(70), sample(75))
        row = self.run_probe(frames, 'ok')
        self.assertEqual((row['var_status'], row['var_total_mib'], row['var_available_mib']), ('ok', 101, 22))
        self.assertEqual(self.run_probe(frames, 'ok', TEST_VAR='empty')['var_available_mib'], 0)
        top = self.run_probe(frames, 'ok', TEST_VAR='maximum')
        self.assertEqual((top['var_total_mib'], top['var_available_mib']), (1 << 44, 1 << 44))
        for mode in ('fail', 'badsize', 'invalid', 'overflow'):
            row = self.run_probe(frames, 'ok', TEST_VAR=mode)
            self.assertEqual((row['var_status'], row['var_total_mib'], row['var_available_mib']),
                             ('unavailable', None, None))

    def test_jpeg_is_one_independent_decode(self):
        frames = (sample(70), sample(75))
        for mode, status, expected in [('missing', 'jpeg', (0, 0, 0)),
                                       ('limit', 'ok', (512, 0, 3)), ('bad', 'jpeg', (512, 2, 5))]:
            row = self.run_probe(frames, status, TEST_JPEG=mode)
            self.assertEqual((row['jpeg_checked'], row['jpeg_errors'], row['jpeg_max_error']), expected)
            self.assertEqual((row['png_checked'], row['png_errors']), (8192, 0))

    def test_en0_exclusions_and_observation_failures(self):
        frames = (sample(70), sample(75))
        for v4, v6 in [('0.0.0.0', '::'), ('127.1.2.3', '::1'), ('169.254.1.9', 'fe80::ab'),
                       ('224.0.0.1', 'ff02::1'), ('255.255.255.255', '::ffff:192.0.2.4')]:
            row = self.run_probe(frames, 'ok', TEST_V4=v4, TEST_V6=v6)
            self.assertFalse(row['en0_ipv4'] or row['en0_ipv6'] or row['en0_running'])
        for mode in ('absent', 'unavailable'):
            row = self.run_probe(frames, 'interface' if mode == 'unavailable' else 'ok', TEST_EN0=mode)
            self.assertEqual(row['en0'], mode)
            self.assertEqual(row['media'], media('unavailable', None, None))
            self.assertFalse(row['en0_up'] or row['en0_running'] or row['en0_ipv4'] or row['en0_ipv6'])
        row = self.run_probe(frames, 'ok', TEST_EN0='truncated', TEST_V4='10.1.2.3', TEST_V6='2001:db8::1')
        self.assertFalse(row['en0_ipv4'] or row['en0_ipv6'])
        for args, expected in [({'TEST_V4': '10.1.2.3'}, (True, False)),
                               ({'TEST_V6': '2001:db8::1'}, (False, True))]:
            row = self.run_probe(frames, 'ok', **args)
            self.assertEqual((row['en0_ipv4'], row['en0_ipv6']), expected)

    def test_late_sample_needs_fresh_cool_frames(self):
        first = (sample(45), sample(50))
        for tail in [(sample(70), sample(75)), (sample(70), sample(75, 80000), sample(80))]:
            row = self.run_probe(first + tail, 'ok')
            self.assertEqual(row['t'], 50)
            self.assertEqual({key: row[key] for key in interface()}, interface())
            late = row['late']
            self.assertEqual(late['t'], 75 if len(tail) == 2 else 80)
            self.assertTrue(late['en0_up'] and late['en0_running'] and late['en0_ipv4'] and late['en0_ipv6'])
            self.assertGreater(late['callbacks'], 0)
        for tail in [(sample(75),), (sample(70), sample(75, link=1)),
                     (sample(75, delay=2001), sample(80, delay=2001)),
                     (sample(70), sample(75, 80000), sample(80, battery=43000), sample(85)),
                     (sample(70), sample(75, gpu=81000), sample(80, speed=92))]:
            self.assertIsNone(self.run_probe(first + tail, 'ok')['late'])

    def test_build_and_host_control(self):
        build = runpy.run_path(str(TOOL / 'build.py'))
        binary = build['build'](self.root)
        self.assertEqual(binary, self.root / 'bin/tb321fu-app27')
        self.assertEqual(subprocess.check_output(['lipo', '-archs', binary], env=ENV).strip(), b'arm64e')
        host = build['build_executable'](self.root / 'host', host=True)
        self.assertEqual(subprocess.run([host, '--timed-probe'], env=ENV, timeout=5).returncode, 2)
        raw = subprocess.check_output([host, '--host-test'], env=ENV, timeout=12)
        row = json.loads(raw)
        self.assertEqual(row['version'], 4)
        self.assertIsNone(row['late'])
        self.assertEqual((row['platform'], row['ok'], row['js_result']), ('macos', True, 774368))
        self.assertEqual((row['png_checked'], row['png_errors'], row['rgba_errors']), (8192, 0, 0))
        self.assertEqual((row['jpeg_checked'], row['jpeg_errors']), (512, 0))
        self.assertLessEqual(row['jpeg_max_error'], 3)
        self.assertEqual(row['var_status'], 'ok')
        self.assertTrue(0 <= row['var_available_mib'] <= row['var_total_mib'])
        self.assertGreater(row['callbacks'], 0)
        with self.assertRaises(ValueError):
            parse(raw)
        row.update(platform='ipados', t=50, cpu_mc=65000)
        self.assertEqual(parse((json.dumps(row) + '\n').encode())['media'], row['media'])


if __name__ == '__main__':
    unittest.main()
