#import "stream.h"
#import <Accelerate/Accelerate.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <mach/mach_time.h>

// Keep exactly one window image. A second capture requires a later compositor
// sample, even when the later sample only reports that the window is idle.
@interface DDFrames : NSObject <SCStreamOutput, SCStreamDelegate>
@property(nonatomic, strong) NSCondition *gate;
@property(nonatomic, strong) id pixel;
@property(nonatomic) uint64_t when;
@property(nonatomic) uint64_t serial;
@property(nonatomic) BOOL idle;
@property(nonatomic) BOOL failed;
@end

@implementation DDFrames
- (instancetype)init {
    if ((self = [super init]))
        _gate = [NSCondition new];
    return self;
}
- (void)stream:(SCStream *)stream didStopWithError:(NSError *)error {
    [_gate lock];
    _failed = YES;
    _pixel = nil;
    [_gate broadcast];
    [_gate unlock];
}
- (void)stream:(SCStream *)stream
    didOutputSampleBuffer:(CMSampleBufferRef)sample
                   ofType:(SCStreamOutputType)type {
    @autoreleasepool {
        if (type != SCStreamOutputTypeScreen || !CMSampleBufferIsValid(sample))
            return;
        NSArray *items = (__bridge NSArray *)CMSampleBufferGetSampleAttachmentsArray(sample, NO);
        NSDictionary *meta = items.firstObject;
        NSNumber *status = meta[SCStreamFrameInfoStatus];
        uint64_t stamp = [meta[SCStreamFrameInfoDisplayTime] unsignedLongLongValue];
        if (!stamp)
            stamp = mach_absolute_time();
        [_gate lock];
        if (status && status.intValue == SCFrameStatusIdle && _pixel) {
            _idle = YES;
        } else if (status &&
                   (status.intValue == SCFrameStatusComplete || status.intValue == SCFrameStatusStarted)) {
            _pixel = (__bridge id)CMSampleBufferGetImageBuffer(sample);
            _idle = NO;
        } else {
            _pixel = nil;
        }
        _when = stamp;
        _serial++;
        [_gate broadcast];
        [_gate unlock];
    }
}
@end

static SCStream *active;
static DDFrames *reader;
static SCStreamConfiguration *format;
static int kind;
static uint64_t used, committed;
void DDFence(void) { committed = mach_absolute_time(); }
int DDFrameKind(void) { return kind; }
void DDStopStream(void) {
    if (active)
        [active stopCaptureWithCompletionHandler:nil];
    active = nil;
    reader = nil;
    format = nil;
}

BOOL DDSample(SCContentFilter *filter, SCStreamConfiguration *config, void *out) {
    kind = 0;
    BOOL cold = !active || config != format;
    if (cold) {
        DDStopStream();
        format = config;
        used = 0;
        config.pixelFormat = kCVPixelFormatType_32BGRA;
        config.queueDepth = 3;
        config.minimumFrameInterval = CMTimeMake(1, 120);
        reader = [DDFrames new];
        active = [[SCStream alloc] initWithFilter:filter configuration:config delegate:reader];
        dispatch_queue_t q = dispatch_queue_create("local.deskdive.single-window", DISPATCH_QUEUE_SERIAL);
        if (![active addStreamOutput:reader type:SCStreamOutputTypeScreen sampleHandlerQueue:q error:nil]) {
            DDStopStream();
            return NO;
        }
        DDFrames *target = reader;
        SCStream *starting = active;
        [active startCaptureWithCompletionHandler:^(NSError *err) {
            if (err)
                [target stream:starting didStopWithError:err];
        }];
    }
    NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:cold ? .4 : .031];
    [reader.gate lock];
    uint64_t prior = used;
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    // A new sample from the rolling stream is valid for up to two refreshes.
    // Never reuse a sample or return one that predates the last native action.
    uint64_t age = 33333333ULL * tb.denom / tb.numer;
    uint64_t start = MAX(committed, mach_absolute_time() - age);
    while (!reader.failed && (!reader.pixel || reader.serial == prior || reader.when < start)) {
        if (![reader.gate waitUntilDate:limit])
            break;
    }
    BOOL valid = reader.pixel && !reader.failed && reader.serial > prior && reader.when >= start;
    __attribute__((objc_precise_lifetime)) id ref = valid ? reader.pixel : nil;
    used = reader.serial;
    BOOL idle = reader.idle, failed = reader.failed;
    [reader.gate unlock];
    if (!ref) {
        if (failed)
            DDStopStream();
        return NO;
    }
    CVPixelBufferRef pb = (__bridge CVPixelBufferRef)ref;
    if (CVPixelBufferGetWidth(pb) != config.width || CVPixelBufferGetHeight(pb) != config.height ||
        CVPixelBufferGetPixelFormatType(pb) != kCVPixelFormatType_32BGRA ||
        CVPixelBufferLockBaseAddress(pb, kCVPixelBufferLock_ReadOnly) != kCVReturnSuccess)
        return NO;
    vImage_Buffer src = {CVPixelBufferGetBaseAddress(pb), config.height, config.width,
                         CVPixelBufferGetBytesPerRow(pb)};
    vImage_Buffer dst = {out, config.height, config.width, config.width * 4};
    const uint8_t order[] = {2, 1, 0, 3};
    vImage_Error e = vImagePermuteChannels_ARGB8888(&src, &dst, order, kvImageNoFlags);
    CVPixelBufferUnlockBaseAddress(pb, kCVPixelBufferLock_ReadOnly);
    if (!e)
        kind = idle ? 2 : 1;
    return !e;
}
