#!/bin/bash

# add_track.sh
# Automates fetching, validating, and deploying a new F1 track screensaver.
# Usage: ./add_track.sh [TrackName] [FastF1RaceName] [Year]
# Example: ./add_track.sh Miami Miami 2026

set -e

# Change to script directory
cd "$(dirname "$0")"

TRACK_NAME=$1
FASTF1_RACE=$2
YEAR=$3

# Interactive prompts if arguments are not provided
if [[ -z "$TRACK_NAME" ]]; then
    read -p "Enter Track Name (e.g. Miami): " TRACK_NAME
fi

if [[ -z "$FASTF1_RACE" ]]; then
    read -p "Enter FastF1 Event Name (e.g. Miami): " FASTF1_RACE
fi

if [[ -z "$YEAR" ]]; then
    read -p "Enter Year [2026]: " YEAR
    if [[ -z "$YEAR" ]]; then
        YEAR="2026"
    fi
fi

TRACK_LOWER=$(echo "$TRACK_NAME" | tr '[:upper:]' '[:lower:]')
OUT_FILE="F1/Resources/${TRACK_LOWER}_${YEAR}.json"

echo "==> 1. Locating Python environment..."
PYTHON_EXEC="python3"
if [[ -d ".venv" && -x ".venv/bin/python3" ]]; then
    PYTHON_EXEC=".venv/bin/python3"
    echo "    Using virtual environment Python: $PYTHON_EXEC"
else
    echo "    Using system Python: $PYTHON_EXEC"
fi

echo "==> 2. Fetching F1 data for '$FASTF1_RACE' ($YEAR)..."
$PYTHON_EXEC fetch_f1_data.py --year "$YEAR" --race "$FASTF1_RACE" --out "$OUT_FILE"

echo "==> 3. Validating leaders in telemetry data..."
$PYTHON_EXEC validate_leaders.py

echo "==> 4. Deploying F1 $TRACK_NAME screensaver..."
./deploy_track.sh "$TRACK_NAME"

echo "==> Success! Track '$TRACK_NAME' has been successfully added, validated, and deployed."
