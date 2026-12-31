import AppKit

struct AccessState: Equatable {
  let controls: Bool
  let escape: Bool
  let screen: Bool

  static func current() -> Self {
    Self(
      controls: AXIsProcessTrusted() && CGPreflightPostEventAccess(),
      escape: CGPreflightListenEventAccess(), screen: CGPreflightScreenCaptureAccess())
  }
  func allows(images: Bool) -> Bool { controls && escape && (!images || screen) }

  func granted(_ permission: Permission) -> Bool {
    switch permission {
    case .controls: return controls
    case .escape: return escape
    case .screen: return screen
    }
  }
}

enum Permission: CaseIterable {
  case controls, escape, screen

  var details: (String, String, String, String) {
    switch self {
    case .controls:
      return (
        "hand.tap", "Accessibility", "Read controls, click and type for you.", "Accessibility"
      )
    case .escape:
      return (
        "escape", "Input Monitoring", "Check Escape during a task so you can stop it.",
        "ListenEvent"
      )
    case .screen:
      return (
        "macwindow", "Screen Recording", "Use window images for hard-to-read controls.",
        "ScreenCapture"
      )
    }
  }
  func request(settings: Bool) {
    if settings {
      let link = "x-apple.systempreferences:com.apple.preference.security?Privacy_" + details.3
      NSWorkspace.shared.open(URL(string: link)!)
      return
    }
    switch self {
    case .controls:
      if AXIsProcessTrusted() {
        _ = CGRequestPostEventAccess()
      } else {
        let prompt = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        _ = AXIsProcessTrustedWithOptions([prompt: true] as CFDictionary)
      }
    case .escape:
      _ = CGRequestListenEventAccess()
    case .screen:
      _ = CGRequestScreenCaptureAccess()
    }
  }
}

final class SetupWindow: NSWindow {
  override func performKeyEquivalent(with event: NSEvent) -> Bool {
    let key = event.charactersIgnoringModifiers?.lowercased()
    if event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command {
      if key == "q" {
        NSApp.terminate(nil)
        return true
      }
      if key == "w" {
        performClose(nil)
        return true
      }
      if let editor = firstResponder as? NSTextView {
        if key == "v" {
          editor.pasteAsPlainText(nil)
          return true
        }
        if key == "a" {
          editor.selectAll(nil)
          return true
        }
      }
    }
    return super.performKeyEquivalent(with: event)
  }
}

private let cardColor = NSColor(srgbRed: 0.115, green: 0.132, blue: 0.156, alpha: 1)
private let edge = NSColor.white.withAlphaComponent(0.095)
private func card(_ view: NSView, _ frame: NSRect) -> Canvas {
  let result = Canvas(frame: frame)
  result.wantsLayer = true
  result.layer?.cornerRadius = 14
  result.layer?.backgroundColor = cardColor.cgColor
  result.layer?.borderWidth = 1
  result.layer?.borderColor = edge.cgColor
  view.addSubview(result)
  return result
}

@discardableResult
private func place<T: NSView>(_ child: T, _ parent: NSView, _ frame: NSRect) -> T {
  child.frame = frame
  parent.addSubview(child)
  return child
}

private func label(
  _ title: String, _ size: CGFloat, _ color: NSColor, _ weight: NSFont.Weight = .regular
)
  -> NSTextField
{
  let result = textField(title, size, color, weight)
  result.usesSingleLineMode = false
  result.lineBreakMode = .byWordWrapping
  result.maximumNumberOfLines = 0
  return result
}

private func setTitle(_ button: Button, _ text: String, _ ink: NSColor = white) {
  button.attributedTitle = NSAttributedString(
    string: text,
    attributes: [
      .font: NSFont.systemFont(ofSize: 12, weight: .semibold), .foregroundColor: ink,
    ])
  button.setAccessibilityLabel(text)
}

final class KeyRow: NSObject, NSTextFieldDelegate {
  let field = NSSecureTextField()
  let check = Button("Check")
  let remove = Button("Remove", fill: .clear, fg: gray)
  let provider: Provider
  private let saved: Bool
  var removed = false
  var changed: (() -> Void)?

