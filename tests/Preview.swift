import AppKit

extension Host {
  func snapshot() {
    if CommandLine.arguments.contains("--bridge") {
      checkBridge()
      return
    }
    ready = true
    version = "057a9dbaf382de51"
    if CommandLine.arguments.contains("--guidance") {
      checkGuidance()
      NSApp.terminate(nil)
      return
    }
    if CommandLine.arguments.contains("--chat") {
      checkChat()
    }
    if CommandLine.arguments.contains("--budget") {
      checkLimit()
    }
    if CommandLine.arguments.contains("--question") {
      checkReply()
    }
    if CommandLine.arguments.contains("--paused") {
      running = true
      paused = true
      progressCount = 2
      cost = 0.0013
    }
    if CommandLine.arguments.contains("--filled") {
      entry.string = "Summarize the selected text in one sentence and keep the important numbers."
    }
    if CommandLine.arguments.contains("--running") {
      running = true
      live = "Reading controls"
      progressCount = 5
      cost = 0.0031
    }
    if CommandLine.arguments.contains("--answer") {
      runMetrics = "{}"
      finalText =
        "The record is saved. I checked the label and comments, and both match your request."
      caption = "Checked  ·  7 actions  ·  6.5 s  ·  ~$0.0034"
    }
    layout(reset: true)
    canvas.layoutSubtreeIfNeeded()
    if let b = canvas.bitmapImageRepForCachingDisplay(in: canvas.bounds) {
      canvas.cacheDisplay(in: canvas.bounds, to: b)
      try? b.representation(using: .png, properties: [:])?.write(
        to: URL(fileURLWithPath: CommandLine.arguments.last!))
    }
    NSApp.terminate(nil)
  }
}

extension Host {
  func checkReply() {
    pipe = Pipe()
    let original = "Keep everything in this task together."
    func nextEvent() -> [String: Any] {
      let buf = pipe!.fileHandleForReading.availableData
      return try! JSONSerialization.jsonObject(with: buf) as! [String: Any]
    }
    func result(_ id: String, _ ask: Bool) {
      let message: [String: Any] = [
        "event": "finished", "asking": ask, "continuation": id,
        "text": ask
          ? "There are two matches. Which one should I use, the first or the second?"
          : "Both changes are saved.",
        "metrics": [
          "status": ask ? "blocked" : "done", "task_actions": 12, "task_usd": 0.005,
          "task_wall_ms": 4290,
        ],
      ]
      let bytes = try! JSONSerialization.data(withJSONObject: message) + Data([10])
      receive(bytes.prefix(13))
      receive(bytes.dropFirst(13))
    }
    entry.string = original
    submit()
    precondition(nextEvent()["op"] as? String == "run")
    result("one", true)
    precondition(replying && needsAnswer && !action.isEnabled && originalRequest == original)
    entry.string = "the second one"
    submit()
    let message = nextEvent()
    precondition(
      message["op"] as? String == "reply" && message["continuation"] as? String == "one"
        && message["task"] as? String == "the second one")
    precondition(originalRequest == original && compact && progressCount == 12)
    result("two", false)
    precondition(!replying && !contextAction.isHidden)
    for prompt in ["What did you try?", "哪个按钮？"] {
      entry.string = prompt
      precondition(asksOnReturn)
    }
    entry.string = ""
    contextAction.invoke?()
    precondition(replying && originalRequest == original)
    contextAction.invoke?()
    precondition(nextEvent()["op"] as? String == "forget")
    precondition(!replying && originalRequest.isEmpty && continuation.isEmpty && !panel.isVisible)
    entry.string = original
    submit()
    precondition(nextEvent()["op"] as? String == "run")
    result("three", true)
    print("Panel request, answer, follow-up and reset passed offscreen")
  }
}

