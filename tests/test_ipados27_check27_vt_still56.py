# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Local, fixed and silent VT outputs and detached image lifetimes."""
from pathlib import Path
import os,subprocess,runpy,sys,tempfile,unittest
from unittest.mock import patch

TESTS=Path(__file__).resolve().parent
OLD=runpy.run_path(str(TESTS/'test_ipados27_check27_vt_ui26.py'))
HERE=OLD['HERE']
source=(HERE/'Main.m').read_text()
sdk=OLD['HOST']['SDK']
fake=r'''
#define UIImageView Fake
#define UIImage Fake
#define NSLayoutConstraint Fake
enum {UIViewContentModeScaleAspectFit, UILayoutPriorityDefaultHigh=750};
static unsigned made;
static int pictureMode;
static BOOL expireAtImage;
@interface Fake (imageHelpers)
- (instancetype)initWithCGImage:(CGImageRef)ref;
- (Fake *)heightAnchor;
- (Fake *)widthAnchor;
- (Fake *)constraintLessThanOrEqualToConstant:(double)h;
- (Fake *)constraintEqualToAnchor:(Fake *)a multiplier:(double)m;
@end
@implementation Fake (imageHelpers)
- (void)stop:(NSString *)why { (void)why; assert(0); }
- (instancetype)initWithCGImage:(CGImageRef)ref {
    assert(NSThread.isMainThread);
    assert(CGImageGetHeight(ref)==360 && CGImageGetWidth(ref)==640 && CGImageGetBytesPerRow(ref)==2560);
    CFDataRef bytes = CGDataProviderCopyData(CGImageGetDataProvider(ref));
    assert(CFDataGetLength(bytes)==VTStillBytes && CFDataGetBytePtr(bytes)[VTStillBytes-1]==0x3f);
    CFRelease(bytes);
    if (expireAtImage) expired=true;
    if (pictureMode==3) return nil;
    ++made;
    return [super init];
}
- (Fake *)heightAnchor { return self; }
- (Fake *)widthAnchor { return self; }
- (Fake *)constraintLessThanOrEqualToConstant:(double)h { assert(h==180); return self; }
- (Fake *)constraintEqualToAnchor:(Fake *)a multiplier:(double)m { assert(a && m==9./16.); return self; }
@end
PreviewVTStatus RunPreviewVTStill(CheckAllowed allowed, CheckResult result, PreviewVTImage image) {
    PreviewVTStatus status=RunPreviewVT(allowed,result);
    assert(!NSThread.isMainThread);
    if (pictureMode!=1) {
        NSMutableData *b=[NSMutableData dataWithLength:pictureMode==2 ? VTStillBytes-1 : VTStillBytes];
        ((uint8_t *)b.mutableBytes)[b.length-1]=0x3f;
        image(b,@"HEVC 末帧 · 报告软解 · 709");
    }
    return status;
}
'''
extra=r'''
static void stillCases(void) {
    for (int k=0;k<13;k++) {
        made=0;
        pictureMode=k<4 ? k : 0;
        expireAtImage=k==4;
        startCase(k==5 ? Fail : k==6 ? Duplicate : Pass);
        assert(!c->_vtStill.image && c->_vtStill.hidden);
        begin();
        assert(!c->_screen.image && c->_screen.hidden);
        barrier();
        show();
        BOOL visible=k==0 || k>=7;
        assert(!c.vtRun && !!c->_vtStill.image==visible && !c->_vtStill.hidden==visible);
        if (!visible) {
            if(k<4) assert([c->_vtStatus.text containsString:@"未提交静帧"] &&
                [c->_vtStatus.text containsString:@"核验通过 2 / 2"]);
            if(k==4)assert([c->_vtStatus.text containsString:@"超时"]);
            continue;
        }
        assert(made==1 && [c->_vtStatus.text containsString:@"报告软解"] &&
               [c->_vtStatus.text containsString:@"屏幕呈现未核实"]);
        NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
        switch(k) {
        case 0: [c didReceiveMemoryWarning]; break;
        case 7: [c inactive]; break;
        case 8: [c viewWillDisappear:YES]; break;
        case 9: [center postNotificationName:UIWindowDidResignKeyNotification object:w]; break;
        case 10: [center postNotificationName:UIWindowDidBecomeHiddenNotification object:w]; break;
        case 11: {
            dispatch_async(worker,^{
                hot=true;
                [center postNotificationName:NSProcessInfoThermalStateDidChangeNotification object:nil];
                hot=false;
            });
            barrier(); show(); break; }
        case 12: [c togglePreview]; break;
        }
        assert(!c->_vtStill.image && c->_vtStill.hidden);
    }
    printf("still outcomes and lifecycle 13 passed\n");
}
'''


