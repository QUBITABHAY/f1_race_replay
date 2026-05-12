//
//  F1.swift
//  F1
//
//  Created by Abhay Pratap Yadav on 28/03/26.
//

import ScreenSaver
import Cocoa

// MARK: - Data Models
struct TelemetryData: Codable {
    let race: RaceInfo
    let drivers: [String: DriverData]
    let track: [[CGFloat]]
    let frames: [FrameData]
}

struct RaceInfo: Codable {
    let name: String
    let track: String
}

struct DriverData: Codable {
    let code: String
    let name: String
    let team: String
    let color: String
}

struct FrameData: Codable {
    let t: Int
    let flag: String
    let sc: Bool
    let cars: [CarData]
}

struct CarData: Codable {
    let n: String // Driver number
    let d: CGFloat // Position along track [0...1]
    let lap: Int
    let drs: Int
    let pos: Int
}

// MARK: - F1 ScreenSaver
class F1: ScreenSaverView {
    private var telemetry: TelemetryData?
    private var trackPoints: [CGPoint] = []
    private var driversMap: [String: DriverData] = [:]

    private var exactFrameIndex: Double = 0
    private var frameIndex: Int = 0
    private var trackPathLengths: [CGFloat] = []
    private var trackTotalLength: CGFloat = 0.0

    private var isDataLoaded: Bool = false
    private var burnInOffset: NSPoint = .zero

    // Fonts
    private var boldFont: NSFont?
    private var regularFont: NSFont?
    private var parseError: String?

    // MARK: - Caches (optimization)
    private var colorCache: [String: NSColor] = [:]
    private var cachedFitted: [CGPoint] = []
    private var cachedBoundsSize: NSSize = .zero
    private var cachedTrackPath: NSBezierPath?
    private var cachedBgGradient: NSGradient?
    private var reusablePath = NSBezierPath()

    // Cached attribute dictionaries — built once after fonts load
    private var tagAttrsCache: [NSAttributedString.Key: Any]?
    private var hudAttrsCache: [NSAttributedString.Key: Any]?
    private var lapAttrsCache: [NSAttributedString.Key: Any]?
    private var leaderTitleAttrsCache: [NSAttributedString.Key: Any]?
    private var leaderRowAttrsCache: [NSAttributedString.Key: Any]?
    private var cachedTrackName: String?

    // Pre-computed driver tag strings (uppercased once)
    private var driverTagCache: [String: String] = [:]
    private var driverNameCache: [String: String] = [:]

    // MARK: - Initialization

    override init?(frame: NSRect, isPreview: Bool) {
        super.init(frame: frame, isPreview: isPreview)
        self.animationTimeInterval = 1.0 / 60.0 // 60 FPS replay
        loadResources()
    }