extension Host {
  func checkLimit() {
    pipe = Pipe()
    func drain() -> [String: Any] {
      let buf = pipe!.fileHandleForReading.availableData
      return try! JSONSerialization.jsonObject(with: buf) as! [String: Any]
    }
    func exhausted(_ token: String, limit: Double, price: Double, calls: Bool = false) {
      let message: [String: Any] = [
        "event": "finished", "asking": false, "continuation": token, "interrupted": true,
        "text": calls
          ? "Reached 96 model calls in this turn."
          : String(format: "Reached the $%.2f task budget.", limit),
        "metrics": [
          "status": "partial", "reason": calls ? "call_limit" : "budget", "task_actions": 52,
          "task_usd": price, "budget": limit, "task_wall_ms": 48634,
        ],
      ]
      receive(try! JSONSerialization.data(withJSONObject: message) + Data([10]))
      precondition(
        replying && interrupted && !needsAnswer && !resumeAction.isHidden && action.isHidden)
      precondition(resumeAction.isEnabled && originalRequest == "Original request")
    }
    entry.string = "Original request"
    submit()
    precondition(drain()["op"] as? String == "run")
    exhausted("a", limit: 0.25, price: 0.251)
    precondition(raisingLimit && nextLimit == 0.5)
    entry.string = "continue"
    submit()
    let first = drain()
    precondition(
      first["op"] as? String == "reply" && first["task"] as? String == "continue"
        && first["continuation"] as? String == "a" && first["budget"] as? Double == 0.5)
    exhausted("b", limit: 0.50, price: 0.33, calls: true)
    precondition(!raisingLimit && nextLimit == 0.5 && entry.string.isEmpty)
    resumeAction.invoke?()
    let second = drain()
    precondition(
      second["op"] as? String == "reply" && second["task"] as? String == ""
        && second["continuation"] as? String == "b" && second["budget"] as? Double == 0.5)
    exhausted("c", limit: 0.50, price: 0.506)
    precondition(nextLimit == 0.75 && budget == 0.25 && !panel.isVisible)
    print("Budget, call ceiling, typed continue and empty resume passed offscreen")
  }
}

// The test runner builds a private preview binary beside a disposable worker.
// It never registers a hotkey, shows a window or touches the user's clipboard.
extension Host {
  func checkBridge() {
    let mock = directory.deletingLastPathComponent().appendingPathComponent("glide")
    guard let marker = try? String(contentsOf: mock, encoding: .utf8),
      marker.contains("# GLIDE_OFFSCREEN_BRIDGE_TEST")
    else { fatalError("Expected an isolated test worker") }
    precondition(!panel.isVisible && NSApp.activationPolicy() == .prohibited)
    func until(_ condition: () -> Bool) {
      let deadline = Date().addingTimeInterval(8)
      while !condition() && deadline.timeIntervalSinceNow > 0 {
        RunLoop.main.run(until: Date().addingTimeInterval(0.02))
      }
      precondition(condition(), "Timed out receiving a worker message")
      precondition(!panel.isVisible && !panel.isKeyWindow)
    }
    func result(_ turn: Int, _ expectedActions: Int, _ expectedState: String) {
      until { !self.running && !self.runMetrics.isEmpty }
      let data = Data(runMetrics.utf8)
      let receipt = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
      precondition(receipt["task_turn"] as? Int == turn)
      precondition(receipt["task_actions"] as? Int == expectedActions)
      precondition(receipt["reason"] as? String == expectedState)
      precondition(!runMetrics.contains("private") && !runMetrics.contains("second"))
    }
    launch()
    until { self.ready }
    budget = 0.05
    let prompt = "First private request 🤖"
    entry.string = prompt
    entry.send?()
    result(1, 0, "clarification")
    precondition(replying && needsAnswer && !interrupted)
    entry.string = "the second one"
    entry.send?()
    result(2, 1, "budget")
    precondition(raisingLimit && nextLimit == 0.10 && footer.stringValue.contains("0.10"))
    precondition(resumeAction.isEnabled && !resumeAction.isHidden && entry.string.isEmpty)
    let original = continuation
    askButton.invoke?()
    until { !self.askingChat }
    precondition(
      finalText.contains("local summary") && cost == 0.05 && continuation == original && !running)
    resumeAction.invoke?()
    result(3, 2, "call_limit")
    precondition(!raisingLimit && nextLimit == 0.10 && interrupted)
    let saved = continuation
    entry.string = "What just happened?"
    entry.send?()
    until { !self.askingChat }
    precondition(
      finalText.contains("Second change") && continuation == saved
        && (lastReport["task_chat_calls"] as? Int) == 1)
    precondition(!running && cost == 0.061 && interrupted && progressCount == 2)
    precondition(
      !runMetrics.contains("What just happened") && !runMetrics.contains("Second change"))
    entry.string = "continue"
    entry.send?()
    result(4, 2, "done")
    precondition(finalText == "Confirmed" && cost == 0.081 && originalRequest == prompt)
    precondition(!replying && !interrupted && !needsAnswer)
    entry.newTask?()
    precondition(originalRequest.isEmpty && !hasResult)
    entry.string = "New request"
    entry.send?()
    result(1, 0, "done")
    precondition(finalText == "Fresh" && taskLimit == 0.05)
    print(
      "Passed offscreen: question → reply → spend limit → Continue button → call limit → typed continue → checked result → new task"
    )
    exiting = true
    send(["op": "shutdown"])
    until { self.worker?.isRunning == false }
    precondition(worker?.terminationStatus == 0)
    NSApp.terminate(nil)
  }
}

