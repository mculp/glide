// Included by mac.m. Background input is deliberately a separate dispatcher.
// No activation, global keys, pasteboard, focus changes, or coordinate fallback.
// The field reference is local to the current window and never crosses a task.
static NSArray *backgroundField;

static BOOL sameVisibleWindow(pid_t pid, id window, CGWindowID number) {
    return number && element(window) && owner(window) == pid &&
           !yes(attr(window, @"AXMinimized")) && number == visibleNumber(pid, bounds(window));
}

static id selectBackground(pid_t pid, id app, NSDictionary *q) {
    backgroundField = nil;
    identify(nil);
    id chosen = nil;
    NSNumber *requested = q[@"win"];
    CGWindowID expected = [q[@"number"] unsignedIntValue], number = 0;
    for (id w in arr(attr(app, @"AXWindows"))) {
        if (requested && !same(w, windows[requested]))
            continue;
        if (owner(w) != pid || yes(attr(w, @"AXMinimized")))
            continue;
        CGWindowID visible = visibleNumber(pid, bounds(w));
        if (!visible || (expected && visible != expected))
            continue;
        if (chosen)
            return err(@"Several windows are available. List windows and choose a window ID.");
        chosen = w;
        number = visible;
    }
    if (!chosen)
        return err(@"No unique open window in this Space. Background mode does not raise windows.");
    return @{@"number": @(number), @"win": hold(chosen)};
}

static BOOL separateKeyboard(pid_t pid) {
    id desktop = CFBridgingRelease(AXUIElementCreateSystemWide());
    pid_t live = owner(attr(desktop, @"AXFocusedApplication"));
    return live > 0 && live != pid &&
           NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier != pid;
}

static BOOL mayEditBackground(pid_t pid, id window, CGWindowID number, id e) {
    return !held() && sameVisibleWindow(pid, window, number) && separateKeyboard(pid) &&
           !arr(attr(window, @"AXSheets")).count && !secure(e) && owner(e) == pid &&
           same(attr(e, @"AXWindow"), window);
}