    @available(*, unavailable)
    required init?(coder decoder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    // MARK: - Data Loading
    private func loadResources() {
        let bundle = Bundle(for: type(of: self))

        func registerFont(name: String) {
            if let fontURL = bundle.url(forResource: name, withExtension: "ttf") {
                CTFontManagerRegisterFontsForURL(fontURL as CFURL, .process, nil)
            }
        }

        registerFont(name: "TitilliumWeb-Bold")
        registerFont(name: "TitilliumWeb-Regular")
        registerFont(name: "TitilliumWeb-SemiBold")

        boldFont = NSFont(name: "TitilliumWeb-Bold", size: 14) ?? NSFont.boldSystemFont(ofSize: 14)
        regularFont = NSFont(name: "TitilliumWeb-Regular", size: 12) ?? NSFont.systemFont(ofSize: 12)

        // Pre-build attribute dictionaries once
        tagAttrsCache = [
            .font: regularFont?.withSize(10) ?? NSFont.systemFont(ofSize: 10),
            .foregroundColor: NSColor.white
        ]
        hudAttrsCache = [
            .font: boldFont?.withSize(36) ?? NSFont.boldSystemFont(ofSize: 36),
            .foregroundColor: NSColor.white
        ]
        lapAttrsCache = [
            .font: regularFont?.withSize(18) ?? NSFont.systemFont(ofSize: 18),
            .foregroundColor: NSColor.lightGray
        ]
        leaderTitleAttrsCache = [
            .font: boldFont?.withSize(18) ?? NSFont.boldSystemFont(ofSize: 18),
            .foregroundColor: NSColor.lightGray
        ]
        leaderRowAttrsCache = [
            .font: boldFont?.withSize(15) ?? NSFont.boldSystemFont(ofSize: 15),
            .foregroundColor: NSColor.white
        ]

        // Pre-build background gradient once
        cachedBgGradient = NSGradient(
            starting: NSColor(calibratedRed: 0.30, green: 0.01, blue: 0.03, alpha: 1.0),
            ending: NSColor(calibratedRed: 0.02, green: 0.02, blue: 0.02, alpha: 1.0)
        )

        if let jsonURL = bundle.urls(forResourcesWithExtension: "json", subdirectory: nil)?.first {
            loadJSONAsync(url: jsonURL)
        } else {
            self.parseError = "No dataset found in bundle."
            self.needsDisplay = true
        }
    }

    private func loadJSONAsync(url: URL) {
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            do {
                let data = try Data(contentsOf: url)
                let decoded = try JSONDecoder().decode(TelemetryData.self, from: data)

                let pts: [CGPoint] = decoded.track.compactMap { arr in
                    guard arr.count >= 2 else { return nil }
                    return CGPoint(x: arr[0], y: arr[1])
                }

                // Pre-compute driver string caches off main thread
                var tags: [String: String] = [:]
                var names: [String: String] = [:]
                for (key, driver) in decoded.drivers {
                    tags[key] = driver.code.uppercased()
                    names[key] = driver.name.uppercased()
                }

                DispatchQueue.main.async {
                    self.telemetry = decoded
                    self.trackPoints = pts
                    self.driversMap = decoded.drivers
                    self.driverTagCache = tags
                    self.driverNameCache = names
                    self.cachedTrackName = decoded.race.name.uppercased()
                    self.setupTrackMetrics()

                    // Pre-cache all driver colors
                    for (_, driver) in decoded.drivers {
                        self.colorCache[driver.color] = self.parseHexColor(driver.color)
                    }

                    self.isDataLoaded = true
                    self.needsDisplay = true
                }
            } catch {
                DispatchQueue.main.async {
                    self.parseError = "JSON Error: \(error.localizedDescription)"
                    self.needsDisplay = true
                }
            }
        }
    }

    private func setupTrackMetrics() {
        guard trackPoints.count > 1 else { return }

        let loopPoints = closedLoopPoints(from: trackPoints)
        trackPathLengths = [0]
        var total: CGFloat = 0
        for i in 1..<loopPoints.count {
            let dx = loopPoints[i].x - loopPoints[i-1].x
            let dy = loopPoints[i].y - loopPoints[i-1].y
            total += sqrt(dx*dx + dy*dy)
            trackPathLengths.append(total)
        }
        trackTotalLength = max(total, 1)
    }

    // MARK: - Geometry

    private func getFittedPoints() -> [CGPoint] {
        let size = bounds.size
        if size == cachedBoundsSize && !cachedFitted.isEmpty {
            return cachedFitted
        }
        cachedFitted = computeFittedPoints(in: bounds)
        cachedBoundsSize = size
        cachedTrackPath = nil // invalidate track path cache on resize
        return cachedFitted
    }

    private func computeFittedPoints(in rect: NSRect) -> [CGPoint] {
        guard !trackPoints.isEmpty else { return [] }

        var minX = CGFloat.greatestFiniteMagnitude
        var maxX = -CGFloat.greatestFiniteMagnitude
        var minY = CGFloat.greatestFiniteMagnitude
        var maxY = -CGFloat.greatestFiniteMagnitude
        for p in trackPoints {
            if p.x < minX { minX = p.x }
            if p.x > maxX { maxX = p.x }
            if p.y < minY { minY = p.y }
            if p.y > maxY { maxY = p.y }
        }

        let trackWidth = max(maxX - minX, 1)
        let trackHeight = max(maxY - minY, 1)

        let paddingX = rect.width * 0.25
        let paddingY = rect.height * 0.25
        let fitRect = rect.insetBy(dx: paddingX, dy: paddingY)

        let scale = min(fitRect.width / trackWidth, fitRect.height / trackHeight)
        let cx = fitRect.midX
        let cy = fitRect.midY
        let halfW = trackWidth / 2.0
        let halfH = trackHeight / 2.0

        let fitted = trackPoints.map { p in
            CGPoint(
                x: cx + ((p.x - minX) - halfW) * scale,
                y: cy + (halfH - (p.y - minY)) * scale
            )
        }

        return closedLoopPoints(from: fitted)
    }

