# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay the optional summary and all three writers with synthetic Foundation objects."""
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import unittest


# Share only the dormant Foundation stubs and source extraction utility.
ROUTE = runpy.run_path(str(Path(__file__).with_name("test_ipados27_hub_route117.py")))
APP, body = ROUTE["APP"], ROUTE["body"]


def between(text, start, stop):
    a = text.index(start)
    return text[a:text.index(stop, a)] + "\n"


def model():
    header = (APP / "VideoHub117.h").read_text().split("#import <UIKit/UIKit.h>", 1)[1]
    menu = (APP / "VideoMenu117.m").read_text()
    d, r, p = pages = [(APP / (name + ".m")).read_text() for _, name, *_ in ROUTE["PAGES"]]
    code = [ROUTE["MODEL"], header, between(menu, "// Eight fixed slots.", "@interface VideoSummaryPage119"),
            STUBS, body(menu, "- (void)refresh {"), body(menu, "- (void)toggle {"),
            body(menu, "- (void)inactive {"), "@end\n", body(menu, "UIViewController<VideoPage117> *VideoSummary119(")]
    for (route, *_), src, arg in zip(ROUTE["PAGES"], pages, ("route", "slot", "index")):
        code += [body(src, f"BOOL Video{route}Busy117("),
                 f"static uint64_t start{route}(unsigned {arg}) {{ return ",
                 re.search(r"= (VideoBegin119\([^;]+;)", src).group(1), " }\n"]

    # Keep the real scalar writers. Substitute the final eligibility checks and
    # already-validated data only. No UI, reader, media object or timer is created.
    code += [between(d, "typedef struct {", "typedef enum { D97Wait"),
             body(p, "enum { HDCount108") + ";\n", body(p, "static BOOL allowAnswer108("),
             body(p, "static NSArray<NSString *> *answers108(")]
    gate = "[page accept:job slot:slot tap:tap until:deadline]"
    pieces = {
        "DELIVER": between(d, "uint64_t token119 = _token119;", "\n#endif") +
                   between(d, "VideoCommit119(token119,", "\n#endif"),
        "CHOICE": between(d, "VideoAnswer119(", "\n#endif"),
        "READ": between(r, "if (token119 && detail.length)", "\n        }\n    });").replace("\n#endif", "", 1),
        "ACCEPT": body(r, f"if ({gate} && token119").replace(gate, "accepted"),
        "CLASSIFY": between(p, "NSString *reason;\n            if (sinkFailure)", "                [owner finish:")
                    .replace("[owner accept:job]", "accepted") + "\n}\n#endif\n",
        "PLAY": between(p, "if (_token119) VideoCommit119(", "\n#endif"),
        "OBSERVE": between(p, "VideoAnswer119(", "\n#endif"),
    }
    writers = WRITERS
    for key, fragment in pieces.items():
        writers = writers.replace(f"// {key}\n", fragment)
    return "".join(code) + writers + REPLAY


STUBS = r'''
enum { UIControlStateNormal = 0 };
@implementation UIButton (Title119)
- (void)setTitle:(NSString *)title forState:(NSUInteger)state { CHECK(title.length && state == 0); }
@end
@interface VideoSummaryPage119 : UIViewController <VideoPage117>
{ @public UIButton *_toggle; UIView *_state, *_values; }
@end
@implementation VideoSummaryPage119
'''

