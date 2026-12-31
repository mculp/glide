// Glide local driver. Synchronous on one worker thread. macOS global coordinates in points.
#import "capture.h"
#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <Carbon/Carbon.h>
#import <dlfcn.h>
#import <libproc.h>
#import <mach/mach_time.h>
#import <stdatomic.h>
#import <sys/resource.h>
extern void DDFence(void);

// The control thread can interrupt a native operation between events, even when the
// worker is inside a call. Finish any paired key-up or mouse-up already owed.
static atomic_bool interrupted;
void glideInterrupt(bool stop) { atomic_store(&interrupted, stop); }
static bool held(void) { return atomic_load(&interrupted); }

static NSMutableDictionary<NSNumber *, id> *tokens;
static NSMutableDictionary<NSNumber *, id> *windows;
static NSMutableDictionary<NSNumber *, id> *apps;
static unsigned counter;
static id err(NSString *s) { return @{@"error" : s}; }
static AXUIElementRef ax(id e) { return (__bridge AXUIElementRef)e; }
static BOOL element(id e) { return e && CFGetTypeID((__bridge CFTypeRef)e) == AXUIElementGetTypeID(); }
static pid_t owner(id e) {
    pid_t pid = 0;
    if (element(e))
        AXUIElementGetPid(ax(e), &pid);
    return pid;
}
static id attr(id e, NSString *k) {
    if (!element(e))
        return nil;
    CFTypeRef r = NULL;
    AXUIElementCopyAttributeValue(ax(e), (__bridge CFStringRef)k, &r);
    return CFBridgingRelease(r);
}
static BOOL set(id e, NSString *k, id value) {
    if (held() || !element(e) || !value)
        return NO;
    return AXUIElementSetAttributeValue(ax(e), (__bridge CFStringRef)k, (__bridge CFTypeRef)value) ==
           kAXErrorSuccess;
}
static BOOL action(id e, NSString *k) {
    return !held() && element(e) &&
           AXUIElementPerformAction(ax(e), (__bridge CFStringRef)k) == kAXErrorSuccess;
}
static NSArray *many(id e, NSArray *k) {
    if (!element(e))
        return nil;
    CFArrayRef r = NULL;
    AXUIElementCopyMultipleAttributeValues(ax(e), (__bridge CFArrayRef)k, 0, &r);
    NSArray *a = CFBridgingRelease(r);
    return a.count == k.count ? a : nil;
}
static NSString *str(id s) {
    if ([s isKindOfClass:NSString.class])
        return s;
    if ([s isKindOfClass:NSNumber.class])
        return [s stringValue];
    if ([s isKindOfClass:NSURL.class])
        return [s absoluteString];
    return @"";
}
static NSString *clip(id s, NSUInteger n) {
    NSString *v = str(s);
    return v.length > n
               ? [v substringWithRange:[v rangeOfComposedCharacterSequencesForRange:NSMakeRange(0, n)]]
               : v;
}
static BOOL yes(id s) { return [s isKindOfClass:NSNumber.class] && [s boolValue]; }
static BOOL same(id a, id b) {
    return element(a) && element(b) && CFEqual((__bridge CFTypeRef)a, (__bridge CFTypeRef)b);
}
static id appref(pid_t pid) {
    if (pid <= 0)
        return nil;
    if (!apps[@(pid)]) {
        id e = CFBridgingRelease(AXUIElementCreateApplication(pid));
        AXUIElementSetMessagingTimeout(ax(e), 0.32);
        apps[@(pid)] = e;
    }
    return apps[@(pid)];
}
static id frontWindow(id app) { return attr(app, @"AXFocusedWindow") ?: attr(app, @"AXMainWindow"); }
static BOOL current(pid_t pid) {
    id w = CFBridgingRelease(AXUIElementCreateSystemWide());
    return pid > 0 && owner(attr(w, @"AXFocusedApplication")) == pid;
}
static NSArray *arr(id v) { return [v isKindOfClass:NSArray.class] ? v : @[]; }
static CGRect rect(id p, id s) {
    CGRect r = CGRectZero;
    if (p && s && CFGetTypeID((__bridge CFTypeRef)p) == AXValueGetTypeID() &&
        CFGetTypeID((__bridge CFTypeRef)s) == AXValueGetTypeID()) {
        AXValueGetValue((__bridge AXValueRef)p, kAXValueCGPointType, &r.origin);
        AXValueGetValue((__bridge AXValueRef)s, kAXValueCGSizeType, &r.size);
    }
    return r;
}
static CGRect bounds(id e) {
    NSArray *a = many(e, @[ @"AXPosition", @"AXSize" ]);
    return rect(a[0], a[1]);
}
static NSArray *box(CGRect r) {
    return @[ @(r.origin.x), @(r.origin.y), @(r.size.width), @(r.size.height) ];
}
static NSNumber *hold(id w) {
    if (!element(w))
        return @0;
    for (NSNumber *i in windows)
        if (same(w, windows[i]))
            return i;
    NSNumber *i = @(++counter);
    windows[i] = w;
    return i;
}
static NSDictionary *appInfo(NSRunningApplication *a) {
    return @{
        @"pid" : @(a.processIdentifier),
        @"name" : a.localizedName ?: @"",
        @"bundle" : a.bundleIdentifier ?: @"",
        @"active" : @(a.active),
        @"hidden" : @(a.hidden)
    };
}
static id windowsFor(id a) {
    NSMutableArray *r = [NSMutableArray array];
    id fw = frontWindow(a);
    for (id w in arr(attr(a, @"AXWindows"))) {
        NSArray *v = many(w, @[
            @"AXTitle", @"AXDocument", @"AXMinimized", @"AXEdited", @"AXSubrole", @"AXSheets",
            @"AXPosition", @"AXSize"
        ]);
        if (!v)
            continue;
        [r addObject:@{
            @"win" : hold(w),
            @"title" : clip(v[0], 512),
            @"doc" : str(v[1]),
            @"minimized" : @(yes(v[2])),
            @"edited" : @(yes(v[3])),
            @"editKnown" : @([v[3] isKindOfClass:NSNumber.class]),
            @"sub" : str(v[4]),
            @"sheets" : @(arr(v[5]).count),
            @"box" : box(rect(v[6], v[7])),
            @"focused" : @(same(w, fw))
        }];
    }
    return r;
}
static BOOL secure(id e) {
    return IsSecureEventInputEnabled() || [str(attr(e, @"AXSubrole")) containsString:@"Secure"] ||
           yes(attr(e, @"AXProtectedContent"));
}
static NSNumber *pin(id e, id w, NSString *role, NSString *label) {
    NSNumber *n = @(++counter);
    tokens[n] = @[ e, w, role, label ];
    return n;
}
static NSString *labelFor(NSArray *a) {
    for (NSNumber *j in @[ @1, @2, @10, @9 ]) {
        NSString *s = clip(a[j.intValue], 256);
        if (s.length)
            return s;
    }
    return @"";
}
static NSArray *keys(void) {
    static NSArray *k;
    if (!k)
        k = @[
            @"AXRole", @"AXTitle", @"AXDescription", @"AXValue", @"AXSubrole", @"AXPosition", @"AXSize",
            @"AXChildren", @"AXEnabled", @"AXHelp", @"AXPlaceholderValue", @"AXFocused", @"AXURL",
            @"AXSelected", @"AXIdentifier", @"AXProtectedContent", @"AXRoleDescription", @"AXExpanded"
        ];
    return k;
}
static void visit(id e, id w, NSMutableArray *rows, int depth, int *left, NSUInteger limit, BOOL readText,
                  NSNumber *parent, NSString *query, BOOL *found) {
    if (held() || *found || depth > 48 || --*left < 0)
        return;
    NSArray *v = many(e, keys());
    if (!v)
        return;
    NSString *role = str(v[0]), *sub = str(v[4]);
    if (yes(v[15]) || [sub containsString:@"Secure"] || [role isEqual:@"AXMenuBar"])
        return;
    NSString *name = labelFor(v);
    BOOL text = [role isEqual:@"AXStaticText"] || [role isEqual:@"AXHeading"] || [role isEqual:@"AXLink"];
    BOOL field =
        [role isEqual:@"AXTextField"] || [role isEqual:@"AXTextArea"] || [role isEqual:@"AXComboBox"];
    BOOL structural = ([@[
        @"AXWindow", @"AXGroup", @"AXSplitGroup", @"AXScrollArea", @"AXList", @"AXRow", @"AXCell",
        @"AXToolbar", @"AXWebArea", @"AXTable", @"AXOutline", @"AXUnknown", @"AXLayoutArea"
    ] containsObject:role]);
    NSString *value = (field && !readText) ? @"" : clip(v[3], limit);
    BOOL emit = role.length &&
                ((!structural && !text) || name.length || text || str(v[12]).length || yes(v[11])) &&
                ![role isEqual:@"AXScrollBar"];
    if (emit && query.length) {
        emit = [name caseInsensitiveCompare:query] == NSOrderedSame ||
               [value caseInsensitiveCompare:query] == NSOrderedSame;
        if (emit)
            *found = YES;
    }
    if (emit) {
        NSNumber *n = pin(e, w, role, name);
        NSMutableDictionary *d = [@{
            @"id" : n,
            @"role" : role,
            @"name" : name,
            @"box" : box(rect(v[5], v[6])),
            @"parent" : parent
        } mutableCopy];
        if (value.length && ![name isEqual:value])
            d[@"value"] = value;
        if (str(v[12]).length)
            d[@"url"] = clip(v[12], 2048);
        if (sub.length)
            d[@"sub"] = sub;
        if (yes(v[11]))
            d[@"focus"] = @YES;
        if (yes(v[13]))
            d[@"selected"] = @YES;
        if ([v[17] isKindOfClass:NSNumber.class])
            d[@"expanded"] = @(yes(v[17]));
        if ([v[8] isKindOfClass:NSNumber.class] && !yes(v[8]))
            d[@"disabled"] = @YES;
        if (str(v[16]).length && (field || [role isEqual:@"AXGroup"]))
            d[@"kind"] = clip(v[16], 55);
        if (str(v[14]).length)
            d[@"identifier"] = clip(v[14], 90);
        [rows addObject:d];
        parent = n;
    }
    if (field || [role isEqual:@"AXScrollBar"])
        return;
    for (id item in arr(v[7])) {
        if (*left <= 0 || *found)
            break;
        visit(item, w, rows, depth + 1, left, limit, readText, parent, query, found);
    }
}
static id scan(id w, NSDictionary *q) {
    [tokens removeAllObjects];
    NSArray *sheets = arr(attr(w, @"AXSheets"));
    id root = sheets.firstObject ?: w;

    NSMutableArray *rows = [NSMutableArray array];
    int remaining = MIN(6000, MAX(1, [q[@"limit"] intValue]));
    BOOL found = NO;
    visit(root, w, rows, 0, &remaining, MAX(40, [q[@"chars"] intValue]), yes(q[@"text"]), @0, q[@"find"],
          &found);
    return @{
        @"win" : hold(w),
        @"box" : box(bounds(w)),
        @"title" : str(attr(w, @"AXTitle")),
        @"sheet" : @(sheets.count > 0),
        @"rows" : rows,
        @"truncated" : @(remaining <= 0)
    };
}
static id sample(void) {
    mach_timebase_info_data_t clock;
    mach_timebase_info(&clock);
    int n = proc_listpids(PROC_ALL_PIDS, 0, NULL, 0);
    if (n <= 0)
        return err(@"Cannot enumerate processes");
    size_t bytes = n + 4096;
    NSMutableData *d = [NSMutableData dataWithLength:bytes];
    pid_t *p = d.mutableBytes;
    int count = proc_listpids(PROC_ALL_PIDS, 0, p, (int)bytes) / sizeof(pid_t);
    NSMutableArray *rows = [NSMutableArray array];
    for (int i = 0; i < count; i++) {
        struct proc_bsdinfo bi = {0};
        struct rusage_info_v4 ru = {0};
        if (p[i] <= 0 || proc_pidinfo(p[i], PROC_PIDTBSDINFO, 0, &bi, sizeof bi) != (int)sizeof bi)
            continue;
        char name[1024] = {0};
        proc_name(p[i], name, sizeof name);
        NSString *s = [NSString stringWithUTF8String:name];
        if (!s.length)
            continue;
        uint64_t mem = 0, ns = 0;
        BOOL physical = proc_pid_rusage(p[i], RUSAGE_INFO_V4, (rusage_info_t *)&ru) == 0;
        if (physical) {
            mem = ru.ri_phys_footprint;
            ns = ru.ri_user_time + ru.ri_system_time;
        } else {
            struct proc_taskinfo ti = {0};
            if (proc_pidinfo(p[i], PROC_PIDTASKINFO, 0, &ti, sizeof ti) != (int)sizeof ti)
                continue;
            mem = ti.pti_resident_size;
            ns = ti.pti_total_user + ti.pti_total_system;
        }
        ns = (uint64_t)(((__uint128_t)ns * clock.numer) / clock.denom);
        [rows addObject:@[ @(p[i]), @(bi.pbi_ppid), s, @(mem), @(ns), @(physical), @(bi.pbi_start_tvsec) ]];
    }
    return @{@"rows" : rows, @"time" : @(NSProcessInfo.processInfo.systemUptime)};
}
static id success(BOOL ok) {
    return ok ? @{@"ok" : @YES} : err(@"The control refused the action");
}
static BOOL focusedWindowMatches(pid_t pid, id w) {
    if (!current(pid))
        return NO;
    return !w || same(w, frontWindow(appref(pid)));
}
static BOOL post(pid_t pid, CGKeyCode code, CGEventFlags mods, NSString *literal) {
    if (held())
        return NO;
    CGEventRef down = CGEventCreateKeyboardEvent(NULL, code, true),
               up = CGEventCreateKeyboardEvent(NULL, code, false);
    if (!down || !up) {
        if (down)
            CFRelease(down);
        if (up)
            CFRelease(up);
        return NO;
    }
    for (int n = 0; n <= 1; n++) {
        CGEventRef e = n ? up : down;
        CGEventSetFlags(e, mods);
        if (literal) {
            UniChar units[32];
            if (literal.length > 32) {
                CFRelease(down);
                CFRelease(up);
                return NO;
            }
            [literal getCharacters:units range:NSMakeRange(0, literal.length)];
            CGEventKeyboardSetUnicodeString(e, literal.length, units);
        }
        CGEventPostToPid(pid, e);
        CFRelease(e);
    }
    return YES;
}
// Acknowledgement from AX is not proof that an app's data model accepted an edit.
// Paste goes through the editor's event handling. Clipboard data stays in this process.
static NSArray *snapshotPasteboard(NSPasteboard *pb) {
    NSUInteger size = 0;
    NSMutableArray *out = [NSMutableArray array];
    NSArray *items = pb.pasteboardItems;
    if (!items)
        return nil;
    for (NSPasteboardItem *item in items) {
        if (item.types.count > 45)
            return nil;
        NSPasteboardItem *saved = [NSPasteboardItem new];
        for (NSString *kind in item.types) {
            NSString *k = kind.lowercaseString;
            if ([k containsString:@"concealed"] || [k containsString:@"transient"] ||
                [k containsString:@"promised"] || [k containsString:@"password"])
                return nil;
            NSData *b = [item dataForType:kind];
            if (!b || b.length > 8 * 1024 * 1024 || size + b.length > 12 * 1024 * 1024)
                return nil;
            if (![saved setData:b forType:kind])
                return nil;
            size += b.length;
        }
        [out addObject:saved];
    }
    return out;
}
static BOOL atFocus(pid_t pid, id w, id focus) {
    return focusedWindowMatches(pid, w) && same(focus, attr(appref(pid), @"AXFocusedUIElement")) &&
           !secure(focus);
}
static BOOL editable(id focus) {
    NSString *role = str(attr(focus, @"AXRole"));
    return [@[ @"AXTextField", @"AXTextArea", @"AXComboBox" ] containsObject:role] ||
           yes(attr(focus, @"AXEditable")) || yes(attr(focus, @"AXIsEditable"));
}
// Each focus change gets a new handle. Never use a stale caret after waiting on a model.
static id lastFocus;
static unsigned focusTag;
static unsigned identify(id f) {
    if (!f) {
        lastFocus = nil;
        return 0;
    }
    if (!same(f, lastFocus)) {
        lastFocus = f;
        focusTag = ++counter;
    }
    return focusTag;
}
static id focusDescription(id f, int chars) {
    if (!f || secure(f))
        return err(@"No readable focus");
    NSArray *k = @[
        @"AXRole", @"AXTitle", @"AXDescription", @"AXValue", @"AXSubrole", @"AXPosition", @"AXSize",
        @"AXSelectedTextRange", @"AXPlaceholderValue", @"AXRoleDescription", @"AXIdentifier", @"AXParent"
    ];
    NSArray *v = many(f, k);
    if (!v || [str(v[4]) containsString:@"Secure"])
        return err(@"No readable focus");
    NSString *value = str(v[3]);
    NSString *name = clip(v[1], 120);
    if (!name.length)
        name = clip(v[2], 120);
    if (!name.length)
        name = clip(v[8], 120);
    NSMutableDictionary *d = [@{
        @"role" : str(v[0]),
        @"name" : name,
        @"value" : clip(value, chars),
        @"length" : @(value.length),
        @"sub" : str(v[4]),
        @"box" : box(rect(v[5], v[6])),
        @"kind" : clip(v[9], 65),
        @"tag" : @(identify(f)),
        @"editable" : @(editable(f))
    } mutableCopy];
    if (CFGetTypeID((__bridge CFTypeRef)v[7]) == AXValueGetTypeID()) {
        CFRange r;
        if (AXValueGetValue((__bridge AXValueRef)v[7], kAXValueCFRangeType, &r) && r.location >= 0 &&
            r.length >= 0 && r.location + r.length <= (CFIndex)value.length)
            d[@"selection"] = @[ @(r.location), @(r.length) ];
    }
    NSMutableArray *context = [NSMutableArray array];
    id parent = v[11];
    for (int i = 0; i < 7 && element(parent) && context.count < 3; i++) {
        NSArray *p = many(
            parent,
            @[ @"AXParent", @"AXRole", @"AXTitle", @"AXDescription", @"AXSubrole", @"AXRoleDescription" ]);
        NSString *role = str(p[1]), *sub = str(p[4]), *description = clip(p[5], 48);
        if (!role.length || [role isEqual:@"AXApplication"] || [role isEqual:@"AXWindow"])
            break;
        NSString *caption = clip(p[2], 65);
        if (!caption.length)
            caption = clip(p[3], 65);
        NSString *category = sub.length ? sub : role;
        if ([category hasPrefix:@"AX"])
            category = [category substringFromIndex:2];
        if (caption.length || ![@[ @"Group", @"ScrollArea", @"SplitGroup", @"LayoutArea",
                                   @"Unknown" ] containsObject:category] ||
            (description.length && ![description isEqual:@"group"])) {
            if (description.length && ![description.lowercaseString isEqual:category.lowercaseString])
                category = [category stringByAppendingFormat:@" (%@)", description];
            [context
                addObject:caption.length ? [category stringByAppendingFormat:@" %@", caption] : category];
        }
        parent = p[0];
    }
    d[@"containers"] = context;
    return d;
}

