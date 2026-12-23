# F1 Race Replay Screen Saver

A native macOS screen saver (`ScreenSaverView` in Swift / AppKit) that replays Formula 1 Grand Prix telemetry from [FastF1](https://docs.fastf1.dev/) as a 60 FPS broadcast-style track map.

## Features

- **60 FPS Interpolated Telemetry Replay:** Advances 1-second race telemetry snapshots at `~8.4x` real-time (`exactFrameIndex += 0.14` per tick in `F1/F1.swift`) with smooth per-frame car interpolation around closed-loop circuit coordinates.
- **Broadcast HUD & Timing Tower:**
  - **Top-Left Race Header:** F1 red accent stripe, uppercase Grand Prix title, and live lap counter (`LAP X / Y`).
  - **Top-Right Leaderboard (`LEADERBOARD`):** All active drivers sorted by official race position with team color bars, 3-letter driver codes, current lap (`L<lap>`), and overtake highlight flashes.
  - **Bottom-Left Circuit Info Panel:** Displays circuit name, track length, and turn count.
  - **Safety Car & Yellow Flag Overlay:** Top-center alert banner (`⚠️ SAFETY CAR DEPLOYED` / `⚠️ YELLOW FLAG ACTIVE`) and pulsing yellow border when flagged in the dataset.
- **Detailed Circuit & Car Rendering:**
  - Deep red radial gradient with subtle dotted grid and radial vignette, roadbed borders and asphalt, dashed racing line, dynamic leader glow, S1/S2 sector markers, start/finish checkerboard line, staggered starting grid slots, and Speed Trap indicator.
  - Built-in corner apex kerbs, turn number badges, circuit metadata, and speed trap coordinates for **Monaco**, **Barcelona (Catalunya)**, **Canada (Circuit Gilles-Villeneuve)**, and **Austria (Red Bull Ring)**, plus automatic generic circuit rendering for any other FastF1 race.
  - Team-colored car markers with 4-step comet trails and capsule tags (`[ Pos | Color Bar | Driver Code ]`).
- **OLED / Plasma Burn-In Protection:** Slow circular 5px-radius pixel shift (`burnInOffset` via `NSAffineTransform`) across the rendered scene.
- **Multi-Track Coexistence:** Build and install multiple Grand Prix screen savers side-by-side in System Settings by assigning distinct `PRODUCT_NAME` and `PRODUCT_BUNDLE_IDENTIFIER` values.

## Prerequisites

- **macOS & Xcode:** Configured in `F1.xcodeproj/project.pbxproj` with `MACOSX_DEPLOYMENT_TARGET = 26.2`, `SWIFT_VERSION = 6.0`, and `GENERATE_INFOPLIST_FILE = YES`. Requires Xcode 26+ (or matching macOS SDK) and Apple Command Line Tools (`xcodebuild`, `pkgbuild`).
- **Python 3.11+:** `.python-version` pins `3.11` (`requires-python = ">=3.11"` in `pyproject.toml`).
- **[uv](https://docs.astral.sh/uv/)** (recommended, uses `uv.lock`) or `pip` to install `fastf1`, `numpy`, and `pandas`.

## Quickstart (Build from Source)

> **Important:** `F1/Resources/` ships only with the bundled `TitilliumWeb-*.ttf` fonts—large multi-MB race `.json` files are gitignored and generated locally. If you compile the screen saver without a `.json` file in `F1/Resources/`, it will build cleanly and display `"No dataset found in bundle."` when launched.

### 1. Set Up the Python Environment

```bash
uv sync
```

### 2. Fetch & Validate Race Telemetry

Fetch official race telemetry from FastF1 and save it under `F1/Resources/`:

```bash
uv run python3 fetch_f1_data.py --year 2026 --race Miami --out F1/Resources/miami_2026.json
```

`fetch_f1_data.py` CLI flags:
- `--year` — Championship year (default: `2026`)
- `--race` — FastF1 event name (default: `"Singapore"`)
- `--out` — Output JSON file path (default: `"F1/Resources/singapore_2026.json"`)

Validate that the telemetry leader progression in `F1/Resources/*.json` matches official FastF1 lap-leader and pole records:

```bash
uv run python3 validate_leaders.py
```

### 3. Build & Install a Track Screen Saver

#### Option A: Deploy a Track Screen Saver (`deploy_track.sh`)

Fetch telemetry, validate leaders via `validate_leaders.py`, build, and install in one command:

```bash
./deploy_track.sh Miami Miami 2026
# Usage: ./deploy_track.sh <TrackName> <FastF1RaceName> [Year]  (default year: 2026)
```

Or deploy an existing `.json` dataset already in `F1/Resources/`:

```bash
./deploy_track.sh Miami
```

`deploy_track.sh`:
1. Uses `.venv/bin/python3` if present (otherwise `python3`) to fetch and validate when `<FastF1RaceName>` is provided.
2. Temporarily moves all `F1/Resources/*.json` files into `./Resources_Backup/` (with an `EXIT` trap so originals are always restored even if the build fails).
3. Selects the single matching `.json` dataset by filename or JSON `race` metadata (`name`, `track`, `country`) and copies only that file into `F1/Resources/`.
4. Builds `RaceReplay_<TrackName>.saver` and `RaceReplay_<TrackName>_Final.pkg` via `build_fresh_pkg.sh`, installs to `/Library/Screen Savers` (requires `sudo`), and clears quarantine/extended attributes.

#### Option B: Build a `.pkg` or `.saver` Manually (`build_fresh_pkg.sh` / `xcodebuild`)

Build a custom `.pkg` installer with `build_fresh_pkg.sh`:

```bash
./build_fresh_pkg.sh \
  --product-name "RaceReplay Custom" \
  --identifier "com.qubitabhay.f1.custom" \
  --pkg-name "RaceReplay_Custom.pkg" \
  --install-location "$HOME/Library/Screen Savers" \
  --non-interactive
```

`build_fresh_pkg.sh` options (run `./build_fresh_pkg.sh --help` for usage):
- `--version <value>` — Package version (default: `1.0`)
- `--identifier <value>` — Bundle & package identifier (default: `com.qubitabhay.f1`)
- `--product-name <value>` — Output `.saver` product name (default: `RaceReplay`)
- `--pkg-name <value>` — Output `.pkg` filename (default: `RaceReplay.pkg`)
- `--install-location <path>` — Target install directory (default: `/Library/Screen Savers`)
- `--non-interactive` — Disable interactive prompts
- `-h`, `--help` — Show help text

> **Install Location Note:** Installing into `/Library/Screen Savers` applies system-wide and requires `sudo`. For local testing of ad-hoc signed builds without elevated privileges, pass `--install-location "$HOME/Library/Screen Savers"` (or build directly with `xcodebuild`, whose `INSTALL_PATH` is `$(HOME)/Library/Screen Savers`).

To compile the `.saver` bundle directly with `xcodebuild`:

```bash
xcodebuild -project F1.xcodeproj -scheme F1 -configuration Release
```

## Installing an Unsigned `.pkg` Release

If you install an unsigned `.pkg` built locally or downloaded from [Releases](https://github.com/QUBITABHAY/f1_race_replay/releases), macOS Gatekeeper may block it by default:

1. **Remove the quarantine attribute** on the `.pkg`:
   ```bash
   xattr -d com.apple.quarantine <PackageName>.pkg
   ```
2. **Install the package:**
   ```bash
   sudo installer -pkg <PackageName>.pkg -target /
   ```
3. **Allow the screen saver in System Settings:**
   - Open **System Settings** > **Privacy & Security** and click **Open Anyway** if `"RaceReplay.saver"` (or `"RaceReplay_<Track>.saver"`) was blocked.
   - If it still does not appear in **Screen Saver**, clear extended attributes on the installed bundle and reopen System Settings:
     ```bash
     sudo xattr -cr "/Library/Screen Savers/RaceReplay.saver"
     ```

## Repository Layout

```text
f1_race_replay/
├── F1/
│   ├── F1.swift                  # ScreenSaverView implementation, track renderer & HUD
│   └── Resources/
│       ├── TitilliumWeb-Bold.ttf
│       ├── TitilliumWeb-Regular.ttf
│       └── TitilliumWeb-SemiBold.ttf
├── F1.xcodeproj/                 # Xcode project & shared F1 scheme (Info.plist generated)
├── fetch_f1_data.py              # FastF1 telemetry fetcher -> JSON dataset
├── validate_leaders.py           # Validates P1 leaders in F1/Resources/*.json vs FastF1
├── deploy_track.sh               # Optionally fetches/validates, isolates one track JSON, builds, and installs
├── build_fresh_pkg.sh            # Release xcodebuild + pkgbuild packager
├── pyproject.toml                # Python package metadata and dependencies
├── uv.lock                       # Locked Python dependency graph
├── .python-version               # Pinned Python 3.11
├── .gitignore
├── LICENSE
├── README.md
└── AGENTS.md
```

## Troubleshooting & Notes

- **`"No dataset found in bundle."` on screen:** `F1/Resources/` contained no `.json` file at build time. Run `fetch_f1_data.py` (or `deploy_track.sh <TrackName> <FastF1RaceName> [Year]`) to generate a race JSON in `F1/Resources/` and rebuild.
- **Generated directories:** `fetch_f1_data.py` and `validate_leaders.py` create a local `cache/` directory for FastF1 HTTP caching, and `build_fresh_pkg.sh` uses `-derivedDataPath build`. Both directories are gitignored.
- **Flag / Safety Car telemetry:** `F1/F1.swift` renders Safety Car and Yellow Flag banners when a frame has `"sc": true` or `"flag": "Y"`. Note that `fetch_f1_data.py` currently emits `"flag": "green"` and `"sc": false` by default.

## License & Attribution

Created by **Abhay Pratap Yadav** ([@QUBITABHAY](https://github.com/QUBITABHAY)).

- **Source Code:** Licensed under the [MIT License](LICENSE). Any copy, modification, or distribution of this software must retain the copyright notice (`Copyright (c) 2026 Abhay Pratap Yadav`) and permission notice from `LICENSE`.
- **Fonts:** Bundled `TitilliumWeb-Bold.ttf`, `TitilliumWeb-Regular.ttf`, and `TitilliumWeb-SemiBold.ttf` fonts (Titillium Web via Google Fonts) are licensed under the **SIL Open Font License 1.1**.
- **Disclaimers:** This project uses telemetry retrieved through [FastF1](https://docs.fastf1.dev/) and is an independent open-source project. It is not affiliated with, endorsed by, or associated with Formula 1, the Formula One group of companies, FIA, or FastF1.
