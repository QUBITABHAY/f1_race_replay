# F1 Race Replay Screen Saver

## Build & Deployment Commands
- **Add & Deploy New Track:** `./add_track.sh <TrackName> <FastF1RaceName> <Year>` (e.g., `./add_track.sh Miami Miami 2026`). Fetches telemetry, validates leader integrity, isolates resources, and compiles + installs the screensaver automatically.
- **Deploy Specific Track:** `./deploy_track.sh <TrackName>` (e.g., `Miami`, `Canada`, `Monaco`). Handles smart resource matching (locating files like `canadian_2026.json` for `Canada`), cleans/builds, and installs.
- **Build Package Manually:** `./build_fresh_pkg.sh --product-name "F1 Custom" --bundle-id "com.qubitabhay.f1.custom"`
- **Xcode Build:** `xcodebuild -project F1.xcodeproj -scheme F1 -configuration Release`

## Data Commands
- **Fetch Race Data:** `python3 fetch_f1_data.py` (fetches FastF1 telemetry and produces telemetry JSON).
- **Validate Data:** `python3 validate_leaders.py` (automatically discovers and validates all JSON files in `F1/Resources/` against official FastF1 race data).

## Architecture & Conventions
- **Framework:** macOS Screen Saver (Swift/AppKit).
- **Rendering:** 60 FPS main loop in `animateOneFrame()`.
- **Playback Speed:** Configured via `framesPerTick` in `F1.swift` (currently `0.20` frames per tick / ~12x real-time speed).
- **Anti-Burn-In:** 5px radius pixel shifting applied via `burnInOffset` and `NSAffineTransform`.
- **UI Aesthetic:** Minimalist broadcast style. No background grids or translucent panels. High-contrast driver tags with team-colored accents.
- **Resource Loading:** Dynamically finds the first `.json` file in the app bundle.
- **Multi-Track Support:** Each track must have a unique `PRODUCT_NAME` and `PRODUCT_BUNDLE_IDENTIFIER` to coexist in System Settings.

## Project Structure
- `F1/F1.swift`: Main logic for rendering and data processing.
- `F1/Resources/`: Contains track JSONs and fonts.
- `add_track.sh`: Master orchestration script for fetching, validating, and deploying a new track screensaver.
- `deploy_track.sh`: Orchestration script for track-specific builds with fallback JSON mapping.
- `fetch_f1_data.py`: Telemetry extraction and processing script (uses FastF1).
- `validate_leaders.py`: Automatic telemetry validator against FastF1 results.
