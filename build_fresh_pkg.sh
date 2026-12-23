#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PROJECT="F1.xcodeproj"
SCHEME="F1"
CONFIGURATION="Release"
DERIVED_DATA="build"
IDENTIFIER="com.qubitabhay.f1"
PRODUCT_NAME="RaceReplay"
VERSION="1.0"
PKG_NAME="RaceReplay.pkg"
INTERACTIVE="1"
INSTALL_LOCATION="/Library/Screen Savers"

# Note: On recent macOS, installing to /Library/Screen Savers may require
# signed/notarized code. For local testing, ~/Library/Screen Savers is preferred.

usage() {
  cat <<'EOF'
Usage: ./build_fresh_pkg.sh [options]

Options:
  --version <value>       Package version (default: 1.0)
  --identifier <value>    Package identifier (default: com.qubitabhay.f1)
  --product-name <value>  Product name (default: RaceReplay, e.g. "RaceReplay Custom")
  --pkg-name <value>      Output pkg name (default: RaceReplay.pkg)
  --install-location <p>  Install location (default: /Library/Screen Savers)
  --non-interactive       Disable prompts
  -h, --help              Show this help

This script:
1) Cleans and builds the F1 target in Release
2) Uses build/Build/Products/Release/<product-name>.saver as package component
3) Creates a fresh .pkg with pkgbuild
EOF
}

require_value() {
  if [[ $# -lt 2 || -z "$2" ]]; then
    echo "Missing value for $1" >&2
    usage >&2
    exit 1
  fi
}

prompt_with_default() {
  local label="$1"
  local default_value="$2"
  local value=""
  read -r -p "$label [$default_value]: " value
  printf '%s' "${value:-$default_value}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)          require_value "$@"; VERSION="$2"; shift 2 ;;
    --identifier)       require_value "$@"; IDENTIFIER="$2"; shift 2 ;;
    --product-name)     require_value "$@"; PRODUCT_NAME="$2"; shift 2 ;;
    --pkg-name)         require_value "$@"; PKG_NAME="$2"; shift 2 ;;
    --install-location) require_value "$@"; INSTALL_LOCATION="$2"; shift 2 ;;
    --non-interactive)  INTERACTIVE="0"; shift ;;
    -h|--help)          usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

if [[ "$INTERACTIVE" == "1" && -t 0 ]]; then
  IDENTIFIER="$(prompt_with_default "Package identifier" "$IDENTIFIER")"
  PKG_NAME="$(prompt_with_default "Output pkg name" "$PKG_NAME")"
  VERSION="$(prompt_with_default "Package version" "$VERSION")"
  INSTALL_LOCATION="$(prompt_with_default "Install location" "$INSTALL_LOCATION")"
elif [[ -z "$IDENTIFIER" || -z "$PKG_NAME" ]]; then
  echo "--identifier and --pkg-name are required in non-interactive mode." >&2
  exit 1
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