static id deliverPaste(pid_t pid, id w, id focus, NSString *s) {
    NSPasteboard *pb = NSPasteboard.generalPasteboard;
    NSInteger initial = pb.changeCount;
    NSArray *old = snapshotPasteboard(pb);
    if (!old || pb.changeCount != initial)
        return nil;
    if (held() || !atFocus(pid, w, focus))
        return err(@"Focus changed before paste");
    NSPasteboardItem *text = [NSPasteboardItem new];
    [text setString:s forType:NSPasteboardTypeString];
    [text setData:[NSData data] forType:@"org.nspasteboard.TransientType"];
    NSInteger token = [pb clearContents];
    @try {
        if (![pb writeObjects:@[ text ]])
            return err(@"Could not stage text");
        token = pb.changeCount;
        if (!atFocus(pid, w, focus) || ![[pb stringForType:NSPasteboardTypeString] isEqual:s])
            return err(@"Paste target or clipboard changed");
        if (!post(pid, kVK_ANSI_V, kCGEventFlagMaskCommand, nil))
            return err(@"Could not post paste");
        // Let the foreground event loop consume the paste. Never overwrite a concurrent copy.
        usleep(105000);
    } @finally {
        if (pb.changeCount == token) {
            [pb clearContents];
            if (old.count)
                [pb writeObjects:old];
        }
    }
    return @{@"ok" : @YES, @"via" : @"paste"};
}
static id writeText(pid_t pid, id w, id focus, NSString *s, BOOL useKeys) {
    if (!focus || secure(focus) || owner(focus) != pid)
        return err(@"No editable target");
    if (!editable(focus))
        return err(@"Focus is not editable");
    if (!s.length)
        return err(@"Empty input");
    if (!useKeys) {
        id dispatched = deliverPaste(pid, w, focus, s);
        if (dispatched)
            return dispatched;
    }
    for (NSUInteger i = 0; i < s.length;) {
        if (!atFocus(pid, w, focus))
            return err(@"Typing interrupted by focus change");
        NSRange r = [s rangeOfComposedCharacterSequencesForRange:NSMakeRange(i, MIN(10, s.length - i))];
        if (!post(pid, 0, 0, [s substringWithRange:r]))
            return err(@"Could not enter text");
        i = NSMaxRange(r);
        usleep(5000);
    }
    return @{@"ok" : @YES, @"via" : @"keystrokes"};
}
static CGWindowID visibleNumber(pid_t pid, CGRect r);

