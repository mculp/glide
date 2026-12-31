// Two separate processes exercise the actual event builder. The recipient
// deserializes the bytes but never dispatches the events or shows the panel.
#import "../native/mac.m"
#include <assert.h>

static const NSEventType types[] = {
    NSEventTypeLeftMouseDown, NSEventTypeLeftMouseUp, NSEventTypeRightMouseDown,
    NSEventTypeRightMouseUp, NSEventTypeLeftMouseDragged, NSEventTypeMouseMoved
};
static NSInteger count(int i) { return i < 2 ? 2 : i == 5 ? 0 : 1; }
static NSPoint local(int i) { return NSMakePoint(111 + i, 224 - i); }
static CGPoint screenPoint(CGRect r, int i) {
    return CGPointMake(CGRectGetMinX(r) + local(i).x, CGRectGetMaxY(r) - local(i).y);
}

static NSArray<NSData *> *events(CGRect r, CGWindowID number) {
    NSMutableArray *result = [NSMutableArray array];
    assert(!createWindowMouse(types[0], r, 0, CGPointZero, 1, 4));
    assert(!createWindowMouse(types[0], CGRectZero, number, CGPointZero, 1, 4));
    assert(!createWindowMouse(types[0], r, number, CGPointMake(CGRectGetMaxX(r)+8,CGRectGetMinY(r)), 1, 4));
    CGEventRef scroll = CGEventCreateScrollWheelEvent(NULL,kCGScrollEventUnitLine,1,2);
    assert(scroll && addressMouse(scroll,r,number,screenPoint(r,0)));
    assert(!addressMouse(scroll,r,number,CGPointMake(CGRectGetMinX(r)-10,CGRectGetMinY(r))));
    CFRelease(scroll);
    for (int i=0; i<6; ++i) {
        CGEventRef event = createWindowMouse(types[i], r, number, screenPoint(r,i),
                                             count(i), nextMouseSerial());
        assert(event != NULL);
        [result addObject:CFBridgingRelease(CGEventCreateData(NULL, event))];
        CFRelease(event);
    }
    return result;
}

static void verify(NSArray<NSData *> *data, CGRect r, CGWindowID number, NSPanel *window) {
    assert(data.count == 6);
    for (int i=0; i<6; ++i) {
        CGEventRef payload = CGEventCreateFromData(NULL, (__bridge CFDataRef)data[i]);
        assert(payload && CGPointEqualToPoint(CGEventGetLocation(payload),screenPoint(r,i)));
        GetLocalPoint getLocal = (GetLocalPoint)dlsym(RTLD_DEFAULT, "CGEventGetWindowLocation");
        assert(getLocal);
        CGPoint inWindow = getLocal(payload);
        assert(inWindow.x == local(i).x && inWindow.y == r.size.height - local(i).y);
        assert(CGEventGetIntegerValueField(payload,kCGMouseEventWindowUnderMousePointer)==number);
        assert(CGEventGetIntegerValueField(payload,kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent)==number);
        NSEvent *received = [NSEvent eventWithCGEvent:payload];
        assert(received.windowNumber == number && received.type == types[i]);
        assert(received.timestamp > 0);
        if (count(i) && i != 4)
            assert(received.clickCount == count(i));
        if (window) {
            assert(received.window == window);
            assert(NSEqualPoints(received.locationInWindow, local(i)));
        }
        CFRelease(payload);
    }
}

static void roundTrip(NSURL *program, NSPanel *window) {
    NSRect f = window.frame;
    CGFloat top = NSMaxY(NSScreen.screens.firstObject.frame);
    CGRect r = CGRectMake(f.origin.x, top - NSMaxY(f), f.size.width, f.size.height);
    assert(!window.visible && !window.keyWindow && window.windowNumber > 0);
    CGWindowID number = (CGWindowID)window.windowNumber;
    NSTask *sender = [NSTask new];
    NSPipe *pipe = [NSPipe pipe];
    sender.executableURL = program;
    sender.arguments = @[@"--encode", @(number).stringValue, NSStringFromRect(r)];
    sender.standardOutput = pipe;
    NSError *err = nil;
    BOOL launched = [sender launchAndReturnError:&err];
    assert(launched);
    NSData *data = [pipe.fileHandleForReading readDataToEndOfFile];
    [sender waitUntilExit];
    assert(sender.terminationStatus == 0 && data.length);
    NSArray *result = [NSPropertyListSerialization propertyListWithData:data options:0
                                                              format:NULL error:&err];
    verify(result,r,number,window);
    assert(!window.visible && !window.keyWindow);
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc == 4 && !strcmp(argv[1],"--encode")) {
            NSArray *result = events(NSRectFromString([NSString stringWithUTF8String:argv[3]]),
                                     (CGWindowID)atoi(argv[2]));
            NSData *data = [NSPropertyListSerialization dataWithPropertyList:result
                                    format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
            [NSFileHandle.fileHandleWithStandardOutput writeData:data];
            return 0;
        }
        CGRect displays[] = { CGRectMake(-832, 134, 800, 470), CGRectMake(97, -780, 950, 612) };
        for (int i=0; i<2; i++) {
            CGWindowID number = 842109 + i;
            verify(events(displays[i],number), displays[i],number,nil);
        }
        puts("Passed 12 serialized mouse events on offset displays, including both screen and window points. No events posted.");
        if (argc == 2 && !strcmp(argv[1],"--transport")) {
            [NSApplication sharedApplication];
            [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
            assert(NSApp.activationPolicy == NSApplicationActivationPolicyProhibited);
            NSURL *program = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[0]]];
            NSPanel *window = [[NSPanel alloc] initWithContentRect:NSMakeRect(156,320,442,370)
                                 styleMask:NSWindowStyleMaskBorderless|NSWindowStyleMaskNonactivatingPanel
                                 backing:NSBackingStoreBuffered defer:NO];
            window.ignoresMouseEvents = YES;
            roundTrip(program,window);
            [window setFrame:NSMakeRect(64,87,507,436) display:NO];
            roundTrip(program,window);
            puts("Passed 12 sender-to-receiver points across a window move. Panel never ordered in.");
        }
    }
}
