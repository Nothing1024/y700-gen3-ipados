// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <UIKit/UIKit.h>
#include "Tb321fuVideoScrubEngine.inc"

@interface TBPreviewScreen : UIViewController
@property(nonatomic,strong) TBPreviewEngine *engine;
@property(nonatomic,strong) UISegmentedControl *codec,*size;
@property(nonatomic,strong) UIImageView *image;
@property(nonatomic,strong) UISlider *position;
@property(nonatomic,strong) UILabel *selected,*shown,*notice;
@property(nonatomic,strong) UIButton *back,*next,*auditButton,*exportButton,*fileButton;
@property(nonatomic,strong) NSURL *savedFile;
@property(nonatomic,strong) NSTimer *poll;
@property(nonatomic) BOOL active,auditing,saving;
@property(nonatomic) unsigned requestedFrame;
@end

@implementation TBPreviewScreen
- (UILabel *)label:(NSString *)text style:(UIFontTextStyle)style {
    UILabel *label=[UILabel new];
    label.text=text;
    label.numberOfLines=0;
    label.font=[UIFont preferredFontForTextStyle:style];
    label.adjustsFontForContentSizeCategory=YES;
    return label;
}
- (UIButton *)button:(NSString *)title action:(SEL)action primary:(BOOL)primary {
    UIButtonConfiguration *config=primary?UIButtonConfiguration.filledButtonConfiguration:
        UIButtonConfiguration.tintedButtonConfiguration;
    config.title=title;
    config.contentInsets=NSDirectionalEdgeInsetsMake(13,16,13,16);
    UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem];
    button.configuration=config;
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    return button;
}
- (UIStackView *)pair:(UIView *)a with:(UIView *)b {
    UIStackView *row=[[UIStackView alloc] initWithArrangedSubviews:@[a,b]];
    row.distribution=UIStackViewDistributionFillEqually;
    row.spacing=12;
    return row;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=UIColor.systemGroupedBackgroundColor;
    self.view.tintColor=UIColor.systemBlueColor;
    UILabel *title=[self label:@"Y700 视频预览" style:UIFontTextStyleLargeTitle];
    title.accessibilityTraits|=UIAccessibilityTraitHeader;
    UILabel *help=[self label:@"拖动查看自带的无声色条。每段 30 帧，只显示核对过的画面。"
                              @"完整检查会将四段结果保存在应用内。" style:UIFontTextStyleBody];
    help.textColor=UIColor.secondaryLabelColor;
    self.codec=[[UISegmentedControl alloc] initWithItems:@[@"H.264",@"HEVC"]];
    self.size=[[UISegmentedControl alloc] initWithItems:@[@"720p",@"1080p"]];
    for (UISegmentedControl *control in @[self.codec,self.size]) {
        control.selectedSegmentIndex=0;
        [control addTarget:self action:@selector(sourceChanged) forControlEvents:UIControlEventValueChanged];
    }
    self.image=[UIImageView new];
    self.image.contentMode=UIViewContentModeScaleAspectFit;
    self.image.backgroundColor=UIColor.secondarySystemFillColor;
    self.image.layer.cornerRadius=16;
    self.image.clipsToBounds=YES;
    self.image.isAccessibilityElement=YES;
    self.image.accessibilityLabel=@"已核对的色条预览";
    [self.image.heightAnchor constraintEqualToAnchor:self.image.widthAnchor multiplier:9.0/16].active=YES;
    self.shown=[self label:@"等待首张预览" style:UIFontTextStyleFootnote];
    self.shown.textColor=UIColor.secondaryLabelColor;
    self.selected=[self label:@"选择第 1 帧" style:UIFontTextStyleTitle3];
    self.position=[UISlider new];
    self.position.maximumValue=29;
    self.position.continuous=YES;
    self.position.accessibilityLabel=@"选择帧";
    [self.position addTarget:self action:@selector(drag) forControlEvents:UIControlEventValueChanged];
    self.back=[self button:@"上一帧" action:@selector(step:) primary:NO];
    self.next=[self button:@"下一帧" action:@selector(step:) primary:NO];
    self.auditButton=[self button:@"核对 120 帧并保存" action:@selector(audit) primary:YES];
    self.exportButton=[self button:@"保存拖动记录" action:@selector(exportDrag) primary:NO];
    self.fileButton=[self button:@"导出最近保存的报告" action:@selector(presentReport) primary:NO];
    self.notice=[self label:@"拖动记录保留最近 64 张图的校验值。开始完整检查前，可先保存拖动记录。"
                             @"再次保存同类记录会替换旧文件。"
                         style:UIFontTextStyleFootnote];
    self.notice.textColor=UIColor.secondaryLabelColor;
    UIStackView *stack=[[UIStackView alloc] initWithArrangedSubviews:@[title,help,
        [self pair:self.codec with:self.size],self.image,self.shown,self.selected,self.position,
        [self pair:self.back with:self.next],self.auditButton,self.exportButton,self.notice,self.fileButton]];
    stack.axis=UILayoutConstraintAxisVertical;
    stack.spacing=14;
    [stack setCustomSpacing:6 afterView:self.image];
    [stack setCustomSpacing:24 afterView:self.shown];
    [stack setCustomSpacing:24 afterView:stack.arrangedSubviews[7]];
    stack.translatesAutoresizingMaskIntoConstraints=NO;
    UIScrollView *scroll=[UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:scroll];
    [scroll addSubview:stack];
    UILayoutGuide *safe=self.view.safeAreaLayoutGuide;
    UILayoutGuide *content=scroll.contentLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [scroll.centerXAnchor constraintEqualToAnchor:safe.centerXAnchor],
        [scroll.widthAnchor constraintEqualToAnchor:self.view.readableContentGuide.widthAnchor],
        [stack.topAnchor constraintEqualToAnchor:content.topAnchor constant:32],
        [stack.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-36],
        [stack.leadingAnchor constraintEqualToAnchor:content.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:content.trailingAnchor],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor]
    ]];
}
- (void)controls {
    BOOL manual=self.active && !self.auditing;
    self.codec.enabled=self.size.enabled=self.position.enabled=manual;
    self.back.enabled=manual && self.requestedFrame>0;
    self.next.enabled=manual && self.requestedFrame<29;
    self.exportButton.enabled=manual && !self.saving && self.engine.report!=nil;
    self.fileButton.enabled=manual && !self.saving && self.savedFile!=nil;
    self.auditButton.enabled=self.active && !self.saving;
    UIButtonConfiguration *config=self.auditButton.configuration;
    config.title=self.auditing?@"停止检查":@"核对 120 帧并保存";
    self.auditButton.configuration=config;
}
- (void)stopPolling {
    [self.poll invalidate];
    self.poll=nil;
}
- (void)resetEngine {
    [self stopPolling];
    [self.engine invalidate];
    self.engine=nil;
    self.auditing=NO;
}
- (void)suspend {
    if (self.auditing) self.notice.text=@"应用离开前台，检查停止。没有保存未完成的记录。";
    self.active=NO;
    [self resetEngine];
    [self controls];
}
- (void)resume {
    [self loadViewIfNeeded];
    if (self.active) return;
    self.active=YES;
    [self sourceChanged];
}
- (void)didReceiveMemoryWarning {
    [super didReceiveMemoryWarning];
    [self resetEngine];
    self.image.image=nil;
    self.image.accessibilityValue=nil;
    self.shown.text=@"已释放预览内存。拖动可重新取图。";
    [self controls];
}
- (void)startPolling {
    if (self.poll) return;
    __weak TBPreviewScreen *weakSelf=self;
    self.poll=[NSTimer timerWithTimeInterval:1.0/60 repeats:YES block:^(NSTimer *timer) {
        TBPreviewScreen *owner=weakSelf;
        if (!owner) [timer invalidate];
        else [owner collect];
    }];
    [NSRunLoop.mainRunLoop addTimer:self.poll forMode:NSRunLoopCommonModes];
}
- (void)step:(UIButton *)sender {
    self.position.value=self.requestedFrame+(sender==self.back?-1.0f:1.0f);
    [self drag];
}
- (void)sourceChanged {
    self.image.image=nil;
    self.image.accessibilityValue=nil;
    self.shown.text=@"正在核对新片段";
    self.requestedFrame=UINT32_MAX;
    [self drag];
}
- (void)drag {
    if (!self.active || self.auditing) return;
    unsigned frame=(unsigned)lroundf(self.position.value);
    if (frame==self.requestedFrame && self.engine && !self.engine.failed) return;
    self.requestedFrame=frame;
    self.selected.text=[NSString stringWithFormat:@"选择第 %u 帧，共 30 帧",frame+1];
    self.position.accessibilityValue=self.selected.text;
    if (self.engine.failed) [self resetEngine];
    if (!self.engine) self.engine=[[TBPreviewEngine alloc] initWithAudit:NO];
    unsigned movie=(unsigned)(2*self.size.selectedSegmentIndex+self.codec.selectedSegmentIndex);
    if (![self.engine requestMovie:movie position:frame]) self.shown.text=@"无法开始取图。";
    else [self startPolling];
    [self controls];
}
- (void)save:(NSDictionary *)record {
    if (!record || self.saving) return;
    self.saving=YES;
    self.notice.text=@"正在写入本次记录…";
    [self controls];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            NSURL *directory=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory
                                             inDomains:NSUserDomainMask].firstObject;
            BOOL saved=TBPreviewSave(record,directory);
            dispatch_async(dispatch_get_main_queue(),^{
                self.saving=NO;
                self.savedFile=saved?[directory URLByAppendingPathComponent:TBPreviewFilename(record)]:nil;
                self.notice.text=saved?[NSString stringWithFormat:@"本次编号 %@\n保存到 %@。"
                    @"再次保存同类记录会替换旧文件。",record[@"run"],TBPreviewFilename(record)]:
                    @"本次未保存。请忽略此前的文件。";
                [self controls];
            });
        }
    });
}
- (void)exportDrag {
    if (!self.auditing && self.active) [self save:self.engine.report];
}
- (void)presentReport {
    if (!self.active || self.saving || self.auditing || !self.savedFile.isFileURL ||
        self.presentedViewController) return;
    UIDocumentPickerViewController *picker=[[UIDocumentPickerViewController alloc]
        initForExportingURLs:@[self.savedFile] asCopy:YES];
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)audit {
    if (!self.active || self.saving) return;
    if (self.auditing) {
        [self resetEngine];
        self.notice.text=@"已停止。未保存这次检查。";
        [self sourceChanged];
        return;
    }
    [self resetEngine];
    self.engine=[[TBPreviewEngine alloc] initWithAudit:YES];
    if (![self.engine nextAuditFrame]) {
        [self resetEngine];
        self.notice.text=@"无法启动完整检查。";
    } else {
        self.auditing=YES;
        self.selected.text=@"正在核对 0 / 120 帧";
        self.notice.text=@"请保持应用在前台。检查只读取自带视频，不连续播放画面。";
        [self startPolling];
    }
    [self controls];
}
- (void)collect {
    if (!self.active || !self.engine.pending) {
        [self stopPolling];
        return;
    }
    CGImageRef cg=NULL;
    unsigned state=[self.engine pollImage:&cg];
    if (state==TB_SCRUB_WAIT) return;
    NSArray<NSNumber *> *row=self.engine.last;
    if (!self.auditing && state==TB_SCRUB_READY && cg) {
        self.image.image=[UIImage imageWithCGImage:cg];
        self.shown.text=[NSString stringWithFormat:@"第 %u 帧 · 预览通过 · 取图 %.2f 毫秒",
                         row[1].unsignedIntValue+1,row[4].doubleValue/1000.0];
        self.image.accessibilityValue=self.shown.text;
    }
    if (cg) CGImageRelease(cg);
    if (state!=TB_SCRUB_READY) {
        self.selected.text=[NSString stringWithFormat:@"第 %u 段第 %u 帧停止，步骤 %@，返回 %@。",
            row[0].unsignedIntValue+1,row[1].unsignedIntValue+1,row[2],row[3]];
    } else if (self.auditing) {
        self.selected.text=[NSString stringWithFormat:@"已核对 %lu / 120 帧",(unsigned long)self.engine.count];
        if ([self.engine nextAuditFrame]) return;
    }
    [self stopPolling];
    if (self.auditing) {
        NSDictionary *report=self.engine.report;
        [self resetEngine];
        if (report) [self save:report];
        else self.notice.text=@"记录不完整，未保存。";
    }
    [self controls];
}
@end

@interface TBSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,strong) TBPreviewScreen *screen;
@end
@implementation TBSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    (void)session;
    (void)options;
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.screen=[TBPreviewScreen new];
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=self.screen;
    [self.window makeKeyAndVisible];
}
- (void)sceneDidBecomeActive:(UIScene *)scene { (void)scene; [self.screen resume]; }
- (void)sceneWillResignActive:(UIScene *)scene { (void)scene; [self.screen suspend]; }
- (void)sceneDidDisconnect:(UIScene *)scene { (void)scene; [self.screen suspend]; }
@end
@interface TBAppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation TBAppDelegate
@end
int main(int argc,char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc,argv,nil,NSStringFromClass(TBAppDelegate.class));
    }
}