// A process-directed event carries two independent positions. Quartz uses
// top-left coordinates for both, but NSEvent takes a bottom-left local point.
// These two CoreGraphics symbols are exported on this Mac but undocumented.
// Without a verified local position, never try a global mouse fallback.
typedef void (*SetLocalPoint)(CGEventRef, CGPoint);
typedef CGPoint (*GetLocalPoint)(CGEventRef);

static BOOL addressMouse(CGEventRef event, CGRect bounds, CGWindowID number, CGPoint global) {
    static SetLocalPoint setLocal;
    static GetLocalPoint getLocal;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        setLocal = (SetLocalPoint)dlsym(RTLD_DEFAULT, "CGEventSetWindowLocation");
        getLocal = (GetLocalPoint)dlsym(RTLD_DEFAULT, "CGEventGetWindowLocation");
    });
    if (!event || !setLocal || !getLocal || !number || !CGRectContainsPoint(bounds,global))
        return NO;
    CGPoint local = CGPointMake(global.x - CGRectGetMinX(bounds), global.y - CGRectGetMinY(bounds));
    CGEventSetLocation(event, global);
    CGEventSetIntegerValueField(event, kCGMouseEventWindowUnderMousePointer,number);
    CGEventSetIntegerValueField(event, kCGMouseEventWindowUnderMousePointerThatCanHandleThisEvent,number);
    setLocal(event,local);
    CGPoint at = getLocal(event), screen = CGEventGetLocation(event);
    return hypot(at.x-local.x,at.y-local.y) < 0.25 && hypot(screen.x-global.x,screen.y-global.y) < 0.25;
}

