# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Manual delivery frontend. No app, window, media, device or graphics calls."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / 'tools/tb321fu-check27'
SRC = (CHECK / 'Check27Delivery.m').read_text()
POLICY = SRC.split('// HD97_POLICY_BEGIN')[1].split('// HD97_POLICY_END')[0]
JOB = SRC[SRC.index('@interface D97Ticket'):SRC.index('static NSString *D97StepName')]


def block(start, end):
    return SRC.split(start, 1)[1].split(end, 1)[0]


def tool(args, directory):
    env = dict(os.environ, TMPDIR=str(directory), CLANG_MODULE_CACHE_PATH=str(directory/'cache'))
    env.pop('SDKROOT', None)
    subprocess.run(args,cwd=directory,env=env,check=True,timeout=45)


class DeliveryController(unittest.TestCase):
    def test_hand_trigger_ui_and_scene(self):
        load = block('- (void)viewDidLoad', '- (BOOL)foreground')
        self.assertIn('A 直接送层', load)
        self.assertIn('B 先解码', load)
        for word in ('看见目标', '色偏或裁切', '未见目标', '未确认', '左上圆环', '右上菱形', '灰阶色块'):
            self.assertIn(word, load)
        self.assertNotIn('HD97Copy',load)
        self.assertEqual(SRC.count('action:@selector(begin:)'),2)
        self.assertNotIn('[self begin:', SRC)
        self.assertIn('UIViewController <UIScrollViewDelegate>', SRC)
        for text in ('usedRoutes & bit', 'usedRoutes |= bit', 'UISceneActivationStateForegroundActive',
                     'isKeyWindow', 'CGRectContainsRect', 'D97Visible(_host,window)',
                     'D97Visible(_stop,window)', 'CGRectEqualToRect(_layer.frame,_host.bounds)',
                     'window.windowScene == _scene', 'sceneWillResignActive:', 'sceneDidEnterBackground:',
                     'sceneDidDisconnect:', 'viewWillDisappear:', 'didReceiveMemoryWarning',
                     'scrollViewWillBeginDragging:', 'scrollViewDidScroll:', 'viewWillTransitionToSize:',
                     'UIWindowDidResignKeyNotification', 'UIWindowDidBecomeHiddenNotification',
                     'NSProcessInfoThermalStateDidChangeNotification', '[_layer removeFromSuperlayer]'):
            self.assertIn(text,SRC)
        answer=block('- (void)answer:', '- (void)stopTap:')
        self.assertIn('_canAnswer = NO',answer)
        self.assertNotIn('_readOK',answer)
        self.assertNotIn('_display.text',answer)

    def test_one_target_one_copy_and_no_other_sources(self):
        for text in ('HD97CopyIDR(', 'HD97CopyVTImage(', 'HD97Check420(', ' enqueueSampleBuffer:',
                     ' copyDisplayedPixelBuffer]', '[AVSampleBufferDisplayLayer layer]', 'dispatch_after('):
            self.assertEqual(SRC.count(text),1,text)
        for forbidden in ('dispatch_sync(', 'dispatch_group_wait(', 'semaphore_wait(', 'NSTimer', 'CADisplayLink',
                          'sleep(', 'AVPlayer', 'AVAudio', 'AVCapture', 'AVAssetReader', 'IOSurface',
                          'kCMSampleAttachmentKey_DisplayImmediately', 'CMSampleBufferSet', 'setAttachment:',
                          'UIImage', 'CGImage', 'CVPixelBufferCreate', 'NSURL', 'NSFile', 'NSUserDefaults',
                          'writeTo', 'NSLog', 'UIPasteboard', 'socket(', 'Metal', 'VTDecompression',
                          'flushWithRemoval', 'renderer flush]', 'setPreferred', 'beginBackgroundTask'):
            self.assertNotIn(forbidden,SRC)
        self.assertIn('CMTimebaseSetRate(base,0.)',SRC)
        self.assertIn('CMTimebaseSetTime(base,kCMTimeZero)',SRC)
        self.assertNotIn('CACurrentMediaTime',SRC)
        self.assertIn('setCompletionBlock:',SRC)
        mounted=block('[CATransaction setCompletionBlock:', '[_host.layer addSublayer:')
        self.assertIn('[page current:job]',mounted)
        self.assertIn('[page dispatchWork:D97Prepare job:job]',mounted)
        self.assertIn('if (_layer.isReadyForDisplay)',SRC)
        self.assertIn('job.generation != _policy.generation',SRC)

    def test_layer_status_and_error_evidence(self):
        self.assertIn('窗内曾报告入队', SRC)
        self.assertNotIn('曾渲染', SRC)
        self.assertIn('abortJob(D97Failure(@"视频层解码失败",e))', SRC)
        self.assertIn('return D97Failure(@"渲染失败",e)', JOB)
        self.assertEqual(JOB.count('[NSUnderlyingErrorKey]'), 1)
        self.assertNotIn('localizedDescription', JOB)

    def test_prior_text_and_observation_times_are_distinct(self):
        begin=block('- (void)begin:', '- (void)answer:')
        self.assertLess(begin.index('if (![self inPlace]'),begin.index('_previous.text ='))
        self.assertLess(begin.index('_previous.hidden = YES'),begin.index('_job = activeTicket'))
        self.assertIn('_canAnswer ? @"目视未确认" : _answer.text',begin)
        self.assertIn('_input.text, _vt.text, _display.text, _elapsed.text',begin)
        done=block('- (void)finish:', '- (void)cancel:')
        self.assertIn('_previous.hidden = !_previous.text.length',done)
        self.assertIn('_canAnswer ? D97SinceTap(_policy.tap,_policy.copyAccepted) : @"—"',done)
        self.assertEqual(SRC.count('_policy.copyAccepted = now;'),1)
        self.assertNotIn('_previous',JOB)

    def test_lease_notifications_and_deadline(self):
        for name in ('AVSampleBufferVideoRendererDidFailToDecodeNotification',
                     'AVSampleBufferVideoRendererRequiresFlushToResumeDecodingDidChangeNotification'):
            observed=SRC.split('addObserverForName:'+name,1)[1]
            self.assertTrue(observed.strip().startswith('object:job.renderer queue:nil'))
        self.assertIn('removeObserver:token',SRC)
        self.assertIn('if (![job seal:why]) return;',SRC)
        self.assertIn('if (page && page->_job == job)',SRC)
        self.assertIn('if (!job || _job != job || activeTicket != job)',SRC)
        self.assertIn('DISPATCH_QUEUE_SERIAL',SRC)
        self.assertIn('if (_working || !_mounted || ![self current:job])',SRC)
        finish=block('- (void)finish:', '- (void)cancel:')
        events=['[job seal:reason check:observe && _policy.requested', '_job = nil', '[_layer removeFromSuperlayer]',
                '[job clear]', 'dispatch_group_notify(drained', 'activeTicket = nil']
        self.assertEqual(sorted(events,key=finish.index),events)
        self.assertNotIn('UIView',JOB)
        self.assertNotIn('UIWindow',JOB)
        for field in ('file_bytes','packet_bytes','timing','callbacks','callback_flags','submit_flags',
                      'hardware','hardware_status','images','matched','format','crc','checked',
                      'matrix','primaries','transfer'):
            self.assertIn('@"'+field+'"',SRC)

    @unittest.skipUnless(shutil.which('clang'), 'a host C compiler is required')
    def test_clock_and_read_state_machine(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            path=d/'policy.c'
            path.write_text('#include <assert.h>\n#include <stdbool.h>\n#include <stdint.h>\n'+POLICY+SEQUENCE)
            tool(['clang','-std=c11','-Wall','-Wextra','-Werror',str(path),'-o','policy'],d)
            tool([str(d/'policy')],d)

    @unittest.skipUnless(shutil.which('xcrun'), 'requires Apple host SDK')
    def test_serial_worker_with_foundation_doubles(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            path=d/'worker.m'
            path.write_text(DOUBLES+POLICY+JOB+WORKER_TESTS)
            tool(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fblocks','-fno-modules',
                  '-Wall','-Wextra','-Werror','-Wno-unused-function',str(path),
                  '-framework','CoreFoundation','-framework','Foundation','-o','worker'],d)
            tool([str(d/'worker')],d)

    @unittest.skipUnless(shutil.which('xcrun'), 'requires iPhoneOS SDK')
    def test_unsigned_sdk_object(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)
            tool(['xcrun','--sdk','iphoneos','clang','-target','arm64-apple-ios27.0',
                  '-Wall','-Wextra','-Werror','-fobjc-arc','-fblocks','-fno-modules','-c',
                  str(CHECK/'Check27Delivery.m'),'-o','ui.o'],d)
            self.assertGreater((d/'ui.o').stat().st_size,0)


SEQUENCE = r"""
int main(void) {
    D97Policy p={0};
    uint64_t tap=123456, t=tap+10000;
    assert(!D97Start(&p,0) && !D97Start(&p,UINT64_MAX-100));
    assert(D97Start(&p,tap) && !D97Start(&p,tap));
    assert(!D97Room(p.deadline-D97ObserveNS,p.deadline));
    assert(D97Room(p.deadline-D97ObserveNS-1,p.deadline));
    assert(D97Step(&p,tap,true,true,1)==D97Wait && !p.sawReady && !p.sawRendering);
    assert(!D97Submitted(&p,tap-1) && D97Submitted(&p,t) && !D97Submitted(&p,t));
    assert(D97Step(&p,t,false,true,1)==D97Wait && !p.readyObserved);
    assert(D97Step(&p,t+10,true,true,1)==D97Wait && p.readyObserved==t+10);
    assert(D97Step(&p,t+9+D97StableNS,true,true,1)==D97Wait);
    assert(D97Step(&p,t+10+D97StableNS,true,true,2)==D97Wait);
    assert(D97Step(&p,t+11+D97StableNS,true,false,3)==D97Wait);
    assert(D97Step(&p,t+20+D97StableNS,true,true,4)==D97Wait);
    assert(D97Step(&p,t+20+2*D97StableNS,true,true,4)==D97Read);
    assert(D97Step(&p,t+21+2*D97StableNS,true,true,4)==D97Wait);
    assert(p.readyObserved==t+10 && !p.copyAccepted);
    D97Policy b=p,c=p;
    assert(D97Step(&b,t+22+2*D97StableNS,true,true,5)==D97Changed);
    assert(D97Step(&c,t+22+2*D97StableNS,false,true,4)==D97Changed);
    assert(D97Step(&p,t+D97ObserveNS,true,true,4)==D97End);
    p=(D97Policy){0}; assert(D97Start(&p,tap));
    assert(!D97Submitted(&p,p.deadline-D97ObserveNS));
    assert(D97Submitted(&p,t));
    assert(D97Step(&p,t+D97ObserveNS,false,false,0)==D97End && !p.requested);
    assert(D97Step(&p,t+D97ObserveNS-1,true,true,0)==D97Late);
    assert(D97Step(&p,p.deadline,true,true,0)==D97Late);
    assert(D97Step(&p,0,true,true,0)==D97Late);
}
"""

DOUBLES = r"""
#import <Foundation/Foundation.h>
#include <assert.h>
#include <stdbool.h>
typedef NS_ENUM(unsigned,HD97Route) { HD97RouteCompressed,HD97RouteVT };
typedef BOOL (^HD97Gate)(void);
typedef CFDataRef CMSampleBufferRef;
typedef CFDataRef CVPixelBufferRef;
enum { AVQueuedSampleBufferRenderingStatusRendering=1,AVQueuedSampleBufferRenderingStatusFailed=2 };
static NSErrorDomain const AVFoundationErrorDomain = @"SyntheticAV";
static uint64_t now;
static BOOL cool,failInput,failVT,noImage,badCRC,blockCopy,blockSend;
static int inputs,decodes,checks,sends,reads,object;
static uint64_t HD97NowNS(void) {return now;}
static BOOL D97Cool(void) {return cool;}
static BOOL D97Paused(int t) {return t==0;}
static CFDataRef makeData(uint8_t v) CF_RETURNS_RETAINED;
static CFDataRef makeData(uint8_t v) { return CFDataCreate(NULL,&v,1); }
@interface AVSampleBufferVideoRenderer : NSObject
@property(nonatomic) int status,timebase;
@property(nonatomic) BOOL isReadyForMoreMediaData,requiresFlushToResumeDecoding;
@property(nonatomic,strong) NSError *error;
@end
@implementation AVSampleBufferVideoRenderer
- (void)enqueueSampleBuffer:(CFDataRef)s {
    sends++;
    object=*CFDataGetBytePtr(s);
    self.status=1;
    if (blockSend) now+=6000000000ULL;
}
- (CFDataRef)copyDisplayedPixelBuffer CF_RETURNS_RETAINED {
    reads++;
    if (blockCopy) now+=1600000000ULL;
    return noImage?NULL:makeData(3);
}
@end
static CFDataRef HD97CopyIDR(uint64_t limit,HD97Gate gate,NSDictionary **facts) CF_RETURNS_RETAINED;
static CFDataRef HD97CopyIDR(uint64_t limit,HD97Gate gate,NSDictionary **facts) {
    inputs++; assert(gate() && now<limit);
    *facts=@{@"status":failInput?@"packet":@"ok"};
    return makeData(1);
}
static CFDataRef HD97CopyVTImage(CFDataRef idr,uint64_t limit,HD97Gate gate,NSDictionary **facts) CF_RETURNS_RETAINED;
static CFDataRef HD97CopyVTImage(CFDataRef idr,uint64_t limit,HD97Gate gate,NSDictionary **facts) {
    decodes++; assert(gate() && now<limit && *CFDataGetBytePtr(idr)==1);
    *facts=@{@"status":failVT?@"no_image":@"ok",@"matched":@(!failVT)};
    return makeData(2);
}
static BOOL HD97Check420(CFDataRef image,uint64_t limit,HD97Gate gate,NSDictionary **facts) {
    checks++; assert(gate() && now<limit && *CFDataGetBytePtr(image)==3);
    *facts=@{@"status":badCRC?@"pixels":@"ok",@"matched":@(!badCRC)};
    return !badCRC;
}
"""

WORKER_TESTS = r"""
static D97Ticket *ticket(HD97Route route) {
    D97Ticket *j=[D97Ticket new];
    j.route=route;
    now=100; j.deadline=now+6000000000ULL;
    j.renderer=[AVSampleBufferVideoRenderer new];
    j.renderer.isReadyForMoreMediaData=YES;
    inputs=decodes=checks=sends=reads=object=0;
    failInput=failVT=noImage=badCRC=blockCopy=blockSend=NO;
    cool=YES;
    return j;
}
int main(void) { @autoreleasepool {
    NSError *other=[NSError errorWithDomain:@"unlisted" code:-12911 userInfo:nil];
    NSError *vt=[NSError errorWithDomain:NSOSStatusErrorDomain code:-12911 userInfo:@{
        NSUnderlyingErrorKey:other, NSLocalizedDescriptionKey:@"not shown"}];
    NSError *av=[NSError errorWithDomain:AVFoundationErrorDomain code:-11821
                                userInfo:@{NSUnderlyingErrorKey:vt}];
    assert([D97Failure(@"X",nil) isEqual:@"X"]);
    assert([D97Failure(@"X",other) isEqual:@"X（其他域 -12911）"]);
    assert([D97Failure(@"X",vt) isEqual:@"X（OSStatus -12911，下层 其他域 -12911）"]);
    assert([D97Failure(@"X",av) isEqual:@"X（AVFoundation -11821，下层 OSStatus -12911）"]);
    NSError *badUnder=[NSError errorWithDomain:AVFoundationErrorDomain code:-11821
                                      userInfo:@{NSUnderlyingErrorKey:NSNull.null}];
    assert([D97Failure(@"X",badUnder) isEqual:@"X（AVFoundation -11821）"]);
    for (unsigned route=0;route<2;route++) {
        D97Ticket *failed=ticket(route);
        failed.renderer.error=av;
        failed.renderer.status=AVQueuedSampleBufferRenderingStatusFailed;
        assert([[failed prepare][@"prepared"] boolValue]);
        assert([[failed send][@"issue"] isEqual:@"渲染失败（AVFoundation -11821，下层 OSStatus -12911）"]);
        assert(!sends && !reads && decodes==(int)route);
        failed.renderer.requiresFlushToResumeDecoding=YES;
        assert([D97LayerIssue(failed.renderer) isEqual:@"渲染器要求清空，已停止"]);
        [failed clear];
    }
    for (unsigned route=0;route<2;route++) {
        D97Ticket *j=ticket(route);
        assert([j prepare][@"prepared"] && inputs==1 && decodes==(int)route);
        assert([j prepare][@"issue"] && inputs==1);
        assert([j read:0 until:500][@"issue"] && !reads);
        assert([j send][@"sent"] && sends==1 && object==(int)route+1);
        assert([j send][@"issue"] && sends==1);
        assert([[j read:0 until:500][@"verified"] boolValue] && checks==1 && reads==1);
        assert([j read:0 until:500][@"issue"] && reads==1);
        [j clear];
    }
    for (int bad=0;bad<8;bad++) {
        D97Ticket *j=ticket(HD97RouteVT);
        if (bad==0) failInput=YES;
        if (bad==1) failVT=YES;
        if (bad==2) cool=NO;
        if (bad==3) [j seal:@"cancel"];
        if (bad==4) j.renderer.isReadyForMoreMediaData=NO;
        if (bad==5) j.renderer.requiresFlushToResumeDecoding=YES;
        if (bad==6) j.renderer.timebase=1;
        if (bad==7) j.renderer.status=2;
        [j prepare];
        assert([j send][@"issue"] && !sends);
        if (bad==0) assert(!decodes);
        [j clear];
    }
    for (int bad=0;bad<7;bad++) {
        D97Ticket *j=ticket(HD97RouteCompressed);
        [j prepare]; [j send];
        if (bad==0) noImage=YES;
        if (bad==1) badCRC=YES;
        if (bad==2) blockCopy=YES;
        if (bad==3) [j changed];
        if (bad==4) [j seal:@"lost"];
        if (bad==5) j.renderer.status=0;
        if (bad==6) cool=NO;
        NSDictionary *r=[j read:0 until:1500000100];
        assert(![r[@"verified"] boolValue]);
        assert(reads==(bad<3) && checks==(bad==1));
        [j clear];
    }
    D97Ticket *old=ticket(HD97RouteCompressed);
    [old prepare]; blockSend=YES;
    assert(![[old send][@"sent"] unsignedLongLongValue]);
    assert(![old seal:@"late"] && [old.reason isEqual:D97Limit]);
    [old clear];
    D97Ticket *next=ticket(HD97RouteVT);
    assert(!old.now && next.now && !next.reason);
    now--; assert(!next.now); now++;
    assert(!next.now && ![next seal:@"stale"]);
    [next clear];
    D97Ticket *changed=ticket(HD97RouteVT);
    [changed changed];
    assert(![changed seal:@"ok" check:YES generation:0]);
    assert(![changed.reason isEqual:@"ok"] && !changed.now);
    [changed clear];
} return 0; }
"""

if __name__ == '__main__':
    unittest.main()
