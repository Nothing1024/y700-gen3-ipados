// SPDX-License-Identifier: BSD-2-Clause-Patent
// Standalone image check or a manual page of the combined media target.
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#include "Check27Images.h"
#if CHECK27_HEIC_SOFTWARE
#if CHECK27_HEIC_SOFTWARE != 1 || CHECK27_MEDIA != 1
#error HEIC software comparison requires the combined media target
#endif
#include "HEICSoftware132.h"
#endif

static uint64_t imageClock(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC); }
static BOOL cool(void) {
    return NSProcessInfo.processInfo.thermalState < NSProcessInfoThermalStateSerious;
}

// Copy only bounded RGBA bytes. Never hand the compressed image back to UIKit.
static UIImage *picture(const uint8_t *bytes, unsigned w, unsigned h) {
    if (!bytes || !((w==32 && h==16) || (w==128 && h==64))) return nil;
    CFDataRef data=CFDataCreate(NULL,bytes,w*h*4);
    CGDataProviderRef provider=data?CGDataProviderCreateWithCFData(data):NULL;
    CGColorSpaceRef space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image=provider && space?CGImageCreate(w,h,8,32,w*4,space,
        kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big,provider,NULL,false,
        kCGRenderingIntentDefault):NULL;
    UIImage *result=image?[UIImage imageWithCGImage:image]:nil;
    if (image) CGImageRelease(image);
    if (space) CGColorSpaceRelease(space);
    if (provider) CGDataProviderRelease(provider);
    if (data) CFRelease(data);
    return result;
}

static UILabel *caption(NSString *text, UIFontTextStyle style) {
    UILabel *v=[UILabel new];
    v.text=text;
    v.font=[UIFont preferredFontForTextStyle:style];
    v.adjustsFontForContentSizeCategory=YES;
    v.numberOfLines=0;
    return v;
}

static NSString *outcome(const ImageReceipt *r) {
    if (!r) return @"内存分配失败";
    if (r->rgbOnly) {
        if (r->measured) return @"RGB 通过，透明度未验";
        if (!strcmp(r->check.stage,"rgbPixels")) return @"RGB 超限，透明度未验";
    }
    if (r->measured) {
        if (!r->check.errors) return @"像素通过";
        if (r->check.fill_rgba==r->check.checked) return @"目标与初值完全相同";
        return @"像素超限";
    }
    NSDictionary *stages=@{@"reference":@"参考校验失败", @"source":@"未能建立图像源",
        @"container":@"格式或图像数量不符", @"decode":@"未取得完整图像",
        @"layout":@"尺寸不符", @"context":@"无法建立绘图环境",
        @"render":@"绘制后图像不完整", @"guard":@"缓冲边界异常，结果已丢弃",
        @"calibration":@"RGBX 校准未通过，未读取 HEIC",
        @"rgbLayout":@"布局与校准不符，RGB 未验",
        @"provider":@"没有可读取的像素来源", @"copy":@"未取得完整拷贝",
        @"length":@"RGBX 字节长度或内容不可用"};
    return stages[@(r->check.stage)] ?: @"已中止";
}

@interface ImageController : UIViewController<UIScrollViewDelegate>
@property(atomic,strong) NSProgress *task;
- (void)inactive;
@end

