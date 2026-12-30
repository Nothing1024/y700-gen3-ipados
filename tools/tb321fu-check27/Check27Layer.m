// SPDX-License-Identifier: BSD-2-Clause-Patent
// Separate iPad app. Only the two fixed, silent, non-reordered motion MP4s.
#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <QuartzCore/QuartzCore.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>
#include "Check27Layer.h"

struct Movie {
    const uint8_t *bytes, *rgb, *alt;
    unsigned length, offsets[31], crc[30], all;
};
#define TB_AV_LOCAL 1
#include "MovieFixtures.h"
_Static_assert(sizeof movies / sizeof movies[0] == 2 && sizeof filenames / sizeof filenames[0] == 2,
               "two motion clips");

static BOOL cool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static BOOL live(NSProgress *task, double start) {
    return task && !task.cancelled && cool() && layerWithin(CACurrentMediaTime(), start);
}

// Only a regular file directly under the immutable app bundle. Never open a
// user-supplied URL. The byte-for-byte check precedes AVURLAsset creation.
static NSURL *verifyMovie(unsigned clip, NSProgress *task, double start) {
    if (!live(task,start) || clip > 1) return nil;
    const struct Movie *m = &movies[clip];
    if (m->length != (clip ? 101798u : 123661u)) return nil;
    NSURL *url = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:
        [NSString stringWithUTF8String:filenames[clip]] isDirectory:NO];
    if (!url.isFileURL || !url.fileSystemRepresentation) return nil;
    int fd = open(url.fileSystemRepresentation, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return nil;
    struct stat st;
    BOOL ok = !fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size == m->length;
    size_t used = 0;
    uint8_t bytes[4096];
    while (ok && live(task,start)) {
        ssize_t n = read(fd,bytes,MIN(sizeof bytes,m->length + 1 - used));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { ok = !n; break; }
        if ((size_t)n > m->length-used || memcmp(bytes,m->bytes+used,(size_t)n)) { ok = NO; break; }
        used += (size_t)n;
    }
    close(fd);
    return ok && used == m->length && live(task,start) ? url : nil;
}

// The displayed buffer is borrowed read-only. Do not modify attachments,
// padding or pixels. Claim a CRC only after a complete successful unlock.
static NSString *readImage(CVPixelBufferRef p, NSProgress *task, double start, LayerReceipt *r) {
    if (!live(task,start)) return @"已中止";
    if (CFGetTypeID(p) != CVPixelBufferGetTypeID()) return @"对象类型异常";
    OSType fmt = CVPixelBufferGetPixelFormatType(p);
    if (fmt != kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange ||
        CVPixelBufferGetWidth(p) != 1280 || CVPixelBufferGetHeight(p) != 720 ||
        !CVPixelBufferIsPlanar(p) || CVPixelBufferGetPlaneCount(p) != 2)
        return [NSString stringWithFormat:@"格式或尺寸不符 · %08x · %zu × %zu",fmt,
                CVPixelBufferGetWidth(p),CVPixelBufferGetHeight(p)];
    for (unsigned i=0; i<2; ++i) {
        size_t pitch = CVPixelBufferGetBytesPerRowOfPlane(p,i);
        if (CVPixelBufferGetWidthOfPlane(p,i) != (1280u >> i) ||
            CVPixelBufferGetHeightOfPlane(p,i) != (720u >> i) || pitch < 1280 || pitch > 16384)
            return @"平面布局不符";
    }
    r->geometry = true;
    if (!live(task,start)) return @"已中止";
    CVReturn rc = CVPixelBufferLockBaseAddress(p,kCVPixelBufferLock_ReadOnly);
    if (rc) return [NSString stringWithFormat:@"锁定错误 %d",rc];
    uLong crc = 0;
    NSString *issue = nil;
    for (unsigned i=0; i<2 && !issue; ++i) {
        const uint8_t *base = CVPixelBufferGetBaseAddressOfPlane(p,i);
        size_t pitch = CVPixelBufferGetBytesPerRowOfPlane(p,i);
        if (!base || pitch < 1280 || pitch > 16384) { issue = @"平面不可读"; break; }
        for (unsigned y=0; y<(720u >> i); ++y) {
            if (!(y % 16) && !live(task,start)) { issue = @"已中止"; break; }
            crc = crc32(crc,base + y*pitch,1280);
        }
    }
    rc = CVPixelBufferUnlockBaseAddress(p,kCVPixelBufferLock_ReadOnly);
    if (rc) return [NSString stringWithFormat:@"解锁错误 %d",rc];
    if (issue) return issue;
    r->actual = (uint32_t)crc;
    r->checked = true;
    return r->actual == r->expected ? nil : @"校验值不符，可能不是目标图";
}