  init(_ p: Provider, in parent: NSView, y: CGFloat, saved: Bool) {
    self.provider = p
    self.saved = saved
    super.init()
    let row = card(parent, box(32, y, 520, 100))
    place(label(p.name, 15, white, .semibold), row, box(15, 13, 135, 22))
    let link = place(Button("Get a key ↗", fill: .clear, fg: mint), row, box(421, 8, 88, 30))
    link.setAccessibilityLabel("Get an \(p.name) API key in your browser")
    link.invoke = { NSWorkspace.shared.open(p.dashboard) }
    if saved {
      place(remove, row, box(338, 8, 76, 30))
      remove.invoke = { [weak self] in
        guard let self else { return }
        removed.toggle()
        field.stringValue = ""
        refresh()
        changed?()
      }
    }
    let well = place(NSView(), row, box(16, 44, 395, 40))
    well.wantsLayer = true
    well.layer?.backgroundColor = bg.withAlphaComponent(1).cgColor
    well.layer?.cornerRadius = 8
    well.layer?.borderColor = edge.cgColor
    well.layer?.borderWidth = 1
    field.isBezeled = false
    field.drawsBackground = false
    field.isEditable = true
    field.font = .systemFont(ofSize: 14)
    field.textColor = white
    field.maximumNumberOfLines = 1
    field.cell?.isScrollable = true
    field.focusRingType = .default
    field.delegate = self
    field.setAccessibilityLabel(p.name + " API key")
    place(field, well, box(10, 9, 375, 21))
    place(check, row, box(421, 44, 83, 40))
    check.setAccessibilityLabel("Check \(p.name) API key")
    refresh()
  }

  func refresh() {
    setTitle(remove, removed ? "Undo" : "Remove", removed ? mint : gray)
    remove.setAccessibilityLabel(
      (removed ? "Undo removal of " : "Remove ") + provider.name + " key")
    field.isEnabled = !removed
    let placeholder =
      removed
      ? "Will be removed when saved"
      : (saved ? "Saved in Keychain  ·  Paste to replace" : "Paste your \(provider.name) API key")
    field.placeholderAttributedString = NSAttributedString(
      string: placeholder,
      attributes: [.foregroundColor: gray, .font: NSFont.systemFont(ofSize: 13)])
    check.isEnabled = !removed && (saved || !field.stringValue.isEmpty)
    check.alphaValue = check.isEnabled ? 1 : 0.55
  }
  func controlTextDidChange(_ obj: Notification) {
    refresh()
    changed?()
  }
  func value(saved: String?) -> String? {
    if removed { return nil }
    let text = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
    return text.isEmpty ? saved : text
  }
}

final class Setup: NSObject, NSWindowDelegate {
  enum Page { case keys, permissions }

  let window: SetupWindow
  let canvas = Canvas()
  var page: Page = .keys
  var saved: ProviderKeys
  var images: Bool
  var working = false
  var keyRows: [Provider: KeyRow] = [:]
  var permissionButtons: [Permission: Button] = [:]
  var requests = Set<Permission>()
  var checkTask: URLSessionDataTask?
  var checkId = UUID()
  var poll: Timer?
  let note = label("", 12, gray, .medium)
  let next = Button("Continue", fill: mint, fg: bg)
  let back = Button("Back")
  let imageToggle = NSButton(
    checkboxWithTitle: "Include target window images", target: nil, action: nil)
  let store: CredentialStore
  var readAccess: () -> AccessState
  var grant: (Permission, Bool) -> Void = { $0.request(settings: $1) }
  var onSaved: (() -> Void)?
  var onDone: ((ProviderKeys, Bool) -> Void)?
  var onClose: (() -> Void)?
  var hasConversation = false

  init(
    keys: ProviderKeys, images: Bool, store: CredentialStore,
    access: @escaping () -> AccessState = AccessState.current
  ) {
    saved = keys
    self.images = images
    self.store = store
    readAccess = access
    window = SetupWindow(
      contentRect: box(0, 0, 584, 540), styleMask: [.titled, .closable, .fullSizeContentView],
      backing: .buffered, defer: true)
    super.init()
    window.delegate = self
    window.title = "Set up Glide"
    window.isReleasedWhenClosed = false
    window.titlebarAppearsTransparent = true
    window.titleVisibility = .hidden
    window.isMovableByWindowBackground = true
    window.appearance = NSAppearance(named: .darkAqua)
    window.backgroundColor = bg.withAlphaComponent(1)
    window.contentView = canvas
    canvas.wantsLayer = true
    canvas.layer?.backgroundColor = bg.withAlphaComponent(1).cgColor
    window.sharingType = .none
    window.center()
    next.keyEquivalent = "\r"
    next.invoke = { [weak self] in self?.advance() }
    back.invoke = { [weak self] in self?.render(.keys) }
    imageToggle.target = self
    imageToggle.action = #selector(toggleImages)
  }

  func show(_ step: Page) {
    render(step)
    bringForward()
  }

  func bringForward() {
    #if !GLIDE_PREVIEW
      NSApp.activate()
      window.makeKeyAndOrderFront(nil)
      if page == .keys, let first = keyRows[.router]?.field { window.makeFirstResponder(first) }
    #endif
  }

  func forgetFields() {
    cancelCheck()
    for row in keyRows.values { row.field.stringValue = "" }
    keyRows.removeAll()
  }

  func finish() {
    poll?.invalidate()
    poll = nil
    forgetFields()
    saved.removeAll()
    window.orderOut(nil)
  }

