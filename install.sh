#!/usr/bin/env bash
# Install the Blood binary and opt-in discovery skill; no sudo or MCP config edits.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
BIN="$ROOT/build/bus-station"
SKILL="$ROOT/skills/bus-station"
BIN_LINK="$HOME/.local/bin/bus-station"
CODEX_LINK="$HOME/.agents/skills/bus-station"
CLAUDE_LINK="$HOME/.claude/skills/bus-station"
usage() {
  printf '%s\n' 'Usage: ./install.sh [--skip-build | --uninstall]' 'Build and install Bus Station plus its Codex and Claude skills; no global MCP settings are changed.'
}
MODE="${1:-}"
if [[ $# -gt 1 || ( "$MODE" != "" && "$MODE" != "--skip-build" && "$MODE" != "--uninstall" && "$MODE" != "--help" && "$MODE" != "-h" ) ]]; then usage >&2; exit 2; fi
if [[ "$MODE" == "--help" || "$MODE" == "-h" ]]; then usage; exit 0; fi
check_link() {
  local dst="$1" src="$2"
  if [[ -e "$dst" || -L "$dst" ]]; then
    if [[ ! -L "$dst" || "$(readlink "$dst")" != "$src" ]]; then
      printf 'Not overwriting existing unrelated path: %s\n' "$dst" >&2
      return 1
    fi
  fi
}
if [[ "$MODE" == "--uninstall" ]]; then
  # Only remove links pointing to this exact checkout, never real files or other skills.
  for pair in "$BIN_LINK|$BIN" "$CODEX_LINK|$SKILL" "$CLAUDE_LINK|$SKILL"; do
    dst="${pair%%|*}"; src="${pair#*|}"
    if [[ -L "$dst" && "$(readlink "$dst")" == "$src" ]]; then rm -- "$dst"; printf 'Removed %s\n' "$dst"; fi
  done
  exit 0
fi
# Detect all collisions up front; the operation is safe to repeat.
check_link "$BIN_LINK" "$BIN"
check_link "$CODEX_LINK" "$SKILL"
check_link "$CLAUDE_LINK" "$SKILL"
if [[ "$MODE" != "--skip-build" ]]; then
  # The version that package.lock and the sources were checked with.
  WANTED="0.0.30"
  BLOOD="${BLOOD_EXE:-$(command -v blood || true)}"
  if [[ -z "$BLOOD" && -x "$HOME/.blood/bin/blood" ]]; then BLOOD="$HOME/.blood/bin/blood"; fi
  [[ -n "$BLOOD" ]] || { printf 'Install Blood %s first, or set BLOOD_EXE.\n' "$WANTED" >&2; exit 1; }
  FOUND="$("$BLOOD" --version)"
  [[ "$FOUND" == *"$WANTED"* ]] || { printf 'Blood %s is required, found: %s\n' "$WANTED" "$FOUND" >&2; exit 1; }
  mkdir -p "$ROOT/build"
  # A frozen build does not download the locked packages of a new machine.
  (cd "$ROOT" && "$BLOOD" pkg fetch && "$BLOOD" --frozen build --release -o "$BIN")
fi
[[ -x "$BIN" && -f "$SKILL/SKILL.md" ]] || { printf '%s\n' 'Missing compiled binary or skill. Run ./install.sh without --skip-build.' >&2; exit 1; }
mkdir -p "$(dirname "$BIN_LINK")" "$(dirname "$CODEX_LINK")" "$(dirname "$CLAUDE_LINK")"
for pair in "$BIN_LINK|$BIN" "$CODEX_LINK|$SKILL" "$CLAUDE_LINK|$SKILL"; do
  dst="${pair%%|*}"; src="${pair#*|}"
  if [[ ! -L "$dst" ]]; then ln -s "$src" "$dst"; fi
done
"$BIN_LINK" --version
printf '%s\n' 'Installed Bus Station and the Codex and Claude discovery skills.' 'Run: bus-station' 'Ask a coding agent: Connect to Bus Station as a worker (or orchestrator).'
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) printf '%s\n' 'If the shell cannot find bus-station, add ~/.local/bin to PATH. No shell startup file was modified.' ;;
esac
