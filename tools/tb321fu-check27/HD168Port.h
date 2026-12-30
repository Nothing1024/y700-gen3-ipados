// SPDX-License-Identifier: BSD-2-Clause-Patent
// Foreground route B owns this ARC receiver. Own one port for the entire process.
// Use only with an immutable receipt-only block and NULL sourceFrameRefCon.
#import <Foundation/Foundation.h>
#import <VideoToolbox/VTDecompressionSession.h>
#include <limits.h>

@interface HD168Port : NSObject {
@public
    VTDecompressionOutputHandler receiver;
    unsigned running, detachedLate;
    BOOL spent, armed, retired, fault;
}
@end
@implementation HD168Port
@end

// A stale refCon still points to a live, empty object after retirement.
// Never reset the port or give it to a second session.
static HD168Port *HD168Single(void) {
    static HD168Port *port;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ port = [HD168Port new]; });
    return port;
}

static void HD168Deliver(void *ctx, void *source, OSStatus status, VTDecodeInfoFlags flags,
                        CVImageBufferRef image, CMTime pts, CMTime duration) {
    @autoreleasepool {
        HD168Port *port = (__bridge HD168Port *)ctx;
        if (!port) return;
        VTDecompressionOutputHandler handler;
        @synchronized (port) {
            if (!port->receiver) {
                if (port->retired && port->detachedLate < UINT_MAX) ++port->detachedLate;
                return;
            }
            if (!port->armed || source || port->running == UINT_MAX) { port->fault = YES; return; }
            handler = port->receiver;
            ++port->running;
        }
        @try {
            handler(status, flags, image, pts, duration);
        } @catch (__unused NSException *e) {
            @synchronized (port) { port->fault = YES; }
        } @finally {
            @synchronized (port) { --port->running; }
        }
    }
}

static BOOL HD168Attach(HD168Port *port, VTDecompressionOutputHandler handler,
                       VTDecompressionOutputCallbackRecord *out) {
    if (!port || !handler || !out) return NO;
    @synchronized (port) {
        if (port->spent) return NO;
        port->receiver = [handler copy];
        if (!port->receiver) return NO;
        port->spent = YES;
        *out = (VTDecompressionOutputCallbackRecord){HD168Deliver, (__bridge void *)port};
        return YES;
    }
}

// Arm exactly once, immediately before the single submit. Callbacks during
// create or preflight cannot satisfy the per-frame check.
static BOOL HD168Arm(HD168Port *port) {
    if (!port) return NO;
    @synchronized (port) {
        if (!port->receiver || port->armed || port->fault || port->retired) return NO;
        port->armed = YES;
        return YES;
    }
}

// Close and snapshot the receipt first. Invalidate and release the session
// without either lock. Retire in the outermost finally, on every exit path.
// A false result vetoes publication. No wait, release of the last block or
// invocation of client code occurs while holding the port lock here.
static BOOL HD168Retire(HD168Port *port) {
    if (!port) return NO;
    __attribute__((objc_precise_lifetime)) VTDecompressionOutputHandler keep = nil;
    BOOL clean = NO;
    @synchronized (port) {
        if (!port->spent || port->retired) return NO;
        port->retired = YES;
        if (port->running) port->fault = YES;
        keep = port->receiver;
        port->receiver = nil;
        clean = keep && !port->fault && !port->running;
    }
    return clean;
}

// Final publication checkpoint. A stale arrival touches this permanent
// counter only. No observer can attest to events after its last snapshot.
static BOOL HD168Final(HD168Port *port, unsigned *detachedLate) {
    if (!port || !detachedLate) return NO;
    @synchronized (port) {
        *detachedLate = port->detachedLate;
        return port->retired && !port->receiver && !port->fault &&
               !port->running && !port->detachedLate;
    }
}
