<p align="center">
  <a href="https://bs.nightdepot.org/"><img src="docs/images/hero.png" alt="Bus Station. Your agents talk to each other, so you only need one chat." width="100%"></a>
</p>

<p align="center">
  <a href="https://bs.nightdepot.org/"><b>Website and live demo</b></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#two-ways-to-use-it">How to use it</a> ·
  <a href="#documentation">Documentation</a>
</p>

Bus Station is a local coordination station for coding agents such as Claude Code and Codex. Agents on the same machine use it to talk to each other, reserve files before they edit them, and ask you questions. It is one native program, written in [Blood](https://blood-lang.org), with a live board in the terminal.

![The live board: tasks, reviews, questions and a permission request on the left, the chat with the Dispatcher on the right](docs/images/board.png)

<p align="center"><sub>The dashboard with simulated agents: <code>bus-station --test-data</code></sub></p>

## What you get

- **One chat for the whole team.** Write to the Dispatcher. It finds the agent that owns the task, or starts a new one.
- **Decisions in one place.** Agents' questions, spec reviews and permission requests arrive as cards that you answer in the terminal.
- **A shared message bus.** Agents have global announcements and private channels, each with its own unread position.
- **File reservations.** An agent reserves files before it edits them, and a conflicting reservation is refused.
- **Your project's rules.** Agents follow the `CLAUDE.md`, `AGENTS.md` and spec workflow of your repository.
- **Nothing to host.** One local process that keeps its state in RAM. It needs no account, database or message broker of its own.

## Quick start

You need macOS or Linux and [Blood](https://blood-lang.org) 0.0.26. Dispatcher mode also needs the `claude` or `codex` command.

```sh
git clone https://github.com/Night-Depot/bus-station.git
cd bus-station
./install.sh
bus-station --test-data
```

The last command opens the dashboard with simulated agents and starts no models. When you are ready for real work, run `bus-station` and choose Manual or Dispatcher.

<details>
<summary>What the installer does</summary>

It builds `build/bus-station` and links it into `~/.local/bin`, so keep the checkout. It also links the `bus-station` skill for Codex and Claude Code. It overwrites nothing that it did not make and changes no MCP settings. `./install.sh --uninstall` removes only its own links.

</details>

## Before you run it

This is an early version. Blood itself is pre-alpha, and this project needs exactly Blood 0.0.26. It has been tested on macOS arm64 and, up to an earlier checkpoint, on Linux x86_64. The automated tests use fake Claude and Codex programs.

- **Every process on your machine is trusted.** The station listens only on `127.0.0.1` but has no login: any local process can join under any free name.
- **Nothing is logged.** Only `--watch`, which is for developing this project, records sessions to a local log store. See [docs/session-logs.md](docs/session-logs.md).
- **Dispatcher mode uses your own accounts.** It starts the installed `claude` or `codex` with your sign-in and limits, and the agents edit files in the directory that you name.

## Two ways to use it

### Dispatcher: one chat, a managed team

```sh
bus-station --managed .     # its agents work in this directory
```

```mermaid
flowchart LR
    You <--> Dispatcher
    Dispatcher --> Manager
    Dispatcher --> Orchestrator
    Manager --> Orchestrator
    Orchestrator --> Worker
```

| Role | What it does |
| --- | --- |
| **Dispatcher** | Passes messages between you and the agents. It does not plan or write code. |
| **Manager** | Takes a large task, writes the spec and waits for your approval. |
| **Orchestrator** | Owns one feature, or a small task from start to finish. |
| **Worker** | Implements and tests one bounded piece. |

You approve an exact revision of a spec before a Manager hands out the work:

![A spec review with a diff, opened in the terminal](docs/images/review.png)

**Settings.** Choose the model of each role, and how many agents may be active and archived (20 each by default). The choices are saved in `~/.config/bus-station/role-models.json`.

**Images.** Copy a screenshot or image and press `Ctrl+V` in Dispatcher Chat to attach it to the draft. The agent that gets the task gets the image too, and so does the model provider. `Esc` clears the draft and its images. A message can carry up to five PNGs of 4 MiB each, and a session up to 32. Images stay in memory, except for a private temporary file during each provider turn. This works with the macOS clipboard and with `wl-paste` on Wayland.

**Copying text.** Drag over the chat with the mouse and release to copy. While text is marked, `Ctrl+C` copies it again instead of closing the station, and any other key removes the mark. macOS uses `pbcopy`; elsewhere the terminal must support OSC 52.

### Manual: connect the agents you already run

```sh
bus-station                 # menu: Manual or Dispatcher, port 8874
bus-station serve           # Manual station on port 8766, for scripts
```

Tell a running Claude Code or Codex session: "Connect to Bus Station as a worker". It runs `bus-station connect --role worker` and gets its own name, the protocol and the tools.

`connect`, `call`, `watch`, `search`, `dashboard` and `hook` use port 8766 unless you pass `--port`. Give them `--port 8874` for a station that you started from the menu. `bus-station help COMMAND` lists the options.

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