WRITERS = r'''
static void delivery(uint64_t _token119, NSDictionary *_prepared119, D97Policy _policy,
                     BOOL _canAnswer, BOOL _copyImage119, BOOL _readOK, BOOL _enqueued, BOOL _sending) {
    // DELIVER
}
static void choose(uint64_t _token119, unsigned choice) {
    NSArray *_choices = @[@0,@1,@2,@3];
    id button = _choices[choice];
    // CHOICE
}
static unsigned reader(uint64_t token119, NSDictionary *row, BOOL valid, BOOL accepted,
                       BOOL image, BOOL thumbnail, NSString *status, NSString *detail) {
    VideoResult119 out119 = {0};
    BOOL (^eligible)(void) = ^{ return valid; };
    NSString *text = nil;
    id pixels = image ? @1 : nil, gray = nil;
    // READ
    id still = gray && thumbnail ? @1 : nil;
    // ACCEPT
    return out119.count;
}
enum { PreviewHDOK, PreviewHDStopped, Error119 };
static void play(uint64_t _token119, unsigned _received, unsigned _assigned, unsigned _answerConfirmed,
                 int status, BOOL onTime, BOOL accepted, NSString *sinkFailure) {
    struct { double start; unsigned acknowledged; } job = {10., _answerConfirmed};
    struct { BOOL _pending; unsigned _received, _assigned; VideoEnd119 _end119; }
        state = {NO, _received, _assigned, VideoInterrupted119}, *owner = &state;
    NSString *result = @"synthetic";
    double _first = 10.125, _longest = 0.0625;
    unsigned _longGaps = 2;
    // CLASSIFY
    VideoEnd119 _end119 = owner->_end119;
    // PLAY
}
static void observe(uint64_t _token119, unsigned received, unsigned assigned, unsigned confirmed, NSInteger answer) {
    if (!allowAnswer108(received, assigned, confirmed, answer)) return;
    // OBSERVE
}
static VideoSummaryPage119 *openPage(UIWindow *w) {
    VideoSummaryPage119 *p = (id)VideoSummary119();
    p->_toggle = [UIButton new];
    p->_toggle.enabled = YES;
    p->_state = [UIView new];
    if (Values119().length) p->_values = [UIView new];
    w.rootViewController = p;
    [p refresh];
    return p;
}
'''

