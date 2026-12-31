// Compiled only for tests. Use a private copy of the bundle, mock Keychain,
// simulated permission results and an actual worker. Never order a window in.
import AppKit

private final class MemoryStore: CredentialStore {
  var saved = ProviderKeys()
  var writes = 0
  var fail = false
  func read() throws -> ProviderKeys { saved }
  func save(_ keys: ProviderKeys) throws {
    if fail { throw VaultError(code: errSecAuthFailed) }
    saved = keys
    writes += 1
  }
}

private func spin(_ condition: () -> Bool) {
  let until = Date(timeIntervalSinceNow: 7)
  while !condition() && Date() < until {
    RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.02))
  }
  precondition(condition(), "Offscreen setup timed out")
}

private func takeImage(_ setup: Setup, _ name: String) {
  let view = setup.canvas
  view.layoutSubtreeIfNeeded()
  precondition(view.frame.size == NSSize(width: 584, height: 540))
  precondition(!setup.window.isVisible)
  let image = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
  view.cacheDisplay(in: view.bounds, to: image)
  let dir = URL(fileURLWithPath: CommandLine.arguments.last!, isDirectory: true)
  try! image.representation(using: .png, properties: [:])!.write(
    to: dir.appendingPathComponent(name))
}

extension Host {
  func snapshot() {
    let store = MemoryStore()
    self.store = store
    var permissions = AccessState(controls: false, escape: false, screen: false)
    readAccess = { permissions }
    let router = "pretend-openrouter"
    let ai = "pretend-openai"
    precondition(Provider.validKeys(["router": router]))
    for bad in [
      "", "a", "x\nnope1234", "abc 12345", "nonASCII🙂", String(repeating: "q", count: 1025),
    ] {
      precondition(!Provider.valid(bad))
    }
    precondition(!Provider.validKeys(["spoof": ai]))
    precondition(KeyCheck.verdict(200).1 && !KeyCheck.verdict(401).1 && !KeyCheck.verdict(302).1)
    for state in 0..<8 {
      let access = AccessState(
        controls: state & 1 > 0, escape: state & 2 > 0, screen: state & 4 > 0)
      precondition(access.allows(images: true) == (state == 7))
      precondition(access.allows(images: false) == (state & 3 == 3))
    }
    startApp()
    spin { self.setup != nil }
    let start = setup!
    precondition(start.page == .keys && !start.next.isEnabled && !ready && worker == nil)
    takeImage(start, "keys.png")
    let field = start.keyRows[.router]!.field
    field.stringValue = "invalid key"
    start.advance()
    precondition(store.writes == 0 && !start.working && start.page == .keys)
    store.fail = true
    field.stringValue = " \(router)\n"
    start.advance()
    spin { !start.working }
    precondition(
      start.page == .keys && store.saved.isEmpty && start.note.stringValue.contains("denied"))
    store.fail = false
    start.advance()
    spin { !start.working }
    precondition(store.saved == ["router": router] && field.stringValue.isEmpty)
    precondition(start.page == .permissions && !start.next.isEnabled && !ready && worker == nil)
    takeImage(start, "permissions.png")
    var requests = [Bool]()
    start.grant = { p, again in
      precondition(p == .controls)
      requests.append(again)
    }
    start.permissionButtons[.controls]!.invoke?()
    start.permissionButtons[.controls]!.invoke?()
    precondition(requests == [false, true])
    permissions = AccessState(controls: true, escape: true, screen: false)
    start.refresh()
    precondition(!start.next.isEnabled)
    start.advance()
    precondition(worker == nil)
    start.imageToggle.state = .off
    start.toggleImages()
    precondition(start.next.isEnabled && !start.permissionButtons[.screen]!.isEnabled)
    takeImage(start, "text-only.png")
    start.advance()
    spin { self.ready }
    precondition(!images && profile == "router" && worker?.isRunning == true)
    precondition(worker?.environment?["OPENAI_API_KEY"] == nil && worker?.arguments == [])
    let first = worker
    entry.string = "A draft for the user"
    permissions = AccessState(controls: false, escape: true, screen: true)
    submit()
    spin { self.setup != nil }
    let repair = setup!
    precondition(!running && !repair.next.isEnabled && entry.string == "A draft for the user")
    permissions = AccessState(controls: true, escape: true, screen: true)
    repair.refresh()
    repair.advance()
    precondition(ready && setup == nil && worker === first)
    openSetup(page: .keys)
    spin { self.setup != nil }
    let replace = setup!
    precondition(replace.keyRows[.router]!.field.stringValue.isEmpty)
    precondition(replace.keyRows[.router]!.field.placeholderString?.contains(router) != true)
    replace.keyRows[.openai]!.field.stringValue = ai
    replace.keyRows[.openai]!.controlTextDidChange(
      Notification(name: NSControl.textDidChangeNotification))
    precondition(replace.keyRows[.openai]!.check.isEnabled)
    takeImage(replace, "replace.png")
    replace.advance()
    spin { !replace.working }
    precondition(store.saved == ["openai": ai, "router": router] && worker == nil)
    precondition(entry.string == "A draft for the user")
    replace.imageToggle.state = .on
    replace.toggleImages()
    takeImage(replace, "ready.png")
    replace.advance()
    spin { self.ready }
    precondition(images && profile == "quick" && worker !== first)
    openSetup(page: .keys)
    spin { self.setup != nil }
    let remove = setup!
    let row = remove.keyRows[.router]!
    row.remove.invoke?()
    precondition(remove.edited == ["openai": ai])
    row.remove.invoke?()
    precondition(remove.edited == store.saved)
    row.remove.invoke?()
    remove.advance()
    spin { !remove.working }
    remove.advance()
    spin { self.ready }
    precondition(profile == "direct" && store.saved == ["openai": ai])
    openSetup(page: .keys)
    spin { self.setup != nil }
    let delete = setup!
    delete.keyRows[.openai]!.remove.invoke?()
    delete.advance()
    spin { !delete.working }
    precondition(store.saved.isEmpty && store.writes == 4)
    precondition(worker == nil && !ready && delete.page == .keys)
    delete.finish()
    setup = nil
    ready = true
    pipe = Pipe()
    entry.string = "My unsent clarification"
    continuation = "resume-token"
    replying = true
    needsAnswer = true
    submit()
    precondition(running && entry.string.isEmpty && continuation.isEmpty)
    receive(Data("{\"event\":\"permission_denied\",\"missing\":[\"Accessibility\"]}\n".utf8))
    precondition(!running && entry.string == "My unsent clarification")
    precondition(replying && needsAnswer && continuation == "resume-token")
    precondition(finalText.contains("Accessibility"))
    submit()
    precondition(running && submitted?.continuation == "resume-token")
    receive(Data("{\"event\":\"progress\"}\n".utf8))
    precondition(submitted == nil)
    precondition(!panel.isVisible && NSApp.windows.allSatisfy { !$0.isVisible })
    print(
      "PASS • setup, Keychain errors, edit/remove, three profiles, permission gate, worker recovery and no visible windows"
    )
    NSApp.terminate(nil)
  }
}
