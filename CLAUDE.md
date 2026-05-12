# F1 Race Replay Screen Saver

## Build & Deployment Commands
- **Deploy Specific Track:** `./deploy_track.sh <TrackName>` (e.g., `Miami`, `Suzuka`). This handles resource isolation and installation.
- **Build Package Manually:** `./build_fresh_pkg.sh --product-name "F1 Custom" --bundle-id "com.qubitabhay.f1.custom"`
- **Xcode Build:** `xcodebuild -project F1.xcodeproj -scheme F1 -configuration Release`

## Data Commands
- **Fetch Race Data:** `python3 fetch_f1_data.py` (requires OpenF1 API access).
- **Validate Data:** `python3 validate_leaders.py`

## Architecture & Conventions
- **Framework:** macOS Screen Saver (Swift/AppKit).
- **Rendering:** 60 FPS main loop in `animateOneFrame()`.
- **Playback Speed:** 9.6x real-time (incrementing `exactFrameIndex` by `0.16` per frame).
- **Anti-Burn-In:** 5px radius pixel shifting applied via `burnInOffset` and `NSAffineTransform`.
- **UI Aesthetic:** Minimalist broadcast style. No background grids or translucent panels. High-contrast driver tags with team-colored accents.
- **Resource Loading:** Dynamically finds the first `.json` file in the app bundle.
- **Multi-Track Support:** Each track must have a unique `PRODUCT_NAME` and `PRODUCT_BUNDLE_IDENTIFIER` to coexist in System Settings.

## Project Structure
- `F1/F1.swift`: Main logic for rendering and data processing.
- `F1/Resources/`: Contains track JSONs and fonts.
- `deploy_track.sh`: Orchestration script for track-specific builds.
- `fetch_f1_data.py`: Telemetry extraction and processing script.
