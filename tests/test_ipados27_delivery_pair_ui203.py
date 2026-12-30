# SPDX-License-Identifier: BSD-2-Clause-Patent
"""One Foundation process, no UI, media or device. Exercise Pair199 menu, scene and D97 ticket."""
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

F = runpy.run_path(str(Path(__file__).with_name('test_ipados27_delivery_ui97.py')))
CHECK, SRC = F['CHECK'], F['SRC']
MENU = (CHECK / 'HD199Menu.h').read_text()
FLAGS = ['-DCHECK27_DELIVERY_MAIN720147=1', '-DCHECK27_DELIVERY_PAIR199=1']


def section(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


class PairUI203(unittest.TestCase):
    def test_no_automatic_or_unselected_work(self):
        load = section(MENU, '- (void)viewDidLoad', '- (void)choose:')
        self.assertIn('@[@1, @3, @7, @15]', MENU)
        self.assertIn('cfg.title = HD199Label(value.unsignedIntValue)', load)
        self.assertIn('button.tag = value.integerValue', load)
        self.assertNotIn('HD199Choose(', load)
        for text in (' begin:', 'HD97Copy', 'dispatchWork:', 'enqueueSampleBuffer:'):
            self.assertNotIn(text, MENU)
        begin = section(SRC, '- (void)begin:', '- (void)answer:')
        self.assertLess(begin.index('if (!HD199Mode()) return;'), begin.index('usedRoutes |= bit'))
        self.assertLess(begin.index('if (!HD199Mode()) return;'), begin.index('D97Start('))
        self.assertIn('if (![self current:job]) return;', section(SRC, '- (void)receive:', '- (void)dispatchWork:'))
        self.assertIn('job.route == HD97RouteVT && !HD168CanSend()', section(SRC, '- (void)finish:', '- (void)cancel:'))

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('xcrun'), 'macOS SDK required')
    def test_fresh_menus_and_worker_receipts(self):
        # Keep all production selection functions unchanged. Four distinct zero-initialized
        # cells stand in for four fresh processes, with no reset or re-use of a chosen cell.
        source = (CHECK / 'HD199Selection.m').read_text()
        self.assertEqual(source.count('static atomic_uint chosen;'), 1)
        selector = source.replace('static atomic_uint chosen;',
            'extern unsigned fixture203; static atomic_uint cells[4];\n#define chosen cells[fixture203]')
        # A deliberately over-generous fake VT can return an object even with a bad receipt.
        doubles = F['DOUBLES']
        statement = '*facts=@{@"status":failVT?@"no_image":@"ok",@"matched":@(!failVT)};'
        self.assertEqual(doubles.count(statement), 1)
        doubles = doubles.replace(statement, '*facts=injected; if (failVT) return NULL;')
        doubles = 'static id injected;\n' + doubles
        unit = ''.join([doubles, PRE, F['POLICY'], F['JOB'],
            section(SRC, 'static NSString *D97StepName', 'static BOOL D97Visible'),
            F['WORKER_TESTS'].split('int main(')[0], MOCK,
            section(MENU, '- (void)choose:', '@end'), '@end\n',
            section(SRC, '@interface SceneDelegate', '@interface AppDelegate'), DRIVER])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main, selection, exe = root/'test.m', root/'selection.m', root/'test'
            main.write_text(unit)
            selection.write_text(selector)
            env = dict(os.environ, HOME=td, TMPDIR=td)
            env.pop('SDKROOT', None)
            subprocess.run(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fblocks','-fno-modules',
                '-Wall','-Wextra','-Werror','-Wno-unused-function','-I',CHECK,*FLAGS,main,selection,
                '-framework','Foundation','-framework','CoreFoundation','-o',exe],
                cwd=td, env=env, check=True, timeout=30)
            libs = subprocess.check_output(['xcrun','otool','-L',exe], env=env, text=True, timeout=10)
            self.assertNotRegex(libs, r'(UIKit|AppKit|QuartzCore|AVFoundation|VideoToolbox|CoreVideo|Metal|Network)\.framework')
            subprocess.run([exe], cwd=td, env=env, check=True, timeout=5)


