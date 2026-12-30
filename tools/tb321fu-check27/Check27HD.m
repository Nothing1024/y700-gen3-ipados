// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone manual CPU decode check. The core owns the two built-in clips.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import "PreviewHD.h"
#include <math.h>

static BOOL hdCool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}
static BOOL hdWithin(double start, double deadline) {
    double now=CACurrentMediaTime();
    return isfinite(now) && now>=start && now<deadline;
}

static UIImage *hdPicture(NSData *rgba) {
    if (rgba.length!=HDStillBytes) return nil;
    CGDataProviderRef provider=CGDataProviderCreateWithCFData((__bridge CFDataRef)rgba);
    CGColorSpaceRef colors=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image=provider && colors?CGImageCreate(HDStillWidth,HDStillHeight,8,32,
        HDStillWidth*4,colors,kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big,
        provider,NULL,false,kCGRenderingIntentDefault):NULL;
    UIImage *result=image?[UIImage imageWithCGImage:image]:nil;
    if (image) CGImageRelease(image);
    if (colors) CGColorSpaceRelease(colors);
    if (provider) CGDataProviderRelease(provider);
    return result;
}

static UILabel *hdLabel(NSString *text, UIFontTextStyle style) {
    UILabel *label=[UILabel new];
    label.text=text;
    label.font=[UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory=YES;
    label.numberOfLines=0;
    return label;
}

@interface HDController : UIViewController<UIScrollViewDelegate>
// Retain only the most recent cancellation token, never a worker's buffers.
@property(atomic,strong) NSProgress *run;
- (void)inactive;
@end

@implementation HDController {
    UIScrollView *_page;
    UISegmentedControl *_choice;
    UIButton *_button;
    UIImageView *_still;
    UILabel *_status, *_details, *_summary;
    NSString *_history[2];
    dispatch_queue_t _work;
    BOOL _busy;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _work=dispatch_queue_create("check27.hd.manual",DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor=UIColor.systemBackgroundColor;
    _page=[UIScrollView new];
    _page.translatesAutoresizingMaskIntoConstraints=NO;
    _page.delegate=self;
    [self.view addSubview:_page];
    _choice=[[UISegmentedControl alloc] initWithItems:@[@"H.264",@"HEVC"]];
    _choice.selectedSegmentIndex=0;
    [_choice addTarget:self action:@selector(selected) forControlEvents:UIControlEventValueChanged];
    _button=[UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
    _status=hdLabel(@"",UIFontTextStyleHeadline);
    _details=hdLabel(@"",UIFontTextStyleBody);
    _summary=hdLabel(@"",UIFontTextStyleFootnote);
    _history[0]=_history[1]=@"未运行";
    _still=[UIImageView new];
    _still.contentMode=UIViewContentModeScaleAspectFit;
    _still.backgroundColor=UIColor.secondarySystemBackgroundColor;
    _still.layer.magnificationFilter=kCAFilterNearest;
    _still.isAccessibilityElement=YES;
    _still.accessibilityLabel=@"首帧缩略图";
    UILabel *intro=hdLabel(@"音频关闭 · 每次手动核验一段内置短片，含排队最多 6 秒。",UIFontTextStyleSubheadline);
    UILabel *hint=hdLabel(@"全段校验通过才显示 320 × 180 首帧缩略图。此项不播放完整视频，也不能验证硬件解码或屏幕显示。",UIFontTextStyleFootnote);
    for (UILabel *label in @[intro,hint,_summary]) label.textColor=UIColor.secondaryLabelColor;
    UIStackView *body=[[UIStackView alloc] initWithArrangedSubviews:@[
        hdLabel(@"1080p 软件解码核验",UIFontTextStyleTitle1),intro,_choice,_button,
        _status,_details,hdLabel(@"首帧缩略图",UIFontTextStyleSubheadline),_still,hint,_summary]];
    body.axis=UILayoutConstraintAxisVertical;
    body.spacing=14;
    body.translatesAutoresizingMaskIntoConstraints=NO;
    [_page addSubview:body];
    UILayoutGuide *safe=self.view.safeAreaLayoutGuide, *content=_page.contentLayoutGuide;
    NSLayoutConstraint *fill=[body.widthAnchor constraintEqualToAnchor:content.widthAnchor constant:-40];
    fill.priority=UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:18],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [body.centerXAnchor constraintEqualToAnchor:content.centerXAnchor],
        [body.widthAnchor constraintLessThanOrEqualToConstant:680],
        [body.widthAnchor constraintLessThanOrEqualToAnchor:content.widthAnchor constant:-40],fill,
        [_button.heightAnchor constraintGreaterThanOrEqualToConstant:48],
        [_choice.heightAnchor constraintGreaterThanOrEqualToConstant:44],
        [_still.heightAnchor constraintEqualToAnchor:_still.widthAnchor multiplier:9./16.]]];
    [self selected];
    [self controls];
    (void)hdCool();
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    for (NSNotificationName n in @[UIWindowDidResignKeyNotification,UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:n object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}
- (void)controls {
    _choice.enabled=!_busy;
    BOOL draining=_busy && self.run.cancelled;
    _button.enabled=!draining;
    [_button setTitle:!_busy?@"开始核验":draining?@"正在收尾":@"停止核验" forState:UIControlStateNormal];
}
- (BOOL)visible {
    UIWindow *w=_window;
    return w && w==self.viewIfLoaded.window && w.isKeyWindow && !w.hidden && w.alpha>.99 &&
        _scene && w.windowScene==_scene && _scene.activationState==UISceneActivationStateForegroundActive &&
        w.rootViewController==self && !self.presentedViewController && !self.viewIfLoaded.hidden &&
        !_page.hidden && !_page.dragging && !_page.decelerating &&
        _button.window==w && !_button.hidden && !CGRectIsEmpty(_button.bounds) &&
        CGRectContainsRect(_page.bounds,[_page convertRect:_button.bounds fromView:_button]);
}
- (void)summary {
    _summary.text=[NSString stringWithFormat:@"本页上次结果\nH.264　%@\nHEVC　%@",_history[0],_history[1]];
}
- (void)clear {
    _still.image=nil;
    _still.accessibilityValue=@"暂无图像";
    _details.text=@"";
}
- (void)selected {
    [self clear];
    _status.text=@"等待手动核验";
    [self summary];
}
- (void)stop:(NSString *)message {
    if (_busy) {
        [self.run cancel];
        if ((NSUInteger)_choice.selectedSegmentIndex<2) _history[_choice.selectedSegmentIndex]=@"已中止";
        [self summary];
    }
    [self clear];
    _status.text=message;
    [self controls];
}
- (BOOL)accept:(NSProgress *)run hevc:(BOOL)hevc start:(double)start deadline:(double)deadline {
    if (!_busy || self.run!=run || run.cancelled) return NO;
    if (_choice.selectedSegmentIndex!=(NSInteger)hevc || ![self visible] ||
        !hdCool() || !hdWithin(start,deadline)) {
        [self stop:@"超时、过热或窗口变化，结果已丢弃"];
        return NO;
    }
    return YES;
}
- (void)toggle {
    if (_busy) { [self stop:@"已停止，结果已丢弃"]; return; }
    const double start=CACurrentMediaTime(), deadline=start+HDSeconds;
    _window=self.viewIfLoaded.window;
    _scene=_window.windowScene;
    if (!isfinite(start) || start<0 || !isfinite(deadline) || deadline<=start ||
        (NSUInteger)_choice.selectedSegmentIndex>=2 || ![self visible] || !hdCool()) {
        [self stop:@"请在窗口前台且温度合适时核验"];
        return;
    }
    const BOOL hevc=_choice.selectedSegmentIndex==1;
    NSProgress *run=[NSProgress discreteProgressWithTotalUnitCount:1];
    self.run=run;
    _busy=YES;
    [self clear];
    [self controls];
    _status.text=@"等待软件解码 · 音频关闭";
    __weak HDController *weakSelf=self;
    double remaining=deadline-CACurrentMediaTime();
    if (!isfinite(remaining) || remaining<=0 || remaining>HDSeconds) {
        [self stop:@"启动超时或时钟异常"];
        _busy=NO;
        [self controls];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,(int64_t)(remaining*NSEC_PER_SEC)),dispatch_get_main_queue(),^{
        HDController *owner=weakSelf;
        if (owner && owner->_busy && owner.run==run && !run.cancelled)
            [owner stop:@"已超时，结果已丢弃"];
    });
    dispatch_async(_work,^{
        @autoreleasepool {
            // UIKit is main-only. Loss of foreground cancels this exact token.
            __block BOOL stopped=NO;
            CheckAllowed allowed=^BOOL{
                if (!stopped && (run.cancelled || !hdCool() || !hdWithin(start,deadline))) stopped=YES;
                return !stopped;
            };
            PreviewHDProgress progress=^(NSString *detail) {
                if (!allowed() || !detail.length) return;
                NSString *snapshot=[detail copy];
                dispatch_async(dispatch_get_main_queue(),^{
                    HDController *owner=weakSelf;
                    if ([owner accept:run hevc:hevc start:start deadline:deadline]) {
                        owner->_status.text=@"软件解码核验中 · 音频关闭";
                        owner->_details.text=snapshot;
                    }
                });
            };
            NSString *detail=nil;
            NSData *rgba=nil;
            PreviewHDStatus status=allowed()?RunPreviewHDUntil(hevc,deadline,allowed,progress,&detail,&rgba):PreviewHDStopped;
            BOOL onTime=allowed();
            NSData *pixels=onTime && status==PreviewHDOK && rgba.length==HDStillBytes?[rgba copy]:nil;
            NSString *result=[detail copy];
            dispatch_async(dispatch_get_main_queue(),^{
                HDController *owner=weakSelf;
                if (!owner || owner.run!=run || !owner->_busy) return;
                if ([owner accept:run hevc:hevc start:start deadline:deadline]) {
                    if (!onTime || status==PreviewHDStopped) {
                        [owner stop:onTime && result.length?result:@"检查中止，结果已丢弃"];
                    } else {
                        UIImage *image=pixels?hdPicture(pixels):nil;
                        if ([owner accept:run hevc:hevc start:start deadline:deadline]) {
                            NSString *state=image?@"软件核验通过":status!=PreviewHDOK?@"软件核验未通过":
                                pixels?@"校验通过，缩略图创建失败":@"缩略图长度不符，结果未采信";
                            owner->_history[hevc]=state;
                            [owner summary];
                            owner->_status.text=[NSString stringWithFormat:@"%@ · %@",hevc?@"HEVC":@"H.264",state];
                            owner->_details.text=status==PreviewHDOK && !pixels?@"":(result?:@"");
                            owner->_still.image=image;
                            owner->_still.accessibilityValue=image?@"本次核验的 320 × 180 首帧":@"暂无图像";
                            [owner accept:run hevc:hevc start:start deadline:deadline];
                        }
                    }
                }
                owner->_busy=NO;
                [owner controls];
            });
        }
    });
}
- (void)inactive { [self stop:@"窗口已离开前台，缩略图已清除"]; }
- (void)lost:(NSNotification *)note {
    if (note.object==_window || note.object==self.viewIfLoaded.window) [self inactive];
}
- (void)thermal:(NSNotification *)note {
    if (hdCool()) return;
    NSProgress *run=self.run;
    [run cancel];
    if (NSThread.isMainThread) [self stop:@"温控中止，缩略图已清除"];
    else dispatch_async(dispatch_get_main_queue(),^{
        if (self.run==run) [self stop:@"温控中止，缩略图已清除"];
    });
}
- (void)scrollViewWillBeginDragging:(UIScrollView *)view {
    if (_busy) [self stop:@"滚动时已停止"];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    if (_busy && !self.run.cancelled && ![self visible]) [self stop:@"窗口变化，检查中止"];
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self stop:@"内存警告，缩略图已清除"]; [super didReceiveMemoryWarning]; }
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=[HDController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(HDController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(HDController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(HDController *)self.window.rootViewController inactive]; self.window=nil; }
@end
@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
