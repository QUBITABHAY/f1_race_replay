import AppKit
import Foundation
import ScreenSaver

func fail(_ message: String) -> Never {
    fputs("ScreenSaverSim ERROR: \(message)\n", stderr)
    exit(1)
}

func inspectField(_ object: Any, name: String) -> Any? {
    var mirror: Mirror? = Mirror(reflecting: object)
    while let current = mirror {
        for child in current.children {
            if child.label == name {
                return child.value
            }
        }
        mirror = current.superclassMirror
    }
    return nil
}

func unwrapOptionalString(_ value: Any?) -> String? {
    guard let value = value else { return nil }
    let mirror = Mirror(reflecting: value)
    if mirror.displayStyle == .optional {
        if let child = mirror.children.first {
            return child.value as? String
        }
        return nil
    }
    return value as? String
}

func renderFrame(view: ScreenSaverView, width: Int = 1280, height: Int = 720) -> Data {
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: width,
        pixelsHigh: height,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ) else {
        fail("Failed to allocate NSBitmapImageRep")
    }
    rep.size = NSSize(width: width, height: height)

    guard let ctx = NSGraphicsContext(bitmapImageRep: rep) else {
        fail("Failed to create NSGraphicsContext from NSBitmapImageRep")
    }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = ctx
    view.draw(view.bounds)
    ctx.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()

    guard let bitmapData = rep.bitmapData else {
        fail("Rendered bitmapData is nil")
    }
    let byteCount = rep.bytesPerRow * rep.pixelsHigh
    if byteCount <= 0 {
        fail("Rendered bitmap byteCount is <= 0")
    }
    return Data(bytes: bitmapData, count: byteCount)
}

func assertBitmapNonEmptyAndNonUniform(_ data: Data, label: String) {
    if data.isEmpty {
        fail("\(label) bitmap data is empty")
    }
    let step = max(4, (data.count / 4096) & ~3)
    var uniqueSamples = Set<UInt32>()
    var i = 0
    while i + 3 < data.count {
        let px = UInt32(data[i])
            | (UInt32(data[i + 1]) << 8)
            | (UInt32(data[i + 2]) << 16)
            | (UInt32(data[i + 3]) << 24)
        uniqueSamples.insert(px)
        if uniqueSamples.count >= 16 {
            break
        }
        i += step
    }
    if uniqueSamples.count < 4 {
        fail("\(label) bitmap appears uniform/blank (distinct sampled pixels=\(uniqueSamples.count))")
    }
}

// Parse CLI arguments: <path-to-.saver> [--frames N]
let args = Array(CommandLine.arguments.dropFirst())
guard let saverPath = args.first, !saverPath.hasPrefix("-") else {
    fail("Usage: ScreenSaverSim <path-to-.saver> [--frames N]")
}

var totalFrames = 120
if args.count >= 3 && args[1] == "--frames" {
    guard let parsed = Int(args[2]), parsed > 0 else {
        fail("Invalid --frames argument: \(args[2])")
    }
    totalFrames = parsed
} else if args.count > 1 {
    fail("Unexpected arguments: \(args.dropFirst().joined(separator: " "))")
}

let app = NSApplication.shared
app.setActivationPolicy(.prohibited)

guard let bundle = Bundle(path: saverPath) else {
    fail("Could not create Bundle at path: \(saverPath)")
}
guard bundle.load() else {
    fail("Could not load bundle at path: \(saverPath)")
}
guard let principal = bundle.principalClass as? ScreenSaverView.Type else {
    fail("Bundle principalClass is not a ScreenSaverView subclass: \(String(describing: bundle.principalClass))")
}

let frameRect = NSRect(x: 0, y: 0, width: 1280, height: 720)
guard let view = principal.init(frame: frameRect, isPreview: false) else {
    fail("Failed to initialize ScreenSaverView from principalClass")
}

view.startAnimation()

let deadline = Date().addingTimeInterval(10.0)
var isDataLoaded = false
while Date() < deadline {
    if let err = unwrapOptionalString(inspectField(view, name: "parseError")) {
        fail("ScreenSaver reported parseError: \(err)")
    }
    if let loaded = inspectField(view, name: "isDataLoaded") as? Bool, loaded {
        isDataLoaded = true
        break
    }
    RunLoop.main.run(until: Date().addingTimeInterval(0.05))
}

if let err = unwrapOptionalString(inspectField(view, name: "parseError")) {
    fail("ScreenSaver reported parseError: \(err)")
}
if !isDataLoaded {
    fail("Timed out after 10s waiting for isDataLoaded == true")
}

guard let maxLap = inspectField(view, name: "maxLap") as? Int, maxLap > 0 else {
    fail("Expected maxLap > 0, got \(String(describing: inspectField(view, name: "maxLap")))")
}

// Render frame 0
let frame0Data = renderFrame(view: view)
assertBitmapNonEmptyAndNonUniform(frame0Data, label: "frame 0")

guard let leaderboard = inspectField(view, name: "stableLeaderboard") as? [String], !leaderboard.isEmpty else {
    fail("Expected stableLeaderboard to be non-empty after frame 0 draw(_:)")
}

let midTick = max(1, totalFrames / 2)
var midFrameData: Data?
var finalFrameData: Data?

for tick in 1...totalFrames {
    view.animateOneFrame()
    if tick == midTick {
        let data = renderFrame(view: view)
        assertBitmapNonEmptyAndNonUniform(data, label: "frame \(tick)")
        midFrameData = data
    }
    if tick == totalFrames {
        let data = renderFrame(view: view)
        assertBitmapNonEmptyAndNonUniform(data, label: "frame \(tick)")
        finalFrameData = data
    }
}

guard let frameIndex = inspectField(view, name: "frameIndex") as? Int, frameIndex > 0 else {
    fail("Expected frameIndex > 0 after \(totalFrames) ticks, got \(String(describing: inspectField(view, name: "frameIndex")))")
}

guard let exactFrameIndex = inspectField(view, name: "exactFrameIndex") as? Double else {
    fail("Missing exactFrameIndex on ScreenSaverView")
}
let minExpectedExact = totalFrames >= 120 ? 16.0 : Double(totalFrames) * 0.14 - 0.01
if exactFrameIndex < minExpectedExact {
    fail("Expected exactFrameIndex >= \(minExpectedExact), got \(exactFrameIndex)")
}

guard let midData = midFrameData, let endData = finalFrameData else {
    fail("Missing rendered mid or final frame data")
}
if midData == endData {
    fail("Frame \(midTick) and frame \(totalFrames) pixel buffers are identical; expected visible animation progress")
}

view.stopAnimation()
print(
    "ScreenSaverSim PASS: maxLap=\(maxLap), leaderboardCount=\(leaderboard.count), "
    + "frameIndex=\(frameIndex), exactFrameIndex=\(String(format: "%.2f", exactFrameIndex))"
)