// The preview uses real canvas views on synthetic content. No screenshots or events are posted.
private final class ExampleList: NSView {
  override var isFlipped: Bool { true }
  override func draw(_ dirtyRect: NSRect) {
    NSColor(srgbRed: 0.087, green: 0.1, blue: 0.112, alpha: 1).setFill()
    bounds.fill()
    let muted = NSColor(white: 0.64, alpha: 1)
    func label(
      _ s: String, _ x: CGFloat, _ y: CGFloat, size: CGFloat = 16,
      weight: NSFont.Weight = .regular, color: NSColor = .white
    ) {
      (s as NSString).draw(
        at: CGPoint(x: x, y: y),
        withAttributes: [
          .font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color,
        ])
    }
    label("Recent exports", 40, 28, size: 24, weight: .semibold)
    label("FILE", 40, 88, size: 11, weight: .semibold, color: muted)
    label("STATUS", 338, 88, size: 11, weight: .semibold, color: muted)
    let items = [
      "Studio notes", "Project overview", "Field recordings", "Reference board", "Storyboard",
    ]
    for (i, item) in items.enumerated() {
      let y = CGFloat(112 + i * 50)
      let paused = i > 0 && i < 4
      NSColor.white.withAlphaComponent(0.09).setFill()
      NSRect(x: 40, y: y, width: 400, height: 1).fill()
      let color = paused ? NSColor(srgbRed: 1, green: 0.75, blue: 0.4, alpha: 1) : muted
      label(item, 40, y + 14, weight: .medium)
      color.setFill()
      NSBezierPath(ovalIn: NSRect(x: 339, y: y + 21, width: 7, height: 7)).fill()
      label(paused ? "Waiting" : "Ready", 355, y + 15, size: 14, weight: .medium, color: color)
    }
  }
}

