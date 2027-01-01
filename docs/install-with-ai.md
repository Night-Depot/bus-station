# Installing Bus Station with a coding agent

These instructions are for the agent. If you are the user, paste this into Claude Code, Codex or another agent that can run shell commands:

> Install Bus Station for me. Follow https://raw.githubusercontent.com/Night-Depot/bus-station/main/docs/install-with-ai.md

## Rules

- Ask the user before you install Blood (step 2): it downloads a compiler and runs a script from `blood-lang.org`.
- Do not use `sudo`, and do not edit MCP settings. Edit a shell startup file only if the user agrees.
- If a file is in the way, do not delete or overwrite it. Show it to the user and ask.
- Do not run `bus-station` without a command: it opens a full-screen program that waits for a key. Do not use `--managed` either: it starts real Claude or Codex agents on the user's account. Both are for the user to start.
- Each block below works in a new shell. If a command fails, look in [Problems](#problems) before you try something else.

## 1. Check the machine

```sh
uname -sm
command -v git curl
command -v bus-station && bus-station --version
ls ~/.blood/toolchains 2>/dev/null
```

| `uname -sm` | |
| --- | --- |
| `Darwin arm64` | Supported |
| `Linux x86_64` | Supported, tested up to an earlier checkpoint |
| `Linux aarch64` | Blood supports it, but Bus Station has not been tested on it. Tell the user. |
| Anything else | Stop: there is no Blood compiler for it. On Windows, suggest WSL 2, and say that Bus Station has not been tested there. |

If `bus-station` is already there, go to [Update](#update) instead.

## 2. Install Blood 0.0.30

Bus Station needs exactly this version, and a newer one does not work. Skip this step if `~/.blood/toolchains/v0.0.30` is there.

```sh
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.30 --no-default
```

`--no-default` leaves any other Blood version of the user as it is. Check the result:

```sh
~/.blood/toolchains/v0.0.30/blood --version     # blood 0.0.30 ...
```

## 3. Get the source

The installed command is a link into this folder, so it must be a folder that stays. Use `~/bus-station` unless the user wants another place, and use the same path in the later steps.

```sh
git clone https://github.com/Night-Depot/bus-station.git ~/bus-station
```

## 4. Build and install

```sh
cd ~/bus-station && BLOOD_EXE="$HOME/.blood/toolchains/v0.0.30/blood" ./install.sh
```

This downloads the locked packages, builds the program and makes three links:

- `~/.local/bin/bus-station`
- `~/.claude/skills/bus-station`
- `~/.agents/skills/bus-station`

## 5. Check that it works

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

## 6. Tell the user

- Where the source is, and that the folder has to stay.
- If `command -v bus-station` finds nothing, that `~/.local/bin` is missing from `PATH`. Offer to add it to their shell startup file.
- What they can run in a terminal of their own:
  - `bus-station --test-data` shows the dashboard with simulated agents and uses no models.
  - `bus-station` opens the menu with the Manual and Dispatcher modes. Dispatcher mode needs a signed-in `claude` or `codex` command.
- That agent sessions which are already open may need a restart before they see the new `bus-station` skill. After that, "Connect to Bus Station as a worker" is enough.
- That any local process can join a station: it listens only on `127.0.0.1` but has no login.

## Update

The link shows where the source is: `readlink ~/.local/bin/bus-station` prints `FOLDER/build/bus-station`. If the folder has changes of the user, ask before you go on. A station that is running keeps the old version until the user restarts it.

```sh
cd FOLDER && git status --short && git pull --ff-only
```

Then read this file again in the new version, because the Blood version may have changed, and repeat steps 2, 4 and 5.

## Uninstall

`./install.sh --uninstall` in the source folder removes the three links. The folder itself, `~/.config/bus-station` with the saved settings, and Blood stay. Ask before you delete any of them.

## Problems

| Message | What to do |
| --- | --- |
| `Blood 0.0.30 is required, found: …` | Another version was used. Set `BLOOD_EXE` as in step 4. |
| `Install Blood 0.0.30 first` | Do step 2, and set `BLOOD_EXE` as in step 4. |
| `missing or invalid package provenance receipt` | The packages are not downloaded. Run `~/.blood/toolchains/v0.0.30/blood pkg fetch` in the source folder, then step 4 again. |
| `Not overwriting existing unrelated path: …` | Something else has this name, perhaps an older copy of Bus Station. Show `ls -l` of the path to the user and ask. |
| The check in step 5 cannot connect | Port 18766 may be in use. Try another one in both commands. |
