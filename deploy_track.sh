#!/bin/bash

# deploy_track.sh
# Automates the removal, build, and installation of a specific F1 track screen saver.
# Usage: ./deploy_track.sh "Miami"
# Usage: ./deploy_track.sh "Suzuka"

set -e

TRACK_NAME=$1

if [[ -z "$TRACK_NAME" ]]; then
    echo "Usage: ./deploy_track.sh <TrackName>"
    echo "Example: ./deploy_track.sh Miami"
    exit 1
fi

# Normalize names
TRACK_LOWER=$(echo "$TRACK_NAME" | tr '[:upper:]' '[:lower:]')
SAVER_DISPLAY_NAME="F1 $TRACK_NAME"
SAVER_FILENAME="F1_$TRACK_NAME.saver"
INSTALL_PATH="/Library/Screen Savers/$SAVER_FILENAME"
IDENTIFIER="com.qubitabhay.f1.$TRACK_LOWER"
PKG_NAME="F1_${TRACK_NAME}_Final.pkg"

# 1. Prepare data (only include the relevant JSON)
echo "==> 1. Preparing resources for $TRACK_NAME..."
mkdir -p ./Resources_Backup
# Backup all json files
mv F1/Resources/*.json ./Resources_Backup/ 2>/dev/null || true

# Find matching JSON file using multiple fallback strategies
MATCHING_JSON=""

# Strategy A: Direct matches (e.g. canada_2026.json or canada.json)
for f in "./Resources_Backup/${TRACK_LOWER}_2026.json" "./Resources_Backup/${TRACK_LOWER}.json"; do
    if [[ -f "$f" ]]; then
        MATCHING_JSON="$f"
        break
    fi
done

# Strategy B: Case-insensitive substring match on filename (e.g. "canadian" containing "canada")
if [[ -z "$MATCHING_JSON" ]]; then
    match=$(find ./Resources_Backup -maxdepth 1 -iname "*${TRACK_LOWER}*.json" | head -n 1)
    if [[ -n "$match" && -f "$match" ]]; then
        MATCHING_JSON="$match"
    fi
fi

# Strategy C: Python-based smart lookup inside the JSON contents (checks event name, track, or country)
if [[ -z "$MATCHING_JSON" ]] && command -v python3 >/dev/null 2>&1; then
    match=$(python3 -c "
import os, json
query = '$TRACK_NAME'.lower()
for f in os.listdir('./Resources_Backup'):
    if f.endswith('.json'):
        p = os.path.join('./Resources_Backup', f)
        try:
            with open(p, 'r', encoding='utf-8') as file:
                d = json.load(file)
                r = d.get('race', {})
                if (query in f.lower() or 
                    query in r.get('name', '').lower() or 
                    query in r.get('track', '').lower() or 
                    query in r.get('country', '').lower()):
                    print(p)
                    break
        except:
            pass
" 2>/dev/null)
    if [[ -n "$match" && -f "$match" ]]; then
        MATCHING_JSON="$match"
    fi
fi

# Strategy D: Simple grep fallback check inside JSON metadata fields
if [[ -z "$MATCHING_JSON" ]]; then
    for f in ./Resources_Backup/*.json; do
        if [[ -f "$f" ]]; then
            if grep -q -i -E "\"name\"|\"track\"|\"country\"" "$f" && grep -q -i "$TRACK_NAME" "$f"; then
                MATCHING_JSON="$f"
                break
            fi
        fi
    done
fi

if [[ -n "$MATCHING_JSON" && -f "$MATCHING_JSON" ]]; then
    echo "    Found matching dataset: $(basename "$MATCHING_JSON")"
    cp "$MATCHING_JSON" F1/Resources/
else
    echo "Error: Could not find any JSON dataset matching '$TRACK_NAME' in resources."
    # Restore whatever we moved
    mv ./Resources_Backup/*.json F1/Resources/ 2>/dev/null || true
    rmdir ./Resources_Backup 2>/dev/null || true
    exit 1
fi

echo "==> 2. Cleaning up old installation: $INSTALL_PATH"
sudo rm -rf "$INSTALL_PATH"

echo "==> 3. Killing active screen saver processes..."
killall -9 legacyScreenSaver 2>/dev/null || true
killall -9 ScreenSaverEngine 2>/dev/null || true

echo "==> 4. Building and packaging: $SAVER_DISPLAY_NAME"
./build_fresh_pkg.sh \
    --product-name "F1_$TRACK_NAME" \
    --identifier "$IDENTIFIER" \
    --pkg-name "$PKG_NAME" \
    --non-interactive

echo "==> 5. Installing package..."
xattr -d com.apple.quarantine "$PKG_NAME" 2>/dev/null || true
sudo installer -pkg "$PKG_NAME" -target /

echo "==> 6. Clearing security attributes..."
sudo xattr -cr "$INSTALL_PATH"

# Restore all JSONs
mv ./Resources_Backup/*.json F1/Resources/ 2>/dev/null || true
rmdir ./Resources_Backup

echo "==> Done! '$SAVER_DISPLAY_NAME' has been installed."
echo "You can now find it in System Settings alongside other versions."