  func windowShouldClose(_ sender: NSWindow) -> Bool { !working }
  func windowWillClose(_ notification: Notification) {
    finish()
    onClose?()
  }
  func windowDidBecomeKey(_ notification: Notification) {
    if page == .permissions { refresh() }
  }

  func render(_ step: Page) {
    poll?.invalidate()
    poll = nil
    forgetFields()
    permissionButtons.removeAll()
    window.makeFirstResponder(nil)
    canvas.subviews.forEach { $0.removeFromSuperview() }
    page = step
    place(Mark(), canvas, box(34, 38, 22, 22))
    place(textField("Glide", 17, white, .semibold), canvas, box(64, 37, 130, 26))
    let progress = textField(page == .keys ? "1 of 2" : "2 of 2", 12, gray, .medium)
    progress.alignment = .right
    place(progress, canvas, box(398, 40, 65, 20))
    for i in 0...1 {
      let line = place(NSView(), canvas, box(476 + CGFloat(i * 41), 47, 35, 4))
      line.wantsLayer = true
      line.layer?.cornerRadius = 2
      line.layer?.backgroundColor = (i == 0 || page == .permissions ? mint : secondary).cgColor
    }
    let heading = page == .keys ? "Connect your models" : "Give Glide access"
    place(textField(heading, 26, white, .semibold), canvas, box(30, 79, 524, 36))
    let subtitle =
      page == .keys
      ? "Use either provider, or add both for Quick mode. Your providers bill you for requests and may receive visible app content."
      : "Choose Allow, then turn on Glide in Privacy & Security. Glide checks for changes here automatically."
    place(label(subtitle, 14, gray), canvas, box(31, 121, 521, 44))
    place(note, canvas, box(32, 423, 520, 43))
    note.textColor = gray
    note.stringValue = ""
    place(next, canvas, box(384, 471, 168, 40))
    if page == .keys { renderKeys() } else { renderPermissions() }
    window.recalculateKeyViewLoop()
  }

  func renderKeys() {
    for (i, p) in Provider.allCases.enumerated() {
      let row = KeyRow(p, in: canvas, y: 173 + CGFloat(i * 111), saved: saved[p.rawValue] != nil)
      keyRows[p] = row
      row.changed = { [weak self] in self?.keysEdited() }
      row.check.invoke = { [weak self] in self?.check(p) }
    }
    let lock = NSImageView(
      image: NSImage(systemSymbolName: "lock.fill", accessibilityDescription: nil)!)
    lock.contentTintColor = mint
    place(lock, canvas, box(32, 398, 16, 16))
    place(
      textField(
        "Stored in your Mac’s Keychain. Check verifies a key without running a task.",
        12, gray), canvas, box(53, 397, 500, 20))
    let cancel = place(
      Button(saved.isEmpty ? "Quit Glide" : "Close"), canvas, box(32, 471, 110, 40))
    cancel.invoke = { [weak self] in self?.window.performClose(nil) }
    keysEdited()
  }

  func cancelCheck() {
    checkId = UUID()
    checkTask?.cancel()
    checkTask = nil
  }

  func check(_ provider: Provider) {
    guard !working, let key = keyRows[provider]?.value(saved: saved[provider.rawValue]),
      Provider.valid(key)
    else {
      feedback("Paste a valid \(provider.name) key first.", danger)
      return
    }
    cancelCheck()
    let id = checkId
    feedback("Checking \(provider.name)…", gray)
    checkTask = KeyCheck().check(provider, key: key) { [weak self] message, ok in
      guard let self, id == checkId else { return }
      feedback(provider.name + " · " + message, ok ? mint : danger)
      checkTask = nil
    }
  }

  func feedback(_ message: String, _ color: NSColor) {
    note.stringValue = message
    note.textColor = color
  }

  var edited: ProviderKeys {
    var result = ProviderKeys()
    for (p, row) in keyRows { result[p.rawValue] = row.value(saved: saved[p.rawValue]) }
    return result
  }

  func keysEdited() {
    cancelCheck()
    let draft = edited
    let removingAll = draft.isEmpty && !saved.isEmpty
    let changed = draft != saved
    enableNext(
      removingAll ? "Remove saved keys" : (changed ? "Save & Continue" : "Continue"),
      (!draft.isEmpty || removingAll) && !working)
    if changed && hasConversation {
      feedback(
        "Saving new keys will end the current conversation. Your unsent draft stays.", danger)
    } else if removingAll {
      feedback("This will remove Glide’s saved keys from Keychain.", danger)
    } else {
      let profile = Provider.profile(draft)
      let description = [
        "quick": "Quick mode  ·  OpenRouter for routine steps, OpenAI for harder ones.",
        "direct": "Direct mode  ·  Tasks use OpenAI only.",
        "router": "OpenRouter only  ·  Tasks use DeepSeek and Tencent.",
      ]
      feedback(description[profile ?? ""] ?? "Add at least one API key to continue.", gray)
    }
  }

