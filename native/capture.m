#import "capture.h"
#import "stream.h"
#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <math.h>
#include <pthread.h>

static _Thread_local const char *lastError;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static SCContentFilter *filter;
static SCStreamConfiguration *config;
static int owner;
static CGWindowID window;
static CGRect geometry;

const char *DDGrabError(void) { return lastError ? lastError : ""; }

static void reset(void) {
    DDStopStream();
    filter = nil;
    config = nil;
    owner = 0;
    window = kCGNullWindowID;
    geometry = CGRectZero;
}

void DDGrabClear(void) {
    @autoreleasepool {
        pthread_mutex_lock(&gate);
        reset();
        pthread_mutex_unlock(&gate);
    }
}

static int fail(int code, const char *message) {
    lastError = message;
    return code;
}

// Accommodate fractional AX points at a high-DPI pixel boundary.
static bool sameFrame(CGRect a, CGRect b) {
    return fabs(a.origin.x - b.origin.x) <= .51 && fabs(a.origin.y - b.origin.y) <= .51 &&
           fabs(a.size.width - b.size.width) <= .51 && fabs(a.size.height - b.size.height) <= .51;
}

// Only ask WindowServer about the requested window. It works on secondary
// displays, including displays with negative global coordinates.
static bool current(int pid, CGWindowID wid, CGRect expected) {
    NSArray *rows = CFBridgingRelease(CGWindowListCopyWindowInfo(kCGWindowListOptionIncludingWindow, wid));
    if (rows.count != 1)
        return false;
    NSDictionary *row = rows.firstObject;
    CGRect rect;
    NSDictionary *bounds = row[(__bridge NSString *)kCGWindowBounds];
    return [row[(__bridge NSString *)kCGWindowNumber] unsignedIntValue] == wid &&
           [row[(__bridge NSString *)kCGWindowOwnerPID] intValue] == pid &&
           [row[(__bridge NSString *)kCGWindowIsOnscreen] boolValue] &&
           [row[(__bridge NSString *)kCGWindowAlpha] doubleValue] > 0 && bounds &&
           CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)bounds, &rect) &&
           sameFrame(rect, expected);
}

static int prepare(int pid, CGWindowID wid, CGRect expected, size_t width, size_t height) {
    if (!filter || owner != pid || window != wid || !CGRectEqualToRect(geometry, expected)) {
        reset();
        dispatch_semaphore_t ready = dispatch_semaphore_create(0);
        __block SCWindow *selected = nil;
        [SCShareableContent
            getShareableContentExcludingDesktopWindows:YES
                                   onScreenWindowsOnly:YES
                                     completionHandler:^(SCShareableContent *content, NSError *error) {
                                         if (!error) {
                                             for (SCWindow *candidate in content.windows) {
                                                 if (candidate.windowID == wid &&
                                                     candidate.owningApplication.processID == pid &&
                                                     candidate.isOnScreen &&
                                                     sameFrame(candidate.frame, expected)) {
                                                     selected = candidate;
                                                     break;
                                                 }
                                             }
                                         }
                                         dispatch_semaphore_signal(ready);
                                     }];
        if (dispatch_semaphore_wait(ready, dispatch_time(DISPATCH_TIME_NOW, 1000 * NSEC_PER_MSEC)))
            return fail(4, "Window discovery timed out");
        if (!selected || !current(pid, wid, expected))
            return fail(5, "Requested window is unavailable, unshareable or changed");
        filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:selected];
        if (!filter)
            return fail(6, "Could not create a single-window filter");
        owner = pid;
        window = wid;
        geometry = expected;
    }
    if (!config || config.width != width || config.height != height) {
        SCStreamConfiguration *c = [SCStreamConfiguration new];
        if (!c)
            return fail(7, "Could not create the capture configuration");
        c.width = width;
        c.height = height;
        c.showsCursor = NO;
        c.capturesAudio = NO;
        c.includeChildWindows = NO;
        c.ignoreShadowsSingleWindow = YES;
        c.ignoreGlobalClipSingleWindow = YES;
        c.shouldBeOpaque = YES;
        // The entire AX rectangle maps to the output, without letterboxing.
        c.scalesToFit = YES;
        c.preservesAspectRatio = NO;
        c.colorSpaceName = kCGColorSpaceSRGB;
        config = c;
    }
    return 0;
}

static int capture(int pid, CGWindowID wid, CGRect expected, size_t width, size_t height, void *rgba) {
    if (!CGPreflightScreenCaptureAccess())
        return fail(2, "Screen recording authorization unavailable");
    if (!current(pid, wid, expected))
        return fail(3, "Window identity, visibility or bounds changed");
    int status = prepare(pid, wid, expected, width, height);
    if (status)
        return status;

    if (DDSample(filter, config, rgba)) {
        if (!CGPreflightScreenCaptureAccess() || !current(pid, wid, expected))
            return fail(11, "Window or authorization changed during capture");
        return 0;
    }
    // When the stream is late, request a new still instead of using old pixels.
    // The asynchronous callback owns its result via ARC. A late callback has
    // no access to the caller's memory or to the shared filter cache.
    __block id retainedImage = nil;
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    [SCScreenshotManager captureImageWithFilter:filter
                                  configuration:config
                              completionHandler:^(CGImageRef image, NSError *error) {
                                  if (!error && image)
                                      retainedImage = (__bridge id)image;
                                  dispatch_semaphore_signal(done);
                              }];
    if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, 500 * NSEC_PER_MSEC)))
        return fail(8, "Window capture timed out");
    __attribute__((objc_precise_lifetime)) id strongImage = retainedImage;
    CGImageRef image = (__bridge CGImageRef)strongImage;
    if (!image)
        return fail(9, "ScreenCaptureKit returned no window image");
    if (CGImageGetWidth(image) != width || CGImageGetHeight(image) != height)
        return fail(10, "Unexpected window capture pixel dimensions");
    if (!CGPreflightScreenCaptureAccess() || !current(pid, wid, expected))
        return fail(11, "Window or authorization changed during capture");
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    if (!rgb)
        return fail(12, "No sRGB color space");
    CGContextRef ctx = CGBitmapContextCreate(rgba, width, height, 8, width * 4, rgb,
                                             kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(rgb);
    if (!ctx)
        return fail(13, "Could not create the RGBA output buffer");
    CGContextSetBlendMode(ctx, kCGBlendModeCopy);
    CGContextDrawImage(ctx, CGRectMake(0, 0, width, height), image);
    CGContextRelease(ctx);
    return 0;
}

int DDGrab(int pid, unsigned int windowID, double x, double y, double w, double h, int outW, int outH,
           void *rgba) {
    lastError = NULL;
    if (pid <= 0 || windowID == kCGNullWindowID || !isfinite(x) || !isfinite(y) || !isfinite(w) ||
        !isfinite(h) || w <= 0 || h <= 0 || !rgba || outW < 1 || outH < 1 || outW > 16384 || outH > 16384 ||
        (size_t)outW * outH > 16777216)
        return fail(1, "Invalid capture arguments or output size");
    if (pthread_mutex_trylock(&gate) != 0)
        return fail(14, "A capture is already running");
    int result;
    @autoreleasepool {
        @try {
            result = capture(pid, windowID, CGRectMake(x, y, w, h), outW, outH, rgba);
        } @catch (NSException *exception) {
            result = fail(15, "Window capture rejected by macOS");
        } @finally {
            if (lastError)
                reset();
            pthread_mutex_unlock(&gate);
        }
    }
    return result;
}
