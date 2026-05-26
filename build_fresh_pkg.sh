#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PROJECT="F1.xcodeproj"
SCHEME="F1"
CONFIGURATION="Release"
DERIVED_DATA="build"
IDENTIFIER="com.qubitabhay.f1"
PRODUCT_NAME="F1"
VERSION="1.0"
PKG_NAME="Canadian_F1.pkg"
INTERACTIVE="1"
INSTALL_LOCATION="/Library/Screen Savers"

# Note: On recent macOS, installing to /Library/Screen Savers might require 
# signed/notarized code. For local testing, ~/Library/Screen Savers is preferred.

usage() {
  cat <<'EOF'
Usage: ./build_fresh_pkg.sh [options]

Options:
  --version <value>       Package version (default: 1.0)
  --identifier <value>    Package identifier (required if --non-interactive)
  --product-name <value>  Product name (e.g. "F1 Canadian")
  --pkg-name <value>      Output pkg name (required if --non-interactive)
  --install-location <p>  Install location (default: /Library/Screen Savers)
  --non-interactive       Disable prompts (all required values must be passed)
  -h, --help              Show this help

This script:
1) Cleans and builds the F1 target in Release
2) Uses build/Build/Products/Release/F1.saver as package component
3) Creates a fresh pkg with pkgbuild
EOF
}

prompt_required() {
  local label="$1"
  local value=""

  while [[ -z "$value" ]]; do
    read -p "$label: " value
  done

  printf '%s' "$value"
}

prompt_with_default() {
  local label="$1"
  local default_value="$2"
  local value=""

  read -p "$label [$default_value]: " value
  if [[ -z "$value" ]]; then
    value="$default_value"
  fi

  printf '%s' "$value"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      VERSION="$2"
      shift 2
      ;;
    --identifier)
      IDENTIFIER="$2"
      shift 2
      ;;
    --product-name)
      PRODUCT_NAME="$2"
      shift 2
      ;;
    --pkg-name)
      PKG_NAME="$2"
      shift 2
      ;;
    --install-location)
      INSTALL_LOCATION="$2"
      shift 2
      ;;
    --non-interactive)
      INTERACTIVE="0"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage
      exit 1
      ;;
  esac
done

if [[ "$INTERACTIVE" == "1" && -t 0 ]]; then
  if [[ -z "$IDENTIFIER" ]]; then
    IDENTIFIER="$(prompt_required "Package identifier (e.g. com.yourname.screensaver)")"
  fi

  if [[ -z "$PKG_NAME" ]]; then
    PKG_NAME="$(prompt_required "Output pkg name (e.g. Suzuka_f1.pkg)")"
  fi

  VERSION="$(prompt_with_default "Package version" "$VERSION")"
  INSTALL_LOCATION="$(prompt_with_default "Install location" "$INSTALL_LOCATION")"
else
  if [[ -z "$IDENTIFIER" || -z "$PKG_NAME" ]]; then
    echo "--identifier and --pkg-name are required in non-interactive mode." >&2
    exit 1
  fi
fi

echo "==> Cleaning + building ${SCHEME} (${CONFIGURATION})"
xcodebuild \
  -project "$PROJECT" \
  -scheme "$SCHEME" \
  -configuration "$CONFIGURATION" \
  -derivedDataPath "$DERIVED_DATA" \
  PRODUCT_NAME="$PRODUCT_NAME" \
  PRODUCT_BUNDLE_IDENTIFIER="$IDENTIFIER" \
  clean build

SAVER_PATH="$DERIVED_DATA/Build/Products/$CONFIGURATION/$PRODUCT_NAME.saver"
if [[ ! -d "$SAVER_PATH" ]]; then
  echo "Build output not found: $SAVER_PATH" >&2
  exit 1
fi

echo "==> Creating fresh package: $PKG_NAME"
rm -f "$PKG_NAME"
pkgbuild \
  --component "$SAVER_PATH" \
  --install-location "$INSTALL_LOCATION" \
  --identifier "$IDENTIFIER" \
  --version "$VERSION" \
  "$PKG_NAME"

echo "==> Verifying payload"
pkgutil --payload-files "$PKG_NAME" | head -n 20

echo
echo "Done: $SCRIPT_DIR/$PKG_NAME"