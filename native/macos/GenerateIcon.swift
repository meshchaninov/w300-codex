// Original vector artwork. Generates all native macOS icon sizes, no downloads.
import AppKit

let directory = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
func color(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> NSColor {
    NSColor(srgbRed: r, green: g, blue: b, alpha: 1)
}
func rounded(_ rect: NSRect, _ radius: CGFloat, _ fill: NSColor) {
    fill.setFill(); NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).fill()
}
func drawIcon(_ pixels: Int, _ path: URL) throws {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    let context = NSGraphicsContext(bitmapImageRep: bitmap)!; NSGraphicsContext.current = context
    context.cgContext.scaleBy(x: CGFloat(pixels)/1024, y: CGFloat(pixels)/1024)
    let tile = NSBezierPath(roundedRect: NSRect(x: 36, y: 36, width: 952, height: 952), xRadius: 210, yRadius: 210)
    NSGradient(starting: color(0.12,0.21,0.27), ending: color(0.025,0.075,0.105))!.draw(in: tile, angle: -70)
    // Open flip phone, with a glowing voice display and tactile keypad.
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow(); shadow.shadowColor = NSColor.black.withAlphaComponent(0.45)
    shadow.shadowBlurRadius = 45; shadow.shadowOffset = NSSize(width: 0, height: -20); shadow.set()
    rounded(NSRect(x: 306,y: 138,width: 412,height: 748),76,color(0.72,0.85,0.83))
    NSGraphicsContext.restoreGraphicsState()
    rounded(NSRect(x: 324,y: 155,width: 376,height: 710),62,color(0.12,0.19,0.22))
    rounded(NSRect(x: 360,y: 503,width: 304,height: 292),30,color(0.09,0.76,0.53))
    rounded(NSRect(x: 456,y: 820,width: 112,height: 12),6,color(0.52,0.65,0.65))
    let heights: [CGFloat] = [52,108,168,108,52]
    for (i,h) in heights.enumerated() {
        rounded(NSRect(x: 400+CGFloat(i)*46,y: 649-h/2,width: 24,height: h),12,color(0.92,1,0.96))
    }
    rounded(NSRect(x: 324,y: 457,width: 376,height: 22),10,color(0.48,0.64,0.63))
    rounded(NSRect(x: 466,y: 341,width: 92,height: 82),24,color(0.09,0.76,0.53))
    rounded(NSRect(x: 489,y: 362,width: 46,height: 40),12,color(0.10,0.23,0.24))
    rounded(NSRect(x: 366,y: 373,width: 60,height: 13),6,color(0.50,0.77,0.66))
    rounded(NSRect(x: 598,y: 373,width: 60,height: 13),6,color(0.89,0.56,0.45))
    for row in 0..<3 { for col in 0..<3 {
        rounded(NSRect(x: 382+CGFloat(col)*100,y: 204+CGFloat(row)*41,width: 60,height: 14),7,color(0.67,0.77,0.77))
    }}
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!.write(to: path)
}
for size in [16,32,128,256,512] {
    try drawIcon(size,directory.appendingPathComponent("icon_\(size)x\(size).png"))
    try drawIcon(size*2,directory.appendingPathComponent("icon_\(size)x\(size)@2x.png"))
}
