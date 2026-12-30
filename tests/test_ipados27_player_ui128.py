# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Manual player controls on a synthetic clock and a deterministic work queue."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest


HOST = runpy.run_path(str(Path(__file__).with_name("test_ipados27_check27_status26.py")))
HERE = HOST["HERE"]
PAGE = (HERE / "Check27Player.m").read_text()


def section(first, last):
    a = PAGE.index(first)
    return PAGE[a:PAGE.index(last, a)]


class SystemPlayer(unittest.TestCase):
    def test_route_and_roles(self):
        self.assertEqual(PAGE.count("[player play]"), 1)
        self.assertEqual(PAGE.count("[_player play]"), 1)
        self.assertIn("_mode.selectedSegmentIndex = 0;", PAGE)
        self.assertIn("_receipt.pending || !_receipt.inspect", PAGE)
        self.assertIn("_player.timeControlStatus != AVPlayerTimeControlStatusPaused", PAGE)
        self.assertIn("_receipt.heldMedia[i]", PAGE)
        self.assertIn("since > _receipt.settledAt", PAGE)
        self.assertEqual(PAGE.count("[_layer copyDisplayedPixelBuffer]"), 1)
        self.assertEqual(PAGE.count("queue:NSOperationQueue.mainQueue"), 2)
        self.assertEqual(PAGE.count("dispatch_group_async(_jobs,_work"), 2)
        self.assertIn("AVPlayerItemFailedToPlayToEndTimeNotification object:item", PAGE)
        self.assertIn("AVPlayerItemDidPlayToEndTimeNotification object:item", PAGE)
        self.assertIn("AVPlayerItemFailedToPlayToEndTimeErrorKey", PAGE)
        self.assertIn("AVPlayerAudiovisualBackgroundPlaybackPolicyPauses", PAGE)
        self.assertIn("player.preventsDisplaySleepDuringVideoPlayback = NO", PAGE)
        for forbidden in ("AVPlayerItemVideoOutput", "AVSampleBufferDisplayLayer", "VideoToolbox", "AVAudio",
                          "playImmediately", "seekTo", "AVAssetReader", "NSURLSession", "NSLog", "AVCapture",
                          "dispatch_sync(", "dispatch_group_wait", "dispatch_semaphore_wait", "NSFileManager"):
            self.assertNotIn(forbidden, PAGE)
        self.assertNotIn("playerAsset128(", section("- (void)viewDidLoad", "- (void)toggle"))
        self.assertIn("playerAsset128(", section("- (void)toggle", "@end"))
        self.assertLess(PAGE.index("self.active = nil;"), PAGE.index("[_player pause]"))
        self.assertLess(PAGE.index("[task cancel]"), PAGE.index("[_player pause]"))

    def test_presence_guards(self):
        view = section("- (BOOL)front", "- (BOOL)quiet")
        for check in ("self.viewIfLoaded.window == w", "w.isKeyWindow", "!w.hidden", "w.alpha > .99",
                      "w.windowScene == _scene", "UISceneActivationStateForegroundActive",
                      "!self.presentedViewController", "_page.dragging", "_page.decelerating",
                      "_host.window != _window", "_button.window != _window", "_layer.superlayer == _host.layer",
                      "CGRectEqualToRect(_layer.frame,_host.bounds)", "_layer.player == _player"):
            self.assertIn(check, view)
        self.assertEqual(view.count("CGRectContainsRect"), 2)
        for notification in ("NSProcessInfoThermalStateDidChangeNotification",
                             "UIWindowDidResignKeyNotification", "UIWindowDidBecomeHiddenNotification"):
            self.assertIn(notification, PAGE)
        for hook in ("sceneWillResignActive:", "sceneDidEnterBackground:", "sceneDidDisconnect:"):
            self.assertIn("inactive]", section(hook, "}"))
        self.assertIn("人工目视", PAGE)
        self.assertIn("回调间隔不代表掉帧数", PAGE)

    @unittest.skipUnless(sys.platform == "darwin" and HOST["SDK"].is_dir(), "requires macOS SDK")
    def test_controller(self):
        header = (HERE / "PlayerSample128.h").read_text()
        definitions = header[header.index("typedef NS_ENUM"):header.index("};")+2]
        fields = section("    UIScrollView *_page;", "\n}")
        methods = section("- (BOOL)quiet", "- (void)viewDidAppear")
        methods += section("- (void)closeQuestion", "\n@end")
        text = (MODEL.replace("// ENUMS", definitions)
                .replace("// CLOCK", section("static BOOL live128", "@interface PlayerController128"))
                .replace("// FIELDS", fields)
                .replace("// FLOW", methods))
        with tempfile.TemporaryDirectory() as tmp:
            HOST["build_and_replay"](text, HERE, Path(tmp), 0)


