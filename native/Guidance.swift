import AppKit
import QuartzCore

// AppKit uses bottom-left global coordinates. Accessibility and Quartz use the
// upper-left of the primary screen, including negative coordinates on other displays.
enum ScreenSpace {
  static var originY: CGFloat { NSScreen.screens.first?.frame.maxY ?? 0 }
  static func appPoint(_ p: CGPoint, top: CGFloat = originY) -> CGPoint {
    CGPoint(x: p.x, y: top - p.y)
  }
  static func quartz(_ frame: CGRect, top: CGFloat = originY) -> CGRect {
    CGRect(x: frame.minX, y: top - frame.maxY, width: frame.width, height: frame.height)
  }
  static func local(_ frame: CGRect, in display: CGRect) -> CGRect {
    let space = quartz(display)
    return frame.offsetBy(dx: -space.minX, dy: -space.minY)
  }
  // Keep the tip beside the target, with the body on the same display. The
  // frame deliberately excludes the location the app will hit-test.
  static func pointer(at a: CGPoint, in display: CGRect) -> (frame: CGRect, left: Bool, up: Bool) {
    let left = a.x + 37 > display.maxX
    let up = a.y - 37 < display.minY
    return (
      CGRect(x: a.x + (left ? -37 : 1), y: a.y + (up ? 1 : -37), width: 36, height: 36), left, up
    )
  }
  static func point(_ value: Any?) -> CGPoint? {
    guard let a = value as? [NSNumber], a.count == 2, a.allSatisfy({ $0.doubleValue.isFinite })
    else { return nil }
    return CGPoint(x: a[0].doubleValue, y: a[1].doubleValue)
  }
  static func rectangle(_ value: Any?) -> CGRect? {
    guard let a = value as? [NSNumber], a.count == 4, a.allSatisfy({ $0.doubleValue.isFinite }),
      a[2].doubleValue > 0, a[3].doubleValue > 0
    else { return nil }
    return CGRect(
      x: a[0].doubleValue, y: a[1].doubleValue, width: a[2].doubleValue, height: a[3].doubleValue)
  }
}

struct Pin {
  let pid: pid_t
  let number: CGWindowID
  let window: CGRect
  let region: CGRect
  let pieces: [CGRect]
  let point: CGPoint
  let text: String
  init?(_ message: [String: Any], cursor: Bool = false) {
    guard let pid = message["pid"] as? NSNumber, pid.int32Value > 0,
      let id = message["number"] as? NSNumber, id.uint32Value > 0,
      let box = ScreenSpace.rectangle(message["box"]),
      let pt = ScreenSpace.point(message["point"]), box.contains(pt),
      let words = cursor ? "" : message["caption"] as? String, cursor || !words.isEmpty
    else { return nil }
    self.pid = pid.int32Value
    number = id.uint32Value
    window = box
    point = pt
    region =
      (ScreenSpace.rectangle(message["region"])
      ?? CGRect(origin: pt, size: CGSize(width: 1, height: 1))).intersection(box)
    if region.isEmpty { return nil }
    let sections = (message["regions"] as? [Any] ?? []).prefix(12)
      .compactMap(ScreenSpace.rectangle)
      .map { $0.intersection(box) }.filter { !$0.isEmpty }
    pieces = sections.isEmpty ? [region] : sections
    text = String(words.prefix(125))
  }