@unittest.skipUnless(sys.platform == 'darwin' and sdk.is_dir(), 'requires local Apple SDKs')
class CheckedStill(unittest.TestCase):
    def test_foreground(self):
        def compile_model(code,folder,temp,preview):
            if not preview:return
            tmp=Path(temp)
            # Main.m is a UIKit source. Select those exact sections for the host double.
            code=code.replace('#if TARGET_OS_IOS','#if 1')
            code=code.replace('Fake *_power,', 'Fake *_present, *_power,')
            code='#import <CoreGraphics/CoreGraphics.h>\n'+code
            code=code.replace('@property NSInteger activationState;', '''@property NSInteger activationState;
        @property BOOL isAccessibilityElement, active;
        @property int contentMode,priority;
        @property(copy) NSString *accessibilityLabel;''')
            helper=source[source.index('static id vtStillImage('):source.index('\n#endif',source.index('static id vtStillImage('))]
            code=code.replace('@interface Controller : Fake',fake+'\n'+helper+'\n@interface Controller : Fake')
            code=code.replace('[c addVTTo:[Fake new]];', '''[c addVTTo:[Fake new]];
            c->_vtStill.window=w;
            c->_screen=[Fake new]; c->_screen.image=[Fake new];''')
            code=code.replace('int main(void) {',extra+'\nint main(void) {').replace('reports(); interrupts(NO); blocked();',
                'reports(); interrupts(NO); blocked(); stillCases();')
            code=code.replace('ended(@"已返回 0 / 2");','ended(@"已返回 0 / 2"); assert(!c->_vtStill.image && c->_vtStill.hidden);')
            code=code.replace('assert(calls == 1 && run ==','assert(!!c->_vtStill.image==(m==Pass)); assert(calls == 1 && run ==')
            # The original double stops immediately before creating a display link.
            # Let its successful link branch run until just before changing frame rate.
            bridge=source[source.index('    CADisplayLink *link = [scene displayLinkWithTarget:'):source.index('    link.preferredFrameRateRange')]
            bridge=bridge.replace(bridge.splitlines()[0],'    Fake *link = [Fake new];').replace('#if TARGET_OS_IOS','#if 1')
            start=code.index('assert(0);',code.index('- (void)togglePreview {'))
            code=code[:start]+bridge+code[start+len('assert(0);'):]
            (tmp/'ui.m').write_text(code)
            exe=tmp/'ui'
            subprocess.run([OLD['HOST']['BIN']/'clang','-isysroot',sdk,'-Wall','-Wextra','-Werror','-fobjc-arc',
                   '-fblocks','-fno-modules','-O2','-I',folder,'-framework','Foundation','-framework','CoreGraphics',
                   '-DCHECK27_PREVIEW=1',tmp/'ui.m','-o',exe],timeout=30,check=True)
            subprocess.run([exe],timeout=18,check=True)
        with patch.dict(OLD['HOST'],{'build_and_replay':compile_model}):
            OLD['VTControls']('test_foreground_results_and_cancellation').test_foreground_results_and_cancellation()

    def test_fixed_stills(self):
        tools=TESTS.parent/'tools'
        with tempfile.TemporaryDirectory() as folder:
            temp=Path(folder)
            env=dict(os.environ,TMPDIR=str(temp),CLANG_MODULE_CACHE_PATH=str(temp))
            env.pop('SDKROOT',None)
            for name,builder in [('plain','tb321fu-swdecode27/build.py'),('motion','tb321fu-frame27/motion.py')]:
                folder=temp/name
                folder.mkdir(exist_ok=True)
                header=runpy.run_path(str(tools/builder))['header']()
                path=folder/('Fixtures.h' if name=='plain' else 'PreviewVTFixtures.h')
                assert header.count('static const struct Clip clips[]')==1
                path.write_text(header.replace('static const struct Clip clips[]','static struct Clip clips[]'))
                flags=[] if name=='plain' else ['-DCHECK27_PREVIEW_REORDER=1','-DCHECK27_PREVIEW_MOTION=1','-DCHECK27_PREVIEW_VT_POOL=1']
                exe=folder/'host'
                print(name,flush=True)
                subprocess.run(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fmodules','-O2','-Wall','-Wextra','-Werror',
                    '-DCHECK27_PREVIEW=1',*flags,'-I',tools/'tb321fu-check27','-I',folder,
                    '-fsanitize=address,undefined','-fno-sanitize-recover=all',TESTS/'ipados27_preview_vt_still56.m','-lz','-o',exe],
                     check=True,timeout=45,env=env)
                result=subprocess.check_output([exe],timeout=40,env=env,text=True)
                self.assertEqual(result.count('case '),21)
                self.assertEqual(result.count('stills 1'),6)


if __name__=='__main__':
    unittest.main()