MODEL = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include "PlayerClock128.h"

// No media, files, UI framework, device or wall clock. Test code advances
// each queue explicitly, including delivery after stop and stale timers.
#define CADisplayLink DisplayStub128
#define AVPlayer PlayerStub128
#define AVPlayerItem ItemStub128
#define AVURLAsset AssetStub128
#define AVPlayerLayer LayerStub128
typedef struct { int64_t value; int32_t timescale; int64_t epoch; } CMTime;
#define CMTIME_IS_NUMERIC(t) ((t).value != INT64_MIN)
typedef int *CVPixelBufferRef;
typedef int AVPlayerTimeControlStatus;
enum {
    AVPlayerAudiovisualBackgroundPlaybackPolicyPauses = 4,
    AVPlayerTimeControlStatusPaused = 0, AVPlayerTimeControlStatusPlaying = 1, AVPlayerTimeControlStatusWaitingToPlayAtSpecifiedRate = 2,
    AVPlayerItemStatusReadyToPlay = 1, AVPlayerStatusReadyToPlay = 1,
    AVPlayerItemStatusFailed = 2, AVPlayerStatusFailed = 2, AVLayerVideoGravityResizeAspect = 1
};
#define AVPlayerItemDidPlayToEndTimeNotification @"ended"
#define AVPlayerItemFailedToPlayToEndTimeNotification @"failed"
#define AVPlayerItemFailedToPlayToEndTimeErrorKey @"error"
// ENUMS

static double now;
static BOOL occupied128, cool, visible, absent;
static unsigned attempts128, plays, released, sampled, prepared, copied;
static int pixel;
static dispatch_block_t timeout, job, completion, drained, effect;
static double time128(void) { return now; }
static BOOL cool128(void) { return cool; }
static void storeJob(dispatch_block_t b) { assert(!job); job=b; }
static void complete(dispatch_block_t b) { assert(!completion); completion=b; }
static void work(void) { assert(job); dispatch_block_t b=job; job=nil; b(); }
static void deliver(void) { assert(completion); dispatch_block_t b=completion; completion=nil; b(); }
static void retire(void) { assert(!job && drained); dispatch_block_t b=drained; drained=nil; b(); }
static uint32_t CVPixelBufferGetPixelFormatType(CVPixelBufferRef p) { assert(p); return 0x34323076; }
static size_t CVPixelBufferGetWidth(CVPixelBufferRef p) { assert(p); return 1920; }
static size_t CVPixelBufferGetHeight(CVPixelBufferRef p) { assert(p); return 1080; }
static void CVPixelBufferRelease(CVPixelBufferRef p) { assert(p == &pixel); ++released; }

@protocol UIViewControllerTransitionCoordinator
@end
@interface WindowPart : NSObject
@property BOOL enabled;
@property NSInteger selectedSegmentIndex;
@property(copy) NSString *text;
@property int bounds;
@property(readonly) WindowPart *layer;
- (NSString *)titleForSegmentAtIndex:(NSInteger)i;
- (void)addSublayer:(id)layer;
- (void)didReceiveMemoryWarning;
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator;
- (void)viewWillDisappear:(BOOL)flag;
- (void)viewDidLayoutSubviews;
@end
@implementation WindowPart
- (NSString *)titleForSegmentAtIndex:(NSInteger)i { assert(i==1); return @"有停顿"; }
- (WindowPart *)layer { return self; }
- (void)addSublayer:(id)layer { assert(layer); }
- (void)didReceiveMemoryWarning {}
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {}
- (void)viewWillDisappear:(BOOL)flag {}
- (void)viewDidLayoutSubviews {}
@end
typedef WindowPart UIScrollView, UISegmentedControl, UIButton, UILabel, UIView, UIWindow, UIWindowScene;

