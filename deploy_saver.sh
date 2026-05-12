#!/bin/bash

# deploy_saver.sh
# Automates the removal, build, and installation of the F1 screen saver.

set -e

SAVER_NAME="F1.saver"
INSTALL_PATH="/Library/Screen Savers/$SAVER_NAME"
IDENTIFIER="com.qubitabhay.f1"
PKG_NAME="F1_Deploy.pkg"

echo "==> 1. Cleaning up old installation..."
sudo rm -rf "$INSTALL_PATH"

echo "==> 2. Killing active screen saver processes..."
killall -9 legacyScreenSaver 2>/dev/null || true
killall -9 ScreenSaverEngine 2>/dev/null || true

echo "==> 3. Building and packaging..."
./build_fresh_pkg.sh --identifier "$IDENTIFIER" --pkg-name "$PKG_NAME" --non-interactive

echo "==> 4. Installing package..."
xattr -d com.apple.quarantine "$PKG_NAME" 2>/dev/null || true
sudo installer -pkg "$PKG_NAME" -target /

echo "==> 5. Clearing security attributes..."
sudo xattr -cr "$INSTALL_PATH"

echo "==> Done! Please restart System Settings to see the changes."