REPLAY = r'''
static void switches(UIWindow *w) {
    VideoSummaryPage119 *p = openPage(w);
    CHECK(!startReader(0) && !recording119 && !Values119().length);
    activeTicket = @1; [p toggle]; CHECK(!recording119); activeTicket = nil;
    activeRead = @1; [p toggle]; CHECK(!recording119); activeRead = nil;
    active108 = @1; [p toggle]; CHECK(!recording119); active108 = nil;
    w.hidden = YES; [p toggle]; CHECK(!recording119); w.hidden = NO;
    w.windowScene.activationState = 1; [p toggle]; CHECK(!recording119); w.windowScene.activationState = 0;
    [p toggle]; CHECK(recording119 && !Values119().length && !VideoBegin119(8));
    uint64_t old = startDelivery(0);
    CHECK(old && !VideoBegin119(UINT_MAX));
    VideoResult119 ok = {VideoChecked119, 1, {0}};
    VideoCommit119(0, ok);
    VideoCommit119(old, (VideoResult119){VideoChecked119, 0, {0}});
    VideoCommit119(old, (VideoResult119){VideoChecked119, 19, {0}});
    VideoCommit119(old, (VideoResult119){(VideoEnd119)4, 1, {0}});
    choose(old, 0);
    CHECK(!rows119[0].value.count && !rows119[0].answer);
    VideoCommit119(old, ok);
    VideoAnswer119(old, 0); VideoAnswer119(old, 5);
    CHECK(!rows119[0].answer);
    choose(old, 2);
    NSString *first = Values119();
    VideoCommit119(old, (VideoResult119){VideoFailed119, 1, {-1}});
    choose(old, 1);
    CHECK([first isEqual:Values119()] && rows119[0].answer == 3);
    VideoSummaryPage119 *q = openPage(w);
    [p toggle]; CHECK(recording119 && [q->_values.text isEqual:first]);
    [q inactive]; [q toggle];
    CHECK(recording119 && !q->_values.text.length && q->_values.hidden && !q->_toggle.enabled);
    q = openPage(w);
    CHECK([q->_values.text isEqual:first]);
    [q toggle];
    CHECK(!recording119 && !Values119().length && !q->_values.text.length && !startDelivery(0));
    [q toggle];
    uint64_t newer = startDelivery(0);
    VideoCommit119(old, ok); choose(old, 0);
    CHECK(newer > old && rows119[0].attempts == 1 && !rows119[0].answer && !rows119[0].value.count);
    startReader(2); VideoCommit119(newer, ok);
    CHECK(!rows119[0].value.count);
    [q toggle]; [q toggle]; CHECK(recording119 && !Values119().length);
}

static void faults(UIWindow *w, NSDictionary *data) {
    uint64_t t = startReader(0);
    reader(t, data, YES, YES, YES, YES, @"ok", @"row");
    CHECK(rows119[2].value.end == VideoChecked119);
    uint64_t next = startReader(0);
    CHECK(!rows119[2].value.count && rows119[2].attempts == 2);
    // Background eligibility lost after populating the result. Main gate recovered.
    CHECK(reader(next, data, NO, YES, YES, YES, @"ok", @"row") == 0);
    reader(t, data, YES, YES, YES, YES, @"ok", @"row");
    CHECK(!rows119[2].value.count && rows119[2].value.end == VideoInterrupted119);
    reader(startReader(0), data, YES, NO, YES, YES, @"ok", @"row");
    CHECK(!rows119[2].value.count);
    reader(startReader(0), data, YES, YES, YES, YES, nil, @"row");
    CHECK(!rows119[2].value.count);
    reader(startReader(0), data, YES, YES, YES, YES, @"ok", nil);
    CHECK(!rows119[2].value.count);
    t = startDelivery(0);
    delivery(t, @{@"prepared":@NO}, (D97Policy){0}, NO, NO, NO, NO, NO);
    CHECK(rows119[0].value.end == VideoFailed119);
    D97Policy read = {.requested=true, .returned=true};
    delivery(startDelivery(0), nil, read, YES, YES, NO, YES, NO);
    CHECK(rows119[0].value.end == VideoFailed119 && rows119[0].value.field[14] == 3);
    t = startDelivery(0);
    delivery(t, @{@"prepared":@YES}, read, YES, YES, YES, YES, NO);
    choose(t, 1);
    CHECK(rows119[0].value.end == VideoChecked119 && rows119[0].answer == 2);
    delivery(startDelivery(0), nil, (D97Policy){.requested=true}, NO, NO, NO, NO, YES);
    CHECK(!rows119[0].answer && !rows119[0].value.end && rows119[0].value.field[11] == 2);
    CHECK(rows119[0].value.field[14] == 1 && rows119[0].value.field[17] == INT64_MIN);
    play(startPlay(0),30,30,30,PreviewHDOK,YES,YES,nil);
    CHECK(rows119[6].value.end == VideoChecked119);
    play(startPlay(0),30,30,29,PreviewHDOK,YES,YES,nil);
    CHECK(rows119[6].value.end == VideoFailed119);
    play(startPlay(0),30,30,30,PreviewHDOK,YES,NO,nil);
    CHECK(!rows119[6].value.end);
    play(startPlay(0),7,6,5,PreviewHDStopped,NO,YES,@"handoff");
    CHECK(rows119[6].value.end == VideoFailed119);
    play(startPlay(0),30,30,30,Error119,YES,YES,nil);
    CHECK(rows119[6].value.end == VideoFailed119);
    VideoSummaryPage119 *q = openPage(w);
    [q toggle]; [q toggle];
}

int main(void) { @autoreleasepool {
    UIWindow *w = [[UIWindow alloc] initWithWindowScene:[UIWindowScene new]];
    [w makeKeyAndVisible];
    NSDictionary *row = @{@"stage":@"ok", @"error":@0, @"completed":@YES, @"frames":@30,
        @"empty_markers":@1, @"crc_match":@30, @"all":@4294967295, @"pts_match":@30, @"pts_absent":@0,
        @"dts_match":@30, @"dts_absent":@0, @"duration_match":@30, @"duration_invalid":@0,
        @"setup_us":@11, @"first_image_us":@22, @"reader_to_eof_us":@33, @"mp4_verified_bytes":@116251,
        @"single_video_no_audio":@YES};
    switches(w); faults(w, row);
    D97Policy policy = {.tap=500, .submitted=51999, .readyObserved=60500, .copyAccepted=83599,
                        .sampled=true, .sawRendering=true, .sawReady=true, .requested=true, .returned=true};
    NSDictionary *input = @{@"error":@0, @"markers":@2};
    // Exercise slot order independently of recording order.
    uint64_t read = startReader(0);
    reader(read, row, YES, YES, YES, YES, @"ok", @"row"); VideoAnswer119(read, 1);
    uint64_t a = startDelivery(0);
    delivery(a, @{@"input":input, @"prepared":@YES}, policy, YES, NO, NO, YES, NO);
    choose(a, 3);
    NSDictionary *vt = @{@"status":@"ok", @"error":@0, @"submit":@0, @"callback":@0, @"callbacks":@1,
                         @"images":@1, @"hardware":@"hardware", @"hardware_status":@0, @"matched":@YES};
    delivery(startDelivery(1), @{@"input":input, @"prepared":@YES, @"vt":vt}, policy, YES, YES, YES, YES, NO);
    choose(a, 0);
    NSMutableDictionary *partial = [row mutableCopy];
    [partial addEntriesFromDictionary:@{@"stage":@"decoded_pts",@"duration_match":@0,@"duration_invalid":@30,
        @"dts_match":@0,@"dts_absent":@30,@"mp4_verified_bytes":@92580}];
    reader(startReader(1), partial, YES, YES, YES, NO, @"partial", @"row");
    reader(startReader(2), @{@"error":@-12911, @"frames":@0, @"all":@0, @"setup_us":@0,
           @"completed":@NO, @"first_image_us":@0, @"reader_to_eof_us":@0}, YES, YES, NO, NO, @"error", @"row");
    reader(startReader(3), row, YES, YES, YES, YES, @"ok", @"row");
    reader(startReader(3), row, NO, YES, YES, YES, @"ok", @"row");
    uint64_t t = startPlay(0);
    play(t, 30,30,30,PreviewHDOK,YES,YES,nil);
    CHECK(!rows119[6].answer); observe(t,30,30,30,2); observe(t,30,30,30,0);
    t = startPlay(1);
    play(t, 2,1,1,PreviewHDStopped,NO,YES,nil);
    observe(t,2,1,1,0); CHECK(!rows119[7].answer); observe(t,2,1,1,1);
    VideoSummaryPage119 *p = openPage(w);
    CHECK([p->_state.text containsString:@"1 · A 直接送层 · 证据不完整 · 目视未确认"]);
    CHECK([p->_state.text containsString:@"2 · B 先解码 · 技术核验通过 · 目视未记录"]);
    CHECK([p->_state.text containsString:@"6 · 4K HEVC · 中断或未采信"]);
    CHECK([p->_state.text containsString:[@"7 · 软件 H.264 · 技术核验通过 · 目视" stringByAppendingString:answers108(30)[2]]]);
    CHECK([p->_state.text containsString:[@"8 · 软件 HEVC · 中断或未采信 · 目视" stringByAppendingString:answers108(1)[1]]]);
    printf("%s", p->_values.text.UTF8String);
    sequence119 = UINT64_MAX - 1;
    CHECK(startPlay(1) == UINT64_MAX && startPlay(0) == 0 && sequence119 == UINT64_MAX);
} return 0; }
'''