extension Host {
  func checkChat() {
    pipe = Pipe()
    func next() -> [String: Any] {
      let buf = pipe!.fileHandleForReading.availableData
      return try! JSONSerialization.jsonObject(with: buf) as! [String: Any]
    }
    func event(_ data: [String: Any]) {
      receive(try! JSONSerialization.data(withJSONObject: data) + Data([10]))
    }
    entry.string = "Check the pending exports."
    submit()
    precondition(next()["op"] as? String == "run")
    discuss.invoke?()
    precondition(next()["op"] as? String == "pause" && expectsPause)
    entry.string = "Which operation got stuck?"
    submit()
    precondition(expectsPause && !askingChat && !entry.string.isEmpty)
    func finish() {
      event([
        "event": "finished", "continuation": "test", "interrupted": true,
        "text": "I paused on the export list. Three items are still waiting.",
        "metrics": [
          "status": "partial", "reason": "user_pause", "task_actions": 6,
          "task_usd": 0.007, "budget": 0.25, "task_wall_ms": 5208,
        ],
      ])
    }
    finish()
    precondition(askingChat && !running)
    func ask() {
      if !askingChat {
        entry.string = "Which operation got stuck?"
        submit()
      }
      let sent = next()
      precondition(sent["op"] as? String == "chat" && sent["continuation"] as? String == "test")
      precondition(askingChat && !running && !resumeAction.isEnabled)
      event(["event": "chat", "continuation": "stale", "text": "Wrong task"])
      precondition(askingChat && !finalText.contains("Wrong task"))
      event([
        "event": "chat", "continuation": "test", "task_usd": 0.0073,
        "task_chat_calls": 1,
        "text":
          "I pressed Retry twice. Both times the same three files stayed in Waiting. I can check the queue details next.",
      ])
      precondition(!askingChat && !running && interrupted && chatMode && continuation == "test")
      precondition(progressCount == 6 && resumeAction.isEnabled && !panel.isVisible)
    }
    ask()
    entry.string = "Check the queue details first"
    entry.proceed?()
    let changed = next()
    precondition(
      changed["op"] as? String == "reply" && changed["continuation"] as? String == "test"
        && changed["task"] as? String == "Check the queue details first")
    finish()
    precondition(!askingChat && queuedQuestion == nil)
    entry.string = "Can you show me?"
    submit()
    precondition(next()["op"] as? String == "chat")
    event([
      "event": "chat", "continuation": "test", "text": "The earlier row.", "mark": ["number": 0],
    ])
    precondition(finalText.contains("couldn’t mark") && !running)
    chatLog.removeAll()
    ask()
    print("Pause, read-only chat, stale reply and explicit steering passed offscreen")
  }