  func isCurrent(background: Bool = false, covering: CGRect? = nil) -> Bool {
    guard background || NSWorkspace.shared.frontmostApplication?.processIdentifier == pid,
      let windows = CGWindowListCopyWindowInfo(
        [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
    else { return false }
    return isVisible(in: windows, background: background, covering: covering) {
      // Some screen-wide overlays have a transparent canvas with an opaque
      // window alpha. Only allow it through if our target still wins hit testing.
      var hit: AXUIElement?
      var owner: pid_t = 0
      let system = AXUIElementCreateSystemWide()
      AXUIElementSetMessagingTimeout(system, 0.06)
      return AXUIElementCopyElementAtPosition(
        system, Float(point.x), Float(point.y), &hit) == .success
        && hit.map { AXUIElementGetPid($0, &owner) == .success } == true && owner == pid
    }
  }
  func isVisible(
    in windows: [[String: Any]], background: Bool, covering: CGRect? = nil,
    hitMatches: () -> Bool = { false }
  ) -> Bool {
    var checkOverlay = false
    for item in windows {
      guard let owner = item[kCGWindowOwnerPID as String] as? NSNumber,
        let layer = item[kCGWindowLayer as String] as? NSNumber,
        let windowNumber = item[kCGWindowNumber as String] as? NSNumber,
        let info = item[kCGWindowBounds as String] as? [String: Any],
        let r = CGRect(dictionaryRepresentation: info as CFDictionary)
      else { continue }
      let visible = (item[kCGWindowAlpha as String] as? NSNumber)?.doubleValue != 0
      if owner.int32Value == pid && windowNumber.uint32Value == number {
        return layer.intValue == 0 && abs(window.minX - r.minX) <= 1
          && abs(window.minY - r.minY) <= 1
          && abs(window.width - r.width) <= 1 && abs(window.height - r.height) <= 1
          && visible && (!checkOverlay || hitMatches())
      }
      if !visible { continue }
      if owner.int32Value == ProcessInfo.processInfo.processIdentifier { continue }
      if !background && layer.intValue != 0 { continue }
      if !background && owner.int32Value == pid { return false }
      if background && layer.intValue > 0 && r.contains(window) && owner.int32Value != pid {
        checkOverlay = true
        continue
      }
      if r.contains(point) || pieces.contains(where: { r.intersects($0) })
        || (covering.map { r.intersects($0) } ?? false)
      {
        return false
      }
    }
    return false
  }
}

final class Glass: NSPanel {
  override var canBecomeKey: Bool { false }
  override var canBecomeMain: Bool { false }
  init(_ content: NSView) {
    super.init(
      contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered,
      defer: false)
    isReleasedWhenClosed = false
    level = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue + 1)
    isOpaque = false
    hasShadow = false
    backgroundColor = .clear
    ignoresMouseEvents = true
    hidesOnDeactivate = false
    collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
    animationBehavior = .none
    contentView = content
    content.setAccessibilityElement(false)
    setAccessibilityElement(false)
  }
}

private let ink = NSColor(srgbRed: 0.042, green: 0.10, blue: 0.123, alpha: 1)
private let pen = NSColor(srgbRed: 0.16, green: 0.86, blue: 0.75, alpha: 1)
private func setInkShadow(_ blur: CGFloat, dy: CGFloat, alpha: CGFloat) {
  let s = NSShadow()
  s.shadowBlurRadius = blur
  s.shadowOffset = NSSize(width: 0, height: dy)
  s.shadowColor = NSColor.black.withAlphaComponent(alpha)
  s.set()
}

final class GlideArrow: NSView {
  override var isFlipped: Bool { true }
  var left = false
  var up = false
  override func draw(_ dirtyRect: NSRect) {
    NSGraphicsContext.saveGraphicsState()
    defer { NSGraphicsContext.restoreGraphicsState() }
    if left || up, let c = NSGraphicsContext.current?.cgContext {
      c.translateBy(x: left ? bounds.width : 0, y: up ? bounds.height : 0)
      c.scaleBy(x: left ? -1 : 1, y: up ? -1 : 1)
    }
    NSGraphicsContext.saveGraphicsState()
    setInkShadow(3, dy: -1, alpha: 0.4)
    let arrow = NSBezierPath()
    arrow.move(to: NSPoint(x: 4, y: 4))
    arrow.line(to: NSPoint(x: 30, y: 15))
    arrow.line(to: NSPoint(x: 18, y: 18))
    arrow.line(to: NSPoint(x: 13, y: 30))
    arrow.close()
    arrow.lineJoinStyle = .round
    arrow.lineWidth = 3.5
    NSColor.white.setStroke()
    arrow.stroke()
    ink.setFill()
    arrow.fill()
    NSGraphicsContext.restoreGraphicsState()
    let accent = NSBezierPath()
    accent.move(to: NSPoint(x: 6.9, y: 7.2))
    accent.line(to: NSPoint(x: 25, y: 14.8))
    accent.line(to: NSPoint(x: 16.3, y: 16.5))
    accent.close()
    pen.setFill()
    accent.fill()
  }
}

final class CalloutCanvas: NSView {
  override var isFlipped: Bool { true }
  var target = CGRect.zero, available = CGRect.zero, avoid = CGRect.zero
  var pieces: [CGRect] = []
  var text = ""
  var bubble = CGRect.zero
  var arrowToRight = true
  var style: [NSAttributedString.Key: Any] {
    let paragraph = NSMutableParagraphStyle()
    paragraph.lineBreakMode = .byWordWrapping
    paragraph.lineSpacing = 2
    return [
      .font: NSFont.systemFont(ofSize: 17, weight: .medium), .foregroundColor: ink,
      .paragraphStyle: paragraph,
    ]
  }
  func arrange() {
    let screen = available.insetBy(dx: 13, dy: 13)
    let limit = min(310, screen.width - 40)
    let size = (text as NSString).boundingRect(
      with: NSSize(width: max(60, limit), height: 800),
      options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: style
    ).size
    let w = min(screen.width, max(102, ceil(size.width) + 37))
    let h = min(screen.height, max(48, ceil(size.height) + 26))
    func fit(_ x: CGFloat, _ y: CGFloat) -> CGRect {
      return CGRect(
        x: min(max(screen.minX, x), screen.maxX - w), y: min(max(screen.minY, y), screen.maxY - h),
        width: w, height: h
      ).integral
    }
    let options = [
      fit(target.maxX + 32, target.midY - h / 2), fit(target.minX - 32 - w, target.midY - h / 2),
      fit(target.midX - w / 2, target.maxY + 29), fit(target.midX - w / 2, target.minY - h - 29),
      fit(target.maxX + 32, target.minY), fit(target.minX - 32 - w, target.minY),
    ]
    func area(_ r: CGRect) -> CGFloat { r.isNull ? 0 : r.width * r.height }
    func loss(_ r: CGRect) -> CGFloat {
      area(r.intersection(avoid.insetBy(dx: -6, dy: -6))) * 3
        + area(r.intersection(target.insetBy(dx: -23, dy: -18)))
    }
    bubble = options.min { loss($0) < loss($1) } ?? .zero
    arrowToRight = bubble.midX >= target.midX
    needsDisplay = true
  }
  private func stroke(_ p: NSBezierPath) {
    p.lineCapStyle = .round
    p.lineJoinStyle = .round
    ink.withAlphaComponent(0.42).setStroke()
    p.lineWidth = 5.5
    p.stroke()
    pen.setStroke()
    p.lineWidth = 3.5
    p.stroke()
  }
  private func drawMarker(_ target: CGRect) {
    let r = target.insetBy(dx: -6, dy: -5)
    if target.height <= 4 && target.width <= 4 {
      let ring = NSBezierPath(
        ovalIn: CGRect(x: target.midX - 13, y: target.midY - 13, width: 26, height: 26))
      stroke(ring)
      pen.setFill()
      NSBezierPath(ovalIn: CGRect(x: target.midX - 3, y: target.midY - 3, width: 6, height: 6))
        .fill()
    } else {
      // Two hand-drawn brackets leave the actual contents visible.
      for side in [-1.0, 1.0] as [CGFloat] {
        let x = side > 0 ? r.maxX : r.minX
        if x < bounds.minX + 2 || x > bounds.maxX - 2 { continue }
        let hook = min(15, r.width / 4)
        let p = NSBezierPath()
        p.move(to: CGPoint(x: x - side * hook, y: r.minY + 0.5))
        p.line(to: CGPoint(x: x, y: r.minY))
        p.curve(
          to: CGPoint(x: x - 0.5 * side, y: r.maxY),
          controlPoint1: CGPoint(x: x + side * 1.8, y: r.minY + r.height * 0.32),
          controlPoint2: CGPoint(x: x + side * 0.6, y: r.maxY - r.height * 0.27))
        p.line(to: CGPoint(x: x - side * hook, y: r.maxY - 0.8))
        stroke(p)
      }
    }
  }
  override func draw(_ dirtyRect: NSRect) {
    guard !text.isEmpty else { return }
    for part in pieces.isEmpty ? [target] : pieces { drawMarker(part) }
    let r = target.insetBy(dx: -6, dy: -5)
    let p = NSBezierPath(roundedRect: bubble, xRadius: 18, yRadius: 18)
    let tail = NSBezierPath()
    if bubble.minX >= r.maxX || bubble.maxX <= r.minX {
      let x = arrowToRight ? bubble.minX : bubble.maxX
      let y = min(bubble.maxY - 17, max(bubble.minY + 17, r.midY))
      let d: CGFloat = arrowToRight ? 1 : -1
      tail.move(to: CGPoint(x: x + d * 2, y: y - 8))
      tail.line(to: CGPoint(x: x - d * 11, y: y + 1))
      tail.line(to: CGPoint(x: x + d * 2, y: y + 8))
    } else {
      let below = bubble.midY > target.midY
      let y = below ? bubble.minY : bubble.maxY
      let x = min(bubble.maxX - 22, max(bubble.minX + 22, r.midX))
      tail.move(to: CGPoint(x: x - 8, y: y + (below ? 2 : -2)))
      tail.line(to: CGPoint(x: x, y: y + (below ? -10 : 10)))
      tail.line(to: CGPoint(x: x + 8, y: y + (below ? 2 : -2)))
    }
    tail.close()
    p.append(tail)
    NSGraphicsContext.saveGraphicsState()
    setInkShadow(11, dy: -3, alpha: 0.28)
    NSColor.white.setFill()
    p.fill()
    NSGraphicsContext.restoreGraphicsState()
    NSColor.white.setFill()
    tail.fill()
    (text as NSString).draw(
      with: bubble.insetBy(dx: 17, dy: 12), options: [.usesLineFragmentOrigin, .usesFontLeading],
      attributes: style)
  }
}

final class Guidance {
  let arrow = GlideArrow(frame: .zero)
  let art = CalloutCanvas(frame: .zero)
  lazy var cursor = Glass(arrow)
  lazy var note = Glass(art)
  private var cursorTimer: Timer?
  private var timer: Timer?
  private var observation: Any?
  private var pin: Pin?
  var anchor: CGPoint? { pin?.point }
  var enabled = true
  func clear() {
    if let observation {
      NSEvent.removeMonitor(observation)
      self.observation = nil
    }
    cursorTimer?.invalidate()
    timer?.invalidate()
    cursor.orderOut(nil)
    note.orderOut(nil)
    pin = nil
    art.text = ""
    art.pieces = []
  }
  func aim(_ p: CGPoint, over window: Pin? = nil) {
    guard enabled else { return }
    let a = ScreenSpace.appPoint(p)
    cursorTimer?.invalidate()
    guard let display = NSScreen.screens.first(where: { ScreenSpace.quartz($0.frame).contains(p) })
    else {
      cursor.orderOut(nil)
      return
    }
    let available =
      window.map { ScreenSpace.quartz($0.window).intersection(display.frame) } ?? display.frame
    let target = ScreenSpace.pointer(at: a, in: available)
    let r = target.frame
    let cover = ScreenSpace.quartz(r)
    if let window,
      !window.window.contains(cover) || !window.isCurrent(background: true, covering: cover)
    {
      cursor.orderOut(nil)
      return
    }
    let flipped = arrow.left != target.left || arrow.up != target.up
    arrow.left = target.left
    arrow.up = target.up
    arrow.frame = CGRect(origin: .zero, size: r.size)
    arrow.needsDisplay = true
    #if !GLIDE_PREVIEW
      if window == nil && cursor.isVisible && !flipped && cursor.screen === display
        && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
      {
        NSAnimationContext.runAnimationGroup { context in
          context.duration = 0.085
          context.timingFunction = CAMediaTimingFunction(name: .easeOut)
          cursor.animator().setFrame(r, display: true)
        }
      } else {
        cursor.setFrame(r, display: true)
        cursor.orderFrontRegardless()
      }
      let until = Date().addingTimeInterval(1.8)
      cursorTimer = Timer.scheduledTimer(
        withTimeInterval: window == nil ? 1.8 : 0.15, repeats: window != nil
      ) { [weak self] timer in
        if self != nil, let window, until.timeIntervalSinceNow > 0,
          window.isCurrent(background: true, covering: cover)
        {
          return
        }
        timer.invalidate()
        self?.cursor.orderOut(nil)
      }
    #else
      cursor.setFrame(r, display: false)
    #endif
  }
  func reflow(avoiding frame: CGRect) {
    guard pin != nil else { return }
    art.avoid = ScreenSpace.local(ScreenSpace.quartz(frame), in: note.frame)
    art.arrange()
  }
  var bubbleBounds: CGRect {
    let frame = ScreenSpace.quartz(note.frame)
    return art.bubble.offsetBy(dx: frame.minX, dy: frame.minY).insetBy(dx: -10, dy: -10)
  }
  @discardableResult func show(_ raw: [String: Any], avoiding: CGRect, background: Bool = false)
    -> Bool
  {
    guard enabled, let request = Pin(raw) else { return false }
    guard
      let screen = NSScreen.screens.first(where: {
        ScreenSpace.quartz($0.frame).contains(request.point)
      })
    else { return false }
    #if !GLIDE_PREVIEW
      guard request.isCurrent(background: background) else { return false }
    #endif
    clear()
    pin = request
    note.setFrame(screen.frame, display: false)
    art.frame = CGRect(origin: .zero, size: screen.frame.size)
    art.available = ScreenSpace.local(ScreenSpace.quartz(screen.visibleFrame), in: screen.frame)
    if background {
      art.available = art.available.intersection(
        ScreenSpace.local(request.window, in: screen.frame))
      if art.available.width < 180 || art.available.height < 106 {
        clear()
        return false
      }
    }
    art.target = ScreenSpace.local(request.region, in: screen.frame).intersection(art.bounds)
    art.pieces = request.pieces.map {
      ScreenSpace.local($0, in: screen.frame).intersection(art.bounds)
    }.filter { !$0.isEmpty }
    guard !art.pieces.isEmpty else {
      clear()
      return false
    }
    art.text = request.text
    reflow(avoiding: avoiding)
    #if !GLIDE_PREVIEW
      if background && !request.isCurrent(background: true, covering: bubbleBounds) {
        clear()
        return false
      }
      note.orderFrontRegardless()
      // A user's click or scroll may change the contents without moving the
      // window. Discard the transient drawing. No event content is retained.
      observation = NSEvent.addGlobalMonitorForEvents(matching: [
        .leftMouseDown, .rightMouseDown, .scrollWheel, .keyDown,
      ]) { [weak self] _ in self?.clear() }
      let until = Date().addingTimeInterval(11)
      timer = Timer.scheduledTimer(withTimeInterval: 0.20, repeats: true) { [weak self] timer in
        guard let self, let pin = self.pin, until.timeIntervalSinceNow > 0,
          pin.isCurrent(background: background, covering: background ? self.bubbleBounds : nil)
        else {
          timer.invalidate()
          self?.clear()
          return
        }
      }
    #endif
    return true
  }
}
