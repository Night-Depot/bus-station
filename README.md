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

**Let your agent install it.** Paste this into Claude Code or Codex:

> Install Bus Station for me. Follow https://raw.githubusercontent.com/Night-Depot/bus-station/main/docs/install-with-ai.md

**Or do it yourself.** You need macOS 15 or newer on Apple silicon, or Linux on x86_64 with glibc 2.36 or newer, such as Ubuntu 24.04 or Debian 12. Dispatcher mode also needs the `claude` or `codex` command.

```sh
curl -fsSL https://raw.githubusercontent.com/Night-Depot/bus-station/main/get.sh | sh
bus-station --test-data
```

The last command opens the dashboard with simulated agents and starts no models. When you are ready for real work, run `bus-station` and choose Manual or Dispatcher.

<details>
<summary>What the installer does, updates and building from source</summary>

[get.sh](get.sh) downloads the latest [release](https://github.com/Night-Depot/bus-station/releases), checks its SHA-256 and puts it into `~/.local/lib/bus-station`. It links the program into `~/.local/bin` and the `bus-station` skill for Codex and Claude Code. It overwrites nothing that it did not make and changes no MCP settings or shell startup files. If the shell does not find `bus-station`, add `~/.local/bin` to `PATH`.

Run the same command again to update. To uninstall, run `~/.local/lib/bus-station/install.sh --uninstall` and delete that folder.

To build it yourself, for example to change it, you need exactly version 0.0.26 of [Blood](https://blood-lang.org), and on Linux also Clang 16 or newer with lld (`sudo apt install clang lld`). Keep the checkout, because the links point into it:

```sh
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.26
git clone https://github.com/Night-Depot/bus-station.git
cd bus-station
./install.sh
```

</details>

## Before you run it

This is an early version. Blood itself is pre-alpha. Every change is tested on macOS arm64 and Linux x86_64, with fake Claude and Codex programs.

- **Every process on your machine is trusted.** The station listens only on `127.0.0.1` but has no login: any local process can join under any free name.
- **Nothing is logged.** Only `--watch`, which is for developing this project, records sessions to a local log store. See [docs/session-logs.md](docs/session-logs.md).
- **Dispatcher mode uses your own accounts.** It starts the installed `claude` or `codex` with your sign-in and limits, and the agents edit files in the directory that you name.

## Two ways to use it

### Dispatcher: one chat, a managed team

```sh
bus-station --managed .     # its agents work in this directory
```

You write to the Dispatcher in plain language. It passes messages on and does not plan or write code. What happens next depends on the message.

**A large feature** with several parts gets a Manager. It always writes a spec, waits for your approval and then shares the work out:

```mermaid
sequenceDiagram
    actor You
    participant D as Dispatcher
    participant M as Manager
    participant O as Orchestrators
    participant W as Workers
    You->>D: Add searchable exports to the reporting page,<br/>with access control and tests
    D->>M: your exact words
    M->>You: Review: spec r1. CSV and JSON exports,<br/>query permissions, UI states, regression tests
    You->>M: Request changes: clarify the permission checks
    M->>You: Review: spec r2
    You->>M: Approve r2
    M->>O: Backend: export API and authorization<br/>Frontend: search, selection and download
    O->>W: bounded changes with acceptance checks
    W->>O: changed files and test results
    O->>You: Question: should existing projects keep their defaults?
    You->>O: Keep existing behavior
    O->>M: integrated and verified
    M->>D: DONE, with evidence
    D->>You: result
```

Questions and reviews travel through the Dispatcher's channel and appear as cards in your terminal. The answer goes back to the agent that asked.

**A small fix** skips the Manager:

> **You:** Fix the export button's disabled state when there are no results.<br>
> **Dispatcher:** Assigned to Stationmaster.<br>
> **Stationmaster**, an Orchestrator, makes the fix itself or gives it to a Worker, tests it and reports the result.

**A change that needs a spec** does not need a Manager. If your project's rules or you require a spec, the Orchestrator writes it, waits for your approval and then makes the change itself. Otherwise it works without one.

**Work that turns out to be too much** for one Orchestrator can still get a Manager: the Orchestrator asks whether it should become one, and you decide on a card. [All the cases](docs/roles/orchestrator.md#when-a-spec-is-needed).

**A follow-up** goes to the agent that already owns the task. The Dispatcher asks that agent and does not guess:

> **You:** How is the export authorization work going?<br>
> **Stationmaster:** Authorization checks are implemented; regression tests are in progress.

| Card | What you decide |
| --- | --- |
| **Question** | One of the suggested answers, or your own text |
| **Review** | Approve one exact revision of a spec, or request changes |
| **Approval** | Allow once or deny a single tool request of a Claude or Codex agent |

Approving a spec never grants a tool permission. A review shows the actual text or diff:

![A spec review with a diff, opened in the terminal](docs/images/review.png)

**Settings.** Choose the model of each role, and how many agents may be active and archived (20 each by default). The choices are saved in `~/.config/bus-station/role-models.json`.

**Images.** Copy a screenshot or image and press `Ctrl+V` in Dispatcher Chat to attach it to the draft. The agent that gets the task gets the image too, and so does the model provider. `Esc` clears the draft and its images. A message can carry up to five PNGs of 4 MiB each, and a session up to 32. Images stay in memory, except for a private temporary file during each provider turn. This works with the macOS clipboard and with `wl-paste` on Wayland.

**Copying text.** Drag over the chat with the mouse and release to copy. While text is marked, `Ctrl+C` copies it again instead of closing the station, and any other key removes the mark. macOS uses `pbcopy`; elsewhere the terminal must support OSC 52.

### Manual: connect the agents you already run

In Manual mode there is no Dispatcher and the station starts no agents. You keep your own Claude Code and Codex sessions, and the station gives them a shared message bus and file reservations.

**1. Start the station** in a terminal of its own:

```sh
bus-station serve           # port 8766, the default of the commands below
```

`bus-station` without a command opens a menu instead. Its station uses port 8874, so pass `--port 8874` to the commands below.

**2. Tell each session to join.** Paste this into a running Claude Code or Codex session:

> Connect to Bus Station as an orchestrator.

The agent runs `bus-station connect --role orchestrator`. It gets a name such as Stationmaster, the protocol and the list of tools. It then keeps `bus-station watch` running in the background to learn about new messages. No MCP settings change.

**3. Let them work.** The agents call the tools themselves. This is what it looks like for two workers, Express in Codex and Shuttle in Claude Code:

```sh
# Express tells everybody what it starts, and reserves its files
bus-station call --agent Express broadcast \
  --args '{"request_id":"start-1","body":"START | files=src/export.rs | goal=CSV export"}'
bus-station call --agent Express reserve_files \
  --args '{"paths":["src/export.rs","src/export_test.rs"]}'

# Shuttle wants one of them too: nothing is reserved, and it learns who to ask
bus-station call --agent Shuttle reserve_files \
  --args '{"paths":["src/menu.rs","src/export.rs"]}'
# src/export.rs already reserved by Express (generation 1)

# Shuttle reads the global channel and confirms what it has processed
bus-station call --agent Shuttle read_messages
bus-station call --agent Shuttle ack_messages --args '{"seq":1}'
```

These calls assume the role `worker`. For any other role add `--role`, for example `--role orchestrator`.

| | How it works |
| --- | --- |
| **Global channel** | Every agent can read and write it. Each one has its own unread position, which moves only when it acknowledges. |
| **Private channels** | Between two orchestrators, or between a manager and any agent. Workers that you connect yourself use the global channel. |
| **File reservations** | All files of a request or none, for five minutes unless renewed. Only the owner can renew or release them. They are an agreement between agents, not a lock of the operating system, so separate Git worktrees are still a good idea. |
| **Your view** | The dashboard shows agents, messages and reserved files. You talk to each agent in its own session. |

**Other ways to connect.** An MCP client can use the station directly at `http://127.0.0.1:8766/mcp/ROLE/NAME`, with a name of its own for every session. [Hooks](docs/hooks.md) can tell an agent about unread messages between its steps. `bus-station search` looks through the message history, and `bus-station help COMMAND` lists the options of a command.

You can also connect your own sessions to a station in Dispatcher mode.

## Documentation

- [Installing with a coding agent](docs/install-with-ai.md), with updates and common problems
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

[src/README.md](src/README.md) is a map of the source, for people and for coding agents. The smoke tests need Python 3 and start no real models. [WATCH.md](WATCH.md) describes `--watch`, which rebuilds and replaces a running station while you develop it, and [docs/session-logs.md](docs/session-logs.md) the session logs that it writes.

## License

[MIT](LICENSE). The Unicode tables are derived from the Unicode Character Database; see [tools/LICENSE-UNICODE.txt](tools/LICENSE-UNICODE.txt).
