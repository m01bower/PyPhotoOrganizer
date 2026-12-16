#!/usr/bin/env bash
# Build the Linux installers from a clean checkout (C18): screens, frozen engine, ExifTool,
# then the AppImage and .deb with electron-builder, then the packaged smoke test.
#
# Usage: v2/packaging/build-linux.sh [--appimage-only] [--no-smoke]
# Needs: Node 18+ with npm, and the repository's .venv with the engine and build extra
#   (.venv/bin/python -m pip install -e 'v2[build]'). PYTHON overrides the build Python.
# Output (never committed): v2/packaging/dist/{engine,exiftool}, v2/desktop/dist/*.AppImage, *.deb
set -euo pipefail
V2="$(cd "$(dirname "$0")/.." && pwd)"
# The build Python: $PYTHON, else the nearest .venv above v2/ (as the desktop wrapper finds it).
if [ -z "${PYTHON:-}" ]; then
  d="$V2"
  while [ "$d" != / ] && [ ! -x "$d/.venv/bin/python" ]; do d="$(dirname "$d")"; done
  PYTHON="$d/.venv/bin/python"
fi
TARGET=dist
SMOKE=1
for a in "$@"; do
  case "$a" in
    --appimage-only) TARGET=dist:appimage ;;
    --no-smoke) SMOKE=0 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done
[ -x "$PYTHON" ] || { echo "no build Python at $PYTHON (set PYTHON=...)"; exit 1; }

"$PYTHON" "$V2/packaging/build_engine.py" --screens
cd "$V2/desktop"
npm ci --no-audit --no-fund
npm test
npm run "$TARGET"
[ "$SMOKE" = 1 ] && scripts/smoke-packaged.sh
du -sh "$V2/packaging/dist/engine" "$V2/packaging/dist/exiftool" dist/*.AppImage dist/*.deb 2>/dev/null || true