// AppKit expects a window number and a bottom-left location in that window.
// A process-directed CGEvent created from a global point alone can be ignored
// by the receiving window even when the accessibility hit-test succeeded.
static CGEventRef createWindowMouse(NSEventType type, CGRect bounds, CGWindowID number,
                                    CGPoint global, NSInteger count, NSInteger serial) CF_RETURNS_RETAINED {
    if (!number || CGRectIsEmpty(bounds))
        return NULL;
    NSPoint at = NSMakePoint(global.x - CGRectGetMinX(bounds), CGRectGetMaxY(bounds) - global.y);
    BOOL down = type == NSEventTypeLeftMouseDown || type == NSEventTypeRightMouseDown ||
                type == NSEventTypeLeftMouseDragged;
    NSEvent *mouse = [NSEvent mouseEventWithType:type
                              location:at
                         modifierFlags:0
                             timestamp:NSProcessInfo.processInfo.systemUptime
                          windowNumber:number
                               context:nil
                           eventNumber:serial
                            clickCount:count
                              pressure:down ? 1 : 0];
    // AppKit cannot look up another process's window origin. Set the screen
    // location on the exact payload we deliver. Asking NSEvent for its CGEvent
    // again can reconstruct the original, unconverted point.
    CGEventRef raw = mouse.CGEvent;
    CGEventRef payload = raw ? CGEventCreateCopy(raw) : NULL;
    if (payload && !addressMouse(payload,bounds,number,global)) {
        CFRelease(payload);
        return NULL;
    }
    return payload;
}

static NSInteger nextMouseSerial(void) {
    static NSInteger serial;
    serial = serial % 32760 + 1;
    return serial;
}

static BOOL postMouse(pid_t pid, CGEventRef event CF_CONSUMED) {
    if (!event)
        return NO;
    CGEventPostToPid(pid, event);
    CFRelease(event);
    return YES;
}

