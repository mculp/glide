import AppKit
import Carbon

// Nonactivating panel. The keyboard shortcut never steals focus from an active edit mid-run.
final class Floating: NSPanel {
  override var canBecomeKey: Bool { true }
  override var canBecomeMain: Bool { false }
}
final class Canvas: NSView {
  override var isFlipped: Bool { true }
  override var mouseDownCanMoveWindow: Bool { true }
}
let mint = NSColor(srgbRed: 0.42, green: 0.92, blue: 0.78, alpha: 1)
let white = NSColor(srgbRed: 0.96, green: 0.97, blue: 0.98, alpha: 1)
let gray = NSColor(srgbRed: 0.68, green: 0.71, blue: 0.74, alpha: 1)
let bg = NSColor(srgbRed: 0.083, green: 0.095, blue: 0.113, alpha: 0.985)
let secondary = NSColor(srgbRed: 0.135, green: 0.154, blue: 0.182, alpha: 1)
let danger = NSColor(srgbRed: 1, green: 0.57, blue: 0.45, alpha: 1)
func textField(
  _ text: String, _ size: CGFloat, _ color: NSColor, _ weight: NSFont.Weight = .regular
) -> NSTextField {
  let v = NSTextField(labelWithString: text)
  v.font = .systemFont(ofSize: size, weight: weight)
  v.textColor = color
  v.lineBreakMode = .byTruncatingTail
  return v
}
func box(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
  NSRect(x: x, y: y, width: w, height: h)
}
final class Mark: NSView {
  override var isFlipped: Bool { true }
  override func draw(_ dirtyRect: NSRect) {
    let p = NSBezierPath()
    p.move(to: NSPoint(x: 0, y: 3))
    p.line(to: NSPoint(x: 22, y: 0))
    p.line(to: NSPoint(x: 13, y: 21))
    p.line(to: NSPoint(x: 9, y: 13))
    p.line(to: NSPoint(x: 17, y: 4))
    p.line(to: NSPoint(x: 7, y: 10))
    p.close()
    mint.setFill()
    p.fill()
  }
}
class Input: NSTextView {
  var send: (() -> Void)?
  var proceed: (() -> Void)?
  var ask: (() -> Void)?
  var escape: (() -> Void)?
  var newTask: (() -> Void)?
  var placeholder = "What would you like me to do?"
  override func keyDown(with e: NSEvent) {
    if e.keyCode == 53 {
      escape?()
      return
    }
    if (e.keyCode == 36 || e.keyCode == 76) && !e.modifierFlags.contains(.shift) && !hasMarkedText()
    {
      if e.modifierFlags.contains(.command) {
        proceed?()
      } else if e.modifierFlags.contains(.option) {
        ask?()
      } else {
        send?()
      }
      return
    }
    super.keyDown(with: e)
  }
  override func performKeyEquivalent(with event: NSEvent) -> Bool {
    if (event.keyCode == 36 || event.keyCode == 76) && !hasMarkedText() {
      let mods = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
      if mods.contains(.command) {
        proceed?()
        return true
      }
      if mods.contains(.option) {
        ask?()
        return true
      }
    }
    if event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command {
      switch event.charactersIgnoringModifiers?.lowercased() {
      case "n":
        if let action = newTask {
          action()
          return true
        }
      case "v":
        pasteAsPlainText(nil)
        return true
      case "a":
        selectAll(nil)
        return true
      case "c":
        copy(nil)
        return true
      case "x":
        cut(nil)
        return true
      case "z":
        undoManager?.undo()
        return true
      default: break
      }
    }
    return super.performKeyEquivalent(with: event)
  }
  override func draw(_ rect: NSRect) {
    super.draw(rect)
    if string.isEmpty && !hasMarkedText() {
      (placeholder as NSString).draw(
        at: NSPoint(x: textContainerInset.width + 5, y: textContainerInset.height),
        withAttributes: [.font: font ?? NSFont.systemFont(ofSize: 16), .foregroundColor: gray])
    }
  }
  override func didChangeText() {
    super.didChangeText()
    needsDisplay = true
  }
}
final class Button: NSButton {
  var invoke: (() -> Void)?
  init(_ title: String, _ sym: String? = nil, fill: NSColor = secondary, fg: NSColor = white) {
    super.init(frame: .zero)
    isBordered = false
    setButtonType(.momentaryChange)
    wantsLayer = true
    layer?.cornerRadius = 9
    layer?.backgroundColor = fill.cgColor
    attributedTitle = NSAttributedString(
      string: title,
      attributes: [.font: NSFont.systemFont(ofSize: 12, weight: .semibold), .foregroundColor: fg])
    if let sym = sym {
      image = NSImage(systemSymbolName: sym, accessibilityDescription: title)?
        .withSymbolConfiguration(.init(pointSize: 13, weight: .semibold))
      imagePosition = .imageOnly
      contentTintColor = fg
      toolTip = title
    }
    setAccessibilityLabel(title)
    target = self
    action = #selector(fire)
  }
  required init?(coder: NSCoder) { fatalError() }
  @objc func fire() { invoke?() }
}
final class Host: NSObject, NSApplicationDelegate, NSTextViewDelegate, NSWindowDelegate {
  var ref: EventHotKeyRef?
  var hot = "⌃⌥G"
  var panel: Floating!
  let canvas = Canvas(frame: .zero)
  let mark = Mark()
  let brand = textField("Glide", 15, white, .semibold)
  let summary = textField("", 12, gray, .medium)
  let footer = textField("", 11, gray)
  let entry = Input()
  let inputScroll = NSScrollView()
  let output = NSTextView()
  let outputScroll = NSScrollView()
  let action = Button("Run", "arrow.up", fill: mint, fg: bg)
  let stop = Button("Stop", "stop.fill", fill: secondary, fg: danger)
  let pause = Button("Pause to ask or steer", "pause.fill")
  let askButton = Button("Ask", nil, fill: secondary, fg: mint)
  let discuss = Button("Pause and ask Glide", "bubble.left")
  let guidance = Guidance()
  var askingChat = false
  var chatMode = false
  var showActivityOnPause = false
  var queuedQuestion: String?
  var chatLog: [(String, String)] = []
  var awaiting = ""
  var baseText = ""
  var pendingMark: [String: Any]?
  var lastReport: [String: Any] = [:]
  var expectsPause: Bool { running && paused }
  var typed: String { entry.string.trimmingCharacters(in: .whitespacesAndNewlines) }
  var explicitResume: Bool {
    interrupted && ["continue", "resume", "/continue", "/resume"].contains(typed.lowercased())
  }
  var asksOnReturn: Bool {
    hasResult && !typed.isEmpty && !explicitResume
      && ((chatMode && !needsAnswer) || interrupted || typed.hasSuffix("?") || typed.hasSuffix("？")
        || typed == "/status")
  }
  let more = Button("Preferences", "slider.horizontal.3", fill: .clear, fg: gray)
  let hide = Button("Hide", "minus", fill: .clear, fg: gray)
  let copyAnswer = Button("Copy answer", "doc.on.doc", fill: .clear, fg: gray)
  var statusItem: NSStatusItem!
  var worker: Process?
  var pipe: Pipe?
  var incoming = Data()
  var profile = "quick"
  var images = true
  var backgroundMode = false
  var budget: Double = 0.25
  var running = false, paused = false, ready = false, exiting = false
  var live = "Ready", finalText = "", caption = "", progressCount = 0
  var cost = 0.0
  var runMetrics = ""
  // Pending conversation identifiers are single-use and live only in this process and its worker.
  var continuation = ""
  var replying = false
  var needsAnswer = false
  var originalRequest = ""
  let contextAction = Button("", nil, fill: secondary, fg: mint)
  var hasResult: Bool { !running && !continuation.isEmpty }
  var interrupted = false
  var taskLimit = 0.25
  var increase = 0.25
  var raisingLimit: Bool { replying && cost >= taskLimit }
  var nextLimit: Double {
    guard replying else { return budget }
    guard raisingLimit else { return taskLimit }
    // Use ceiling cents if an already-billed request overshot the previous limit.
    return max((taskLimit + increase) * 100, floor(cost * 100) + 1).rounded() / 100
  }
  let resumeAction = Button("Continue  ↩", nil, fill: mint, fg: bg)
  var version = ""
  var access: [String: Bool] = [:]
  let stats = Button("Copy timing and cost", "chart.bar", fill: .clear, fg: gray)
  let plate = NSView(frame: .zero)
  var lockFile: Int32 = -1
  #if GLIDE_APP
    var setup: Setup?
    var openingSetup = false
    var store: CredentialStore = KeychainStore()
    var readAccess: () -> AccessState = AccessState.current
    var submitted: SubmittedDraft?
  #else
    var reportFirst = CommandLine.arguments.contains("--report-once")
  #endif
  func report(_ event: String, _ fields: [String: Any] = [:]) {
    #if !GLIDE_APP
      guard reportFirst,
        let bytes = try? JSONSerialization.data(
          withJSONObject: ["event": event, "data": fields], options: [.sortedKeys])
      else { return }
      try? FileHandle.standardOutput.write(contentsOf: bytes + Data([10]))
      if event == "finished" { reportFirst = false }
    #endif
  }
  let directory = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL
    .deletingLastPathComponent()
  let profiles = ["quick": "Quick", "direct": "Direct", "economy": "Economy", "router": "Router"]
  var keyBadge: String { hot.isEmpty ? "Menu bar" : hot }
  func applicationDidFinishLaunching(_ n: Notification) {
    panel = Floating(
      contentRect: box(0, 0, 536, 158), styleMask: [.borderless, .nonactivatingPanel],
      backing: .buffered, defer: false)
    panel.contentView = canvas
    panel.title = "Glide"
    panel.isFloatingPanel = true
    panel.level = .floating
    panel.isReleasedWhenClosed = false
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.hasShadow = true
    panel.hidesOnDeactivate = false
    panel.isMovableByWindowBackground = true
    panel.delegate = self
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
    panel.appearance = NSAppearance(named: .darkAqua)
    canvas.wantsLayer = true
    canvas.layer?.backgroundColor = bg.cgColor
    canvas.layer?.cornerRadius = 20
    canvas.layer?.borderWidth = 1
    canvas.layer?.borderColor = NSColor.white.withAlphaComponent(0.16).cgColor
    for x: NSView in [
      mark, brand, summary, footer, plate, inputScroll, outputScroll, action, stop, pause, more,
      hide, copyAnswer, stats, contextAction, resumeAction,
      askButton, discuss,
    ] { canvas.addSubview(x) }
    for (text, scroll) in [(entry as NSTextView, inputScroll), (output, outputScroll)] {
      text.isRichText = false
      text.drawsBackground = false
      text.isHorizontallyResizable = false
      text.isVerticallyResizable = true
      text.textColor = white
      text.insertionPointColor = mint
      text.allowsUndo = true
      text.isAutomaticQuoteSubstitutionEnabled = false
      text.isAutomaticDashSubstitutionEnabled = false
      text.isAutomaticTextReplacementEnabled = false
      text.isAutomaticSpellingCorrectionEnabled = false
      text.textContainer?.widthTracksTextView = true
      text.textContainerInset = NSSize(width: 6, height: 9)
      text.autoresizingMask = [.width]
      text.font = .systemFont(ofSize: 16)
      scroll.drawsBackground = false
      scroll.hasVerticalScroller = true
      scroll.autohidesScrollers = true
      scroll.documentView = text
    }
    plate.wantsLayer = true
    plate.layer?.backgroundColor = secondary.cgColor
    plate.layer?.cornerRadius = 12
    entry.delegate = self
    entry.setAccessibilityLabel("Task or steering instruction")
    output.isEditable = false
    output.isSelectable = true
    output.font = .systemFont(ofSize: 14)
    entry.send = { [weak self] in self?.submit() }
    entry.proceed = { [weak self] in self?.submit(forceAction: true) }
    entry.ask = { [weak self] in self?.askGlide() }
    entry.escape = { [weak self] in self?.dismiss() }
    entry.newTask = { [weak self] in self?.clearTask() }
    contextAction.invoke = { [weak self] in
      guard let self, self.hasResult else { return }
      if self.replying {
        self.clearTask()
      } else {
        self.replying = true
        self.present()
      }
    }
    action.invoke = entry.proceed
    resumeAction.invoke = entry.proceed
    askButton.invoke = entry.ask
    discuss.invoke = { [weak self] in
      guard let self, self.compact else { return }
      self.showActivityOnPause = true
      self.edit()
    }
    hide.invoke = { [weak self] in self?.dismiss() }
    pause.invoke = { [weak self] in self?.edit() }
    stop.invoke = { [weak self] in self?.cancel() }
    more.invoke = { [weak self] in self?.preferences() }
    copyAnswer.invoke = { [weak self] in
      guard let str = self?.finalText, !str.isEmpty else { return }
      NSPasteboard.general.clearContents()
      NSPasteboard.general.setString(str, forType: .string)
      self?.copyAnswer.image = NSImage(
        systemSymbolName: "checkmark", accessibilityDescription: "Copied")
    }
    stats.invoke = { [weak self] in self?.copyStats() }
    #if GLIDE_PREVIEW
      if CommandLine.arguments.contains("--preview") {
        snapshot()
        return
      }
    #endif
    NSApp.setActivationPolicy(.accessory)
    #if GLIDE_APP
      guard installed() else { return }
    #endif
    let local = FileManager.default.temporaryDirectory.appendingPathComponent("glide-panel.lock")
    lockFile = Darwin.open(local.path, O_RDWR | O_CREAT | O_NOFOLLOW, 0o600)
    #if GLIDE_APP
      guard takeLock() else { return }
    #else
      if lockFile >= 0 && flock(lockFile, LOCK_EX | LOCK_NB) != 0 {
        report("already_running")
        DistributedNotificationCenter.default().postNotificationName(
          .init("local.glide.show"), object: nil, userInfo: nil, deliverImmediately: true)
        NSApp.terminate(nil)
        return
      }
    #endif
    DistributedNotificationCenter.default().addObserver(
      self, selector: #selector(revealExisting), name: .init("local.glide.show"), object: nil)
    statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    statusItem.button?.image = NSImage(
      systemSymbolName: "paperplane", accessibilityDescription: "Glide")
    statusItem.button?.target = self
    statusItem.button?.action = #selector(toggle)
    statusItem.button?.toolTip = "Glide"
    register()
    #if GLIDE_APP
      startApp()
    #else
      loadDraft()
      launch()
      if !CommandLine.arguments.contains("--hidden") { present() }
    #endif
  }
  #if !GLIDE_APP
    func loadDraft() {
      // Explicit file input only. Opening a draft can never submit it.
      guard let i = CommandLine.arguments.firstIndex(of: "--draft-file") else { return }
      guard i + 1 < CommandLine.arguments.count else { return }
      let url = URL(fileURLWithPath: CommandLine.arguments[i + 1])
      guard let info = try? url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey]),
        info.isRegularFile == true, let length = info.fileSize, length <= 40000,
        let draft = try? String(contentsOf: url, encoding: .utf8),
        draft.unicodeScalars.count <= 10000
      else {
        finalText = "Unable to open the draft. Use a plain text file of up to 10,000 characters."
        return
      }
      entry.string = draft
      entry.setSelectedRange(NSRange(location: (draft as NSString).length, length: 0))
    }
  #endif
  func clearTask(draft: String = "", show: Bool = true) {
    guard !running && !askingChat else { return }
    resetChat()
    guidance.clear()
    if !continuation.isEmpty { send(["op": "forget"]) }
    replying = false
    needsAnswer = false
    continuation = ""
    originalRequest = ""
    interrupted = false
    taskLimit = budget
    caption = ""
    runMetrics = ""
    if ready { finalText = "" }
    progressCount = 0
    cost = 0
    output.string = ""
    entry.string = draft
    entry.setSelectedRange(NSRange(location: (draft as NSString).length, length: 0))
    entry.undoManager?.removeAllActions()
    if show { present() }
  }
  func register() {
    var hotkey = EventTypeSpec(
      eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    let cb: EventHandlerUPP = { _, _, opaque in
      if let data = opaque {
        let app = Unmanaged<Host>.fromOpaque(data).takeUnretainedValue()
        DispatchQueue.main.async { app.toggle() }
      }
      return noErr
    }
    InstallEventHandler(
      GetApplicationEventTarget(), cb, 1, &hotkey, Unmanaged.passUnretained(self).toOpaque(), nil)
    let id = EventHotKeyID(signature: 0x474C_4944, id: 1)
    if RegisterEventHotKey(
      UInt32(kVK_ANSI_G), UInt32(controlKey | optionKey), id, GetApplicationEventTarget(), 0, &ref)
      != noErr
    {
      hot = ""
    }
  }
  func launch(keys: [String: String] = [:]) {
    let p = Process()
    let input = Pipe()
    let events = Pipe()
    #if GLIDE_APP
      configureEngine(p)
      p.standardError = FileHandle.nullDevice
    #else
      p.executableURL = directory.deletingLastPathComponent().appendingPathComponent("glide")
      p.arguments = ["--panel"]
      p.standardError = FileHandle.standardError
    #endif
    p.standardOutput = events
    p.standardInput = input
    pipe = input
    worker = p
    events.fileHandleForReading.readabilityHandler = { [weak self, weak p] file in
      let chunk = file.availableData
      if chunk.isEmpty {
        file.readabilityHandler = nil
        return
      }
      DispatchQueue.main.async {
        guard let p, self?.worker === p else { return }
        self?.receive(chunk)
      }
    }
    p.terminationHandler = { [weak self] ended in
      DispatchQueue.main.async {
        guard let s = self, !s.exiting, s.worker === ended else { return }
        s.worker = nil
        s.pipe = nil
        s.incoming.removeAll()
        #if GLIDE_APP
          s.submitted = nil
        #endif
        s.running = false
        s.paused = false
        s.ready = false
        s.replying = false
        s.needsAnswer = false
        s.interrupted = false
        s.askingChat = false
        s.guidance.clear()
        s.continuation = ""
        #if GLIDE_APP
          s.finalText = "Glide’s worker stopped. Open API Keys & Permissions to reconnect."
        #else
          if s.finalText.isEmpty { s.finalText = "Driver exited. Reopen Glide from Terminal." }
        #endif
        s.layout()
      }
    }
    do {
      try p.run()
      #if GLIDE_APP
        send(["op": "configure", "keys": keys])
      #endif
    } catch {
      worker = nil
      pipe = nil
      finalText = "Unable to open the local driver. Check the installation."
    }
  }
  func send(_ value: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: value) else { return }
    do { try pipe?.fileHandleForWriting.write(contentsOf: data + Data([10])) } catch {
      ready = false
      running = false
      finalText = "Driver unavailable"
      layout()
    }
  }
  func receive(_ chunk: Data) {
    incoming.append(chunk)
    while let end = incoming.firstIndex(of: 10) {
      let piece = Data(incoming[..<end])
      incoming.removeSubrange(...end)
      guard let q = try? JSONSerialization.jsonObject(with: piece) as? [String: Any] else {
        continue
      }
      switch q["event"] as? String {
      #if GLIDE_APP
        case "permission_denied":
          restoreBlockedDraft(q["missing"] as? [String] ?? [])
      #endif
      case "ready":
        access = q["available"] as? [String: Bool] ?? [:]
        version = q["build"] as? String ?? ""
        ready = access["router"] == true || access["openai"] == true
        if access["router"] != true { profile = "direct" }
        if access["openai"] != true { profile = "router" }
        report(
          ready ? "ready" : "unavailable",
          ["build": version, "hotkey": keyBadge, "profile": profile])
        if !ready {
          #if GLIDE_APP
            finalText = "Open API Keys & Permissions to add a provider."
          #else
            finalText = "Set an OpenRouter or OpenAI API key in Terminal and reopen Glide."
          #endif
        }
        layout()
      case "fatal":
        report("unavailable")
        ready = false
        finalText = q["text"] as? String ?? "Driver unavailable"
        layout()
      case "progress":
        #if GLIDE_APP
          submitted = nil
        #endif
        live = q["text"] as? String ?? "Working"
        if pendingMark != nil, (q["actions"] as? Int ?? 0) > progressCount {
          pendingMark = nil
          if guidance.anchor != nil { guidance.clear() }
        }
        progressCount = q["actions"] as? Int ?? 0
        cost = (q["usd"] as? NSNumber)?.doubleValue ?? 0
        status()
      case "aim":
        if compact, let p = ScreenSpace.point(q["point"]) {
          if backgroundMode {
            guard var window = q["window"] as? [String: Any] else { break }
            window["point"] = q["point"]
            guard let pin = Pin(window, cursor: true),
              !panel.frame.contains(ScreenSpace.appPoint(p))
            else { break }
            guidance.aim(p, over: pin)
          } else {
            dodge(p)
            guidance.aim(p)
          }
        }
      case "callout":
        let shown = compact && showMark(q["mark"] as? [String: Any])
        send(["op": "displayed", "id": q["id"] as? String ?? "", "shown": shown])
      case "chat":
        receiveChat(q)
      case "finished":
        #if GLIDE_APP
          submitted = nil
        #endif
        running = false
        paused = false
        finalText = q["text"] as? String ?? ""
        let m = q["metrics"] as? [String: Any] ?? [:]
        lastReport = m
        // Detailed turn diagnostics are available only via the explicit copy action.
        report("finished", m.filter { $0.key != "recent_turns" })
        continuation = q["continuation"] as? String ?? ""
        needsAnswer = !continuation.isEmpty && (q["asking"] as? Bool == true)
        interrupted =
          !continuation.isEmpty
          && (q["interrupted"] as? Bool == true || m["status"] as? String == "partial")
        replying = needsAnswer || interrupted
        taskLimit = (m["budget"] as? NSNumber)?.doubleValue ?? budget
        increase = budget
        let state = m["status"] as? String ?? "finished"
        if let data = try? JSONSerialization.data(
          withJSONObject: m, options: [.prettyPrinted, .sortedKeys])
        {
          runMetrics = String(decoding: data, as: UTF8.self)
        }
        let p50 = (m["decision_gap_p50"] as? NSNumber)?.intValue
        stats.toolTip =
          (p50.map { "Median interaction gap \($0) ms · " } ?? "")
          + "Copy timing, cost, operation order and repeated attempts without task content"
        stats.image = NSImage(
          systemSymbolName: "chart.bar", accessibilityDescription: "Copy run metrics")
        let n = (m["task_actions"] ?? m["actions"]) as? Int ?? 0
        let ms = ((m["task_wall_ms"] ?? m["wall_ms"]) as? NSNumber)?.doubleValue ?? 0
        let price = ((m["task_usd"] ?? m["usd"]) as? NSNumber)?.doubleValue ?? 0
        let fees = ((m["task_unpriced"] ?? m["unpriced"]) as? Int ?? 0) > 0 ? " + ?" : ""
        progressCount = n
        cost = price
        let label =
          interrupted
          ? "Paused"
          : (needsAnswer ? "Question" : (state == "done" ? "Checked" : state.capitalized))
        if interrupted
          && (m["reason"] as? String == "budget" || m["reason"] as? String == "call_limit")
        {
          finalText += " Your task and earlier answers are still here."
        }
        caption =
          String(
            format: "%@  ·  %d actions  ·  %.1f s  ·  ~$%.4f",
            label, n, ms / 1000, price) + fees
        copyAnswer.image = NSImage(systemSymbolName: "doc.on.doc", accessibilityDescription: "Copy")
        baseText = finalText
        chatMode = false
        askingChat = false
        layout()
        if let mark = q["mark"] as? [String: Any] { showMark(mark) }
        #if !GLIDE_PREVIEW
          panel.orderFrontRegardless()
        #endif
        let question = queuedQuestion
        queuedQuestion = nil
        let showRecent = showActivityOnPause
        showActivityOnPause = false
        if hasResult && question != nil && typed == question {
          askGlide()
        } else if showRecent && interrupted && typed.isEmpty {
          askGlide(statusOnly: true)
        }
      default: break
      }
    }
  }
  var compact: Bool { running && !paused }
  var screenRect: NSRect {
    let pointer = NSEvent.mouseLocation
    return NSScreen.screens.first(where: { $0.frame.contains(pointer) })?.visibleFrame
      ?? NSScreen.main!.visibleFrame
  }
  func status() {
    footer.textColor = gray
    if compact {
      summary.stringValue = String(
        format: "%@  ·  %d  ·  ~$%.4f", backgroundMode ? "Background" : live, progressCount, cost)
    } else if paused {
      summary.stringValue = "Pausing…"
      footer.stringValue =
        queuedQuestion != nil && queuedQuestion == typed
        ? "I’ll answer as soon as the current input finishes"
        : "Finishing the current input before you ask or steer"
    } else {
      summary.stringValue =
        !caption.isEmpty
        ? caption
        : (ready
          ? (profiles[profile] ?? profile) + (backgroundMode ? "  ·  Background" : "") + "  ·  "
            + String(format: "$%.2f budget", budget)
          : (finalText.isEmpty ? "Connecting…" : "Unavailable"))
      let providers =
        profile == "direct"
        ? "OpenAI" : (profile == "router" ? "OpenRouter" : "OpenRouter + OpenAI")
      footer.stringValue =
        "\(keyBadge)  ·  \(providers)  ·  " + (images ? "Text + window images" : "Text only")
      if backgroundMode {
        footer.stringValue =
          "Other open windows  ·  " + providers + (images ? "  ·  Images on" : "  ·  Text only")
      }
    }
    if hasResult {
      let title = replying ? "New task  ⌘N" : "Follow up"
      contextAction.attributedTitle = NSAttributedString(
        string: title,
        attributes: [
          .font: NSFont.systemFont(ofSize: 12, weight: .semibold), .foregroundColor: mint,
        ])
      contextAction.setAccessibilityLabel(replying ? "Start a new task" : "Follow up on this task")
      contextAction.toolTip =
        replying ? "Clear this conversation and draft" : "Continue with this task’s context"
      if replying {
        let remaining = max(0, taskLimit - cost)
        if raisingLimit {
          footer.stringValue = String(format: "Return raises the task limit to $%.2f", nextLimit)
        } else if interrupted {
          footer.stringValue = String(
            format: "Same task  ·  $%.2f limit  ·  ~$%.3f left", taskLimit, remaining)
        } else {
          footer.stringValue = String(
            format: "Same task  ·  ~$%.3f left  ·  Return to reply", remaining)
        }
        footer.textColor = raisingLimit ? mint : gray
      }
    }
    if askingChat {
      summary.stringValue = "Answering  ·  Controls paused"
      footer.stringValue = "No desktop actions"
    } else if interrupted {
      if raisingLimit {
        footer.stringValue = String(format: "Continue raises limit to $%.2f", nextLimit)
      } else if typed.isEmpty {
        footer.stringValue = String(
          format: (backgroundMode ? "Background" : "Paused") + "  ·  ~$%.3f left",
          max(0, taskLimit - cost))
      } else {
        footer.stringValue = explicitResume ? "Return to continue" : "↩ Ask   ·   ⌘↩ Steer"
      }
    } else if hasResult && asksOnReturn {
      footer.stringValue = needsAnswer ? "↩ Ask   ·   ⌘↩ Reply" : "↩ Ask   ·   ⌘↩ Run"
    }
    askButton.isEnabled = hasResult && ready && !askingChat
    askButton.toolTip =
      typed.isEmpty
      ? "Show recent actions without a model call" : "Ask about this task without resuming  ⌥↩"
    askButton.setAccessibilityLabel(askButton.toolTip)
    askButton.attributedTitle = NSAttributedString(
      string: typed.isEmpty ? "Status" : "Ask",
      attributes: [.font: NSFont.systemFont(ofSize: 12, weight: .semibold), .foregroundColor: mint])
    contextAction.isEnabled = !askingChat
    more.isEnabled = !askingChat
    action.isEnabled = ready && !running && !askingChat && (interrupted || !typed.isEmpty)
    resumeAction.isEnabled = ready && interrupted && !askingChat
    resumeAction.attributedTitle = NSAttributedString(
      string: typed.isEmpty || explicitResume ? "Continue  ↩" : "Steer  ⌘↩",
      attributes: [.font: NSFont.systemFont(ofSize: 12, weight: .semibold), .foregroundColor: bg])
    resumeAction.toolTip =
      raisingLimit
      ? String(format: "Continue with a $%.2f task limit", nextLimit)
      : "Continue this task with any typed correction  ⌘↩"
    resumeAction.setAccessibilityLabel(resumeAction.toolTip)
    action.alphaValue = action.isEnabled ? 1 : 0.5
    action.toolTip = replying ? "Reply and continue  ⌘↩" : "Run task"
    action.setAccessibilityLabel(action.toolTip)
  }
  func textDidChange(_ n: Notification) {
    if queuedQuestion != typed { queuedQuestion = nil }
    status()
  }
  func layout(reset: Bool = false) {
    let small = compact
    let result = !finalText.isEmpty && !running
    let w: CGFloat = small ? 408 : (hasResult ? 578 : 536)
    let answerHeight: CGFloat =
      result
      ? min(
        240,
        max(
          61,
          22
            + ceil(
              (finalText as NSString).boundingRect(
                with: NSSize(width: w - 56, height: 10000),
                options: [.usesLineFragmentOrigin, .usesFontLeading],
                attributes: [.font: NSFont.systemFont(ofSize: 14)]
              ).height))) : 0
    let h: CGFloat = small ? 52 : 158 + answerHeight
    let old = panel.frame
    let screen = reset ? screenRect : (panel.screen?.visibleFrame ?? screenRect)
    let center = reset ? screen.midX : old.midX
    let top = reset ? screen.maxY - 26 : old.maxY
    let x = min(max(screen.minX + 6, center - w / 2), screen.maxX - w - 6)
    let y = max(screen.minY + 6, min(screen.maxY - 6, top) - h)
    panel.setFrame(box(x.rounded(), y.rounded(), w, h), display: false)
    canvas.frame = box(0, 0, w, h)
    mark.frame = box(17, small ? 16 : 15, 23, 22)
    brand.isHidden = small
    brand.frame = box(45, 15, 49, 21)
    summary.frame = box(
      small ? 48 : 98, small ? 18 : 17, small ? w - 140 : w - (result ? 240 : 205), 18)
    summary.textColor = small || paused || replying ? mint : gray
    for v in [entry as NSView, inputScroll, footer, action] { v.isHidden = small }
    outputScroll.isHidden = !result
    copyAnswer.isHidden = !result
    stats.isHidden = !result || runMetrics.isEmpty
    stats.frame = box(w - 137, 10, 29, 29)
    plate.isHidden = small
    hide.isHidden = running
    more.isHidden = running
    pause.isHidden = !small
    discuss.isHidden = !small
    discuss.frame = box(w - 112, 11, 29, 30)
    if small { summary.frame = box(48, 17, w - 166, 18) }
    stop.isHidden = !running
    more.frame = box(w - 74, 10, 29, 29)
    hide.frame = box(w - 42, 10, 29, 29)
    copyAnswer.frame = box(w - 106, 10, 29, 29)
    stop.frame = box(w - 44, 11, 31, 30)
    pause.frame = box(w - 81, 11, 31, 30)
    entry.placeholder =
      paused
      ? "Ask about the task or enter a correction…"
      : (replying
        ? (needsAnswer ? "Reply to Glide…" : "Ask a follow-up…") : "What would you like me to do?")
    if interrupted || (chatMode && !needsAnswer) {
      entry.placeholder =
        interrupted
        ? "Ask Glide a question, or steer with ⌘↩" : "Ask about this result, or follow up with ⌘↩"
    }
    entry.setAccessibilityLabel(
      interrupted
        ? "Ask a question or steer the paused task"
        : (replying ? "Reply to this task" : "Task or steering instruction"))
    action.isHidden = small || interrupted
    resumeAction.isHidden = small || !interrupted
    contextAction.isHidden = !hasResult
    askButton.isHidden = !hasResult
    entry.needsDisplay = true
    if result {
      outputScroll.frame = box(11, 43, w - 22, answerHeight - 3)
      output.frame = box(0, 0, outputScroll.contentSize.width, answerHeight - 3)
      if output.string != finalText {
        if chatLog.isEmpty && !askingChat {
          output.textStorage?.setAttributedString(
            NSAttributedString(
              string: finalText,
              attributes: [.font: NSFont.systemFont(ofSize: 14), .foregroundColor: white]))
        } else {
          output.textStorage?.setAttributedString(chatTranscript())
        }
        if chatLog.isEmpty && !askingChat { output.scrollToBeginningOfDocument(nil) }
      }
      output.sizeToFit()
      if !chatLog.isEmpty || askingChat { output.scrollToEndOfDocument(nil) }
    }
    if !small {
      inputScroll.frame = box(14, 48 + answerHeight, w - 28, 66)
      plate.frame = inputScroll.frame
      entry.frame = box(0, 0, inputScroll.contentSize.width, 66)
      entry.minSize = NSSize(width: 0, height: 66)
      entry.maxSize = NSSize(
        width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
      entry.sizeToFit()
      contextAction.frame = box(14, h - 36, 107, 28)
      let start: CGFloat = hasResult ? 132 : 17
      footer.frame = box(
        start, h - 31, w - start - (interrupted ? 199 : (hasResult ? 130 : 57)), 19)
      resumeAction.frame = box(w - 116, h - 38, 102, 32)
      askButton.frame = box(w - (interrupted ? 187 : 118), h - 38, 63, 32)
      action.frame = box(w - 47, h - 39, 33, 30)
    }
    status()
    canvas.needsDisplay = true
    if let anchor = guidance.anchor {
      dodge(anchor)
      guidance.reflow(avoiding: panel.frame)
    }
    if small { reportPlacement() }
  }
  func present() {
    #if GLIDE_APP
      if openingSetup { return }
      if let setup {
        setup.bringForward()
        return
      }
    #endif
    layout(reset: !panel.isVisible)
    #if !GLIDE_PREVIEW
      panel.orderFrontRegardless()
      panel.makeKey()
      panel.makeFirstResponder(entry)
    #endif
  }
  @objc func revealExisting(_ notification: Notification) {
    if !running { present() }
  }
  func copyStats() {
    guard !runMetrics.isEmpty else { return }
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(runMetrics, forType: .string)
    stats.image = NSImage(systemSymbolName: "checkmark", accessibilityDescription: "Copied")
  }
  @objc func toggle() {
    if compact {
      edit()
    } else if paused {
      present()
    } else if panel.isVisible && panel.isKeyWindow {
      dismiss()
    } else {
      present()
    }
  }
  func dismiss() {
    guidance.clear()
    if running {
      cancel()
      return
    }
    panel.orderOut(nil)
  }
  func edit() {
    guard running && !paused else { return }
    guidance.clear()
    send(["op": "pause"])
    paused = true
    present()
  }
  func submit(forceAction: Bool = false) {
    #if GLIDE_APP
      guard setup == nil && !openingSetup else { return }
    #endif
    guard !askingChat else { return }
    if expectsPause {
      // During a pause transition queue only a read-only question, never a resume.
      if !forceAction && !typed.isEmpty
        && !["resume", "continue", "/resume", "/continue"].contains(typed.lowercased())
      {
        queuedQuestion = typed
        status()
      }
      return
    }
    if !forceAction && asksOnReturn {
      askGlide()
      return
    }
    let str = entry.string.trimmingCharacters(in: .whitespacesAndNewlines)
    guard ready && !compact && (paused || interrupted || !str.isEmpty) else { return }
    #if GLIDE_APP
      guard readAccess().allows(images: images) else {
        openSetup(page: .permissions)
        return
      }
    #endif
    guard str.unicodeScalars.count <= (paused ? 5000 : 10000) else {
      footer.stringValue = "Request is too long. Shorten it and try again."
      return
    }
    let steering = paused
    let replyTo = replying ? continuation : ""
    let limit = nextLimit
    guard !replying || !replyTo.isEmpty else { return }
    #if GLIDE_APP
      submitted = SubmittedDraft(
        text: entry.string, continuation: continuation, replying: replying,
        needsAnswer: needsAnswer, interrupted: interrupted)
    #endif
    guidance.clear()
    resetChat()
    continuation = ""
    replying = false
    needsAnswer = false
    interrupted = false
    paused = false
    running = true
    if !steering && replyTo.isEmpty {
      originalRequest = str
      cost = 0
      progressCount = 0
    }
    live = (steering || !replyTo.isEmpty) ? "Resuming" : "Starting"
    finalText = ""
    caption = ""
    runMetrics = ""
    entry.string = ""
    entry.undoManager?.removeAllActions()
    output.string = ""
    panel.resignKey()
    layout()
    if steering {
      send(["op": str.isEmpty ? "resume" : "steer", "task": str])
    } else if !replyTo.isEmpty {
      send([
        "op": "reply", "continuation": replyTo, "profile": profile, "visual": images,
        "budget": limit, "task": str, "background": backgroundMode, "guidance": guidance.enabled,
      ])
    } else {
      report("started")
      send([
        "op": "run", "profile": profile, "visual": images, "budget": budget, "task": str,
        "background": backgroundMode, "guidance": guidance.enabled,
      ])
    }
  }
  func cancel() {
    guard running else { return }
    queuedQuestion = nil
    guidance.clear()
    paused = false
    live = "Stopping"
    panel.resignKey()
    layout()
    send(["op": "stop"])
  }
  func preferences() {
    let menu = NSMenu()
    menu.autoenablesItems = false
    func item(_ title: String, _ id: String, _ selected: Bool = false) {
      let i = NSMenuItem(title: title, action: #selector(option(_:)), keyEquivalent: "")
      i.target = self
      i.representedObject = id
      i.state = selected ? .on : .off
      menu.addItem(i)
    }
    #if GLIDE_APP
      item("API Keys & Permissions…", "setup")
      menu.items.last?.isEnabled = !running && !askingChat
      menu.addItem(.separator())
    #endif
    if !originalRequest.isEmpty {
      item("Copy original request", "copyTask")
      item("Use original request as new draft", "reuse")
      item("New task", "new")
      menu.addItem(.separator())
    }
    for (id, title) in [
      ("quick", "Quick   ·   DeepSeek Flash + Terra"),
      ("economy", "Economy   ·   Together Spot + Terra"),
      ("direct", "Direct   ·   OpenAI Terra"),
      ("router", "OpenRouter only   ·   DeepSeek + Tencent"),
    ] {
      item(title, id, profile == id)
      menu.items.last?.isEnabled =
        (!replying || profile == id) && (id == "router" || access["openai"] == true)
        && (id == "direct" || access["router"] == true)
    }
    menu.addItem(.separator())
    item("Allow window images", "images", images)
    item("Show Glide cursor and callouts", "guidance", guidance.enabled)
    item("Work in background  ·  Experimental", "background", backgroundMode)
    menu.items.last?.toolTip =
      "Use direct controls in other open windows. No global typing, shortcuts or clipboard. An app may still bring itself forward."
    if hasResult { item("Show recent actions", "recent") }
    if pendingMark != nil { item("Show marker again", "revealMark") }
    menu.addItem(.separator())
    for n in [0.05, 0.10, 0.25, 0.50, 1.00] {
      if raisingLimit {
        item(String(format: "Add $%.2f on Return", n), "add" + String(n), n == increase)
      } else if replying {
        item(String(format: "$%.2f task limit", n), "cap" + String(n), n == taskLimit)
        menu.items.last?.isEnabled = n > cost
      } else {
        item(String(format: "$%.2f per task", n), "usd" + String(n), n == budget)
      }
    }
    menu.addItem(.separator())
    if !runMetrics.isEmpty { item("Copy run metrics", "metrics") }
    if !version.isEmpty {
      item("Build " + version, "version")
      menu.items.last?.isEnabled = false
    }
    item("Quit Glide", "quit")
    menu.popUp(positioning: nil, at: NSPoint(x: 0, y: more.bounds.height), in: more)
  }
  @objc func option(_ sender: NSMenuItem) {
    guard let id = sender.representedObject as? String else { return }
    if id == "quit" {
      NSApp.terminate(nil)
      return
    }
    if id == "metrics" {
      copyStats()
      return
    }
    if id == "recent" {
      askGlide(statusOnly: true)
      return
    }
    if id == "revealMark" {
      if !showMark(pendingMark) {
        footer.stringValue =
          guidance.enabled
          ? "Return to the original window to show the marker."
          : "Turn on the Glide cursor and callouts first."
      }
      return
    }
    if id == "guidance" {
      guidance.enabled.toggle()
      if !guidance.enabled { guidance.clear() }
      return
    }
    if id == "background" {
      guard !running && !askingChat else { return }
      backgroundMode.toggle()
      layout()
      return
    }
    #if GLIDE_APP
      if id == "setup" {
        openSetup(page: .keys)
        return
      }
      if id == "images" {
        guard !running && !askingChat else { return }
        if !images && !readAccess().screen {
          openSetup(page: .permissions, enableImages: true)
          return
        }
        images.toggle()
        saveImagePreference()
      }
    #else
      if id == "images" { images.toggle() }
    #endif
    if id == "copyTask" {
      NSPasteboard.general.clearContents()
      NSPasteboard.general.setString(originalRequest, forType: .string)
      return
    }
    if id == "reuse" || id == "new" {
      clearTask(draft: id == "reuse" ? originalRequest : "")
      return
    }
    if profiles[id] != nil && profile != id {
      guard !replying else { return }
      if !continuation.isEmpty {
        send(["op": "forget"])
        continuation = ""
      }
      profile = id
      layout()
    }
    if id.hasPrefix("usd"), let n = Double(id.dropFirst(3)) { budget = n }
    if id.hasPrefix("add"), let n = Double(id.dropFirst(3)) { increase = n }
    if id.hasPrefix("cap"), let n = Double(id.dropFirst(3)), n > cost { taskLimit = n }
    status()
  }
  func applicationWillTerminate(_ note: Notification) {
    exiting = true
    guidance.clear()
    report("exited")
    DistributedNotificationCenter.default().removeObserver(self)
    if lockFile >= 0 { Darwin.close(lockFile) }
    if let ref = ref { UnregisterEventHotKey(ref) }
    if worker?.isRunning == true {
      send(["op": "shutdown"])
      try? pipe?.fileHandleForWriting.close()
    }
  }
}
@main
struct Launch {
  static func main() {
    signal(SIGPIPE, SIG_IGN)
    let app = NSApplication.shared
    let host = Host()
    #if GLIDE_PREVIEW
      app.setActivationPolicy(.prohibited)
    #else
      app.setActivationPolicy(.accessory)
    #endif
    app.delegate = host
    withExtendedLifetime(host) { app.run() }
  }
}

extension Host {
  func windowDidMove(_ notification: Notification) {
    guidance.reflow(avoiding: panel.frame)
    if compact { reportPlacement() }
  }

  func reportPlacement() {
    #if !GLIDE_PREVIEW
      let r = ScreenSpace.quartz(panel.frame)
      send(["op": "placement", "box": [r.minX, r.minY, r.width, r.height]])
    #endif
  }

  func dodge(_ target: CGPoint) {
    let p = ScreenSpace.appPoint(target)
    guard panel.frame.insetBy(dx: -10, dy: -10).contains(p) else { return }
    let screen = panel.screen?.visibleFrame ?? screenRect
    var moved = panel.frame
    moved.origin.y = p.y > screen.midY ? screen.minY + 18 : screen.maxY - moved.height - 18
    panel.setFrame(moved, display: true, animate: false)
    reportPlacement()
  }

  @discardableResult func showMark(_ item: [String: Any]?) -> Bool {
    guard let item, let mark = Pin(item), guidance.enabled else { return false }
    #if !GLIDE_PREVIEW
      guard mark.isCurrent(background: backgroundMode) else { return false }
    #endif
    dodge(mark.point)
    let shown = guidance.show(item, avoiding: panel.frame, background: backgroundMode)
    if shown { pendingMark = item }
    return shown
  }

  func resetChat() {
    chatMode = false
    askingChat = false
    showActivityOnPause = false
    queuedQuestion = nil
    chatLog = []
    awaiting = ""
    baseText = ""
    pendingMark = nil
    lastReport = [:]
  }

  func chatTranscript() -> NSAttributedString {
    let transcript = NSMutableAttributedString()
    func add(_ text: String, _ color: NSColor, _ weight: NSFont.Weight = .regular) {
      if text.isEmpty { return }
      let prefix = transcript.length > 0 ? "\n\n" : ""
      transcript.append(
        NSAttributedString(
          string: prefix + text,
          attributes: [
            .font: NSFont.systemFont(ofSize: 14, weight: weight), .foregroundColor: color,
          ]))
    }
    add(baseText, gray)
    for (question, answer) in chatLog.suffix(6) {
      if question != "/status" { add("You  ·  " + question, mint, .medium) }
      add(answer, white)
    }
    if askingChat {
      if awaiting != "/status" { add("You  ·  " + awaiting, mint, .medium) }
      add(awaiting == "/status" ? "Reading recent activity…" : "Thinking…", gray)
    }
    return transcript
  }
  func chatView() {
    finalText = chatTranscript().string
    layout()
  }

  func askGlide(statusOnly: Bool = false) {
    #if GLIDE_APP
      guard setup == nil && !openingSetup else { return }
    #endif
    if expectsPause && !statusOnly && !typed.isEmpty {
      queuedQuestion = typed
      status()
      return
    }
    guard ready, hasResult, !askingChat else { return }
    let question = statusOnly || typed.isEmpty ? "/status" : typed
    guard question.unicodeScalars.count <= 5000 else {
      footer.stringValue = "Shorten the question to 5,000 characters."
      return
    }
    if !statusOnly {
      entry.string = ""
      entry.undoManager?.removeAllActions()
    }
    askingChat = true
    awaiting = question
    chatView()
    send(["op": "chat", "task": question, "continuation": continuation, "profile": profile])
  }

  func receiveChat(_ q: [String: Any]) {
    guard askingChat, let id = q["continuation"] as? String, id == continuation else { return }
    askingChat = false
    let answer = q["text"] as? String ?? "Couldn’t read the reply."
    let statusOnly = awaiting == "/status"
    chatLog.append((awaiting, answer))
    chatLog = Array(chatLog.suffix(6))
    if awaiting != "/status" {
      chatMode = true
      replying = true
    }
    awaiting = ""
    if let price = (q["task_usd"] as? NSNumber)?.doubleValue {
      cost = price
      for key in ["task_usd", "task_unpriced", "task_chat_usd", "task_chat_calls"] {
        if let value = q[key] { lastReport[key] = value }
      }
      if let data = try? JSONSerialization.data(
        withJSONObject: lastReport, options: [.prettyPrinted, .sortedKeys])
      {
        runMetrics = String(decoding: data, as: UTF8.self)
      }
      let unknown = (lastReport["task_unpriced"] as? Int ?? 0) > 0 ? " + ?" : ""
      caption = String(format: "Chat  ·  %d actions  ·  ~$%.4f", progressCount, price) + unknown
    }
    chatView()
    if let mark = q["mark"] as? [String: Any], !showMark(mark), !statusOnly {
      if Pin(mark) != nil { pendingMark = mark }
      chatLog[chatLog.count - 1].1 +=
        guidance.enabled
        ? "\n\nI couldn’t mark the original window. This answer uses the last view."
        : "\n\nOn-screen markers are turned off."
      chatView()
    }
  }
}
