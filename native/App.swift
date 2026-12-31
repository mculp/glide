import AppKit

struct SubmittedDraft {
  let text: String
  let continuation: String
  let replying: Bool
  let needsAnswer: Bool
  let interrupted: Bool
}

extension Host {
  func restoreBlockedDraft(_ missing: [String]) {
    guard let draft = submitted else { return }
    submitted = nil
    running = false
    paused = false
    entry.string = draft.text
    continuation = draft.continuation
    replying = draft.replying
    needsAnswer = draft.needsAnswer
    interrupted = draft.interrupted
    caption = "Permissions needed"
    let names = missing.joined(separator: ", ")
    finalText =
      "Nothing ran. Check \(names) for Glide under Privacy & Security. If already enabled, save your draft and reopen Glide."
    baseText = finalText
    present()
  }

  func installed() -> Bool {
    let app = Bundle.main.bundleURL
    let disk = (try? app.resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly == true
    guard disk && (app.path.hasPrefix("/Volumes/") || app.path.contains("/AppTranslocation/"))
    else { return true }
    let warning = NSAlert()
    warning.messageText = "Install Glide in Applications"
    warning.informativeText =
      "Drag Glide into Applications in Finder. Eject the disk image, then open Glide from Applications so macOS can remember its permissions."
    warning.addButton(withTitle: "Quit Glide")
    NSApp.activate()
    warning.runModal()
    NSApp.terminate(nil)
    return false
  }

  func takeLock() -> Bool {
    while lockFile < 0 || flock(lockFile, LOCK_EX | LOCK_NB) != 0 {
      let another = NSRunningApplication.runningApplications(
        withBundleIdentifier: "com.mculp.glide"
      )
      .contains { $0.processIdentifier != getpid() }
      if another {
        DistributedNotificationCenter.default().postNotificationName(
          .init("local.glide.show"), object: nil, userInfo: nil, deliverImmediately: true)
      } else if lockFile >= 0 {
        let alert = NSAlert()
        alert.messageText = "An earlier Glide panel is open"
        alert.informativeText =
          "Finish your current task, then choose Quit Glide from the sliders on the old panel. Your existing session will stay open until you quit it."
        alert.addButton(withTitle: "Try Again")
        alert.addButton(withTitle: "Quit New Copy")
        NSApp.activate()
        if alert.runModal() == .alertFirstButtonReturn { continue }
      } else {
        let alert = NSAlert()
        alert.messageText = "Glide can’t start a local session"
        alert.informativeText =
          "Check that your Mac has space for temporary files and reopen Glide."
        alert.runModal()
      }
      NSApp.terminate(nil)
      return false
    }
    return true
  }

  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
    if panel != nil && !running { present() }
    return true
  }

  func configureEngine(_ p: Process) {
    let bundle = Bundle.main.bundleURL
    p.executableURL = bundle.appendingPathComponent("Contents/Helpers/GlideEngine")
    p.currentDirectoryURL = bundle.appendingPathComponent("Contents/Resources")
    p.arguments = []
    p.environment = [
      "HOME": NSHomeDirectory(), "USER": NSUserName(), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
      "TMPDIR": NSTemporaryDirectory(), "LANG": "en_US.UTF-8",
    ]
  }

  func saveImagePreference() {
    #if !GLIDE_PREVIEW
      UserDefaults.standard.set(images, forKey: "allowWindowImages")
    #endif
  }

  func startApp() {
    UserDefaults.standard.register(defaults: ["allowWindowImages": true])
    images = UserDefaults.standard.bool(forKey: "allowWindowImages")
    openSetup(page: nil)
  }

  // Read keys only for startup or a deliberate visit to settings. Never give
  // the worker a task while the key fields are visible or being edited.
  func openSetup(page: Setup.Page?, enableImages: Bool = false) {
    guard !running && !askingChat && !openingSetup && !exiting else { return }
    if let setup {
      setup.bringForward()
      return
    }
    openingSetup = true
    panel.orderOut(nil)
    guidance.clear()
    let vault = store
    DispatchQueue.global(qos: .userInitiated).async { [self] in
      let result = Result { try vault.read() }
      DispatchQueue.main.async { [self] in
        guard !exiting else { return }
        openingSetup = false
        switch result {
        case .success(let keys):
          if page == nil && !keys.isEmpty && UserDefaults.standard.bool(forKey: "completedSetup")
            && readAccess().allows(images: images)
          {
            connect(keys: keys, images: images)
          } else {
            let step = keys.isEmpty ? Setup.Page.keys : (page ?? .permissions)
            displaySetup(keys: keys, page: step, includeImages: images || enableImages)
          }
        case .failure(let error):
          let alert = NSAlert()
          alert.messageText = "Glide couldn’t read your API keys"
          alert.informativeText = (error as? VaultError)?.hint ?? "Check your login keychain."
          alert.addButton(withTitle: "Try Again")
          alert.addButton(withTitle: worker == nil ? "Quit Glide" : "Cancel")
          NSApp.activate()
          if alert.runModal() == .alertFirstButtonReturn {
            openSetup(page: page, enableImages: enableImages)
          } else {
            closeSetup()
          }
        }
      }
    }
  }

  func displaySetup(keys: ProviderKeys, page: Setup.Page, includeImages: Bool) {
    let setup = Setup(keys: keys, images: includeImages, store: store, access: readAccess)
    setup.hasConversation = !continuation.isEmpty || !originalRequest.isEmpty
    setup.onSaved = { [weak self] in self?.disconnect() }
    setup.onDone = { [weak self] keys, images in self?.connect(keys: keys, images: images) }
    setup.onClose = { [weak self] in self?.closeSetup() }
    self.setup = setup
    setup.show(page)
  }

  func closeSetup() {
    setup = nil
    if worker == nil {
      NSApp.terminate(nil)
    } else {
      NSApp.deactivate()
      present()
    }
  }

  func disconnect() {
    guard !running && !askingChat else { return }
    if worker?.isRunning == true {
      send(["op": "shutdown"])
      try? pipe?.fileHandleForWriting.close()
    }
    worker = nil
    pipe = nil
    incoming.removeAll()
    submitted = nil
    access = [:]
    ready = false
    finalText = ""
    clearTask(draft: entry.string, show: false)
  }

  func connect(keys: ProviderKeys, images: Bool) {
    guard let match = Provider.profile(keys), Provider.validKeys(keys) else { return }
    setup?.finish()
    setup = nil
    self.images = images
    saveImagePreference()
    #if !GLIDE_PREVIEW
      UserDefaults.standard.set(true, forKey: "completedSetup")
      if NSApp.isActive { NSApp.deactivate() }
    #endif
    if worker == nil || worker?.isRunning != true {
      profile = match
      finalText = ""
      launch(keys: keys)
    }
    present()
  }
}