@interface AVURLAsset : NSObject
@property BOOL cancelled;
- (void)cancelLoading;
@end
@implementation AVURLAsset
- (void)cancelLoading { _cancelled = YES; }
@end
@interface AVPlayerItem : NSObject
@property(strong) AVURLAsset *asset;
@property int status;
@property(strong) NSError *error;
@property CMTime currentTime;
+ (instancetype)playerItemWithAsset:(AVURLAsset *)asset;
@end
@implementation AVPlayerItem
+ (instancetype)playerItemWithAsset:(AVURLAsset *)a {
    AVPlayerItem *item=[AVPlayerItem new]; item.asset=a; return item;
}
@end
@interface AVPlayer : NSObject
@property(strong) AVPlayerItem *currentItem;
@property(strong) NSError *error;
@property int status, audiovisualBackgroundPlaybackPolicy, timeControlStatus;
@property BOOL muted, allowsExternalPlayback, externalPlaybackActive, preventsDisplaySleepDuringVideoPlayback;
@property float rate, volume;
- (void)play;
- (void)pause;
- (void)replaceCurrentItemWithPlayerItem:(AVPlayerItem *)item;
@end
@implementation AVPlayer
- (instancetype)init {
    if ((self=[super init])) { _volume=1; _allowsExternalPlayback=YES; _preventsDisplaySleepDuringVideoPlayback=YES; }
    return self;
}
- (void)play {
    assert(_muted && !_volume && !_allowsExternalPlayback && !_externalPlaybackActive && _currentItem &&
           !_preventsDisplaySleepDuringVideoPlayback && _audiovisualBackgroundPlaybackPolicy==4);
    ++plays; _rate=1; _timeControlStatus=AVPlayerTimeControlStatusPlaying;
}
- (void)pause { _rate=0; _timeControlStatus=AVPlayerTimeControlStatusPaused; }
- (void)replaceCurrentItemWithPlayerItem:(AVPlayerItem *)item { _currentItem=item; }
@end
@interface AVPlayerLayer : NSObject
@property(strong) AVPlayer *player;
@property BOOL readyForDisplay, removed;
@property int frame, videoGravity;
+ (instancetype)playerLayerWithPlayer:(AVPlayer *)p;
- (void)removeFromSuperlayer;
- (CVPixelBufferRef)copyDisplayedPixelBuffer;
@end
@implementation AVPlayerLayer
+ (instancetype)playerLayerWithPlayer:(AVPlayer *)p {
    AVPlayerLayer *layer=[AVPlayerLayer new]; layer.player=p; return layer;
}
- (void)removeFromSuperlayer { _removed=YES; }
- (CVPixelBufferRef)copyDisplayedPixelBuffer {
    assert(_readyForDisplay && _player.timeControlStatus == AVPlayerTimeControlStatusPaused && !_player.rate);
    ++copied;
    if (effect) { dispatch_block_t f=effect; effect=nil; f(); }
    return absent ? NULL : &pixel;
}
@end
@interface CADisplayLink : NSObject
@property BOOL invalid;
+ (instancetype)displayLinkWithTarget:(id)target selector:(SEL)s;
- (void)addToRunLoop:(id)loop forMode:(id)mode;
- (void)invalidate;
@end
@implementation CADisplayLink
+ (instancetype)displayLinkWithTarget:(id)t selector:(SEL)s { return [CADisplayLink new]; }
- (void)addToRunLoop:(id)loop forMode:(id)mode {}
- (void)invalidate { _invalid=YES; }
@end
// CLOCK
static BOOL rejectAsset;
static AVURLAsset *playerAsset128(unsigned slot, BOOL (^gate)(void), NSString **stage) {
    ++prepared; assert(slot < 2); *stage=@"local_file";
    return !rejectAsset && gate() ? [AVURLAsset new] : nil;
}
static int playerFrame128(unsigned slot, CVPixelBufferRef p, BOOL (^gate)(void)) {
    ++sampled; assert(p == &pixel && slot < 2);
    return gate() ? *p : PlayerFrame128Cancelled;
}
#define dispatch_after(when,on,...) do { timeout = (__VA_ARGS__); } while(0)
#define dispatch_group_async(g,q,...) storeJob(__VA_ARGS__)
#define dispatch_async(q,...) complete(__VA_ARGS__)
#define dispatch_group_notify(g,q,...) do { assert(!drained); drained = (__VA_ARGS__); } while (0)

@interface PlayerController128 : WindowPart
@property(atomic,strong) NSProgress *active;
@end
@implementation PlayerController128 {
@public
// FIELDS
}
- (BOOL)front { return visible; }
- (BOOL)visible { return visible; }
- (void)buttonTitle:(NSString *)title { _button.text = title; }
// FLOW
@end
#undef dispatch_after
#undef dispatch_group_async
#undef dispatch_async
#undef dispatch_group_notify