class HubLedger119(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "requires host Foundation")
    def test_ledger_and_writers(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, TMPDIR=tmp, CLANG_MODULE_CACHE_PATH=tmp)
            env.pop("SDKROOT", None)
            exe = Path(tmp) / "ledger"
            subprocess.run(["/usr/bin/clang", "-x", "objective-c", "-fobjc-arc", "-fblocks",
                            "-Wall", "-Wextra", "-Werror", "-fno-modules", "-framework", "Foundation",
                            "-", "-o", exe], input=model(), env=env, cwd=tmp, text=True, check=True, timeout=30)
            images = subprocess.check_output(["/usr/bin/otool", "-L", exe], env=env, cwd=tmp, text=True, timeout=5)
            self.assertNotRegex(images, r"/(?:UIKit|AppKit|AVFoundation|AVKit|Metal|VideoToolbox)\.framework/")
            output = subprocess.check_output([exe], env=env, cwd=tmp, text=True, timeout=5)

        rows = [[int(x) if x else None for x in line.split(",")] for line in output.splitlines()]
        self.assertEqual(len(rows), 8)
        first = rows[2][2]
        # slot order, attempt count, technical result, manual answer, evidence vector
        expected = [
            (1, 1, 2, 4, [0, 2, 1] + [None]*8 + [1, 1, 1, 2, 51, 60, 83]),
            (2, 1, 1, 0, [0, 2, 1, 0, 0, 0, 1, 1, 2, 0, 1, 1, 1, 1, 4, 51, 60, 83]),
            (0, 1, 1, 0, [0, 1, 30, 1, 30, 4294967295, 30, 0, 30, 0, 30, 0, 11, 22, 33, 116251, 1, 1]),
            (3, 1, 2, 0, [0, 1, 30, 1, 30, 4294967295, 30, 0, 0, 30, 0, 30, 11, 22, 33, 92580, 1, 0]),
            (4, 1, 3, 0, [-12911, 0, 0]),
            (6, 2, 0, 0, []),
            (7, 1, 1, 3, [30, 30, 30, 125000, 62500, 2]),
            (8, 1, 0, 2, [2, 1, 1, 125000]),
        ]
        for slot, (offset, attempts, end, answer, values) in enumerate(expected, 1):
            with self.subTest(slot=slot):
                self.assertEqual(rows[slot-1], [119, slot, first+offset, attempts, end, answer] +
                                 values + [None]*(18-len(values)))


if __name__ == "__main__":
    unittest.main()