PRE = r'''
#define CHECK27_DELIVERY_ACCESS168 0
#import "HD168Plan.h"
enum { kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange=0x34323076 };
static BOOL portOK;
BOOL HD168CanSend(void) {return portOK;}
unsigned fixture203;
'''
MOCK = r'''
@protocol UIWindowSceneDelegate @end
typedef NSObject UIResponder, UIScene, UISceneSession, UISceneConnectionOptions;
enum { UISceneActivationStateForegroundActive=1 };
@interface UIWindowScene : NSObject
@property int activationState;
@end
@implementation UIWindowScene @end
@interface Stub203 : NSObject
@property(nonatomic,strong) Stub203 *viewIfLoaded,*window,*rootViewController,*presentedViewController;
@property(nonatomic,strong) UIWindowScene *windowScene;
@property(nonatomic,copy) NSString *text;
@property NSInteger tag;
@property BOOL isKeyWindow, enabled, hidden;
@end
@implementation Stub203
- (instancetype)initWithWindowScene:(UIWindowScene *)scene {
    if ((self=[super init])) self.windowScene=scene;
    return self;
}
- (void)makeKeyAndVisible { self.isKeyWindow=YES; }
@end
typedef Stub203 UIViewController, UIButton, UIWindow;
static BOOL D97Visible(UIButton *sender, UIWindow *window) {return sender.window==window && !sender.hidden;}
static int stops;
@interface Check27Delivery : UIViewController @end
@implementation Check27Delivery
- (void)inactive { ++stops; }
@end
@interface HD199Menu : UIViewController {
@public NSArray *_options; Stub203 *_notice;
}
@end
@implementation HD199Menu
'''
DRIVER = r'''
static const unsigned modes[]={1,3,7,15};
static void choose203(unsigned value) {
    UIWindowScene *s=[UIWindowScene new]; s.activationState=1;
    SceneDelegate *d=[SceneDelegate new]; stops=0;
    [d scene:s willConnectToSession:nil options:nil];
    assert([d.window.rootViewController isKindOfClass:HD199Menu.class]);
    [d sceneWillResignActive:s]; [d sceneDidEnterBackground:s]; [d sceneDidDisconnect:s];
    assert(!stops && !d.window && !HD199Mode());
    [d scene:s willConnectToSession:nil options:nil];
    UIWindow *w=d.window;
    HD199Menu *m=(HD199Menu *)w.rootViewController;
    assert([m isKindOfClass:HD199Menu.class]);
    m.viewIfLoaded=[Stub203 new]; m.viewIfLoaded.window=w; m->_notice=[Stub203 new];
    NSMutableArray *a=[NSMutableArray array];
    for (int i=0;i<4;i++) {
        UIButton *b=[Stub203 new]; b.tag=modes[i]; b.enabled=YES; b.window=w; [a addObject:b];
    }
    m->_options=[a copy]; UIButton *b=a[fixture203];
    UIButton *fake=[Stub203 new]; fake.window=w; fake.tag=value; fake.enabled=YES;
    [m choose:fake]; [m choose:nil];
    b.enabled=NO; [m choose:b]; b.enabled=YES;
    b.hidden=YES; [m choose:b]; b.hidden=NO;
    b.window=nil; [m choose:b]; b.window=w;
    b.tag=5; [m choose:b]; b.tag=(NSInteger)(value+(1ULL<<32)); [m choose:b]; b.tag=value;
    b.tag=(value==1?3:1); [m choose:b]; b.tag=value;
    assert(!HD199Mode() && w.rootViewController==m);
    w.isKeyWindow=NO; [m choose:b]; w.isKeyWindow=YES;
    w.rootViewController=[Stub203 new]; [m choose:b]; w.rootViewController=m;
    m.presentedViewController=[Stub203 new]; [m choose:b]; m.presentedViewController=nil;
    w.windowScene=nil; [m choose:b]; w.windowScene=s;
    s.activationState=0; [m choose:b]; s.activationState=1;
    cool=NO; [m choose:b]; cool=YES;
    assert(!HD199Mode() && w.rootViewController==m);
    [m choose:b];
    assert(HD199Mode()==value && [w.rootViewController isKindOfClass:Check27Delivery.class]);
    NSArray *titles=@[@"1 · 记录式回调",@"3 · 提交后等待",@"7 · 允许异步",@"15 · 请求共享表面"];
    assert([HD168Title isEqual:titles[fixture203]]);
    assert(!!HD168Has(HD168Wait)==(value>=3) && !!HD168Has(HD168AllowAsync)==(value>=7));
    assert(!!HD168Has(HD168Surface)==(value==15) && !HD168Has(HD168Rewrap | HD168Support));
    for (UIButton *other in a) {assert(!other.enabled); [m choose:other];}
    [d sceneWillResignActive:s]; [d sceneDidEnterBackground:s]; [d sceneDidDisconnect:s];
    assert(!d.window && stops==3 && HD199Mode()==value);
    [d scene:s willConnectToSession:nil options:nil];
    assert([d.window.rootViewController isKindOfClass:Check27Delivery.class]);
    assert(HD199Mode()==value && !HD199Choose(value==1?3:1));
    assert(!inputs && !decodes && !sends && !reads);
}
static void tickets203(unsigned value) {
    portOK=YES;
    NSDictionary *ok=@{@"mode":@(value),@"status":@"ok",@"matched":@YES};
    for (id bad in @[@0,@YES,@NO,@((double)value),@"1",@(value==1?3:1),@(value+(1ULL<<32)),NSNull.null]) {
        D97Ticket *t=ticket(HD97RouteVT);
        NSMutableDictionary *f=[ok mutableCopy]; f[@"mode"]=bad; injected=f;
        assert([t prepare][@"issue"] && ![t send][@"sent"] && !sends); [t clear];
    }
    injected=@{@"status":@"ok",@"matched":@YES};
    D97Ticket *j=ticket(HD97RouteVT);
    assert([j prepare][@"issue"] && ![j send][@"sent"] && !sends); [j clear];
    // Genuine input failures happen before the profile receipt exists. Preserve their reason.
    j=ticket(HD97RouteVT); failVT=YES; injected=@{@"status":@"input"};
    NSDictionary *f=[j prepare]; assert(!f[@"issue"] && ![f[@"prepared"] boolValue]);
    assert([f[@"vt"][@"status"] isEqual:@"input"] && !sends); [j clear];
    for(int n=0;n<=1;n++){
        injected=@{@"mode":@(value),@"status":@"callback",@"callback":@(-12911),@"images":@(n),@"callbacks":@1};
        j=ticket(HD97RouteVT); NSDictionary *f=[j prepare]; NSString *text=D97VTLine(f[@"vt"]);
        assert(![f[@"prepared"] boolValue] && ![j send][@"sent"] && !sends);
        assert([text containsString:n?@"图像 1 张":@"图像 0 张"]);
        assert([text containsString:HD168Title] && [text containsString:@"回调码 -12911"]);
        assert([text containsString:@"返回后首查已收 —"]);
        for (NSNumber *received in @[@0,@1,@2]) {
            NSMutableDictionary *row=[f[@"vt"] mutableCopy];
            row[@"callbacks_at_return"]=received;
            NSString *needle=[@"返回后首查已收 " stringByAppendingString:received.stringValue];
            assert([D97VTLine(row) containsString:needle]);
        }
        [j clear];
    }
    injected=ok;
    for(int state=0;state<=5;state++) {
        j=ticket(state==5?HD97RouteCompressed:HD97RouteVT); portOK=YES;
        assert([[j prepare][@"prepared"] boolValue] && decodes==(state!=5));
        if(state==1) [j seal:@"cancel"];
        if(state==2) now=j.deadline;
        if(state==3 || state==5) portOK=NO;
        BOOL send=state==0 || state==4 || state==5;
        assert((!![j send][@"sent"])==send && sends==send);
        if(state==4) portOK=NO;
        NSDictionary *r=[j read:0 until:1500000100];
        assert([r[@"verified"] boolValue]==(state==0 || state==5));
        [j clear];
    }
}
int main(void) { @autoreleasepool {
    for(fixture203=0; fixture203<4; fixture203++) {
        unsigned value=modes[fixture203];
        assert(!HD199Mode() && !HD168Title);
        for(int route=0;route<2;route++) {
            D97Ticket *t=ticket(route);
            assert([t prepare][@"issue"] && !inputs && !decodes && !sends); [t clear];
        }
        choose203(value); tickets203(value);
        printf("mode=%u menu, scene, route and receipt checks OK\n",value);
    }
} return 0; }
'''
if __name__ == '__main__':
    unittest.main()
