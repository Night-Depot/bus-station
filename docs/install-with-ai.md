# Installing Bus Station with a coding agent

These instructions are for the agent. If you are the user, paste this into Claude Code, Codex or another agent that can run shell commands:

> Install Bus Station for me. Follow https://raw.githubusercontent.com/Night-Depot/bus-station/main/docs/install-with-ai.md

## Rules

- Do not use `sudo`, and do not edit MCP settings. Edit a shell startup file only if the user agrees.
- If a file is in the way, do not delete or overwrite it. Show it to the user and ask.
- Do not run `bus-station` without a command: it opens a full-screen program that waits for a key. Do not use `--managed` either: it starts real Claude or Codex agents on the user's account. Both are for the user to start.
- Each block below works in a new shell. If a command fails, look in [Problems](#problems) before you try something else.

## 1. Check the machine

```sh
uname -sm
readlink ~/.local/bin/bus-station
```

| `uname -sm` | |
| --- | --- |
| `Darwin arm64` | Supported from macOS 15 (`sw_vers -productVersion`) |
| `Linux x86_64` | Supported from glibc 2.36 (`ldd --version`), for example Ubuntu 24.04 or Debian 12. Older systems, such as Ubuntu 22.04, are not supported. |
| `Linux aarch64` | There is no ready program. It can be [built from source](#build-from-source), but is not tested there. |
| Anything else | Not supported. On Windows, suggest WSL 2, and say that Bus Station has not been tested there. |

If `readlink` prints a path, Bus Station is already installed. A path in `~/.local/lib/bus-station` is updated by step 2. Any other path is a source folder: see [Update a source folder](#update-a-source-folder).

## 2. Install or update

```sh
curl -fsSL https://raw.githubusercontent.com/Night-Depot/bus-station/main/get.sh | sh
```

This downloads the latest release, checks its SHA-256, puts it into `~/.local/lib/bus-station` and makes three links:

- `~/.local/bin/bus-station`
- `~/.claude/skills/bus-station`
- `~/.agents/skills/bus-station`

If it fails, it changes nothing. A station that is already running keeps its old version until the user restarts it.

## 3. Check that it works

This starts a station on a port of its own, joins it once and stops it:

```sh
BUS="$HOME/.local/bin/bus-station"
"$BUS" --version
"$BUS" serve --port 18766 --no-dashboard & STATION=$!
sleep 2
"$BUS" connect --role worker --port 18766 > /dev/null && echo "Bus Station works"
kill "$STATION"
```

It is installed when you see `Bus Station works`. Do not report success without it.

## 4. Tell the user

- If `command -v bus-station` finds nothing, that `~/.local/bin` is missing from `PATH`. Offer to add it to their shell startup file.
- What they can run in a terminal of their own:
  - `bus-station --test-data` shows the dashboard with simulated agents and uses no models.
  - `bus-station` opens the menu with the Manual and Dispatcher modes. Dispatcher mode needs a signed-in `claude` or `codex` command.
- That agent sessions which are already open may need a restart before they see the new `bus-station` skill. After that, "Connect to Bus Station as a worker" is enough.
- That any local process can join a station: it listens only on `127.0.0.1` but has no login.

## Uninstall

`~/.local/lib/bus-station/install.sh --uninstall` removes the three links. Then delete `~/.local/lib/bus-station`. The saved settings in `~/.config/bus-station` stay; ask before you delete them.

## Build from source

Only for a platform without a ready program, or if the user wants to change Bus Station. It needs exactly version 0.0.26 of the Blood compiler. Ask the user before you install that: it runs a script from `blood-lang.org`. `--no-default` leaves any other Blood version as it is. On Linux it also needs Clang 16 or newer and lld. If they are missing, ask the user to install them, because that needs `sudo`: `sudo apt install clang lld` on Debian and Ubuntu.

```sh
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.26 --no-default
```

The links point into the source folder, so it must be a folder that stays. Use `~/bus-station` unless the user wants another place.

```sh
git clone https://github.com/Night-Depot/bus-station.git ~/bus-station
cd ~/bus-station && BLOOD_EXE="$HOME/.blood/toolchains/v0.0.26/blood" ./install.sh
```

Go on with step 3. `./install.sh --uninstall` in that folder removes the links.

### Update a source folder

`readlink ~/.local/bin/bus-station` prints `FOLDER/build/bus-station`. If the folder has changes of the user, ask before you go on.

```sh
cd FOLDER && git status --short && git pull --ff-only
```

Then read this file again in the new version, because the Blood version may have changed, and build again. To change to the ready program instead, run `./install.sh --uninstall` there first.

## Problems

| Message | What to do |
| --- | --- |
| `There is no released Bus Station for this platform` | See the table in step 1. |
| `The checksum of … is wrong` or `SHA256SUMS has no checksum` | Try once more. If it stays, stop and report it to the user. Do not go around the check. |
| ``version `GLIBC_…' not found`` | The system is too old for the ready program. See the table in step 1. |
| `Not replacing a folder that get.sh did not make` | Something else is in `~/.local/lib/bus-station`. Show it to the user and ask. |
| `Not overwriting existing unrelated path: …` | Something else has this name, perhaps a Bus Station from a source folder. Show `ls -l` of the path to the user and ask. |
| `Blood 0.0.26 is required, found: …` | Set `BLOOD_EXE` as in [Build from source](#build-from-source). |
| `could not start clang` or `requires Clang 16+` | See [Build from source](#build-from-source). |
| The check in step 3 cannot connect | Port 18766 may be in use. Try another one in both commands. |