static PlayerController128 *c;
static void setup(void) {
    assert(!occupied128 && !job && !completion && !drained);
    now=1; timeout=nil; effect=nil; cool=visible=YES; absent=rejectAsset=NO;
    attempts128=plays=released=sampled=prepared=copied=0;
    c=[PlayerController128 new];
    c->_button=[WindowPart new];
    c->_choice=[WindowPart new];
    c->_mode=[WindowPart new]; c->_mode.selectedSegmentIndex=1;
    c->_seen=[WindowPart new];
    c->_details=[WindowPart new];
    c->_status=[WindowPart new];
    c->_host=[WindowPart new];
    c->_work=dispatch_get_main_queue();
    c->_choice.enabled=c->_mode.enabled=c->_button.enabled=YES;
}
static void start(void) {
    [c toggle];
    assert(c.active && !c->_choice.enabled && !c->_mode.enabled && !c->_seen.enabled && occupied128 && timeout && job);
    work(); deliver();
    assert(c.active && c->_receipt.issued && c->_link && c->_layer && c->_item && [c quiet]);
}
static void tick(int ms) {
    AVPlayerItem *it=c->_item;
    assert(it && c->_link && c.active);
    now+=.05;
    it.currentTime=(CMTime){ms,1000,0};
    it.status=1; c->_player.status=1;
    [c tick:c->_link];
}
static void at(int ms) {
    c->_layer.readyForDisplay=YES; c->_player.timeControlStatus=1; tick(ms);
    if (c.active && c->_receipt.holding) {
        assert(!c->_player.rate && !job);
        tick(ms);
        if (c.active) tick(ms);
        if (c.active) { assert(c->_player.rate==1); tick(ms); }
    }
}
static void end(int ms) {
    now+=.05;
    c->_item.currentTime=(CMTime){ms,1000,0};
    [NSNotificationCenter.defaultCenter postNotificationName:@"ended" object:c->_item];
}
static void checkClosed(BOOL error) {
    assert(!c.active && !c->_link && !c->_layer && !c->_player && !c->_asset && !c->_item);
    assert(!c->_jobs && !c->_endObserver && !c->_errorObserver && !c->_button.enabled && c->_choice.enabled && c->_mode.enabled);
    assert(c->_receipt.failed==error && c->_canAnswer==!error && c->_seen.enabled==!error);
    assert(!job && !completion);
    retire();
    assert(!occupied128);
    [c toggle]; assert(!c.active);
}
static void examples(void) {
    setup(); start();
    c->_player.timeControlStatus=2; tick(0); tick(0);
    c->_player.timeControlStatus=1; tick(100);
    assert(!job && c->_receipt.clock.waits==1);
    at(100); assert(job); pixel=3; work();
    at(400); assert(!job && copied==1); deliver();
    at(450); assert(!job);
    at(550); pixel=16; work();
    assert(c->_receipt.pending && c->_receipt.answers==1);
    CADisplayLink *link=c->_link;
    AVPlayer *player=c->_player; AVPlayerLayer *layer=c->_layer; AVURLAsset *asset=c->_asset;
    NSProgress *first=c.active;
    end(1000);
    assert(c.active && link.invalid && !player.rate && c->_receipt.ended && !c->_link);
    [c tick:link]; assert(copied==2);
    deliver();
    assert(layer.removed && !layer.player && !player.currentItem && asset.cancelled && first.cancelled);
    assert(changed128(c->_receipt) && [c->_status.text containsString:@"帧号递增"]);
    assert(plays==3 && copied==2 && sampled==2 && released==2 && prepared==1);
    assert([c->_details.text containsString:@"1920×1080 · 34323076"]);
    checkClosed(NO);
    c->_seen.selectedSegmentIndex=1;
    [c answer]; assert(!c->_canAnswer && [c->_details.text containsString:@"人工目视"]);
    NSString *r=c->_details.text; [c answer]; assert([r isEqual:c->_details.text]);
    dispatch_block_t old=timeout; c->_choice.selectedSegmentIndex=1; start();
    [c answerTask:first index:0 frame:29]; [c failed:first error:nil]; old();
    assert(plays==4 && attempts128==3 && c.active && !c->_receipt.answers);
    at(600); pixel=23; work(); deliver(); end(1000);
    assert(!changed128(c->_receipt) && c->_receipt.answers==2 && c->_receipt.clock.requestMask==2);
    assert([c->_details.text containsString:@"错过采样窗口"]);
    checkClosed(NO); [c inactive]; assert(!c->_seen.enabled);
    setup(); start(); end(1000);
    assert(!changed128(c->_receipt) && !c->_receipt.clock.ticks);
    checkClosed(NO);
    setup(); start(); absent=YES; at(105); at(160); at(720); at(730); end(1000);
    assert(!changed128(c->_receipt) && !sampled && !released && copied==2 &&
           [c->_details.text containsString:@"未取到图像"]);
    checkClosed(NO);
    int frames[]={-5,-3,-2,-1,0,1,7,8,9,29};
    for (unsigned i=0;i<10;i++) {
        setup(); start();
        at(120); pixel=8; work(); deliver();
        at(605); pixel=frames[i]; work(); deliver(); end(1000);
        assert(changed128(c->_receipt)==(frames[i]>8));
        checkClosed(NO);
    }
    setup(); start();
    effect=^{ c->_item.currentTime=(CMTime){450,1000,0}; };
    at(449);
    assert(!changed128(c->_receipt) && [c->_details.text containsString:@"媒体时钟改变"]);
    assert(!sampled && released==1 && plays==1);
    checkClosed(YES);
}
static void pauses(void) {
    // The default mode must never ask for a pixel, even with both windows open.
    setup(); c->_mode.selectedSegmentIndex=0; start();
    at(101); at(333); at(550); at(854); end(1000);
    assert(plays==1 && !copied && !c->_receipt.clock.requestMask && !changed128(c->_receipt));
    assert([c->_details.text containsString:@"连续目视，未请求取图"]);
    checkClosed(NO);
    c->_mode.selectedSegmentIndex=1; [c toggle]; assert(!c.active && plays==1);
    setup(); c->_mode.selectedSegmentIndex=-1; [c toggle]; assert(!c.active && !attempts128);
    c->_mode.selectedSegmentIndex=2; [c toggle]; assert(!c.active && !attempts128);
    // Pause may be asynchronous. Do not read on the request or first paused tick.
    setup(); start(); c->_layer.readyForDisplay=YES;
    tick(100); assert(!copied && !c->_player.rate && c->_receipt.holding==1);
    c->_player.timeControlStatus=1; tick(102); assert(!copied && !job);
    c->_player.timeControlStatus=0; tick(103); assert(!copied && !job);
    [c tick:c->_link]; assert(!copied && !job);
    tick(103); assert(copied==1 && job && plays==2);
    assert(!c->_receipt.observedPlaying && c->_receipt.resumed==1);
    c->_player.timeControlStatus=2; tick(103);
    assert(!c->_receipt.observedPlaying && !c->_receipt.holding);
    pixel=3; work(); deliver(); at(111);
    assert(c->_receipt.observedPlaying==1 &&
           c->_receipt.observedAt[0]>c->_receipt.resumeAt[0] &&
           c->_receipt.resumeAt[0]>c->_receipt.pauseAt[0]);
    at(595); pixel=17; work(); deliver(); end(1000);
    assert(copied==2 && plays==3 && changed128(c->_receipt));
    assert([c->_details.text containsString:@"至观察到播放"]);
    Receipt128 record=c->_receipt; record.observedPlaying=1; assert(!changed128(record));
    record=c->_receipt; record.resumeAt[1]=NAN; assert(!changed128(record));
    record=c->_receipt; record.heldMedia[0]=.108; assert(!changed128(record));
    checkClosed(NO);
    // Never resume a cancelled item or publish a copied buffer after a state change.
    for (int i=0;i<16;i++) {
        setup(); start(); c->_layer.readyForDisplay=YES; tick(110); tick(110);
        assert(!copied && !job && c->_receipt.settling);
        switch (i) {
        case 0: [c inactive]; break;
        case 1: tick(450); break;
        case 2: c->_player.timeControlStatus=1; tick(110); break;
        case 3: c->_player.rate=1; tick(110); break;
        case 4: c->_layer.readyForDisplay=NO; tick(110); break;
        case 5: tick(111); break;
        case 6: now=7; tick(110); break;
        case 7: end(1000); break;
        case 8: c->_player.volume=1; tick(110); break;
        case 9: cool=NO; tick(110); break;
        default:
            effect=^{
                if (i==10) c->_player.timeControlStatus=1;
                if (i==11) c->_player.rate=1;
                if (i==12) c->_layer.readyForDisplay=NO;
                if (i==13) end(1000);
                if (i==14) c->_item.status=0;
                if (i==15) c->_player.status=0;
            };
            tick(110);
        }
        assert(plays==1 && !sampled && !c->_receipt.answers);
        assert(copied==(i>=10) && copied==released && !changed128(c->_receipt));
        checkClosed(YES);
    }
}
static void aborts(void) {
    setup(); visible=NO; [c toggle];
    visible=YES; cool=NO; [c toggle]; assert(!attempts128 && !occupied128);
    setup(); rejectAsset=YES; [c toggle]; work(); deliver();
    assert(!plays && !copied); checkClosed(YES);
    setup(); [c toggle]; work(); now=7; deliver();
    assert(!plays); checkClosed(YES);
    setup(); [c toggle]; [c toggle]; assert(!c.active && job);
    c->_choice.selectedSegmentIndex=1; [c toggle];
    assert(!c.active && attempts128==1 && occupied128);
    work(); deliver(); retire(); assert(!occupied128 && !plays);
    for (int problem=0;problem<23;problem++) {
        setup(); start();
        AVPlayer *p=c->_player; NSProgress *token=c.active;
        CADisplayLink *l=c->_link;
        switch (problem) {
            case 0: [c toggle]; break;
            case 1: [c inactive]; break;
            case 2: visible=NO; [c viewDidLayoutSubviews]; break;
            case 3: [c didReceiveMemoryWarning]; break;
            case 4: [c scrollViewWillBeginDragging:nil]; break;
            case 5: [c viewWillDisappear:NO]; break;
            case 6: timeout(); break;
            case 7: cool=NO; [c thermal:nil]; assert(token.cancelled); deliver(); break;
            case 8: now=7; at(200); break;
            case 9: p.volume=.01f; at(200); break;
            case 10: p.muted=NO; at(200); break;
            case 11: p.allowsExternalPlayback=YES; at(200); break;
            case 12: p.externalPlaybackActive=YES; at(200); break;
            case 13: p.audiovisualBackgroundPlaybackPolicy=0; at(200); break;
            case 14: [p replaceCurrentItemWithPlayerItem:nil]; at(200); break;
            case 15: p.status=2; [c tick:l]; break;
            case 16: [NSNotificationCenter.defaultCenter postNotificationName:@"failed" object:c->_item
                          userInfo:@{@"error":[NSError errorWithDomain:@"local" code:-55 userInfo:nil]}];
                     assert([c->_details.text containsString:@"-55"]); break;
            case 17: end(990); break;
            case 18: at(-1); break;
            case 19: at(1001); break;
            case 20: at(99); at(98); break;
            case 21: at(99); now-=.1; at(100); break;
            case 22: [c viewWillTransitionToSize:(CGSize){100,200} withTransitionCoordinator:nil]; break;
        }
        assert(!copied && token.cancelled && l.invalid && !p.rate && !p.currentItem);
        timeout(); [c tick:l]; checkClosed(YES);
    }
    for (int i=0;i<4;i++) {
        setup(); start();
        effect=^{
            if (i==0) [c inactive];
            if (i==1) now=7;
            if (i==2) c->_item.currentTime=(CMTime){90,1000,0};
            if (i==3) c->_player.volume=1;
        };
        at(100);
        assert(copied==1 && released==1 && !sampled && !c->_receipt.answers);
        checkClosed(YES);
    }
    setup(); start(); at(201); [c inactive]; work(); deliver();
    assert(released==1 && !c->_receipt.answers); checkClosed(YES);
    setup(); start(); at(201); pixel=6; work(); end(1000);
    now=7; deliver();
    assert(released==1 && !c->_receipt.answers); checkClosed(YES);
    setup(); start(); at(201); work(); [c toggle];
    dispatch_block_t late=completion; completion=nil; retire();
    c->_choice.selectedSegmentIndex=1; start(); at(200);
    late(); assert(c.active && !c->_receipt.answers && c->_receipt.pending);
    pixel=5; work(); deliver();
    assert(c->_receipt.answers==1 && c->_receipt.frame[0]==5);
    [c toggle]; checkClosed(YES);
}
int main(void) {
    @autoreleasepool {
        double t;
        assert(!movieTime128((CMTime){0,0,0},&t) && !movieTime128((CMTime){1,1,1},&t));
        assert(!movieTime128((CMTime){INT64_MIN,1000,0},&t));
        assert(movieTime128((CMTime){30000,30000,0},&t) && t==1.);
        examples();
        pauses();
        aborts();
    }
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
