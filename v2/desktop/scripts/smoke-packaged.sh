#!/usr/bin/env bash
# Smoke test of the packaged app (C18): runs the AppImage (or dist/linux-unpacked) hidden with a
# fresh user-data folder, so the database is created where a first run would put it.
#
# What it checks: the frozen engine starts from the bundle (not the .venv), its ready line
# parses, /api/v1/jobs/list_jobs answers with the key and refuses without it, the screens page
# loads in the locked-down window, Open in its own window (the preload's openPhotoWindow) opens a second
# locked-down window that draws the photo (CC-070), an import of a few photos runs through the bundled ExifTool,
# and after quitting no engine or ExifTool process is left; then, with a pointer naming a database that is not
# there, the app stops at the start window (exit 2) and makes no database anywhere.
# Usage: scripts/smoke-packaged.sh [APP] [PHOTO_FOLDER]
#   APP defaults to the newest dist/*.AppImage; PHOTO_FOLDER (optional) is copied and imported.
#   With PYPHOTO_SMOKE_PLAY=<photo id of a video> (and a database that has one, --db), the window also plays
#   and seeks that video from the engine (CC-070).
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
APP="${1:-$(ls -t "$HERE"/dist/*.AppImage 2>/dev/null | head -1)}"
PHOTOS="${2:-}"
[ -x "$APP" ] || { echo "no packaged app found (build with npm run dist:appimage)"; exit 1; }
WORK="$(mktemp -d "${TMPDIR:-/tmp}/pyphoto-smoke-XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
export XDG_CONFIG_HOME="$WORK/config"

# Every module on its stand-in except imports and storage (the archive disk); imports then reads the photos with ExifTool.
STANDINS=all
if [ -n "$PHOTOS" ]; then
  mkdir -p "$WORK/photos"
  find "$PHOTOS" -maxdepth 1 -type f \( -iname '*.jpg' -o -iname '*.jpeg' \) | head -40 | xargs -r -I{} cp {} "$WORK/photos/"
  export PYPHOTO_SMOKE_IMPORT="$WORK/photos" PYPHOTO_SMOKE_ARCHIVE="$WORK/archive"
  mkdir -p "$PYPHOTO_SMOKE_ARCHIVE"
  STANDINS=$(cd "$HERE/../core" && ls -d */ | tr -d / | while read -r m; do
    [ -f "$m/service.py" ] && [ "$m" != imports ] && [ "$m" != storage ] && echo "$m"; done | paste -sd,)
fi

before=$(pgrep -fc 'pyphoto-engine|exiftool|ffmpeg -hide_banner -nostdin' || true)
set +e
"$APP" --smoke-test --standins "$STANDINS" 2>&1 | tee "$WORK/out.log" | grep -E '^SMOKE|rror'
code=${PIPESTATUS[0]}
set -e
sleep 1
after=$(pgrep -fc 'pyphoto-engine|exiftool|ffmpeg -hide_banner -nostdin' || true)
grep -q '^SMOKE engine: frozen ' "$WORK/out.log" || { echo "FAIL: the engine did not come from the bundle"; code=1; }
[ -f "$XDG_CONFIG_HOME/PyPhotoOrganizer/PyPhotoOrganizer.pyphoto.db" ] || { echo "FAIL: no database in the user-data folder"; code=1; }
if [ "$after" -gt "$before" ]; then
  echo "FAIL: processes left behind:"; pgrep -fa 'pyphoto-engine|exiftool|ffmpeg -hide_banner -nostdin'; code=1
else
  echo "no engine or ExifTool process left behind"
fi
# Start fresh or not at all: a pointer naming a database that is not there must not make one.
export XDG_CONFIG_HOME="$WORK/config-missing"
MISSING="$WORK/unplugged/Photos-DB/PyPhotoOrganizer.pyphoto.db"
mkdir -p "$XDG_CONFIG_HOME/PyPhotoOrganizer"
printf '{"database": "%s"}\n' "$MISSING" > "$XDG_CONFIG_HOME/PyPhotoOrganizer/database-location.json"
set +e
"$APP" --smoke-test 2>&1 | tee "$WORK/missing.log" | grep -E '^SMOKE'
mcode=${PIPESTATUS[0]}
set -e
if [ "$mcode" -ne 2 ] || ! grep -q '^SMOKE start: missing ' "$WORK/missing.log"; then
  echo "FAIL: a missing pointer database was not stopped at the start window (exit $mcode)"; code=1
elif [ -e "$MISSING" ] || [ -e "$WORK/unplugged" ] || [ -e "$XDG_CONFIG_HOME/PyPhotoOrganizer/PyPhotoOrganizer.pyphoto.db" ]; then
  echo "FAIL: a database was made although the pointer's one is missing"; code=1
else
  echo "a missing pointer database is not made (start window asks)"
fi
[ "$code" -eq 0 ] && echo "PACKAGED SMOKE PASSED" || echo "PACKAGED SMOKE FAILED (exit $code)"
exit "$code"
