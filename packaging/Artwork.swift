// Render the app icon and both Finder background resolutions without launching Finder.
import AppKit

private func color(_ rgb: Int, _ alpha: CGFloat = 1) -> NSColor {
  NSColor(
    srgbRed: CGFloat((rgb >> 16) & 255) / 255, green: CGFloat((rgb >> 8) & 255) / 255,
    blue: CGFloat(rgb & 255) / 255, alpha: alpha)
}

private func bitmap(_ width: Int, _ height: Int, scale: Int, to url: URL, render: () -> Void) throws
{
  let image = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: width * scale, pixelsHigh: height * scale,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
  NSGraphicsContext.saveGraphicsState()
  NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: image)!
  let ctx = NSGraphicsContext.current!.cgContext
  ctx.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
  render()
  NSGraphicsContext.restoreGraphicsState()
  try image.representation(using: .png, properties: [:])!.write(to: url)
}

private func shape(_ points: [(CGFloat, CGFloat)]) -> NSBezierPath {
  let p = NSBezierPath()
  for (i, point) in points.enumerated() {
    let v = NSPoint(x: point.0, y: point.1)
    if i == 0 { p.move(to: v) } else { p.line(to: v) }
  }
  p.close()
  return p
}

private func gradient(_ a: Int, _ b: Int) -> NSGradient {
  NSGradient(starting: color(a), ending: color(b))!
}

private func icon(_ size: Int) {
  let ctx = NSGraphicsContext.current!.cgContext
  ctx.scaleBy(x: CGFloat(size) / 1024, y: CGFloat(size) / 1024)
  let tile = NSBezierPath(
    roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824),
    xRadius: 189, yRadius: 189)
  ctx.saveGState()
  ctx.setShadow(
    offset: CGSize(width: 0, height: -15), blur: 28, color: color(0x001526, 0.4).cgColor)
  color(0x18252C).setFill()
  tile.fill()
  ctx.restoreGState()
  gradient(0x0C141F, 0x27424A).draw(in: tile, angle: 65)
  ctx.saveGState()
  tile.addClip()
  let light = NSGradient(starting: color(0x51E7CC, 0.21), ending: color(0x51E7CC, 0))!
  light.draw(
    fromCenter: NSPoint(x: 718, y: 846), radius: 0, toCenter: NSPoint(x: 718, y: 846),
    radius: 690, options: [])
  color(0xC3FFFF, 0.22).setStroke()
  tile.lineWidth = 9
  tile.stroke()
  ctx.restoreGState()
  let wing = shape([
    (203, 671), (806, 780), (583, 218), (460, 445),
    (681, 665), (403, 495),
  ])
  wing.lineJoinStyle = .round
  wing.lineWidth = 12
  ctx.saveGState()
  ctx.setShadow(
    offset: CGSize(width: 0, height: -14), blur: 22, color: color(0x010A0E, 0.4).cgColor)
  color(0x5DEBC3).setFill()
  wing.fill()
  ctx.restoreGState()
  gradient(0x27D1AC, 0x95FFE0).draw(in: wing, angle: 83)
  gradient(0x1BBCAC, 0x6FFAD1).draw(
    in: shape([(460, 445), (681, 665), (806, 780), (583, 218)]), angle: 70)
  gradient(0x7FF7D6, 0xE6FFF6).draw(in: shape([(203, 671), (806, 780), (681, 665)]), angle: 158)
}

private func installer() {
  let rect = NSRect(x: 0, y: 0, width: 620, height: 360)
  gradient(0xE5F9F5, 0xF9FCFC).draw(in: rect, angle: 70)
  func label(_ title: String, _ y: CGFloat, _ size: CGFloat, _ weight: NSFont.Weight, _ ink: Int) {
    let attrs: [NSAttributedString.Key: Any] = [
      .foregroundColor: color(ink), .font: NSFont.systemFont(ofSize: size, weight: weight),
    ]
    let width = (title as NSString).size(withAttributes: attrs).width
    (title as NSString).draw(at: NSPoint(x: (620 - width) / 2, y: y), withAttributes: attrs)
  }
  label("Install Glide", 295, 26, .semibold, 0x112D35)
  label("Drag Glide to Applications, then open it from there.", 266, 14, .regular, 0x355960)
  let arrow = NSBezierPath()
  arrow.move(to: NSPoint(x: 267, y: 172))
  arrow.line(to: NSPoint(x: 353, y: 172))
  arrow.move(to: NSPoint(x: 335, y: 190))
  arrow.line(to: NSPoint(x: 353, y: 172))
  arrow.line(to: NSPoint(x: 335, y: 154))
  arrow.lineWidth = 4.5
  arrow.lineCapStyle = .round
  arrow.lineJoinStyle = .round
  color(0x159C83).setStroke()
  arrow.stroke()
  label("Apple silicon   •   macOS 14.2 or later", 27, 12, .medium, 0x45696E)
}

@main
struct Artwork {
  static func main() throws {
    let target = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
    let icons = target.appendingPathComponent("Glide.iconset")
    try FileManager.default.createDirectory(at: icons, withIntermediateDirectories: true)
    for scale in [1, 2] {
      let suffix = scale == 2 ? "@2x" : ""
      for size in [16, 32, 128, 256, 512] {
        let url = icons.appendingPathComponent("icon_\(size)x\(size)\(suffix).png")
        try bitmap(size, size, scale: scale, to: url) { icon(size) }
      }
      try bitmap(
        620, 360, scale: scale, to: target.appendingPathComponent("Install\(suffix).png"),
        render: installer)
    }
  }
}
