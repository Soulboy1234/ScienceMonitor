#!/bin/bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION=""
OUTPUT_DIR="$ROOT/dist"
STAGE_ONLY=0
DEFAULT_MODEL="${SCIENCEMONITOR_INSTALL_MODEL:-qwen3:8b}"

usage() {
  cat <<'EOF'
Usage: ./scripts/build_macos_installer.sh [--version VERSION] [--output-dir DIR] [--stage-only]

Builds a macOS DMG containing ScienceMonitor and its one-click installer.
Set SCIENCEMONITOR_INSTALL_MODEL to override the packaged default Ollama model.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version)
      VERSION="${2:-}"
      shift 2
      ;;
    --output-dir)
      OUTPUT_DIR="${2:-}"
      shift 2
      ;;
    --stage-only)
      STAGE_ONLY=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  VERSION="$(git -C "$ROOT" describe --tags --always 2>/dev/null || echo dev)"
fi
VERSION="${VERSION#v}"
SAFE_VERSION="${VERSION//\//-}"
PACKAGE_NAME="ScienceMonitor-$SAFE_VERSION-macOS"
STAGE_ROOT="$OUTPUT_DIR/$PACKAGE_NAME"
PAYLOAD_ROOT="$STAGE_ROOT/payload/ScienceMonitor"
DMG_PATH="$OUTPUT_DIR/$PACKAGE_NAME.dmg"

mkdir -p "$OUTPUT_DIR"
rm -rf "$STAGE_ROOT"
mkdir -p "$PAYLOAD_ROOT"

echo "Staging ScienceMonitor $VERSION with default model $DEFAULT_MODEL"
/usr/bin/rsync -a \
  --exclude-from="$ROOT/scripts/installer/release_excludes.txt" \
  "$ROOT/" "$PAYLOAD_ROOT/"

/usr/bin/ditto \
  "$ROOT/scripts/installer/macos/install_sciencemonitor.sh" \
  "$STAGE_ROOT/安装 ScienceMonitor.command"
chmod +x "$STAGE_ROOT/安装 ScienceMonitor.command"

/usr/bin/ditto \
  "$ROOT/docs/user_guides/macos_installer_quick_start.md" \
  "$STAGE_ROOT/先读我.md"

printf '%s\n' "$DEFAULT_MODEL" > "$STAGE_ROOT/默认模型.txt"

if [[ "$STAGE_ONLY" -eq 1 ]]; then
  echo "Installer stage ready: $STAGE_ROOT"
  exit 0
fi

[[ "$(uname -s)" == "Darwin" ]] || {
  echo "DMG creation requires macOS. Use --stage-only on other systems." >&2
  exit 1
}

rm -f "$DMG_PATH"
if [[ -x /usr/sbin/diskutil ]] && /usr/sbin/diskutil image create from --help >/dev/null 2>&1; then
  /usr/sbin/diskutil image create from \
    --volumeName "ScienceMonitor $VERSION" \
    --format UDZO \
    "$STAGE_ROOT" \
    "$DMG_PATH"
else
  /usr/bin/hdiutil create \
    -volname "ScienceMonitor $VERSION" \
    -srcfolder "$STAGE_ROOT" \
    -ov \
    -format UDZO \
    "$DMG_PATH"
fi

if [[ -n "${SCIENCEMONITOR_CODESIGN_IDENTITY:-}" ]]; then
  /usr/bin/codesign --force --sign "$SCIENCEMONITOR_CODESIGN_IDENTITY" "$DMG_PATH"
fi

echo "Installer ready: $DMG_PATH"