    private func closedLoopPoints(from points: [CGPoint]) -> [CGPoint] {
        guard let first = points.first, let last = points.last else { return points }

        let dx = first.x - last.x
        let dy = first.y - last.y
        if dx * dx + dy * dy < 0.25 { // avoid sqrt — compare squared
            return points
        }

        var loopPoints = points
        loopPoints.append(first)
        return loopPoints
    }

    private func getInterpolatedPoint(targetD: CGFloat, fitted: [CGPoint]) -> CGPoint? {
        guard fitted.count > 1 else { return fitted.first }

        var normalizedD = targetD.truncatingRemainder(dividingBy: 1.0)
        if normalizedD < 0 { normalizedD += 1.0 }

        let targetDistance = normalizedD * trackTotalLength

        // Binary search for the segment containing targetDistance
        var lo = 1
        var hi = trackPathLengths.count - 1
        while lo < hi {
            let mid = (lo + hi) / 2
            if trackPathLengths[mid] < targetDistance {
                lo = mid + 1
            } else {
                hi = mid
            }
        }
        let i = lo
        guard i < trackPathLengths.count else { return fitted.last }

        let segmentStart = trackPathLengths[i - 1]
        let segmentEnd = trackPathLengths[i]
        let span = segmentEnd - segmentStart
        let t = span > 0 ? (targetDistance - segmentStart) / span : 0

        let p1 = fitted[i - 1]
        let p2 = fitted[i]

        return CGPoint(
            x: p1.x + (p2.x - p1.x) * t,
            y: p1.y + (p2.y - p1.y) * t
        )
    }

    // MARK: - Cached track path

    private func getTrackPath(fitted: [CGPoint]) -> NSBezierPath {
        if let cached = cachedTrackPath {
            return cached
        }
        let path = NSBezierPath()
        path.move(to: fitted[0])
        for p in fitted.dropFirst() {
            path.line(to: p)
        }
        path.lineJoinStyle = .round
        path.lineCapStyle = .round
        cachedTrackPath = path
        return path
    }

    // MARK: - Lifecycle

