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
@objc(F1)
class F1: ScreenSaverView {
    private var telemetry: TelemetryData?
    private var trackPoints: [CGPoint] = []
    private var driversMap: [String: DriverData] = [:]
    
    private var exactFrameIndex: Double = 0
    private var frameIndex: Int = 0
    private var trackPathLengths: [CGFloat] = []
    private var trackTotalLength: CGFloat = 0.0
    
    private var isDataLoaded: Bool = false

    // Fonts
    private var boldFont: NSFont?
    private var regularFont: NSFont?
    private var parseError: String?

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
        // Find local bundle
        let bundle = Bundle(for: type(of: self))
        
        // Helper to load fonts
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

        // Try to find any JSON file in the bundle
        let datasets = ["miami_2026", "suzuka_2026"]
        var foundURL: URL?
        
        for ds in datasets {
            if let url = bundle.url(forResource: ds, withExtension: "json") {
                foundURL = url
                break
            }
        }

        if let jsonURL = foundURL {
            loadJSONAsync(url: jsonURL)
        } else {
            self.parseError = "No dataset found in bundle."
            self.needsDisplay = true
        }
    }

    private func loadJSONAsync(url: URL) {
        print("F1: Attempting to load dataset at \(url.path)")
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            do {
                let data = try Data(contentsOf: url)
                let decoder = JSONDecoder()
                let decoded = try decoder.decode(TelemetryData.self, from: data)
                
                // Map track to CGPoint array
                let pts: [CGPoint] = decoded.track.compactMap { arr in
                    guard arr.count >= 2 else { return nil }
                    return CGPoint(x: arr[0], y: arr[1]) // raw values
                }
                
                DispatchQueue.main.async {
                    self.telemetry = decoded
                    self.trackPoints = pts
                    self.driversMap = decoded.drivers
                    self.setupTrackMetrics()
                    self.isDataLoaded = true
                    self.needsDisplay = true
                }
            } catch {
                print("Error parsing F1 JSON: \(error)")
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

    private func fittedPoints(in rect: NSRect) -> [CGPoint] {
        guard !trackPoints.isEmpty else { return [] }
        
        let minX = trackPoints.map { $0.x }.min() ?? 0
        let maxX = trackPoints.map { $0.x }.max() ?? 1
        let minY = trackPoints.map { $0.y }.min() ?? 0
        let maxY = trackPoints.map { $0.y }.max() ?? 1
        
        let trackWidth = max(maxX - minX, 1)
        let trackHeight = max(maxY - minY, 1)
        
        // Use 25% padding on all sides to neatly size the track smaller
        let paddingX = rect.width * 0.25
        let paddingY = rect.height * 0.25
        let fitRect = rect.insetBy(dx: paddingX, dy: paddingY)
        
        let sx = fitRect.width / trackWidth
        let sy = fitRect.height / trackHeight
        let scale = min(sx, sy)
        
        let cx = fitRect.midX
        let cy = fitRect.midY
        
        let fitted = trackPoints.map { p in
            // Shift points to origin, center them, then flip Y.
            let nx = (p.x - minX) - (trackWidth / 2.0)
            let ny = (trackHeight / 2.0) - (p.y - minY)
            return CGPoint(x: cx + nx * scale, y: cy + ny * scale)
        }

        return closedLoopPoints(from: fitted)
    }

    private func closedLoopPoints(from points: [CGPoint]) -> [CGPoint] {
        guard let first = points.first, let last = points.last else { return points }

        let dx = first.x - last.x
        let dy = first.y - last.y
        if sqrt(dx * dx + dy * dy) < 0.5 {
            return points
        }

        var loopPoints = points
        loopPoints.append(first)
        return loopPoints
    }

    private func getInterpolatedPoint(targetD: CGFloat, fitted: [CGPoint]) -> CGPoint? {
        // targetD spans [0.0...1.0] across total track length
        guard fitted.count > 1 else { return fitted.first }
        
        var normalizedD = targetD.truncatingRemainder(dividingBy: 1.0)
        if normalizedD < 0 { normalizedD += 1.0 }
        
        let targetDistance = normalizedD * trackTotalLength
        
        for i in 1..<fitted.count {
            let segmentEnd = trackPathLengths[i]
            if segmentEnd >= targetDistance {
                let segmentStart = trackPathLengths[i-1]
                let span = segmentEnd - segmentStart
                let t = span > 0 ? (targetDistance - segmentStart) / span : 0
                
                let p1 = fitted[i-1]
                let p2 = fitted[i]
                
                return CGPoint(
                    x: p1.x + (p2.x - p1.x) * t,
                    y: p1.y + (p2.y - p1.y) * t
                )
            }
        }
        return fitted.last
    }

    // MARK: - Lifecycle

    override func draw(_ rect: NSRect) {
        // Draw smooth radial background gradient instead of solid + ovals
        if let bgGradient = NSGradient(
            starting: NSColor(calibratedRed: 0.30, green: 0.01, blue: 0.03, alpha: 1.0),
            ending: NSColor(calibratedRed: 0.02, green: 0.02, blue: 0.02, alpha: 1.0)
        ) {
            let center = NSPoint(x: rect.midX, y: rect.midY)
            let radius = max(rect.width, rect.height) * 0.65
            bgGradient.draw(fromCenter: center, radius: 0.0,
                            toCenter: center, radius: radius,
                            options: [.drawsBeforeStartingLocation, .drawsAfterEndingLocation])
        } else {
            NSColor(calibratedWhite: 0.04, alpha: 1).setFill()
            rect.fill()
        }

        // Background Grid
        let gridPath = NSBezierPath()
        let gridStep: CGFloat = 50.0
        NSColor(white: 1.0, alpha: 0.05).setStroke()
        gridPath.lineWidth = 1.0
        
        for x in stride(from: 0, through: bounds.width, by: gridStep) {
            gridPath.move(to: NSPoint(x: x, y: 0))
            gridPath.line(to: NSPoint(x: x, y: bounds.height))
        }
        for y in stride(from: 0, through: bounds.height, by: gridStep) {
            gridPath.move(to: NSPoint(x: 0, y: y))
            gridPath.line(to: NSPoint(x: bounds.width, y: y))
        }
        gridPath.stroke()
        
        guard isDataLoaded, let telemetry = telemetry else {
            // Draw loading
            let str = parseError ?? "Opening Suzuka 2026..."
            let attrs: [NSAttributedString.Key: Any] = [
                .foregroundColor: parseError != nil ? NSColor.systemRed : NSColor.lightGray,
                .font: boldFont ?? NSFont.boldSystemFont(ofSize: 20)
            ]
            let size = (str as NSString).size(withAttributes: attrs)
            (str as NSString).draw(at: NSPoint(x: rect.midX - size.width/2, y: rect.midY), withAttributes: attrs)
            return
        }

        let framesCount = telemetry.frames.count
        let activeFrameIndex = framesCount > 0 ? frameIndex % framesCount : 0
        let nextFrameIndex = framesCount > 0 ? (activeFrameIndex + 1) % framesCount : 0
        let currentFrame = framesCount > 0 ? telemetry.frames[activeFrameIndex] : nil
        let nextFrame = framesCount > 0 ? telemetry.frames[nextFrameIndex] : nil

        let fitted = fittedPoints(in: bounds)
        guard fitted.count > 1 else { return }

        // Draw track layout
        let path = NSBezierPath()
        path.move(to: fitted[0])
        for p in fitted.dropFirst() {
            path.line(to: p)
        }
        path.lineJoinStyle = .round
        path.lineCapStyle = .round
        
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
            let angle = atan2(dy, dx)
            let perp = angle + .pi/2
            
            let linePath = NSBezierPath()
            let length: CGFloat = 15.0
            linePath.move(to: NSPoint(x: startLoc.x + cos(perp) * length, y: startLoc.y + sin(perp) * length))
            linePath.line(to: NSPoint(x: startLoc.x - cos(perp) * length, y: startLoc.y - sin(perp) * length))
            
            NSColor.white.setStroke()
            linePath.lineWidth = 4
            linePath.stroke()
        }
        
        // Render Cars
        if let currentFrame = currentFrame {
            // Sort to render lower pos cars on top
            let sortedCars = currentFrame.cars.sorted { $0.pos > $1.pos }
            let t = exactFrameIndex - Double(frameIndex)
            let raceStarted = sortedCars.contains { $0.d > 0.05 && $0.d < 0.95 }
            
            for car in sortedCars {
                var interpD = car.d
                if let nextFrame = nextFrame, let nextCar = nextFrame.cars.first(where: { $0.n == car.n }) {
                    // Hide cars that park exactly at zero (Pit/DNF fallback in data) once the race starts
                    if raceStarted && car.d == 0.0 && nextCar.d == 0.0 {
                        continue
                    }
                    
                    var diff = nextCar.d - car.d
                    if diff > 0.5 {
                        diff -= 1.0
                    } else if diff < -0.5 {
                        diff += 1.0
                    }
                    interpD = car.d + CGFloat(t) * diff
                }
                
                if let driver = driversMap[car.n], let loc = getInterpolatedPoint(targetD: interpD, fitted: fitted) {
                    let color = nsColor(fromHex: driver.color)
                    
                    // Speed Trails
                    for i in 1...3 {
                        let trailD = interpD - CGFloat(i) * 0.002
                        if let trailLoc = getInterpolatedPoint(targetD: trailD, fitted: fitted) {
                            color.withAlphaComponent(0.4 / CGFloat(i)).setFill()
                            NSBezierPath(ovalIn: NSRect(x: trailLoc.x - 3, y: trailLoc.y - 3, width: 6, height: 6)).fill()
                        }
                    }

                    // Track Glow
                    color.withAlphaComponent(0.4).setFill()
                    NSBezierPath(ovalIn: NSRect(x: loc.x - 10, y: loc.y - 10, width: 20, height: 20)).fill()
                    
                    // Driver Point
                    color.setFill()
                    NSBezierPath(ovalIn: NSRect(x: loc.x - 5, y: loc.y - 5, width: 10, height: 10)).fill()

                    // Driver Tag
                    let tagAttrs: [NSAttributedString.Key: Any] = [
                        .font: regularFont?.withSize(10) ?? NSFont.systemFont(ofSize: 10),
                        .foregroundColor: NSColor.white
                    ]
                    let tag = driver.code.uppercased()
                    (tag as NSString).draw(at: NSPoint(x: loc.x + 8, y: loc.y + 2), withAttributes: tagAttrs)

                    // DRS Indicator
                    if car.drs == 1 {
                        NSColor.systemGreen.setFill()
                        NSBezierPath(ovalIn: NSRect(x: loc.x + 8, y: loc.y - 4, width: 4, height: 4)).fill()
                    }
                }
            }
            
            // Safety Car Overlay
            if currentFrame.sc || currentFrame.flag == "Y" {
                let pulse = (sin(exactFrameIndex * 0.5) + 1.0) / 2.0
                let scColor = NSColor.systemYellow.withAlphaComponent(0.2 + 0.3 * CGFloat(pulse))
                scColor.setStroke()
                let scPath = NSBezierPath(rect: bounds)
                scPath.lineWidth = 20
                scPath.stroke()
                
                let scAttrs: [NSAttributedString.Key: Any] = [
                    .font: boldFont?.withSize(24) ?? NSFont.boldSystemFont(ofSize: 24),
                    .foregroundColor: NSColor.black,
                    .backgroundColor: NSColor.systemYellow
                ]
                let scText = " SAFETY CAR "
                let scSize = (scText as NSString).size(withAttributes: scAttrs)
                (scText as NSString).draw(at: NSPoint(x: rect.midX - scSize.width/2, y: rect.height - 40), withAttributes: scAttrs)
            }
            
            // HUD Panel
            let hudRect = NSRect(x: 30, y: rect.height - 110, width: 400, height: 80)
            NSColor(white: 0, alpha: 0.6).setFill()
            NSBezierPath(roundedRect: hudRect, xRadius: 8, yRadius: 8).fill()

            // Draw HUD (Track Name)
            let hudAttrs: [NSAttributedString.Key: Any] = [
                .font: boldFont?.withSize(36) ?? NSFont.boldSystemFont(ofSize: 36),
                .foregroundColor: NSColor.white
            ]
            let trackName = telemetry.race.name.uppercased()
            (trackName as NSString).draw(at: NSPoint(x: 45, y: rect.height - 75), withAttributes: hudAttrs)

            // Lap Counter
            let currentLap = currentFrame.cars.map { $0.lap }.max() ?? 1
            let lapStr = "LAP \(currentLap)"
            let lapAttrs: [NSAttributedString.Key: Any] = [
                .font: regularFont?.withSize(18) ?? NSFont.systemFont(ofSize: 18),
                .foregroundColor: NSColor.lightGray
            ]
            (lapStr as NSString).draw(at: NSPoint(x: 45, y: rect.height - 100), withAttributes: lapAttrs)

            // Draw Dynamic Leaderboard
            let boardX = rect.width - 250
            var boardY = rect.height - 70
            
            let leaderCars = currentFrame.cars.sorted { $0.pos < $1.pos }
            let boardHeight = CGFloat(leaderCars.count * 22 + 45)
            let boardRect = NSRect(x: boardX - 10, y: boardY - boardHeight + 25, width: 220, height: boardHeight)
            NSColor(white: 0, alpha: 0.6).setFill()
            NSBezierPath(roundedRect: boardRect, xRadius: 8, yRadius: 8).fill()

            let leaderTitleStr = "LEADERBOARD"
            let titleAttrs: [NSAttributedString.Key: Any] = [
                .font: boldFont?.withSize(18) ?? NSFont.boldSystemFont(ofSize: 18),
                .foregroundColor: NSColor.lightGray
            ]
            (leaderTitleStr as NSString).draw(at: NSPoint(x: boardX, y: boardY), withAttributes: titleAttrs)
            boardY -= 30
            
            for car in leaderCars {
                if let driver = driversMap[car.n] {
                    let teamColor = nsColor(fromHex: driver.color)
                    
                    // Team Stripe
                    teamColor.setFill()
                    NSBezierPath(rect: NSRect(x: boardX, y: boardY + 2, width: 4, height: 16)).fill()

                    let text = String(format: "%02d   %@", car.pos, driver.name.uppercased())
                    let attrs: [NSAttributedString.Key: Any] = [
                        .font: boldFont?.withSize(15) ?? NSFont.boldSystemFont(ofSize: 15),
                        .foregroundColor: NSColor.white
                    ]
                    (text as NSString).draw(at: NSPoint(x: boardX + 12, y: boardY), withAttributes: attrs)
                    boardY -= 22
                }
            }
        }
    }

    override func animateOneFrame() {
        if isDataLoaded {
            exactFrameIndex += 0.2 // playback speed (approx 12x real-time)
            frameIndex = Int(exactFrameIndex)
        }
        needsDisplay = true
    }

    // MARK: - Helpers

    private func nsColor(fromHex hex: String) -> NSColor {
        var cString:String = hex.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()

        if (cString.hasPrefix("#")) {
            cString.remove(at: cString.startIndex)
        }

        if ((cString.count) != 6) { return NSColor.white }

        var rgbValue:UInt64 = 0
        Scanner(string: cString).scanHexInt64(&rgbValue)

        return NSColor(
            red: CGFloat((rgbValue & 0xFF0000) >> 16) / 255.0,
            green: CGFloat((rgbValue & 0x00FF00) >> 8) / 255.0,
            blue: CGFloat(rgbValue & 0x0000FF) / 255.0,
            alpha: CGFloat(1.0)
        )
    }
}