static id backgroundCommand(NSDictionary *q, pid_t pid, NSRunningApplication *running) {
    NSString *op = str(q[@"method"]);
    id app = appref(pid);
    if (running.hidden)
        return err(@"Background window is hidden");
    if ([op isEqual:@"select"])
        return selectBackground(pid, app, q);
    CGWindowID number = [q[@"number"] unsignedIntValue];
    id w = windows[q[@"win"] ?: @0];
    BOOL live = sameVisibleWindow(pid, w, number);
    if ([op isEqual:@"active"])
        return @{@"current": @(live), @"win": live ? q[@"win"] : @0};
    if (!live)
        return err(@"Background window changed or is no longer visible");
    if ([op isEqual:@"windowNumber"])
        return @{@"number": @(number)};
    if ([op isEqual:@"document"])
        return @{@"sheet": @(arr(attr(w, @"AXSheets")).count > 0)};
    if ([op isEqual:@"protected"])
        return @{@"protected": @(secure(attr(app, @"AXFocusedUIElement")))};
    if (secure(attr(app, @"AXFocusedUIElement")))
        return err(@"Protected entry");
    if ([op isEqual:@"image"]) {
        id pixels = picture(pid, w, [q[@"edge"] intValue]);
        if (!sameVisibleWindow(pid, w, number) || secure(attr(app, @"AXFocusedUIElement")))
            return err(@"Background window changed");
        return pixels;
    }
    if ([op isEqual:@"scan"]) {
        NSDictionary *s = scan(w, q);
        BOOL found = NO;
        for (NSMutableDictionary *row in s[@"rows"]) {
            [row removeObjectForKey:@"focus"];
            NSArray *info = tokens[row[@"id"]];
            if (backgroundField && same(backgroundField[0], info[0]) && same(backgroundField[1], w) &&
                [backgroundField[2] isEqual:info[2]] && [backgroundField[3] isEqual:info[3]]) {
                row[@"focus"] = @YES;
                found = YES;
            }
        }
        if (!found)
            backgroundField = nil;
        if (!sameVisibleWindow(pid, w, number) || secure(attr(app, @"AXFocusedUIElement")))
            return err(@"Background window changed while reading");
        return s;
    }
    BOOL atField = [op isEqual:@"focusInfo"] || [op isEqual:@"write"];
    NSArray *info = atField ? backgroundField : tokens[q[@"id"] ?: @0];
    if (!info && [op isEqual:@"focusInfo"])
        return @{};
    if (!info || !same(w, info[1]))
        return err(@"Select a current control in the background window first");
    id e = info[0];
    NSArray *values = many(e, keys());
    if (!values || !same(attr(e, @"AXWindow"), w) || owner(e) != pid ||
        ![str(values[0]) isEqual:info[2]] || ![labelFor(values) isEqual:info[3]] ||
        yes(values[15]) || [str(values[4]) containsString:@"Secure"] || secure(e))
        return err(@"Background control changed");
    NSString *role = str(values[0]);
    NSString *value = str(values[3]);
    if ([op isEqual:@"read"])
        return @{@"value": clip(value, 65536), @"name": labelFor(values)};
    if ([op isEqual:@"focusInfo"])
        return focusDescription(e, MIN(65536, MAX(1,[q[@"chars"] intValue])));
    if ([values[8] isKindOfClass:NSNumber.class] && !yes(values[8]))
        return err(@"Control disabled");
    BOOL simple = [role isEqual:@"AXTextField"] || [role isEqual:@"AXTextArea"];
    if ([op isEqual:@"focus"]) {
        if (!simple)
            return err(@"Use focus only for a simple editable field in background mode");
        backgroundField = info;
        return @{@"ok": @YES, @"via": @"private selection"};
    }
    if (!mayEditBackground(pid, w, number, e))
        return err(@"The app is active or its window changed. No background input sent.");
    if ([op isEqual:@"press"]) {
        if (![@[@"AXButton", @"AXRadioButton", @"AXCheckBox", @"AXDisclosureTriangle",
                @"AXLink", @"AXTab", @"AXRow", @"AXCell", @"AXStaticText"] containsObject:role] ||
            [info[3] hasSuffix:@"…"] || [info[3] hasSuffix:@"..."] ||
            yes(attr(e, @"AXHasPopup")) || str(attr(e, @"AXPopupValue")).length ||
            [str(values[4]) containsString:@"Menu"])
            return err(@"This control may need foreground interaction. No input sent.");
        backgroundField = nil;
        if (!action(e, @"AXPress"))
            return err(@"No background AXPress action. Check state before trying another control.");
        return @{@"ok": @YES, @"via": @"AXPress"};
    }
    if (!simple || ![@[@"set", @"write"] containsObject:op] ||
        ![values[3] isKindOfClass:NSString.class] || ![value isEqual:q[@"original"]] ||
        ![q[@"text"] isKindOfClass:NSString.class] || ![q[@"text"] length])
        return err(@"Background field unavailable, incomplete or changed");
    NSString *text = q[@"text"];
    if ([op isEqual:@"set"]) {
        if (![attr(e, @"AXValue") isEqual:value] || !separateKeyboard(pid))
            return err(@"Field changed before update");
        backgroundField = nil;
        return success(set(e, @"AXValue", text));
    }
    // Insert only at a previously observed selection in this exact field.
    // Do not fall back to synthesizing keystrokes, even if the app ignores AX.
    if (identify(e) != [q[@"expectedFocus"] unsignedIntValue])
        return err(@"Different field selected before editing");
    NSDictionary *now = focusDescription(e, 32768);
    if (![now[@"value"] isEqual:value] || !separateKeyboard(pid))
        return err(@"Field changed before insertion");
    // An unfocused NSTextField may acknowledge AXSelectedText without
    // actually inserting anything. Prefer AXValue for an empty field, or
    // splice an exact, rechecked UTF-16 selection in a small plain field.
    if (!value.length) {
        if ([attr(e, @"AXValue") isEqual:@""] && mayEditBackground(pid,w,number,e) &&
            set(e, @"AXValue", text))
            return @{@"ok": @YES, @"via": @"AXValue"};
    } else if (now[@"selection"] && [now[@"selection"] isEqual:q[@"selection"]]) {
        if ([role isEqual:@"AXTextField"] && value.length <= 500 &&
            ![value containsString:@"\n"] && ![text containsString:@"\n"]) {
            NSArray *selection = now[@"selection"];
            NSRange range = NSMakeRange([selection[0] unsignedIntegerValue],
                                        [selection[1] unsignedIntegerValue]);
            if (NSMaxRange(range) > value.length)
                return err(@"The selected range changed");
            NSString *inserted = [value stringByReplacingCharactersInRange:range withString:text];
            NSDictionary *fresh = focusDescription(e, 32768);
            if (![fresh[@"value"] isEqual:value] || ![fresh[@"selection"] isEqual:selection] ||
                !mayEditBackground(pid,w,number,e))
                return err(@"Field changed before insertion");
            if (set(e, @"AXValue", inserted))
                return @{@"ok": @YES, @"via": @"AXValue"};
            return err(@"Field did not accept insertion. Inspect before another attempt.");
        }
        if (set(e, @"AXSelectedText", text))
            return @{@"ok": @YES, @"via": @"AXSelectedText"};
    }
    return err(@"This field did not confirm background insertion. Inspect before another attempt.");
}

