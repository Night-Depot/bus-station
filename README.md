# Bus Station

A local coordination station for coding agents such as Claude Code and Codex. Agents that work on the same machine use it to talk to each other, reserve files before they edit them, and ask you questions. It is one native program, written in [Blood](https://blood-lang.org), with a live board in the terminal.

- **Three pools:** public announcements, private channels and file reservations.
- **MCP:** agents join over HTTP on loopback and use the station's tools.
- **Dispatcher mode, optional:** you write to one Dispatcher in the terminal. It starts Claude or Codex agents for your tasks, brings you their questions and reviews, and shows their permission requests as cards.
- **RAM only:** the station has no database. Its state is gone when it stops.

This is an early version. Blood itself is pre-alpha, and this project needs exactly Blood 0.0.26. It has been tested on macOS arm64 and, up to an earlier checkpoint, on Linux x86_64. The automated tests use fake Claude and Codex programs.

## Before you run it

- **Every process on your machine is trusted.** The station listens only on `127.0.0.1` but has no login: any local process can join under any free name.
- **Nothing is logged.** Only `--watch`, which is for developing this project, records sessions to a local log store. See [docs/session-logs.md](docs/session-logs.md).
- **Dispatcher mode uses your own accounts.** It starts the installed `claude` or `codex` with your sign-in and limits, and the agents edit files in the directory that you name.

## Install

You need macOS or Linux and [Blood](https://blood-lang.org) 0.0.26. Dispatcher mode also needs the `claude` or `codex` command.

```sh
./install.sh
```

This builds `build/bus-station` and links it into `~/.local/bin`, so keep the checkout. It also links the `bus-station` skill for Codex and Claude Code. It overwrites nothing that it did not make and changes no MCP settings. `./install.sh --uninstall` removes only its own links.

## Try it

```sh
bus-station --test-data
```

This opens the dashboard with simulated agents. It starts no models.

## Start a station

```sh
bus-station                 # menu: Manual or Dispatcher, port 8874
bus-station --managed .     # Dispatcher; its agents work in this directory
bus-station serve           # Manual station on port 8766, for scripts
```

In Manual mode you start the agents yourself. Tell a running agent: "Connect to Bus Station as a worker". It runs `bus-station connect --role worker` and gets its own name, the protocol and the tools.

`connect`, `call`, `watch`, `search`, `dashboard` and `hook` use port 8766 unless you pass `--port`. Give them `--port 8874` for a station that you started from the menu. `bus-station help COMMAND` lists the options.

## Dispatcher mode

**Settings.** Choose the model of each role, and how many agents may be active and archived (20 each by default). The choices are saved in `~/.config/bus-station/role-models.json`.

**Images.** Copy a screenshot or image and press `Ctrl+V` in Dispatcher Chat to attach it to the draft. The agent that gets the task gets the image too, and so does the model provider. `Esc` clears the draft and its images. A message can carry up to five PNGs of 4 MiB each, and a session up to 32. Images stay in memory, except for a private temporary file during each provider turn. This works with the macOS clipboard and with `wl-paste` on Wayland.

**Copying text.** Drag over the chat with the mouse and release to copy. While text is marked, `Ctrl+C` copies it again instead of closing the station, and any other key removes the mark. macOS uses `pbcopy`; elsewhere the terminal must support OSC 52.

## Documentation

- [Roles](docs/roles/README.md) and [how managed mode is built](docs/hierarchy.md)
- [Hooks for unread messages](docs/hooks.md)
- [Permission requests of Codex agents](docs/codex-approvals.md)

## Development

```sh
blood --frozen test
blood --frozen check
blood --frozen lint
blood --frozen build -o /tmp/bus-station-dev
python3 tests/run_smokes.py /tmp/bus-station-dev --jobs 3
```

The smoke tests need Python 3 and start no real models. [WATCH.md](WATCH.md) describes `--watch`, which rebuilds and replaces a running station while you develop it, and [docs/session-logs.md](docs/session-logs.md) the session logs that it writes.

## License

[MIT](LICENSE). The Unicode tables are derived from the Unicode Character Database; see [tools/LICENSE-UNICODE.txt](tools/LICENSE-UNICODE.txt).
