#!/bin/sh
# Download the released Bus Station and install it; run it again to update.
#
#   curl -fsSL https://raw.githubusercontent.com/Night-Depot/bus-station/main/get.sh | sh
#
# The program goes to ~/.local/lib/bus-station. Its install.sh links it into
# ~/.local/bin and links the skill for Codex and Claude. No sudo, no change to
# shell startup files.
#
# BUS_STATION_RELEASE is the URL of the folder with the archives, by default the
# latest release. To install a certain version:
#
#   curl -fsSL https://raw.githubusercontent.com/Night-Depot/bus-station/main/get.sh |
#     BUS_STATION_RELEASE=https://github.com/Night-Depot/bus-station/releases/download/v0.9.4 sh
#
# To uninstall, remove the links and then the folder:
#
#   ~/.local/lib/bus-station/install.sh --uninstall
#   rm -r ~/.local/lib/bus-station
set -eu

fail() {
  printf '%s\n' "$@" >&2
  exit 1
}

# Runs at every exit. Unless the new version is complete, put back what was there.
cleanup() {
  trap '' HUP INT TERM
  if [ "$complete" = no ]; then
    if [ -d "$work/old" ]; then
      if ! { rm -rf "$lib" && mv "$work/old" "$lib"; }; then
        printf 'Could not restore the previous version. It is in %s\n' "$work/old" >&2
        return
      fi
    elif [ "$fresh" = yes ] && [ -d "$lib" ]; then
      # install.sh may have made links before it failed.
      "$lib/install.sh" --uninstall >/dev/null 2>&1 || true
      rm -rf "$lib"
    fi
  fi
  rm -rf "$work"
}

# All the work is in a function that the last line calls, so a download that was
# cut off runs nothing.
main() {
  release="${BUS_STATION_RELEASE:-https://github.com/Night-Depot/bus-station/releases/latest/download}"
  lib="$HOME/.local/lib/bus-station"

  # tools/package.sh has the same names.
  case "$(uname -sm)" in
    "Darwin arm64") name="bus-station-macos-arm64.tar.gz" ;;
    "Linux x86_64") name="bus-station-linux-x86_64.tar.gz" ;;
    *) fail "There is no released Bus Station for this platform: $(uname -sm)" \
      'Build it from source: https://github.com/Night-Depot/bus-station#readme' ;;
  esac

  fresh=yes
  if [ -e "$lib" ] || [ -L "$lib" ]; then
    fresh=no
    if [ -L "$lib" ] || [ -e "$lib/.git" ] || [ ! -f "$lib/build/bus-station" ] || [ ! -f "$lib/install.sh" ]; then
      fail "Not replacing a folder that get.sh did not make: $lib"
    fi
  fi

  # Beside the final folder, so that both moves below are renames on one disk.
  mkdir -p "$HOME/.local/lib"
  complete=no
  work="$(mktemp -d "$HOME/.local/lib/.bus-station.XXXXXX")"
  trap cleanup EXIT
  trap 'exit 1' HUP INT TERM

  printf 'Downloading %s\n' "$release/$name"
  curl -fsSL -o "$work/$name" "$release/$name"
  curl -fsSL -o "$work/SHA256SUMS" "$release/SHA256SUMS"
  wanted="$(awk -v name="$name" '$2 == name || $2 == "*" name { print $1 }' "$work/SHA256SUMS")"
  [ -n "$wanted" ] || fail "SHA256SUMS has no checksum for $name. Nothing was installed."
  if command -v sha256sum >/dev/null; then
    found="$(sha256sum <"$work/$name")"
  else
    found="$(shasum -a 256 <"$work/$name")"
  fi
  [ "${found%% *}" = "$wanted" ] || fail "The checksum of $name is wrong. Nothing was installed."

  # -o: files belong to the user who runs this, also when that is root.
  tar -xzof "$work/$name" -C "$work"
  # A running station keeps its old program: the folder is replaced, not written over.
  if [ "$fresh" = no ]; then mv "$lib" "$work/old"; fi
  mv "$work/bus-station" "$lib"
  "$lib/install.sh" --skip-build || fail 'The installation failed and was undone.'
  complete=yes
}

main