@implementation ImageController {
    UIScrollView *_page;
    UIStackView *_panels;
    UIImageView *_images[3];
    UILabel *_summary, *_status, *_details;
    UISegmentedControl *_choice;
    UIButton *_button;
    NSString *_history[4];
#if CHECK27_HEIC_SOFTWARE
    UIButton *_softwareButton;
    NSString *_softwareHistory;
    BOOL _softwareActive, _softwareUsed;
#endif
    dispatch_queue_t _work;
    __weak UIWindow *_window;
    __weak UIWindowScene *_scene;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    _work=dispatch_queue_create("check27.static.images",DISPATCH_QUEUE_SERIAL);
    self.view.backgroundColor=UIColor.systemBackgroundColor;
    _page=[UIScrollView new];
    _page.translatesAutoresizingMaskIntoConstraints=NO;
    _page.delegate=self;
    [self.view addSubview:_page];
    _choice=[[UISegmentedControl alloc] initWithItems:@[@"WebP",@"HEIC",@"HEIC 即时",@"HEIC 只读 RGB"]];
    _choice.apportionsSegmentWidthsByContent=YES;
    _choice.selectedSegmentIndex=0;
    [_choice addTarget:self action:@selector(selected) forControlEvents:UIControlEventValueChanged];
    _button=[UIButton buttonWithConfiguration:UIButtonConfiguration.filledButtonConfiguration primaryAction:nil];
    [_button addTarget:self action:@selector(toggle) forControlEvents:UIControlEventTouchUpInside];
#if CHECK27_HEIC_SOFTWARE
    _softwareHistory=@"未运行";
    _softwareButton=[UIButton buttonWithConfiguration:UIButtonConfiguration.tintedButtonConfiguration primaryAction:nil];
    _softwareButton.accessibilityHint=@"单独核对内置 HEIC，限一次。点按后可再次点按停止。";
    [_softwareButton addTarget:self action:@selector(software132) forControlEvents:UIControlEventTouchUpInside];
    [_softwareButton.heightAnchor constraintGreaterThanOrEqualToConstant:48].active=YES;
#endif
    _summary=caption(@"",UIFontTextStyleFootnote);
    _status=caption(@"",UIFontTextStyleHeadline);
    _details=caption(@"",UIFontTextStyleBody);
    _panels=[UIStackView new];
    _panels.spacing=12;
    _panels.distribution=UIStackViewDistributionFillEqually;
    NSArray *names=@[@"实测缓冲",@"数学参考",@"差异 ×32"];
    _history[ImageRGB]=@"未运行";
    for (unsigned i=0; i<3; ++i) {
        _history[i]=@"未运行";
        UIImageView *v=[UIImageView new];
        v.contentMode=UIViewContentModeScaleAspectFit;
        v.layer.magnificationFilter=kCAFilterNearest;
        v.layer.minificationFilter=kCAFilterNearest;
        v.backgroundColor=UIColor.systemGray4Color;
        v.accessibilityLabel=names[i];
        v.isAccessibilityElement=YES;
        _images[i]=v;
        UILabel *title=caption(names[i],UIFontTextStyleSubheadline);
        title.textAlignment=NSTextAlignmentCenter;
        UIStackView *panel=[[UIStackView alloc] initWithArrangedSubviews:@[title,v]];
        panel.axis=UILayoutConstraintAxisVertical;
        panel.spacing=6;
        [_panels addArrangedSubview:panel];
        [v.heightAnchor constraintEqualToAnchor:v.widthAnchor multiplier:.5].active=YES;
    }
    UILabel *explain=caption(@"黑色表示完全一致，灰白表示最大 RGB 差值放大 32 倍，洋红表示透明度不同。灰色背景可透过透明区域。",UIFontTextStyleFootnote);
    UILabel *scope=caption(@"请目视比较实测和参考。像素结果只核对内存，不能确认屏幕实际显示，也无法判定视频硬解。",UIFontTextStyleFootnote);
    UILabel *hint=caption(@"选择一项，点按后只取图一次。即时模式在创建时请求解码。只读 RGB 先用色块校准，再读取颜色，透明度未验。",UIFontTextStyleSubheadline);
#if CHECK27_HEIC_SOFTWARE
    hint.text=[@"系统解码 · " stringByAppendingString:hint.text];
#endif
    for (UILabel *v in @[hint,scope,explain,_summary]) v.textColor=UIColor.secondaryLabelColor;
    UIStackView *body=[[UIStackView alloc] initWithArrangedSubviews:@[
#if CHECK27_HEIC_SOFTWARE
        caption(@"静态图像核验",UIFontTextStyleTitle1),hint,_choice,_button,
        caption(@"另用软件核对同一张 HEIC。仅一次，结果与上方系统检查分开。",UIFontTextStyleFootnote),
        _softwareButton,_status,
#else
        caption(@"静态图像核验",UIFontTextStyleTitle1),hint,_choice,_button,_status,
#endif
        _panels,explain,_details,_summary,scope]];
    body.axis=UILayoutConstraintAxisVertical;
    body.spacing=14;
    body.translatesAutoresizingMaskIntoConstraints=NO;
    [_page addSubview:body];
    UILayoutGuide *safe=self.view.safeAreaLayoutGuide, *content=_page.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [_page.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_page.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [_page.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_page.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:_page.frameLayoutGuide.widthAnchor],
        [body.topAnchor constraintEqualToAnchor:content.topAnchor constant:18],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-20],
        [body.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:20],
        [body.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-20],
        [_button.heightAnchor constraintGreaterThanOrEqualToConstant:48],
        [_choice.heightAnchor constraintGreaterThanOrEqualToConstant:44]]];
    [self selected];
    [self controls];
    (void)cool();
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    for (NSNotificationName n in @[UIWindowDidResignKeyNotification,UIWindowDidBecomeHiddenNotification])
        [center addObserver:self selector:@selector(lost:) name:n object:nil];
    [center addObserver:self selector:@selector(thermal:) name:NSProcessInfoThermalStateDidChangeNotification object:nil];
}

