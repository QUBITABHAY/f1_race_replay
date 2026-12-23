# F1 Race Replay Screen Saver

## Build & Deployment Commands
- **Deploy Track (Fetch + Validate + Deploy):** `./deploy_track.sh <TrackName> <FastF1RaceName> [Year]` (e.g., `./deploy_track.sh Miami Miami 2026`; default year `2026`). Fetches telemetry via `fetch_f1_data.py`, validates leaders via `validate_leaders.py`, isolates the track JSON (with an `EXIT` trap restoring `F1/Resources/*.json` from `./Resources_Backup/`), and builds + installs `RaceReplay_<TrackName>.saver` / `RaceReplay_<TrackName>_Final.pkg` via `build_fresh_pkg.sh`.
- **Deploy Existing Track Dataset:** `./deploy_track.sh <TrackName>` (e.g., `Miami`, `Canada`, `Monaco`).
- **Build Package Manually:** `./build_fresh_pkg.sh --product-name "RaceReplay Custom" --identifier "com.qubitabhay.f1.custom" --pkg-name "RaceReplay_Custom.pkg" --non-interactive` (valid flags: `--version`, `--identifier`, `--product-name`, `--pkg-name`, `--install-location`, `--non-interactive`, `-h`/`--help`).
- **Xcode Build:** `xcodebuild -project F1.xcodeproj -scheme F1 -configuration Release`

## Data Commands
- **Setup Python Environment:** `uv sync` (Python 3.11+ pinned in `.python-version`; dependencies `fastf1`, `numpy`, `pandas` in `pyproject.toml` and `uv.lock`).
- **Fetch Race Data:** `uv run python3 fetch_f1_data.py --year <Year> --race <Race> --out F1/Resources/<track>_<year>.json` (CLI defaults: `--year 2026`, `--race Singapore`, `--out F1/Resources/singapore_2026.json`).
- **Validate Data:** `uv run python3 validate_leaders.py` (automatically discovers and validates all `F1/Resources/*.json` files against official FastF1 race results).

## Architecture & Conventions
- **Framework:** macOS Screen Saver (`ScreenSaverView` / AppKit, Swift 6.0, `MACOSX_DEPLOYMENT_TARGET = 26.2`, `GENERATE_INFOPLIST_FILE = YES`).
- **Rendering:** 60 FPS main loop in `animateOneFrame()` (`animationTimeInterval = 1.0 / 60.0`), with per-frame car interpolation and caching in `draw(_:)`.
- **Playback Speed:** `exactFrameIndex += 0.14` per tick in `animateOneFrame()` in `F1/F1.swift` (`60 * 0.14 = 8.4` data-frames/sec, ~8.4x real-time speed).
- **Anti-Burn-In:** 5px radius circular pixel shift applied via `burnInOffset` and `NSAffineTransform` in `draw(_:)`.
- **UI Aesthetic:** Broadcast telemetry HUD style — deep red radial gradient background, subtle dotted background grid (`gridSpacing = 80.0`), radial dark vignette, translucent broadcast HUD panels (bottom-left Circuit Info panel, top-right `LEADERBOARD` timing tower, top-center Safety Car / Yellow Flag alert bar), and high-contrast driver capsule tags with team-colored accents and comet trails.
- **Circuit Metadata:** Built-in turn annotations and circuit metrics in `F1/F1.swift` for Monaco, Barcelona (Catalunya), Canada (Gilles-Villeneuve), and Austria (Red Bull Ring), with generic circuit rendering fallback for all other races.
- **Resource Loading:** Dynamically loads the first `.json` file in the bundle via `bundle.urls(forResourcesWithExtension: "json", subdirectory: nil)?.first`, displaying `"No dataset found in bundle."` if no `.json` is bundled. Registers `TitilliumWeb-{Bold,Regular,SemiBold}.ttf` at runtime.
- **Multi-Track Support:** Each track screen saver must have a unique `PRODUCT_NAME` and `PRODUCT_BUNDLE_IDENTIFIER` to coexist in macOS System Settings.

## Project Structure
- `F1/F1.swift`: Core `F1: ScreenSaverView` rendering, interpolation, and HUD logic.
- `F1/Resources/`: Bundled `TitilliumWeb-Bold.ttf`, `TitilliumWeb-Regular.ttf`, and `TitilliumWeb-SemiBold.ttf` fonts (generated `*.json` race datasets are gitignored).
- `F1.xcodeproj/`: Xcode project (`project.pbxproj`, `project.xcworkspace/contents.xcworkspacedata`, `xcshareddata/xcschemes/F1.xcscheme`).
- `deploy_track.sh`: Track deployment script (optional fetch/validate, safe JSON isolation with `EXIT` trap restore, build, and install).
- `build_fresh_pkg.sh`: Release `xcodebuild` + `pkgbuild` packaging script.
- `fetch_f1_data.py`: FastF1 telemetry extraction and JSON generation script.
- `validate_leaders.py`: Telemetry leader validator against official FastF1 session results.
- `pyproject.toml`, `uv.lock`, `.python-version`: Python 3.11+ dependency specification and lockfile.
- `.gitignore`: Ignore rules for generated race JSONs, FastF1 `cache/`, `build/`, Python venvs/caches, packages, and user Xcode state.
- `LICENSE`: MIT License (`Copyright (c) 2026 Abhay Pratap Yadav`).
- `README.md`: End-user setup, build, installation, and attribution documentation.
- `AGENTS.md`: Repository conventions, commands, and file guide.