static BOOL sendPair(pid_t pid, CGRect bounds, CGWindowID number, CGPoint point,
                     NSInteger count, BOOL right) {
    NSInteger serial = nextMouseSerial();
    CGEventRef down = createWindowMouse(right ? NSEventTypeRightMouseDown : NSEventTypeLeftMouseDown,
                                        bounds, number, point, count, serial);
    CGEventRef up = createWindowMouse(right ? NSEventTypeRightMouseUp : NSEventTypeLeftMouseUp,
                                      bounds, number, point, count, serial);
    if (!down || !up || held()) {
        if (down) CFRelease(down);
        if (up) CFRelease(up);
        return NO;
    }
    postMouse(pid, down);
    usleep(10000);
    // Always finish a mouse-down at the original destination, even on pause.
    return postMouse(pid, up);
}

static BOOL containsHit(id control, id target, pid_t pid) {
    // A text or icon child can be hit inside a button. An overlapping control
    // or a nested button is a different destination and needs a fresh decision.
    for (int depth = 0; depth < 6 && element(target) && owner(target) == pid; depth++) {
        if (same(control, target))
            return YES;
        NSString *role = str(attr(target, @"AXRole"));
        if (![@[@"AXStaticText", @"AXImage", @"AXGroup", @"AXHeading", @"AXUnknown"] containsObject:role])
            return NO;
        target = attr(target, @"AXParent");
    }
    return NO;
}
static id pointPress(pid_t pid, id w, CGPoint p, BOOL doubleClick, id expected) {
    CGRect r = bounds(w);
    if (!CGRectContainsPoint(r, p) || !focusedWindowMatches(pid, w))
        return err(@"Changed window");
    AXUIElementRef system = AXUIElementCreateSystemWide(), hit = NULL;
    AXUIElementCopyElementAtPosition(system, p.x, p.y, &hit);
    CFRelease(system);
    id target = CFBridgingRelease(hit);
    if (!element(target) || owner(target) != pid || secure(target))
        return err(@"Point hits another app or a secure control");
    if (expected && !containsHit(expected, target, pid))
        return err(@"Point hits a different control. Recheck the window.");
    id hitWindow = attr(target, @"AXWindow");
    if (hitWindow && !same(w, hitWindow) && ![arr(attr(w, @"AXSheets")) containsObject:hitWindow])
        return err(@"Point hits another window");
    // A coordinate click must be a different input path from AXPress.
    // Some custom controls acknowledge AXPress but change only on real mouse events.
    id enabled = attr(target, @"AXEnabled");
    if ([enabled isKindOfClass:NSNumber.class] && !yes(enabled))
        return err(@"Control disabled");
    CGWindowID number = visibleNumber(pid, r);
    if (!number || !CGPreflightPostEventAccess())
        return err(@"Point no longer available");
    for (int n = 1; n <= (doubleClick ? 2 : 1); n++) {
        if (held() || !focusedWindowMatches(pid,w) || !CGRectEqualToRect(r,bounds(w)))
            return err(@"Input interrupted or target window changed");
        if (!sendPair(pid, r, number, p, n, NO))
            return err(@"Window click unavailable");
        if (n == 1 && doubleClick)
            usleep(30000);
    }
    return @{@"ok" : @YES, @"via" : @"WindowClick"};
}
// A short-lived AX handle expires on clear. Only the WindowServer number
// survives a pause, and it never authorizes an action or restores a window.
static CGWindowID visibleNumber(pid_t pid, CGRect r) {
    if (pid <= 0 || CGRectIsEmpty(r))
        return 0;
    NSArray *cg = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
    CGWindowID selected = 0;
    for (NSDictionary *d in cg) {
        if ([d[@"kCGWindowOwnerPID"] intValue] != pid || [d[@"kCGWindowLayer"] intValue] != 0)
            continue;
        CGRect b;
        if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)d[@"kCGWindowBounds"], &b))
            continue;
        if (!CGRectContainsRect(CGRectInset(r, -1, -1), b) ||
            !CGRectContainsRect(CGRectInset(b, -1, -1), r))
            continue;
        if (selected)
            return 0;
        selected = [d[@"kCGWindowNumber"] unsignedIntValue];
    }
    return selected;
}
static id picture(pid_t pid, id w, int edge) {
    CGRect r = bounds(w);
    CGWindowID selected = visibleNumber(pid, r);
    if (!selected)
        return err(@"No unique visible window with those bounds");
    CGFloat scale = MIN(2.0, MAX(128, MIN(2048, edge)) / MAX(r.size.width, r.size.height));
    int width = MAX(1, lround(scale * r.size.width)), height = MAX(1, lround(scale * r.size.height));
    NSBitmapImageRep *bm =
        [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
                                                pixelsWide:width
                                                pixelsHigh:height
                                             bitsPerSample:8
                                           samplesPerPixel:4
                                                  hasAlpha:YES
                                                  isPlanar:NO
                                            colorSpaceName:NSDeviceRGBColorSpace
                                              bitmapFormat:NSBitmapFormatAlphaNonpremultiplied
                                               bytesPerRow:width * 4
                                              bitsPerPixel:32];
    if (!bm || DDGrab(pid, selected, r.origin.x, r.origin.y, r.size.width, r.size.height, width, height,
                      bm.bitmapData) != 0)
        return err(@"No verified screen capture");
    NSData *jpeg = [bm representationUsingType:NSBitmapImageFileTypeJPEG
                                    properties:@{
                                        NSImageCompressionFactor : @0.84
                                    }];
    if (!jpeg)
        return err(@"JPEG failed");
    return @{
        @"jpeg" : [jpeg base64EncodedStringWithOptions:0],
        @"box" : box(r),
        @"size" : @[ @(width), @(height) ]
    };
}
static NSURL *appURL(NSString *name) {
    if (!name.length || [name containsString:@"/"] || [name containsString:@".."])
        return nil;
    NSWorkspace *ws = NSWorkspace.sharedWorkspace;
    NSURL *url = [ws URLForApplicationWithBundleIdentifier:name];
    if (url)
        return url;
    for (NSString *root in @[
             @"/Applications", @"/System/Applications", @"/System/Applications/Utilities",
             @"/Applications/Utilities", [NSHomeDirectory() stringByAppendingPathComponent:@"Applications"]
         ]) {
        NSString *p = [root stringByAppendingPathComponent:[name stringByAppendingPathExtension:@"app"]];
        if ([NSFileManager.defaultManager fileExistsAtPath:p])
            return [NSURL fileURLWithPath:p];
    }
    return nil;
}
static id dockSnapshot(void) {
    id dock = [NSRunningApplication runningApplicationsWithBundleIdentifier:@"com.apple.dock"].firstObject;
    id root = appref([dock processIdentifier]);
    NSMutableArray *items = [NSMutableArray new];
    for (id list in arr(attr(root, @"AXChildren"))) {
        if (![str(attr(list, @"AXRole")) isEqual:@"AXList"])
            continue;
        for (id item in arr(attr(list, @"AXChildren"))) {
            NSArray *v = many(item, @[ @"AXTitle", @"AXStatusLabel", @"AXSubrole" ]);
            if (str(v[0]).length)
                [items
                    addObject:@{@"title" : clip(v[0], 128), @"badge" : clip(v[1], 96), @"sub" : str(v[2])}];
        }
    }
    return items;
}
static id appMenu(id app, pid_t pid, NSArray *path, BOOL act) {
    if (!current(pid))
        return err(@"Menu app lost focus");
    id menu = attr(app, @"AXMenuBar");
    if (!menu)
        return err(@"Menu bar unavailable");
    for (NSUInteger i = 0; i < path.count; ++i) {
        NSString *name = path[i];
        id match = nil;
        for (id child in arr(attr(menu, @"AXChildren"))) {
            NSString *title = str(attr(child, @"AXTitle"));
            if ([[title stringByReplacingOccurrencesOfString:@"…" withString:@""]
                    caseInsensitiveCompare:[name stringByReplacingOccurrencesOfString:@"…"
                                                                           withString:@""]] ==
                NSOrderedSame) {
                if (match)
                    return err(@"Ambiguous menu item");
                match = child;
            }
        }
        if (!match)
            return err(@"Menu item not found");
        if (act && i + 1 == path.count)
            return success(current(pid) && action(match, @"AXPress"));
        menu = arr(attr(match, @"AXChildren")).firstObject;
    }
    NSMutableArray *items = [NSMutableArray new];
    for (id child in arr(attr(menu, @"AXChildren"))) {
        NSArray *v =
            many(child, @[ @"AXTitle", @"AXEnabled", @"AXMenuItemMarkChar", @"AXMenuItemCmdChar" ]);
        if (str(v[0]).length)
            [items addObject:@{
                @"name" : clip(v[0], 128),
                @"enabled" : @(yes(v[1])),
                @"mark" : str(v[2]),
                @"key" : str(v[3])
            }];
    }
    return items;
}
static BOOL localPoint(pid_t pid, id w, CGPoint p) {
    if (!CGRectContainsPoint(bounds(w), p) || !focusedWindowMatches(pid, w))
        return NO;
    AXUIElementRef system = AXUIElementCreateSystemWide(), hit = NULL;
    AXUIElementCopyElementAtPosition(system, p.x, p.y, &hit);
    CFRelease(system);
    id target = CFBridgingRelease(hit);
    if (!element(target) || owner(target) != pid || secure(target))
        return NO;
    id win = attr(target, @"AXWindow");
    return !win || same(w, win) || [arr(attr(w, @"AXSheets")) containsObject:win];
}
static id gesture(pid_t pid, id w, NSDictionary *q) {
    CGRect r = bounds(w);
    if (![q[@"box"] isEqual:box(r)])
        return err(@"Window moved");
    CGPoint p = CGPointMake(r.origin.x + r.size.width * [q[@"x"] doubleValue],
                            r.origin.y + r.size.height * [q[@"y"] doubleValue]);
    NSString *kind = q[@"kind"];
    if (!localPoint(pid, w, p))
        return err(@"Point no longer belongs to the intended window");
    CGWindowID number = visibleNumber(pid, r);
    if (!number || !focusedWindowMatches(pid,w) || !CGPreflightPostEventAccess() || held())
        return err(@"Target window no longer available");
    if ([kind isEqual:@"move"])
        return success(postMouse(pid, createWindowMouse(NSEventTypeMouseMoved,r,number,p,0,nextMouseSerial())));
    if ([kind isEqual:@"right"]) {
        return success(sendPair(pid, r, number, p, 1, YES));
    }
    if ([kind isEqual:@"scroll"]) {
        CGEventRef ev = CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitLine, 2, [q[@"dy"] intValue],
                                                      [q[@"dx"] intValue]);
        if (!ev)
            return err(@"Scroll unavailable");
        if (!addressMouse(ev,r,number,p) || held()) {
            CFRelease(ev);
            return err(@"Window scroll unavailable");
        }
        return success(postMouse(pid,ev));
    }
    if ([kind isEqual:@"drag"]) {
        CGPoint end = CGPointMake(r.origin.x + r.size.width * [q[@"ex"] doubleValue],
                                  r.origin.y + r.size.height * [q[@"ey"] doubleValue]);
        if (!localPoint(pid, w, end))
            return err(@"Drag endpoint is outside this window");
        NSInteger serial = nextMouseSerial();
        if (!postMouse(pid, createWindowMouse(NSEventTypeLeftMouseDown,r,number,p,1,serial)))
            return err(@"Drag unavailable");
        BOOL live = YES;
        CGPoint at = p;
        for (int i = 1; i <= 14; ++i) {
            usleep(9000);
            if (held() || !current(pid)) {
                live = NO;
                break;
            }
            at = CGPointMake(p.x + (end.x - p.x) * i / 14, p.y + (end.y - p.y) * i / 14);
            if (!postMouse(pid, createWindowMouse(NSEventTypeLeftMouseDragged,r,number,at,1,serial))) {
                live = NO;
                break;
            }
        }
        return success(postMouse(pid, createWindowMouse(NSEventTypeLeftMouseUp,r,number,at,1,serial)) && live);
    }
    return err(@"Unsupported gesture");
}