    override func draw(_ rect: NSRect) {
        // Background gradient (cached)
        if let bgGradient = cachedBgGradient {
            let center = NSPoint(x: rect.midX, y: rect.midY)
            let radius = max(rect.width, rect.height) * 0.65
            bgGradient.draw(fromCenter: center, radius: 0.0,
                            toCenter: center, radius: radius,
                            options: [.drawsBeforeStartingLocation, .drawsAfterEndingLocation])
        } else {
            NSColor(calibratedWhite: 0.04, alpha: 1).setFill()
            rect.fill()
        }

        NSGraphicsContext.current?.saveGraphicsState()
        let shift = NSAffineTransform()
        shift.translateX(by: burnInOffset.x, yBy: burnInOffset.y)
        shift.concat()

        guard isDataLoaded, let telemetry = telemetry else {
            let str = parseError ?? "Loading race data..."
            let attrs: [NSAttributedString.Key: Any] = [
                .foregroundColor: parseError != nil ? NSColor.systemRed : NSColor.lightGray,
                .font: boldFont ?? NSFont.boldSystemFont(ofSize: 20)
            ]
            let size = (str as NSString).size(withAttributes: attrs)
            (str as NSString).draw(at: NSPoint(x: rect.midX - size.width/2, y: rect.midY), withAttributes: attrs)
            NSGraphicsContext.current?.restoreGraphicsState()
            return
        }

        let framesCount = telemetry.frames.count
        guard framesCount > 0 else {
            NSGraphicsContext.current?.restoreGraphicsState()
            return
        }
        let activeFrameIndex = frameIndex % framesCount
        let nextFrameIndex = (activeFrameIndex + 1) % framesCount
        let currentFrame = telemetry.frames[activeFrameIndex]
        let nextFrame = telemetry.frames[nextFrameIndex]

        let fitted = getFittedPoints()
        guard fitted.count > 1 else {
            NSGraphicsContext.current?.restoreGraphicsState()
            return
        }

        // Draw track layout (path is cached)
        let path = getTrackPath(fitted: fitted)

        NSColor(calibratedWhite: 1.0, alpha: 0.20).setStroke()
        path.lineWidth = 10
        path.stroke()

        NSColor(calibratedWhite: 1.0, alpha: 0.90).setStroke()
        path.lineWidth = 2.5
        path.stroke()

        // Start/Finish Line
        if let startLoc = getInterpolatedPoint(targetD: 0.0, fitted: fitted),
           let nextLoc = getInterpolatedPoint(targetD: 0.01, fitted: fitted) {

            let dx = nextLoc.x - startLoc.x
            let dy = nextLoc.y - startLoc.y
            let perp = atan2(dy, dx) + .pi/2
            let length: CGFloat = 15.0
            let cosP = cos(perp) * length
            let sinP = sin(perp) * length

            reusablePath.removeAllPoints()
            reusablePath.move(to: NSPoint(x: startLoc.x + cosP, y: startLoc.y + sinP))
            reusablePath.line(to: NSPoint(x: startLoc.x - cosP, y: startLoc.y - sinP))

            NSColor.white.setStroke()
            reusablePath.lineWidth = 4
            reusablePath.stroke()
        }

        // Render Cars
        let sortedCars = currentFrame.cars.sorted { $0.pos > $1.pos }
        let t = exactFrameIndex - Double(frameIndex)
        let raceStarted = sortedCars.contains { $0.d > 0.05 && $0.d < 0.95 }

        for car in sortedCars {
            var interpD = car.d
            if let nextCar = nextFrame.cars.first(where: { $0.n == car.n }) {
                if raceStarted && car.d == 0.0 && nextCar.d == 0.0 {
                    continue
                }
                var diff = nextCar.d - car.d
                if diff > 0.5 { diff -= 1.0 }
                else if diff < -0.5 { diff += 1.0 }
                interpD = car.d + CGFloat(t) * diff
            }

            guard let driver = driversMap[car.n],
                  let loc = getInterpolatedPoint(targetD: interpD, fitted: fitted) else { continue }

            let color = cachedColor(for: driver.color)

            // Speed Trail — single trail point instead of 3 (saves 2 interpolations per car)
            let trailD = interpD - 0.003
            if let trailLoc = getInterpolatedPoint(targetD: trailD, fitted: fitted) {
                color.withAlphaComponent(0.3).setFill()
                reusablePath.removeAllPoints()
                reusablePath.appendOval(in: NSRect(x: trailLoc.x - 3, y: trailLoc.y - 3, width: 6, height: 6))
                reusablePath.fill()
            }

            // Track Glow
            color.withAlphaComponent(0.4).setFill()
            reusablePath.removeAllPoints()
            reusablePath.appendOval(in: NSRect(x: loc.x - 10, y: loc.y - 10, width: 20, height: 20))
            reusablePath.fill()

            // Driver Point
            color.setFill()
            reusablePath.removeAllPoints()
            reusablePath.appendOval(in: NSRect(x: loc.x - 5, y: loc.y - 5, width: 10, height: 10))
            reusablePath.fill()

            // Driver Tag (using cached attrs and pre-uppercased string)
            if let attrs = tagAttrsCache, let tag = driverTagCache[car.n] {
                (tag as NSString).draw(at: NSPoint(x: loc.x + 8, y: loc.y + 2), withAttributes: attrs)
            }

            // DRS Indicator
            if car.drs == 1 {
                NSColor.systemGreen.setFill()
                reusablePath.removeAllPoints()
                reusablePath.appendOval(in: NSRect(x: loc.x + 8, y: loc.y - 4, width: 4, height: 4))
                reusablePath.fill()
            }
        }

        // Safety Car Overlay
        if currentFrame.sc || currentFrame.flag == "Y" {
            let pulse = (sin(exactFrameIndex * 0.5) + 1.0) / 2.0
            NSColor.systemYellow.withAlphaComponent(0.2 + 0.3 * CGFloat(pulse)).setStroke()
            reusablePath.removeAllPoints()
            reusablePath.appendRect(bounds)
            reusablePath.lineWidth = 20
            reusablePath.stroke()

            let scAttrs: [NSAttributedString.Key: Any] = [
                .font: boldFont?.withSize(24) ?? NSFont.boldSystemFont(ofSize: 24),
                .foregroundColor: NSColor.black,
                .backgroundColor: NSColor.systemYellow
            ]
            let scText = " SAFETY CAR "
            let scSize = (scText as NSString).size(withAttributes: scAttrs)
            (scText as NSString).draw(at: NSPoint(x: rect.midX - scSize.width/2, y: rect.height - 40), withAttributes: scAttrs)
        }

        // HUD — Track Name (cached string + attrs)
        if let attrs = hudAttrsCache, let trackName = cachedTrackName {
            (trackName as NSString).draw(at: NSPoint(x: 45, y: rect.height - 75), withAttributes: attrs)
        }

        // Lap Counter
        if let attrs = lapAttrsCache {
            let currentLap = currentFrame.cars.reduce(0) { max($0, $1.lap) }
            let lapStr = "LAP \(currentLap)"
            (lapStr as NSString).draw(at: NSPoint(x: 45, y: rect.height - 100), withAttributes: attrs)
        }

        // Leaderboard
        let boardX = rect.width - 250
        var boardY = rect.height - 70

        let leaderCars = currentFrame.cars.sorted { $0.pos < $1.pos }

        if let attrs = leaderTitleAttrsCache {
            ("LEADERBOARD" as NSString).draw(at: NSPoint(x: boardX, y: boardY), withAttributes: attrs)
        }
        boardY -= 30

        if let rowAttrs = leaderRowAttrsCache {
            for car in leaderCars {
                guard let driver = driversMap[car.n] else { continue }
                let teamColor = cachedColor(for: driver.color)

                teamColor.setFill()
                reusablePath.removeAllPoints()
                reusablePath.appendRect(NSRect(x: boardX, y: boardY + 2, width: 4, height: 16))
                reusablePath.fill()

                let name = driverNameCache[car.n] ?? driver.name
                let text = String(format: "%02d   %@", car.pos, name)
                (text as NSString).draw(at: NSPoint(x: boardX + 12, y: boardY), withAttributes: rowAttrs)
                boardY -= 22
            }
        }

        NSGraphicsContext.current?.restoreGraphicsState()
    }

