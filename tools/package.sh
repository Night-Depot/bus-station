#!/usr/bin/env bash
# Pack a built binary with its installer and skill as the release archive that get.sh downloads.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
[[ $# -eq 2 ]] || { printf '%s\n' 'Usage: tools/package.sh BINARY OUTDIR' >&2; exit 2; }
# get.sh has the same names.
case "$(uname -sm)" in
  "Darwin arm64") NAME="bus-station-macos-arm64.tar.gz" ;;
  "Linux x86_64") NAME="bus-station-linux-x86_64.tar.gz" ;;
  *) printf 'No release archive for this platform: %s\n' "$(uname -sm)" >&2; exit 1 ;;
esac
WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT
# The same layout as a checkout, so install.sh works in the unpacked folder as it is.
TOP="$WORK/bus-station"
mkdir -p "$TOP/build" "$2"
cp "$1" "$TOP/build/bus-station"
# A binary that came through a CI artifact has lost its mode.
chmod 755 "$TOP/build/bus-station"
cp -R "$ROOT/install.sh" "$ROOT/skills" "$ROOT/LICENSE" "$ROOT/tools/LICENSE-UNICODE.txt" "$TOP"
# Without these two, macOS adds its file attributes as "._" files.
COPYFILE_DISABLE=1 tar --no-xattrs --exclude __pycache__ --exclude .DS_Store -czf "$2/$NAME" -C "$WORK" bus-station
printf 'Packed %s\n' "$2/$NAME"