- (void)refreshSummary {
    _summary.text=[NSString stringWithFormat:@"上次结果\nWebP　%@\nHEIC　%@\nHEIC 即时　%@\nHEIC 只读 RGB　%@",
                   _history[0],_history[1],_history[2],_history[3]];
#if CHECK27_HEIC_SOFTWARE
    _summary.text=[_summary.text stringByAppendingFormat:@"\nHEIC 软件对照　%@",_softwareHistory];
#endif
}
- (void)clear {
    for (unsigned i=0; i<3; ++i) {
        _images[i].image=nil;
        _images[i].accessibilityValue=@"暂无图像";
    }
    _details.text=@"";
}
- (void)selected {
    [self clear];
    _status.text=@"等待手动检查";
    _details.text=_choice.selectedSegmentIndex==0 ?
        @"32 × 16 · WebP 的预乘色和透明度必须完全一致。" :
        _choice.selectedSegmentIndex==ImageRGB ?
        @"128 × 64 · HEIC 只读 RGB。每个颜色通道允许相差 1 级，透明度未验。仅当颜色全部合格才展示实测图。" :
        @"128 × 64 · HEIC 每个 RGB 通道允许相差 1 级，透明度必须完全一致。";
    [self refreshSummary];
}
- (void)controls {
    NSProgress *task=self.task;
    _choice.enabled=!task;
#if CHECK27_HEIC_SOFTWARE
    if (!task) _softwareActive=NO;
    _softwareButton.enabled=_softwareActive ? !task.cancelled : !task && !_softwareUsed;
    [_softwareButton setTitle:_softwareActive ? (task.cancelled?@"正在收尾":@"停止软件对照") :
        (_softwareUsed?@"软件对照已结束":@"HEIC 软件对照") forState:UIControlStateNormal];
    _button.enabled=!_softwareActive && !task.cancelled;
    [_button setTitle:!task || _softwareActive ? @"开始系统检查" :
        (task.cancelled?@"正在收尾":@"停止系统检查") forState:UIControlStateNormal];
#else
    _button.enabled=!task.cancelled;
    [_button setTitle:!task?@"检查并显示":task.cancelled?@"正在收尾":@"停止检查" forState:UIControlStateNormal];
#endif
}
- (BOOL)visible {
    UIWindow *w=_window;
#if CHECK27_HEIC_SOFTWARE
    UIButton *target=_softwareActive?_softwareButton:_button;
#endif
    return w && w==self.viewIfLoaded.window && w.isKeyWindow && !w.hidden && w.alpha>.99 &&
        _scene && w.windowScene==_scene && _scene.activationState==UISceneActivationStateForegroundActive &&
        w.rootViewController==self && !self.presentedViewController && !_page.dragging && !_page.decelerating &&
#if CHECK27_HEIC_SOFTWARE
        target.window==w && !target.hidden && !CGRectIsEmpty(target.bounds) &&
        CGRectContainsRect(_page.bounds,[_page convertRect:target.bounds fromView:target]);
#else
        _button.window==w && !_button.hidden && !CGRectIsEmpty(_button.bounds) &&
        CGRectContainsRect(_page.bounds,[_page convertRect:_button.bounds fromView:_button]);
#endif
}
- (void)stop:(NSString *)message {
    NSProgress *task=self.task;
    if (task) {
        [task cancel];
#if CHECK27_HEIC_SOFTWARE
        if (_softwareActive) _softwareHistory=message;
        else
#endif
        if ((NSUInteger)_choice.selectedSegmentIndex<=ImageRGB)
            _history[_choice.selectedSegmentIndex]=message;
        [self refreshSummary];
    }
    [self clear];
    _status.text=message;
    [self controls];
}
#if CHECK27_HEIC_SOFTWARE
- (void)showSoftware132:(const ImageReceipt *)r {
    const struct AppImage69 *c=r?&r->check:NULL;
    NSString *stage=c&&c->stage?@(c->stage):nil;
    BOOL reference=r && r->reference && r->w==128 && r->h==64;
    BOOL pass=reference && r->measured && !r->rgbOnly && [stage isEqual:@"softwareOK"] &&
        c->checked==8192 && !c->changed && !c->errors && !c->peak_rgb && !c->alpha_errors;
    NSDictionary *fail=@{@"stopped":@"已中止", @"reference":@"数学参考不符",
        @"fixture":@"固定样本不符", @"library":@"软件库不可用", @"open":@"无法开启解码",
        @"send":@"送入图像数据失败", @"receive":@"取图失败或图像数量异常",
        @"drain":@"解码收尾失败", @"layout":@"图像布局不符", @"color":@"色彩标记不符",
        @"yuv":@"原始色值不符", @"rgba":@"颜色换算不符", @"context":@"绘图环境不可用",
        @"guard":@"缓冲边界异常", @"draw":@"绘图读回不符"};
    if (pass) _softwareHistory=@"8,192 个像素完全一致";
    else if (!r) _softwareHistory=@"内存分配失败";
    else _softwareHistory=fail[stage?:@""]?:@"结果不完整";
    [self refreshSummary];
    _status.text=[@"HEIC 软件对照 · " stringByAppendingString:_softwareHistory];
    if (reference) _images[1].image=picture(r->expected,128,64);
    if (pass) {
        _images[0].image=picture(r->storage+App69Guard,128,64);
        _images[2].image=picture(r->difference,128,64);
    }
    for (unsigned i=0; i<3; ++i)
        if (_images[i].image) _images[i].accessibilityValue=@"软件对照";
    NSMutableString *text=[NSMutableString stringWithString:@"软件解码与绘图读回。透明度由软件设为 255，系统 HEIC 能力需单独检查。"];
    if (c && c->elapsed_us) [text appendFormat:@"\n工作线程检查 %u µs。",c->elapsed_us];
    if (pass || ([stage isEqual:@"draw"] && c->checked==8192))
        [text appendFormat:@"\n已核验 %u 个像素，存在差异 %u，最大 RGB 差值 %u。",c->checked,c->changed,c->peak_rgb];
    if (!pass) [text appendString:@"\n实测和差异区留空。"];
    else if (!_images[0].image || !_images[1].image || !_images[2].image)
        [text appendString:@"\n部分预览创建失败，空位没有图像。"];
    _details.text=text;
}
#endif
- (void)show:(const ImageReceipt *)r mode:(enum ImageMode)mode {
    NSString *result=outcome(r);
    _history[mode]=result;
    [self refreshSummary];
    _status.text=[NSString stringWithFormat:@"%@ · %@",[_choice titleForSegmentAtIndex:mode],result];
    if (!r) return;
    const struct AppImage69 c=r->check;
    if (r->reference) _images[1].image=picture(r->expected,r->w,r->h);
    if (r->measured) {
        _images[0].image=picture(r->storage+App69Guard,r->w,r->h);
        _images[2].image=picture(r->difference,r->w,r->h);
    }
    for (unsigned i=0; i<3; ++i)
        if (_images[i].image) _images[i].accessibilityValue=@"本次结果";
    NSMutableString *text=[NSMutableString stringWithFormat:@"图像创建 %@　检查 %@",
        c.create_us?[NSString stringWithFormat:@"%u µs",c.create_us]:@"未计时",
        c.elapsed_us?[NSString stringWithFormat:@"%u µs",c.elapsed_us]:@"未计时"];
    if (r->rgbOnly) {
        [text appendFormat:@"\nRGBX 校准%@　取色拷贝 %@",
         r->calibrated?@"通过":@"未完成",
         r->copy_us?[NSString stringWithFormat:@"%u µs",r->copy_us]:@"未计时"];
        if (r->measured || !strcmp(c.stage,"rgbPixels"))
            [text appendFormat:@"\n已核验 %u 处 RGB，存在差异 %u，超限 %u，最大差值 %u。",
             c.checked,c.changed,c.errors,c.peak_rgb];
        [text appendString:@"\n透明度未验。跳过填充字节 X，实测颜色仅以不透明方式展示。"];
        if (!r->measured) [text appendString:@"\n未取得全部合格的颜色，实测和差异区已留空。"];
        else if (!_images[0].image || !_images[1].image || !_images[2].image)
            [text appendString:@"\n部分预览创建失败，空位没有图像。"];
    } else if (r->measured) {
        [text appendFormat:@"\n已核验 %u 个像素，存在差异 %u，超限 %u。\n最大 RGB 差值 %u，透明度错误 %u。",
         c.checked,c.changed,c.errors,c.peak_rgb,c.alpha_errors];
        if (mode!=ImageWebP)
            [text appendFormat:@"\n与初值相同的像素　RGB %u　透明度 %u　全部 %u。相同不能证明未写入。",
             c.fill_rgb,c.fill_alpha,c.fill_rgba];
        if (!_images[0].image || !_images[1].image || !_images[2].image)
            [text appendString:@"\n部分预览创建失败，空位没有图像。"];
    } else [text appendString:@"\n没有可比较的实测图，实测和差异区已留空。"];
    _details.text=text;
}
- (void)toggle {
#if CHECK27_HEIC_SOFTWARE
    [self run132:NO];
}
- (void)software132 { [self run132:YES]; }
- (void)run132:(BOOL)software {
    if (self.task && _softwareActive!=software) return;
    if (!self.task && software && _softwareUsed) return;
    _softwareActive=software;
#endif
    if (self.task) { [self stop:@"已停止"]; return; }
    _window=self.viewIfLoaded.window;
    _scene=_window.windowScene;
    if (![self visible] || !cool()) { [self stop:@"请在窗口前台且温度合适时检查"]; return; }
    enum ImageMode mode=(enum ImageMode)_choice.selectedSegmentIndex;
#if CHECK27_HEIC_SOFTWARE
    if (!software && (unsigned)mode>ImageRGB) return;
#else
    if ((unsigned)mode>ImageRGB) return;
#endif
    const uint64_t start=imageClock();
    NSProgress *task=[NSProgress discreteProgressWithTotalUnitCount:1];
    self.task=task;
    [self clear];
#if CHECK27_HEIC_SOFTWARE
    if (software) _softwareUsed=YES;
#endif
    [self controls];
#if CHECK27_HEIC_SOFTWARE
    _status.text=software?@"正在进行 HEIC 软件对照 · 含排队最多 6 秒":@"正在进行系统检查 · 含排队最多 6 秒";
#else
    _status.text=@"正在核验 · 含排队最多 6 秒";
#endif
    __weak ImageController *weakSelf=self;
    // The worker alone uses this gate until it hands back the result on main.
    __block bool stopped=false;
    ImageAllowed allowed=^bool{
        if (!stopped && (task.cancelled || !imageWithin(start,imageClock()) || !cool())) stopped=true;
        return !stopped;
    };
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,6*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        ImageController *owner=weakSelf;
        if (owner.task==task && !task.cancelled) [owner stop:@"已超时，结果不采信"];
    });
    dispatch_async(_work,^{
        @autoreleasepool {
            ImageReceipt *r=allowed()?calloc(1,sizeof *r):NULL;
#if CHECK27_HEIC_SOFTWARE
            if (software) {
                if (r) imageSoftware132(r,start,allowed);
            } else
#endif
            if (r) imageMeasure(r,mode,allowed);
            dispatch_async(dispatch_get_main_queue(),^{
                ImageController *owner=weakSelf;
                if (owner.task==task) {
                    if (!task.cancelled) {
                        if (!allowed() || ![owner visible]) [owner stop:@"超时、过热或窗口不可见，结果已丢弃"];
                        else {
#if CHECK27_HEIC_SOFTWARE
                            if (software) [owner showSoftware132:r];
                            else
#endif
                            [owner show:r mode:mode];
                            if (!allowed() || ![owner visible]) [owner stop:@"检查中止，结果已丢弃"];
                        }
                    }
                    owner.task=nil;
                    [owner controls];
                }
                free(r);
            });
        }
    });
}
- (void)inactive {
#if CHECK27_HEIC_SOFTWARE
    if (_softwareUsed && !_softwareActive) {
        _softwareHistory=@"已过期";
        [self refreshSummary];
    }
#endif
    [self stop:@"窗口已离开前台，图像已清除"];
}
- (void)lost:(NSNotification *)note {
    if (note.object==_window || note.object==self.viewIfLoaded.window) [self inactive];
}
- (void)thermal:(NSNotification *)note {
    if (cool()) return;
    NSProgress *task=self.task;
    [task cancel];
    if (NSThread.isMainThread) [self stop:@"温控中止，图像已清除"];
    else dispatch_async(dispatch_get_main_queue(),^{
        if (!self.task || self.task==task) [self stop:@"温控中止，图像已清除"];
    });
}
- (void)viewWillDisappear:(BOOL)animated { [self inactive]; [super viewWillDisappear:animated]; }
- (void)didReceiveMemoryWarning { [self stop:@"内存警告，图像已清除"]; [super didReceiveMemoryWarning]; }
- (void)scrollViewWillBeginDragging:(UIScrollView *)view { if (self.task) [self stop:@"滚动时已停止"]; }
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    _panels.axis=_page.bounds.size.width<640?UILayoutConstraintAxisVertical:UILayoutConstraintAxisHorizontal;
    if (self.task && !self.task.cancelled && ![self visible]) [self stop:@"窗口变化，检查中止"];
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=[ImageController new];
    [self.window makeKeyAndVisible];
}
- (void)sceneWillResignActive:(UIScene *)scene { [(ImageController *)self.window.rootViewController inactive]; }
- (void)sceneDidEnterBackground:(UIScene *)scene { [(ImageController *)self.window.rootViewController inactive]; }
- (void)sceneDidDisconnect:(UIScene *)scene { [(ImageController *)self.window.rootViewController inactive]; self.window=nil; }
@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation AppDelegate
@end
int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass([AppDelegate class])); }
}
