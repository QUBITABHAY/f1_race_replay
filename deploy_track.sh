#!/usr/bin/env bash
set -euo pipefail

# deploy_track.sh
# Builds and installs a track-specific F1 screen saver, optionally fetching and
# validating telemetry first.
#
# Usage:
#   ./deploy_track.sh <TrackName>                       # deploy existing JSON
#   ./deploy_track.sh <TrackName> <FastF1Race> [Year]   # fetch, validate, deploy

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ $# -lt 1 || $# -gt 3 || "$1" == "-h" || "$1" == "--help" ]]; then
  echo "Usage:"
  echo "  ./deploy_track.sh <TrackName>                     # deploy existing JSON in F1/Resources/"
  echo "  ./deploy_track.sh <TrackName> <FastF1Race> [Year] # fetch, validate, then deploy (default year: 2026)"
  echo "Example: ./deploy_track.sh Miami Miami 2026"
  [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]] && exit 0 || exit 1
fi

TRACK_NAME="$1"
FASTF1_RACE="${2:-}"
YEAR="${3:-2026}"
TRACK_LOWER="$(printf '%s' "$TRACK_NAME" | tr '[:upper:]' '[:lower:]')"
SAVER_PRODUCT="RaceReplay_$TRACK_NAME"
INSTALL_PATH="/Library/Screen Savers/${SAVER_PRODUCT}.saver"
IDENTIFIER="com.qubitabhay.f1.$TRACK_LOWER"
PKG_NAME="RaceReplay_${TRACK_NAME}_Final.pkg"
BACKUP_DIR="./Resources_Backup"

PYTHON_EXEC="python3"
if [[ -x ".venv/bin/python3" ]]; then
  PYTHON_EXEC=".venv/bin/python3"
fi

if [[ -n "$FASTF1_RACE" ]]; then
  OUT_FILE="F1/Resources/${TRACK_LOWER}_${YEAR}.json"
  echo "==> Fetching '$FASTF1_RACE' ($YEAR) -> $OUT_FILE"
  "$PYTHON_EXEC" fetch_f1_data.py --year "$YEAR" --race "$FASTF1_RACE" --out "$OUT_FILE"

  echo "==> Validating leaders in telemetry data..."
  "$PYTHON_EXEC" validate_leaders.py
fi

restore_resources() {
  shopt -s nullglob
  local backed_up=("$BACKUP_DIR"/*.json)
  if (( ${#backed_up[@]} > 0 )); then
    mv "${backed_up[@]}" F1/Resources/
  fi
  rmdir "$BACKUP_DIR" 2>/dev/null || true
}

echo "==> Isolating dataset for $TRACK_NAME..."
mkdir -p "$BACKUP_DIR"
trap restore_resources EXIT

shopt -s nullglob
EXISTING_JSONS=(F1/Resources/*.json)
if (( ${#EXISTING_JSONS[@]} > 0 )); then
  mv "${EXISTING_JSONS[@]}" "$BACKUP_DIR/"
fi
shopt -u nullglob

MATCHING_JSON="$("$PYTHON_EXEC" - "$BACKUP_DIR" "$TRACK_LOWER" "$YEAR" <<'PY'
import json, os, sys

backup_dir, query, year = sys.argv[1], sys.argv[2], sys.argv[3]
files = sorted(f for f in os.listdir(backup_dir) if f.endswith(".json"))

for exact in (f"{query}_{year}.json", f"{query}_2026.json", f"{query}.json"):
    if exact in files:
        print(os.path.join(backup_dir, exact))
        sys.exit(0)

for f in files:
    if query in f.lower():
        print(os.path.join(backup_dir, f))
        sys.exit(0)

for f in files:
    path = os.path.join(backup_dir, f)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            race = json.load(fh).get("race", {})
    except Exception:
        continue
    if any(query in str(race.get(k, "")).lower() for k in ("name", "track", "country")):
        print(path)
        sys.exit(0)
PY
)"

if [[ -z "$MATCHING_JSON" || ! -f "$MATCHING_JSON" ]]; then
  echo "Error: Could not find any JSON dataset matching '$TRACK_NAME' in F1/Resources/." >&2
  exit 1
fi

echo "    Using dataset: $(basename "$MATCHING_JSON")"
cp "$MATCHING_JSON" F1/Resources/

echo "==> Removing old installation: $INSTALL_PATH"
sudo rm -rf "$INSTALL_PATH"

echo "==> Stopping active screen saver processes..."
killall -9 legacyScreenSaver 2>/dev/null || true
killall -9 ScreenSaverEngine 2>/dev/null || true

echo "==> Building and packaging: $SAVER_PRODUCT"
./build_fresh_pkg.sh \
  --product-name "$SAVER_PRODUCT" \
  --identifier "$IDENTIFIER" \
  --pkg-name "$PKG_NAME" \
  --non-interactive

echo "==> Installing package..."
xattr -d com.apple.quarantine "$PKG_NAME" 2>/dev/null || true
sudo installer -pkg "$PKG_NAME" -target /

echo "==> Clearing security attributes..."
sudo xattr -cr "$INSTALL_PATH"

echo "==> Done! '$SAVER_PRODUCT' has been installed."
echo "    You can now select it in System Preferences -> Desktop & Screen Saver -> Screen Saver."