static UILabel *label(NSString *text, UIFontTextStyle style) {
    UILabel *v = [UILabel new];
    v.font = [UIFont preferredFontForTextStyle:style];
    v.adjustsFontForContentSizeCategory = YES;
    v.numberOfLines = 0;
    v.text = text;
    return v;
}

@interface LayerController : UIViewController <UIScrollViewDelegate>
- (void)inactive;
@end

@implementation LayerController {
    UIScrollView *_page;
    UISegmentedControl *_codec, *_position, *_seen;
    UILabel *_status, *_details, *_hint;
    UIButton *_button;
    UIView *_host;
    AVPlayer *_player;
    AVPlayerLayer *_layer;
    AVURLAsset *_asset;
    NSProgress *_task;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
    dispatch_queue_t _work;
    dispatch_group_t _jobs;
    double _start, _locatedAt, _doneAt;
    unsigned _frame;
    LayerReceipt _r;
    CMTime _current, _before, _after;
    NSString *_issue;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _jobs = dispatch_group_create();
    _work = dispatch_queue_create("check27.layer",DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor = UIColor.systemBackgroundColor;
    _page = [UIScrollView new];
    _page.delegate = self;
    _page.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:_page];
    _codec = [[UISegmentedControl alloc] initWithItems:@[@"H.264",@"HEVC"]];
    _position = [[UISegmentedControl alloc] initWithItems:@[@"第 1 张 · 0 秒",@"第 14 张 · 13/30 秒"]];
    _codec.selectedSegmentIndex = _position.selectedSegmentIndex = 0;
    [_position addTarget:self action:@selector(hint) forControlEvents:UIControlEventValueChanged];
    [_codec addTarget:self action:@selector(hint) forControlEvents:UIControlEventValueChanged];
    _hint = label(nil,UIFontTextStyleSubheadline);
    [self hint];
    _button = [UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button setTitle:@"静音定位并取图" forState:UIControlStateNormal];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _host = [UIView new];
    _host.backgroundColor = UIColor.blackColor;
    _status = label(@"只检查内置无声短片，始终暂停。按下后最长 6 秒，可随时停止。",UIFontTextStyleHeadline);
    _seen = [[UISegmentedControl alloc] initWithItems:@[@"未确认",@"看到目标",@"未看到目标"]];
    _seen.selectedSegmentIndex = 0;
    _seen.enabled = NO;
    _details = label(@"尚无取图记录。",UIFontTextStyleBody);
    UIStackView *body = [[UIStackView alloc] initWithArrangedSubviews:@[
        label(@"暂停取图",UIFontTextStyleTitle1), _codec, _position, _hint, _button, _host, _status,
        label(@"目视核对 · 仅本页，不改变像素结论",UIFontTextStyleFootnote), _seen, _details,
        label(@"图层就绪不能证明可见。时间为播放器进度，图层不提供图像时间戳。未测硬解或连续播放。",UIFontTextStyleFootnote)]];
    body.axis = UILayoutConstraintAxisVertical;
    body.spacing = 12;
    body.translatesAutoresizingMaskIntoConstraints = NO;
    [_page addSubview:body];
    UILayoutGuide *safe = self.view.safeAreaLayoutGuide, *content = _page.contentLayoutGuide;
    NSLayoutConstraint *aspect = [_host.heightAnchor constraintEqualToAnchor:_host.widthAnchor multiplier:9./16.];
    aspect.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [body.centerXAnchor constraintEqualToAnchor:_page.frameLayoutGuide.centerXAnchor],
        [body.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor constant:-40],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:18],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [content.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor],
        aspect, [_host.heightAnchor constraintLessThanOrEqualToConstant:320],
        [_host.heightAnchor constraintLessThanOrEqualToAnchor:safe.heightAnchor multiplier:.55]
    ]];
    (void)cool();
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    for (NSNotificationName name in @[UIWindowDidResignKeyNotification, UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:name object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (void)hint {
    _seen.enabled = NO;
    _seen.selectedSegmentIndex = 0;
    _details.text = @"本次选择尚未测量。";
    _status.text = @"内置静音样片 · 最长 6 秒，可随时停止。";
    _hint.text = _position.selectedSegmentIndex ?
        @"目视目标 · 圆环在中间偏下，菱形在中间偏右。" : @"目视目标 · 圆环切过左边缘，菱形靠右上角。";
}

- (BOOL)visible {
    UIWindow *w = _window;
    return w && self.viewIfLoaded.window == w && w.isKeyWindow && !w.hidden && w.alpha > .99 &&
        w.windowScene && w.windowScene == _scene && _scene.activationState == UISceneActivationStateForegroundActive &&
        w.rootViewController == self && !self.presentedViewController && !_page.dragging && !_page.decelerating &&
        _host.window == w && !_host.hidden && _host.bounds.size.height >= 80 && _host.bounds.size.width >= 160 &&
        (!_layer || (_layer.superlayer == _host.layer && _layer.player == _player && !_layer.hidden &&
                     CGRectEqualToRect(_layer.frame,_host.bounds))) &&
        CGRectContainsRect(_page.bounds,[_page convertRect:_host.bounds fromView:_host]) &&
        CGRectContainsRect(_page.bounds,[_page convertRect:_button.bounds fromView:_button]);
}

- (BOOL)paused {
    return _player && _player.currentItem.asset == _asset && _player.muted && _player.volume == 0 &&
           !_player.allowsExternalPlayback && !_player.externalPlaybackActive && _player.rate == 0 &&
           _player.timeControlStatus == AVPlayerTimeControlStatusPaused;
}

- (BOOL)allowed:(NSProgress *)task {
    if (!task || task != _task) return NO;
    if (!live(task,_start)) [self finish:cool() ? @"已超时" : @"温控中止"];
    else if (![self visible]) [self finish:@"窗口或画面不可见"];
    else if (_player && ![self paused]) [self finish:@"暂停或本地静音条件变化"];
    return _task == task;
}

static BOOL reached(CMTime t, unsigned index) {
    return layerTarget(index,CMTIME_IS_NUMERIC(t) && !(t.flags & kCMTimeFlags_HasBeenRounded),
                       t.value,t.timescale,t.epoch);
}
static NSString *instant(CMTime t) {
    return CMTIME_IS_NUMERIC(t) ? [NSString stringWithFormat:@"%lld/%d 秒",t.value,t.timescale] : @"未测";
}

- (void)finish:(NSString *)status {
    if (!_task) return;
    [_task cancel];
    _task = nil;
    [_player pause];
    [_player.currentItem cancelPendingSeeks];
    _layer.player = nil;
    [_layer removeFromSuperlayer];
    [_player replaceCurrentItemWithPlayerItem:nil];
    [_asset cancelLoading];
    _player = nil; _layer = nil; _asset = nil;
    _window = nil; _scene = nil;
    _codec.enabled = _position.enabled = YES;
    [_button setTitle:@"静音定位并取图" forState:UIControlStateNormal];
    _seen.enabled = _r.located;
    _status.text = status;
    NSString *crc = _r.checked ? [NSString stringWithFormat:@"%08x · 预期 %08x",_r.actual,_r.expected] : @"未核验";
    _details.text = [NSString stringWithFormat:
        @"%@ · 第 %u 张 · 目标 %u/30 秒\n文件 %@ · 单视频无音轨 %@ · 定位 %@\n"
        @"定位后图层就绪 %@ · 取图 %@\n末次进度 %@\n取图前 %@ · 取图后 %@\n布局 %@ · CRC32 %@\n%@",
        [_codec titleForSegmentAtIndex:_codec.selectedSegmentIndex],_frame+1,_frame,
        _r.pinned ? @"已核对" : @"未确认", _r.tracks ? @"已核对" : @"未确认", _r.located ? @"已完成" : @"未完成",
        _r.ready ? @"是" : @"未观察到", !_r.requested ? @"未执行" : !_r.returned ? @"未采信" :
            _r.received ? @"有图" : @"空图",
        instant(_current),instant(_before),instant(_after),_r.geometry ? @"720p 420v" : @"未确认",crc,_issue ?: @""];
}

- (void)toggle {
    if (_task) { [self finish:@"手动停止"]; return; }
    if (dispatch_group_wait(_jobs,DISPATCH_TIME_NOW)) { _status.text = @"前次操作仍在收尾。"; return; }
    _window = self.viewIfLoaded.window;
    _scene = _window.windowScene;
    if (![self visible] || !cool()) { _status.text = @"请让按钮及画面完整可见、停止滚动，并确认温度正常。"; return; }
    NSUInteger clip = _codec.selectedSegmentIndex;
    if (clip > 1 || (NSUInteger)_position.selectedSegmentIndex > 1) return;
    _frame = _position.selectedSegmentIndex ? 13 : 0;
    _r = (LayerReceipt){.expected=movies[clip].crc[_frame]};
    _current = _before = _after = kCMTimeInvalid;
    _issue = nil; _doneAt = 0; _locatedAt = 0;
    _codec.enabled = _position.enabled = _seen.enabled = NO;
    _seen.selectedSegmentIndex = 0;
    [_button setTitle:@"停止并清除画面" forState:UIControlStateNormal];
    _status.text = @"正在核对资源及轨道…";
    _details.text = @"等待取图";
    NSProgress *task = _task = [NSProgress discreteProgressWithTotalUnitCount:1];
    double start = _start = CACurrentMediaTime();
    __weak LayerController *weakSelf = self;
    dispatch_group_async(_jobs,_work,^{
        NSURL *url = verifyMovie((unsigned)clip,task,start);
        dispatch_async(dispatch_get_main_queue(),^{
            LayerController *owner = weakSelf;
            if (![owner allowed:task]) return;
            if (!url) { [owner finish:@"内置样片未通过字节核对"]; return; }
            owner->_r.pinned = true;
            owner->_asset = [AVURLAsset URLAssetWithURL:url options:@{
                AVURLAssetReferenceRestrictionsKey:@(AVAssetReferenceRestrictionForbidAll),
                AVURLAssetPreferPreciseDurationAndTimingKey:@YES}];
            [owner tracks:task video:YES];
        });
    });
    [self tick:task];
}

- (void)tracks:(NSProgress *)task video:(BOOL)video {
    if (![self allowed:task]) return;
    if (!_asset) { [self finish:@"无本地资源"]; return; }
    __weak LayerController *weakSelf = self;
    [_asset loadTracksWithMediaType:video ? AVMediaTypeVideo : AVMediaTypeAudio
        completionHandler:^(NSArray<AVAssetTrack *> *tracks, NSError *error) {
        dispatch_async(dispatch_get_main_queue(),^{
            LayerController *owner = weakSelf;
            if (![owner allowed:task]) return;
            if (error || !tracks || tracks.count != (video ? 1u : 0u)) {
                [owner finish:@"未确认单视频轨和零音轨"]; return;
            }
            if (video) [owner tracks:task video:NO];
            else [owner attach:task];
        });
    }];
}

- (void)attach:(NSProgress *)task {
    if (![self allowed:task]) return;
    _r.tracks = true;
    AVPlayerItem *item = [AVPlayerItem playerItemWithAsset:_asset];
    AVPlayer *player = [AVPlayer new];
    player.muted = YES;
    player.volume = 0;
    player.allowsExternalPlayback = NO;
    player.audiovisualBackgroundPlaybackPolicy = AVPlayerAudiovisualBackgroundPlaybackPolicyPauses;
    player.preventsDisplaySleepDuringVideoPlayback = NO;
    [player pause];
    if (![self allowed:task]) return;
    if (!item || !player.isMuted || player.volume || player.allowsExternalPlayback || player.rate) {
        [self finish:@"静音条件未满足"]; return;
    }
    _player = player;
    [player replaceCurrentItemWithPlayerItem:item];
    if (![self allowed:task]) return;
    _layer = [AVPlayerLayer playerLayerWithPlayer:player];
    if (!_layer) { [self finish:@"图层创建失败"]; return; }
    _layer.videoGravity = AVLayerVideoGravityResizeAspect;
    _layer.frame = _host.bounds;
    [_host.layer addSublayer:_layer];
    _status.text = @"准备暂停定位…";
}

- (void)seek:(NSProgress *)task {
    _r.prepared = true;
    __weak LayerController *weakSelf = self;
    [_player seekToTime:CMTimeMake(_frame,30) toleranceBefore:kCMTimeZero toleranceAfter:kCMTimeZero
        completionHandler:^(BOOL finished) {
        dispatch_async(dispatch_get_main_queue(),^{
            LayerController *owner = weakSelf;
            if (![owner allowed:task]) return;
            if (!finished) { [owner finish:@"定位被中断"]; return; }
            owner->_r.located = true;
            owner->_locatedAt = CACurrentMediaTime();
            owner->_status.text = @"请目视核对圆环与菱形的位置。";
        });
    }];
}

- (void)copyOnce:(NSProgress *)task at:(CMTime)t {
    if (![self allowed:task]) return;
    _r.requested = true;
    _before = t;
    CVPixelBufferRef p = [_layer copyDisplayedPixelBuffer];
    if (![self allowed:task]) { if (p) CFRelease(p); return; }
    _after = _player.currentTime;
    _r.returned = true;
    _r.sameTime = reached(_after,_frame);
    _r.received = p != NULL;
    if (!_r.sameTime || !_layer.readyForDisplay) {
        if (p) CFRelease(p);
        [self finish:@"取图时定位或图层状态改变"]; return;
    }
    if (!p) { _doneAt = CACurrentMediaTime(); return; }
    LayerReceipt sample = _r;
    double start = _start;
    __weak LayerController *weakSelf = self;
    dispatch_group_async(_jobs,_work,^{
        LayerReceipt checked = sample;
        NSString *issue = readImage(p,task,start,&checked);
        CFRelease(p);
        dispatch_async(dispatch_get_main_queue(),^{
            LayerController *owner = weakSelf;
            if (![owner allowed:task]) return;
            owner->_r = checked;
            owner->_issue = issue;
            owner->_doneAt = CACurrentMediaTime();
        });
    });
}

- (void)tick:(NSProgress *)task {
    if (![self allowed:task]) return;
    if (_player) {
        AVPlayerItem *item = _player.currentItem;
        if (_player.status == AVPlayerStatusFailed || item.status == AVPlayerItemStatusFailed) {
            NSError *error = item.error ?: _player.error;
            [self finish:[NSString stringWithFormat:@"播放器失败 · %ld",(long)error.code]]; return;
        }
        if (!_r.prepared && item.status == AVPlayerItemStatusReadyToPlay && [self allowed:task]) [self seek:task];
        if (_r.located) {
            CMTime t = _current = _player.currentTime;
            BOOL atTarget = reached(t,_frame);
            _r.ready |= _layer.readyForDisplay;
            if (_r.requested && (!atTarget || !_layer.readyForDisplay)) {
                [self finish:@"定位或就绪状态改变"]; return;
            }
            double now = CACurrentMediaTime();
            if (layerMayRead(_r,now,_start,_locatedAt,[self visible] && _layer.readyForDisplay,[self paused],atTarget))
                [self copyOnce:task at:t];
            if (_doneAt && now >= _doneAt + 1.5 && [self allowed:task]) {
                [self finish:layerMatched(_r) ? @"目标图像像素核验通过" :
                    _r.received ? @"已收到图像，未通过核验" : @"未取回图像，像素缺测"]; return;
            }
        }
    }
    __weak LayerController *weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,50000000),dispatch_get_main_queue(),^{ [weakSelf tick:task]; });
}

- (void)inactive { [self finish:@"离开前台，已清除画面"]; }
- (void)lost:(NSNotification *)note { if (note.object == _window) [self inactive]; }
- (void)thermal:(NSNotification *)note {
    if (!cool()) dispatch_async(dispatch_get_main_queue(),^{ [self finish:@"温控中止"]; });
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self finish:@"内存警告"]; [super didReceiveMemoryWarning]; }
- (void)scrollViewDidScroll:(UIScrollView *)view { if (_task && ![self visible]) [self inactive]; }
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_task && (![self visible] || (_layer && !CGRectEqualToRect(_layer.frame,_host.bounds)))) [self inactive];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [LayerController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(LayerController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(LayerController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(LayerController *)self.window.rootViewController inactive]; self.window = nil; }
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