  func enableNext(_ title: String, _ on: Bool) {
    setTitle(next, title, on ? bg : gray)
    next.layer?.backgroundColor = (on ? mint : secondary).cgColor
    next.isEnabled = on
    next.alphaValue = 1
  }

  func advance() {
    guard !working else { return }
    if page == .permissions {
      guard !saved.isEmpty, readAccess().allows(images: images) else {
        refresh()
        return
      }
      onDone?(saved, images)
      return
    }
    let desired = edited
    if desired.isEmpty && saved.isEmpty { return }
    guard Provider.validKeys(desired) else {
      feedback("Check the key format. Paste just the key, with no spaces or quotes.", danger)
      return
    }
    if desired == saved {
      render(.permissions)
      return
    }
    cancelCheck()
    working = true
    enableNext("Saving…", false)
    for row in keyRows.values {
      row.field.isEnabled = false
      row.remove.isEnabled = false
      row.check.isEnabled = false
    }
    let vault = store
    DispatchQueue.global(qos: .userInitiated).async { [self] in
      let result = Result { try vault.save(desired) }
      DispatchQueue.main.async { [self] in
        working = false
        switch result {
        case .success:
          saved = desired
          hasConversation = false
          onSaved?()
          if desired.isEmpty {
            render(.keys)
            feedback("Keys removed from Keychain.", mint)
          } else {
            render(.permissions)
          }
        case .failure(let error):
          for row in keyRows.values {
            row.remove.isEnabled = true
            row.refresh()
          }
          keysEdited()
          feedback((error as? VaultError)?.hint ?? "Couldn’t save to Keychain. Try again.", danger)
        }
      }
    }
  }

  func renderPermissions() {
    for (i, p) in Permission.allCases.enumerated() {
      let (symbol, name, purpose, _) = p.details
      let row = card(canvas, box(32, 172 + CGFloat(i * 73), 520, 64))
      let icon = NSImageView(
        image: NSImage(systemSymbolName: symbol, accessibilityDescription: nil)!)
      icon.symbolConfiguration = .init(pointSize: 19, weight: .medium)
      icon.contentTintColor = mint
      place(icon, row, box(14, 17, 31, 30))
      place(textField(name, 14, white, .semibold), row, box(54, 12, 335, 20))
      place(textField(purpose, 12, gray), row, box(54, 34, 345, 19))
      let button = place(Button("Allow"), row, box(405, 14, 99, 36))
      button.invoke = { [weak self] in
        guard let self else { return }
        let previouslyAsked = !requests.insert(p).inserted
        grant(p, previouslyAsked)
        refresh()
      }
      permissionButtons[p] = button
    }
    imageToggle.state = images ? .on : .off
    imageToggle.attributedTitle = NSAttributedString(
      string: "Include target window images",
      attributes: [
        .foregroundColor: white, .font: NSFont.systemFont(ofSize: 13, weight: .medium),
      ])
    place(imageToggle, canvas, box(32, 393, 380, 23))
    place(back, canvas, box(32, 471, 97, 40))
    let quit = place(Button("Quit Glide", fill: .clear, fg: gray), canvas, box(138, 471, 91, 40))
    quit.invoke = { NSApp.terminate(nil) }
    refresh()
    poll = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
      self?.refresh()
    }
  }
  @objc func toggleImages() {
    images = imageToggle.state == .on
    refresh()
  }

  func refresh() {
    guard page == .permissions else { return }
    let access = readAccess()
    for (p, button) in permissionButtons {
      let skip = p == .screen && !images
      let granted = access.granted(p)
      let title =
        skip ? "Off" : (granted ? "Allowed ✓" : (requests.contains(p) ? "Settings…" : "Allow"))
      button.isEnabled = !skip && !granted
      setTitle(button, title, skip ? gray : (granted ? mint : white))
      button.setAccessibilityLabel(p.details.1 + ", " + title)
    }
    let ready = access.allows(images: images)
    enableNext("Open Glide", ready && !saved.isEmpty)
    if ready {
      feedback("Ready. Use the menu bar plane to show Glide. Press Escape to stop a task.", mint)
    } else if !requests.isEmpty {
      feedback(
        "Still waiting? Confirm Glide is enabled in Settings, then quit Glide and reopen it from Applications.",
        gray)
    } else if !images {
      feedback(
        "Text only. Glide can read visible controls and text, but some apps may need images.", gray)
    } else {
      feedback(
        "Images may go to your providers during a task. Turn them off above to skip Screen Recording. Glide doesn’t record audio.",
        gray)
    }
  }
}