  func checkGuidance() {
    precondition(NSApp.activationPolicy() == .prohibited && !panel.isVisible)
    let p = CGPoint(x: -221, y: 97)
    precondition(ScreenSpace.appPoint(ScreenSpace.appPoint(p, top: 900), top: 900) == p)
    let r = CGRect(x: -1700, y: 705, width: 1200, height: 1200)
    precondition(ScreenSpace.local(ScreenSpace.quartz(r), in: r).origin == .zero)
    for display in [r, CGRect(x: 290, y: -1500, width: 886, height: 880)] {
      for x in [display.minX, display.midX, display.maxX - 1] {
        for y in [display.minY, display.midY, display.maxY - 1] {
          let target = CGPoint(x: x, y: y)
          let arrow = ScreenSpace.pointer(at: target, in: display)
          precondition(!arrow.frame.contains(target) && display.contains(arrow.frame))
          precondition(arrow.left == (x > display.midX) && arrow.up == (y < display.midY))
        }
      }
    }
    let invalid: [String: Any] = [
      "pid": 12, "number": 4, "box": [0, 0, 140, 100], "point": [145, 0], "caption": "Out",
    ]
    precondition(Pin(invalid) == nil)
    let raw: [String: Any] = [
      "pid": 12, "number": 4, "box": [0, 0, 400, 280], "point": [100, 86], "caption": "One item",
    ]
    func info(_ pid: Int, _ id: Int, _ bounds: CGRect) -> [String: Any] {
      [
        kCGWindowOwnerPID as String: pid, kCGWindowNumber as String: id,
        kCGWindowLayer as String: 0,
        kCGWindowBounds as String: bounds.dictionaryRepresentation,
      ]
    }
    let source = Pin(raw, cursor: true)!
    let addressed = info(12, 4, source.window)
    let neighbor = info(48, 8, CGRect(x: 220, y: 0, width: 520, height: 400))
    let covered = info(48, 8, CGRect(x: 0, y: 0, width: 520, height: 400))
    let wrongWindow = info(12, 5, source.window)
    let moved = info(12, 4, source.window.offsetBy(dx: 15, dy: 0))
    precondition(source.isVisible(in: [neighbor, addressed], background: true))
    precondition(source.isVisible(in: [addressed, covered], background: true))
    var transparent = covered
    transparent[kCGWindowAlpha as String] = 0.0
    precondition(source.isVisible(in: [transparent, addressed], background: true))
    var overlay = covered
    overlay[kCGWindowLayer as String] = 22
    precondition(!source.isVisible(in: [overlay, addressed], background: true))
    precondition(
      source.isVisible(in: [overlay, addressed], background: true, hitMatches: { true }))
    precondition(
      !source.isVisible(in: [covered, addressed], background: true, hitMatches: { true }))
    precondition(!source.isVisible(in: [overlay, moved], background: true, hitMatches: { true }))
    precondition(
      !source.isVisible(in: [overlay, covered, addressed], background: true, hitMatches: { true }))
    var invisible = addressed
    invisible[kCGWindowAlpha as String] = 0.0
    precondition(!source.isVisible(in: [invisible], background: true))
    precondition(
      !source.isVisible(
        in: [neighbor, addressed], background: true,
        covering: CGRect(x: 240, y: 30, width: 130, height: 60)))
    for stack in [
      [moved], [covered, addressed], [wrongWindow, addressed], [neighbor], [wrongWindow],
    ] {
      precondition(!source.isVisible(in: stack, background: true))
    }
    precondition(guidance.show(raw, avoiding: .zero, background: true))
    precondition(source.window.contains(guidance.bubbleBounds))
    precondition(guidance.show(raw, avoiding: .zero))
    let actual = CGPoint(x: 100, y: 86)
    guidance.aim(actual)
    precondition(!guidance.cursor.frame.contains(ScreenSpace.appPoint(actual)))
    precondition(guidance.arrow.frame.size == CGSize(width: 36, height: 36))
    precondition(guidance.anchor == actual)
    let oldBubble = guidance.art.bubble
    let area = ScreenSpace.quartz(guidance.note.frame)
    let avoid = ScreenSpace.quartz(oldBubble.offsetBy(dx: area.minX, dy: area.minY))
    guidance.reflow(avoiding: avoid)
    precondition(!guidance.art.bubble.intersects(oldBubble))
    for surface in [guidance.cursor, guidance.note] {
      precondition(
        !surface.isVisible && surface.ignoresMouseEvents && !surface.canBecomeKey
          && !surface.canBecomeMain)
      precondition(surface.styleMask.contains(.nonactivatingPanel))
    }
    guidance.clear()
    let list = ExampleList(frame: NSRect(x: 0, y: 0, width: 866, height: 391))
    let testSurface = Glass(list)
    testSurface.setFrame(
      list.frame == .zero ? CGRect(x: 0, y: 0, width: 866, height: 391) : list.frame, display: false
    )
    list.frame = CGRect(x: 0, y: 0, width: 866, height: 391)
    let mark = CalloutCanvas(frame: list.bounds)
    mark.available = list.bounds
    mark.text = String(repeating: "Queue update ", count: 9)
    for x in [19.0, 415.0, 837.0] {
      for y in [18.0, 179.0, 357.0] {
        mark.target = CGRect(x: x, y: y, width: 8, height: 10)
        mark.arrange()
        precondition(list.bounds.contains(mark.bubble) && !mark.bubble.intersects(mark.target))
      }
    }
    mark.target = CGRect(x: 37, y: 169, width: 402, height: 136)
    mark.text = "These three exports are waiting. The other two are ready."
    mark.avoid = CGRect(x: 460, y: 160, width: 396, height: 132)
    mark.arrange()
    precondition(!mark.bubble.intersects(mark.avoid))
    mark.avoid = .zero
    mark.arrange()
    precondition(mark.bubble.minX > mark.target.maxX)
    list.addSubview(mark)
    list.addSubview(GlideArrow(frame: NSRect(x: 437, y: 306, width: 36, height: 36)))
    list.layoutSubtreeIfNeeded()
    let b = list.bitmapImageRepForCachingDisplay(in: list.bounds)!
    list.cacheDisplay(in: list.bounds, to: b)
    try! b.representation(using: .png, properties: [:])!.write(
      to: URL(fileURLWithPath: CommandLine.arguments.last!))
    precondition(!testSurface.isVisible)
    print("Cursor, marker geometry, bubble placement and click-through panels passed offscreen")
  }
}