    override func animateOneFrame() {
        if isDataLoaded {
            exactFrameIndex += 0.16 // playback speed (approx 9.6x real-time)
            frameIndex = Int(exactFrameIndex)

            let angle = exactFrameIndex * 0.0005
            burnInOffset = NSPoint(x: cos(angle) * 5.0, y: sin(angle * 0.7) * 5.0)
        }
        needsDisplay = true
    }

    // MARK: - Helpers

    private func cachedColor(for hex: String) -> NSColor {
        if let cached = colorCache[hex] {
            return cached
        }
        let color = parseHexColor(hex)
        colorCache[hex] = color
        return color
    }

    private func parseHexColor(_ hex: String) -> NSColor {
        var cString = hex.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        if cString.hasPrefix("#") {
            cString.remove(at: cString.startIndex)
        }
        if cString.count != 6 { return NSColor.white }

        var rgbValue: UInt64 = 0
        Scanner(string: cString).scanHexInt64(&rgbValue)

        return NSColor(
            red: CGFloat((rgbValue & 0xFF0000) >> 16) / 255.0,
            green: CGFloat((rgbValue & 0x00FF00) >> 8) / 255.0,
            blue: CGFloat(rgbValue & 0x0000FF) / 255.0,
            alpha: 1.0
        )
    }
}