#include "background.inc"

static id command(NSDictionary *q) {
    if (!windows) {
        windows = [NSMutableDictionary dictionary];
        tokens = [NSMutableDictionary dictionary];
        apps = [NSMutableDictionary dictionary];
    }
    NSString *op = q[@"op"];
    if (held() && ![op isEqual:@"clear"] && ![op isEqual:@"health"])
        return err(@"User interrupted input");
    if ([op isEqual:@"health"])
        return @{
            @"ax" : @((BOOL)AXIsProcessTrusted()),
            @"post" : @(CGPreflightPostEventAccess()),
            @"listen" : @(CGPreflightListenEventAccess()),
            @"screen" : @(CGPreflightScreenCaptureAccess())
        };
    if ([op isEqual:@"clipboard"]) {
        NSPasteboard *pb = NSPasteboard.generalPasteboard;
        NSString *value = str(q[@"value"]);
        if (!value.length)
            return err(@"Empty copy");
        [pb clearContents];
        return success([pb setString:value forType:NSPasteboardTypeString] &&
                       [[pb stringForType:NSPasteboardTypeString] isEqual:value]);
    }
    if ([op isEqual:@"releaseFrame"]) {
        DDGrabClear();
        return success(YES);
    }
    if ([op isEqual:@"dock"])
        return dockSnapshot();
    if ([op isEqual:@"fence"]) {
        DDFence();
        return success(YES);
    }
    if ([op isEqual:@"sample"])
        return sample();
    if ([op isEqual:@"clear"]) {
        id finalWindow = windows[q[@"lastWindow"] ?: @0];
        CGWindowID number = 0;
        if (finalWindow && !held()) {
            pid_t pid = [q[@"lastOwner"] intValue];
            CGWindowID pinned = [q[@"backgroundNumber"] unsignedIntValue];
            if (pinned && sameVisibleWindow(pid, finalWindow, pinned))
                number = pinned;
            else if (!pinned && pid > 0 && owner(finalWindow) == pid && focusedWindowMatches(pid, finalWindow))
                number = visibleNumber(pid, bounds(finalWindow));
        }
        lastFocus = nil;
        backgroundField = nil;
        [windows removeAllObjects];
        [tokens removeAllObjects];
        [apps removeAllObjects];
        DDGrabClear();
        return @{@"ok" : @YES, @"number" : @(number)};
    }
    if ([op isEqual:@"apps"]) {
        NSMutableArray *r = [NSMutableArray array];
        for (NSRunningApplication *app in NSWorkspace.sharedWorkspace.runningApplications) {
            if (app.activationPolicy == NSApplicationActivationPolicyRegular || app.active)
                [r addObject:appInfo(app)];
        }
        return r;
    }
    if ([op isEqual:@"front"]) {
        id sys = CFBridgingRelease(AXUIElementCreateSystemWide());
        return @{@"pid" : @(owner(attr(sys, @"AXFocusedApplication")))};
    }
    if ([op isEqual:@"launch"]) {
        NSURL *url = appURL(str(q[@"name"]));
        if (!url)
            return err(@"Application not found");
        NSString *link = str(q[@"url"]);
        NSURL *dest = [NSURL URLWithString:link];
        if (link.length &&
            (!dest.host.length || ![@[ @"https", @"http" ] containsObject:dest.scheme.lowercaseString] ||
             dest.user || dest.password))
            return err(@"Expected an HTTP(S) URL");
        NSWorkspaceOpenConfiguration *c = NSWorkspaceOpenConfiguration.configuration;
        c.activates = YES;
        __block BOOL ready = NO;
        __block pid_t found = 0;
        void (^handler)(NSRunningApplication *, NSError *) = ^(NSRunningApplication *a, NSError *error) {
            found = error ? 0 : a.processIdentifier;
            ready = YES;
        };
        if (link.length)
            [NSWorkspace.sharedWorkspace openURLs:@[ dest ]
                             withApplicationAtURL:url
                                    configuration:c
                                completionHandler:handler];
        else
            [NSWorkspace.sharedWorkspace openApplicationAtURL:url
                                                configuration:c
                                            completionHandler:handler];
        NSDate *until = [NSDate dateWithTimeIntervalSinceNow:3.5];
        while (!ready && until.timeIntervalSinceNow > 0)
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
        return found ? @{@"pid" : @(found)} : err(@"Could not open the requested application");
    }
    pid_t pid = [q[@"pid"] intValue];
    NSRunningApplication *a = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
    if (!a || a.terminated)
        return err(@"Application closed");
    if ([op isEqual:@"background"])
        return backgroundCommand(q, pid, a);
    if ([op isEqual:@"activate"]) {
        if (a.hidden)
            [a unhide];
        [a activateWithOptions:0];
        id app = appref(pid);
        set(app, @"AXFrontmost", @YES);
        id w = frontWindow(app);
        if (w)
            action(w, @"AXRaise");
        return success(YES);
    }
    id app = appref(pid);
    if ([op isEqual:@"enable"]) {
        set(app, @"AXManualAccessibility", @YES);
        return success(YES);
    }
    if ([op isEqual:@"windows"])
        return windowsFor(app);
    if ([op isEqual:@"resumeWindow"]) {
        id fresh = frontWindow(app);
        CGWindowID expected = [q[@"number"] unsignedIntValue];
        if (!expected || !fresh || owner(fresh) != pid || !focusedWindowMatches(pid, fresh) ||
            expected != visibleNumber(pid, bounds(fresh)))
            return @{@"win" : @0};
        return @{@"win" : hold(fresh)};
    }
    if ([op isEqual:@"active"])
        return @{@"win" : hold(frontWindow(app)), @"current" : @(current(pid))};
    if ([op isEqual:@"menu"] || [op isEqual:@"menus"])
        return appMenu(app, pid, arr(q[@"path"]), [op isEqual:@"menu"]);
    id w = q[@"win"] ? windows[q[@"win"]] : frontWindow(app);
    if (!w && [op isEqual:@"key"] && [q[@"win"] intValue] == 0 && !frontWindow(app) &&
        ([q[@"flags"] longLongValue] & kCGEventFlagMaskCommand) && current(pid) &&
        !secure(attr(app, @"AXFocusedUIElement")))
        return success(post(pid, [q[@"code"] intValue], [q[@"flags"] unsignedLongLongValue], nil));
    if (!w || owner(w) != pid)
        return err(@"Window closed or mismatched");
    if ([op isEqual:@"document"])
        return @{@"doc" : str(attr(w, @"AXDocument")), @"sheet" : @(arr(attr(w, @"AXSheets")).count > 0)};
    if ([op isEqual:@"minimize"])
        return success(set(w, @"AXMinimized", @YES));
    if ([op isEqual:@"scan"])
        return scan(w, q);
    if ([op isEqual:@"image"]) {
        if (!focusedWindowMatches(pid, w) || secure(attr(app, @"AXFocusedUIElement")))
            return err(@"Screen changed");
        id image = picture(pid, w, [q[@"edge"] intValue]);
        if (!focusedWindowMatches(pid, w) || secure(attr(app, @"AXFocusedUIElement")))
            return err(@"Screen changed");
        return image;
    }
    if ([op isEqual:@"raise"]) {
        if (yes(attr(w, @"AXMinimized")))
            set(w, @"AXMinimized", @NO);
        [a activateWithOptions:0];
        set(app, @"AXFrontmost", @YES);
        action(w, @"AXRaise");
        set(w, @"AXMain", @YES);
        return success(YES);
    }
    if (!focusedWindowMatches(pid, w))
        return err(@"Focus changed");
    id f = attr(app, @"AXFocusedUIElement");
    if ([op isEqual:@"protected"])
        return @{@"protected" : @(secure(f))};
    if ([op isEqual:@"focusInfo"])
        return focusDescription(f, MIN(65536, MAX(1, [q[@"chars"] intValue])));
    if (q[@"expectedFocus"] && [q[@"expectedFocus"] unsignedIntValue] != identify(f))
        return err(@"Focus moved since observation");
    if (secure(f))
        return err(@"Protected entry");
    if ([op isEqual:@"windowNumber"])
        return @{@"number" : @(visibleNumber(pid, bounds(w)))};
    if ([op isEqual:@"key"]) {
        if (!CGPreflightPostEventAccess())
            return err(@"Allow event posting");
        return success(post(pid, [q[@"code"] intValue], [q[@"flags"] unsignedLongLongValue], nil));
    }
    if ([op isEqual:@"pastecheck"]) {
        NSPasteboard *pb = NSPasteboard.generalPasteboard;
        return @{@"valid" : @([[pb stringForType:NSPasteboardTypeString] isEqual:q[@"expected"]])};
    }
    if ([op isEqual:@"write"])
        return writeText(pid, w, f, str(q[@"text"]), yes(q[@"keys"]));
    if ([op isEqual:@"gesture"])
        return gesture(pid, w, q);
    if ([op isEqual:@"point"]) {
        CGRect r = bounds(w);
        if (![q[@"box"] isEqual:box(r)])
            return err(@"Window moved");
        return pointPress(pid, w,
                          CGPointMake(r.origin.x + r.size.width * [q[@"x"] doubleValue],
                                      r.origin.y + r.size.height * [q[@"y"] doubleValue]),
                          yes(q[@"double"]), nil);
    }
    if ([op isEqual:@"close"]) {
        if (arr(attr(w, @"AXSheets")).count || yes(attr(w, @"AXEdited")))
            return err(@"Document changed or sheet open");
        return success(action(attr(w, @"AXCloseButton"), @"AXPress"));
    }
    NSArray *info = tokens[q[@"id"] ?: @0];
    if (!info || !same(w, info[1]))
        return err(@"Expired UI reference");
    id e = info[0];
    NSArray *v = many(e, keys());
    if (!v || yes(v[15]) || [str(v[4]) containsString:@"Secure"] || ![str(v[0]) isEqual:info[2]] ||
        ![labelFor(v) isEqual:info[3]] || owner(e) != pid)
        return err(@"Control changed");
    if ([v[8] isKindOfClass:NSNumber.class] && !yes(v[8]))
        return err(@"Control disabled");
    if ([op isEqual:@"set"]) {
        if (![@[ @"AXTextField", @"AXTextArea", @"AXComboBox" ] containsObject:str(v[0])] || secure(e) ||
            !focusedWindowMatches(pid, w) || ![str(v[3]) isEqual:str(q[@"original"])])
            return err(@"Field is unavailable or changed");
        // Web and native editors can acknowledge AXValue yet ignore it unless editing.
        if (!same(e, f)) {
            set(e, @"AXFocused", @YES);
            for (int i = 0; i < 8 && !same(e, attr(app, @"AXFocusedUIElement")); i++)
                usleep(6000);
        }
        if (!atFocus(pid, w, e) || ![str(attr(e, @"AXValue")) isEqual:str(q[@"original"])])
            return err(@"Could not focus this unchanged field");
        return success(set(e, @"AXValue", str(q[@"text"])));
    }
    if ([op isEqual:@"focus"]) {
        if (set(e, @"AXFocused", @YES) && same(e, attr(app, @"AXFocusedUIElement")))
            return success(YES);
        CGRect r = rect(v[5], v[6]);
        if (CGRectIsEmpty(r))
            return err(@"Missing control bounds");
        return pointPress(pid, w, CGPointMake(CGRectGetMidX(r), CGRectGetMidY(r)), NO, e);
    }
    if ([op isEqual:@"tap"]) {
        CGRect r = rect(v[5], v[6]);
        if (CGRectIsEmpty(r) || ![q[@"box"] isEqual:box(r)] || !same(attr(e, @"AXWindow"), w))
            return err(@"Control changed or moved before the click");
        return pointPress(pid, w, CGPointMake(CGRectGetMidX(r), CGRectGetMidY(r)), NO, e);
    }
    if ([op isEqual:@"read"])
        return @{@"value" : clip(v[3], 65536), @"name" : labelFor(v)};
    if ([op isEqual:@"press"]) {
        if (action(e, @"AXPress"))
            return @{@"ok" : @YES, @"via" : @"AXPress"};
        if (!yes(q[@"pointer"]))
            return err(@"Control does not expose AXPress");
        CGRect r = rect(v[5], v[6]);
        if (CGRectIsEmpty(r))
            return err(@"Missing bounds");
        return pointPress(pid, w, CGPointMake(CGRectGetMidX(r), CGRectGetMidY(r)), NO, e);
    }
    return err(@"Unknown operation");
}
const char *glideJSON(const char *input) {
    static NSData *result;
    @autoreleasepool {
        @try {
            NSDictionary *q = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:input
                                                                                     length:strlen(input)]
                                                              options:0
                                                                error:NULL];
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.0001]];
            id response = command(q);
            NSMutableData *b = [[NSJSONSerialization dataWithJSONObject:response options:0
                                                                  error:NULL] mutableCopy];
            if (!b)
                return "{\"error\":\"Serialization error\"}";
            [b appendBytes:"" length:1];
            result = b;
            return result.bytes;
        } @catch (NSException *exception) {
            return "{\"error\":\"Native accessibility exception\"}";
        }
    }
}
