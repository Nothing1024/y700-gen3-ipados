// SPDX-License-Identifier: BSD-2-Clause-Patent
#import <UIKit/UIKit.h>
#include "Tb321fuVideoAppReport.inc"

@interface TBVideoScreen : UIViewController
@property(nonatomic,strong) UILabel *result;
@property(nonatomic,strong) UILabel *report;
@property(nonatomic,strong) UIButton *test;
@end

@implementation TBVideoScreen
- (UILabel *)label:(NSString *)text style:(UIFontTextStyle)style {
    UILabel *label=[UILabel new];
    label.numberOfLines=0;
    label.adjustsFontForContentSizeCategory=YES;
    label.font=[UIFont preferredFontForTextStyle:style];
    label.text=text;
    return label;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=UIColor.systemGroupedBackgroundColor;
    UILabel *title=[self label:@"Y700 视频定位" style:UIFontTextStyleLargeTitle];
    title.accessibilityTraits|=UIAccessibilityTraitHeader;
    UILabel *about=[self label:@"使用自带的 H.264 和 HEVC 短片，分别检查 720p 和 1080p。"
                               @"每段定位 8 次，核对时间和像素。全程暂停，短片没有音轨。"
                             style:UIFontTextStyleBody];
    about.textColor=UIColor.secondaryLabelColor;
    self.result=[self label:@"尚未开始" style:UIFontTextStyleTitle2];
    self.result.accessibilityTraits|=UIAccessibilityTraitUpdatesFrequently;
    self.report=[self label:@"测试会把编号和检测数字写入本应用的 Y700Seeks-v1.json。"
                             @"重测会替换上一份文件。" style:UIFontTextStyleFootnote];
    self.report.textColor=UIColor.secondaryLabelColor;
    self.test=[UIButton buttonWithType:UIButtonTypeSystem];
    UIButtonConfiguration *button=UIButtonConfiguration.filledButtonConfiguration;
    button.title=@"开始无声测试";
    button.contentInsets=NSDirectionalEdgeInsetsMake(16,20,16,20);
    self.test.configuration=button;
    [self.test addTarget:self action:@selector(begin) forControlEvents:UIControlEventTouchUpInside];
    UIStackView *stack=[[UIStackView alloc] initWithArrangedSubviews:
                          @[title,about,self.result,self.test,self.report]];
    stack.axis=UILayoutConstraintAxisVertical;
    stack.spacing=22;
    [stack setCustomSpacing:38 afterView:about];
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
        [stack.topAnchor constraintEqualToAnchor:content.topAnchor constant:56],
        [stack.bottomAnchor constraintEqualToAnchor:content.bottomAnchor constant:-40],
        [stack.leadingAnchor constraintEqualToAnchor:content.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:content.trailingAnchor],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor]
    ]];
}

- (void)begin {
    UIWindowScene *scene=self.view.window.windowScene;
    if (!scene || scene.activationState!=UISceneActivationStateForegroundActive || !self.test.enabled)
        return;
    self.test.enabled=NO;
    self.result.text=@"正在核对画面，请保持应用在前台…";
    self.report.text=@"本次尚未保存。";
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once,^{
        queue=dispatch_queue_create("org.unixnu.tb321fu.VideoInline.check",DISPATCH_QUEUE_SERIAL);
    });
    dispatch_async(queue,^{
        @autoreleasepool {
            NSDictionary *report=TBInlineRun();
            NSString *summary=TBInlineSummary(report);
            NSURL *documents=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory
                                     inDomains:NSUserDomainMask].firstObject;
            BOOL saved=documents && TBInlineSave(report,documents);
            dispatch_async(dispatch_get_main_queue(),^{
                self.result.text=summary;
                self.report.text=saved ? [NSString stringWithFormat:
                    @"本次编号 %@。检测数字保存在本应用的 %@。重测会替换这份文件。",
                    report[@"run"],TBInlineName] : @"本次未保存，请忽略旧文件。";
                self.test.enabled=YES;
            });
        }
    });
}
@end

@interface TBSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic,strong) UIWindow *window;
@end
@implementation TBSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    (void)session;
    (void)options;
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window=[[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=[TBVideoScreen new];
    [self.window makeKeyAndVisible];
}
@end

@interface TBAppDelegate : UIResponder <UIApplicationDelegate>
@end
@implementation TBAppDelegate
@end
int main(int argc,char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc,argv,nil,NSStringFromClass(TBAppDelegate.class));
    }
}
