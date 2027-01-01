# Source map

Find the folder here, then the file, then open only what you need. `blood show NAMESPACE.symbol` prints one definition and `blood show --callers NAMESPACE.symbol` its uses. Tests are beside their source as `NAME_tests.blood`, and the smoke tests are in `tests/` and `tools/`.

## I want to change…

| What | Where |
| --- | --- |
| What agents and the Dispatcher are told | `prompts/` |
| An MCP tool: name, description, arguments | `protocol/tools.blood`; its rule is in `store/` |
| A rule about messages, files, tasks or reviews | `store/` |
| How a Claude or Codex process is started | `agents/provider.blood` |
| When an agent gets a turn, or what a turn contains | `agents/turns.blood`, for the Dispatcher `agents/coordinator.blood` |
| What the operator sees | `dashboard/`, one file for each part of the screen |
| A command or an option | `main.blood`, then `cli/` |

## Folders

A folder is a topic and a namespace is a privacy boundary, so one namespace can span several folders. Dependencies go down this list: `store` knows nothing about the others, and `dashboard` draws data without asking the station for anything.

### `main.blood`

Arguments, help and the choice of a command. Namespace `bus_station`.

### `cli/`: commands outside the station's process

Namespace `bus_station`, for the menu `bus_station.launcher`.

- `client.blood`: `connect`, `call`, `watch`, `search`, `dashboard`
- `client_start.blood`: `connect --start`
- `hook.blood`: `hook` and `hook-config`
- `launcher.blood`: the menu of a start without arguments

### `host/`: the process of a running station

- `run.blood`: the main loop of the window and of the text output (`bus_station`)
- `transport.blood`: HTTP on loopback (`bus_station.transport`)
- `rebuild.blood`: `--watch` scans, builds and checks the source (`bus_station.watch_dev`)
- `handover.blood`: a new version takes the running station over (`bus_station`)
- `carried.blood`: child processes that survive this (`bus_station.carried`)

### `agents/`: agents that the station runs

Namespace `bus_station.protocol` unless noted, because they share the private state of `StationApp`.

- `coordinator.blood`: the supervisor, the Dispatcher's turns, delivery without a model
- `dialogue.blood`: what the Dispatcher decides about an operator message
- `turns.blood`: turns of Managers, Orchestrators and Workers
- `spawn.blood`: the `spawn_agent` tool and the limit of active agents
- `completion.blood`: looks for uncommitted files before DONE
- `titles.blood`: short model turns for task titles
- `provider.blood`: arguments, process and result of one Claude or Codex turn (`bus_station.managed_provider`)
- `model_config.blood`, `model_catalog.blood`: models of the roles and the lists of the CLIs (`bus_station.model_config`)
- `approvals.blood`: the ledger of permission requests (`bus_station.approvals`)
- `approvals_http.blood`: its HTTP side
- `codex_hook.blood`: the permission hook of Codex (`bus_station.codex_hook`)

### `prompts/`: texts for models

- `guide.blood`: the protocol of agents that connect themselves, and the short one of managed agents (`bus_station`)
- `agent_policy.blood`: managed agents, with a contract for each role (`bus_station.protocol`)
- `dispatcher.blood`: the Dispatcher (`bus_station.protocol`)

The envelope of a turn is built in `agents/turns.blood` and `agents/coordinator.blood`, the title prompt in `agents/titles.blood`. Keep `docs/roles/` in step.

### `protocol/`: MCP and HTTP

Namespace `bus_station.protocol`.

- `app.blood`: `StationApp`, routes, MCP sessions, `wait_messages`
- `tools.blood`: the MCP tools
- `stdio.blood`: MCP over stdio
- `apply_file.blood`: the optional `apply_file` tool
- `images.blood`: images of operator messages
- `saved.blood`: this state for a handover

### `log/`: the session log of `--watch`

- `log.blood`: records, redaction, buffer (`bus_station.session_log`)
- `sender.blood`: sends them without blocking (`bus_station.session_log`)
- `describe.blood`: readable text of provider events (`bus_station.session_log`)
- `record.blood`: finds what changed after each step (`bus_station.protocol`)

### `lab/`: simulated agents

- `lab.blood`: `--test-data` and `ux-lab` (`bus_station`)
- `data.blood`: the synthetic station (`bus_station.protocol`)

### `dashboard/`: the terminal UI

Namespace `bus_station.dashboard` unless noted.

- `screen.blood`: view, focus, scrolling, input. Large: find the function by name first.
- `frame.blood`: which view draws what
- `board.blood`: the live board
- `lists.blood`: the full list behind each section
- `chat.blood`: the chat with the Dispatcher
- `cards.blood`: questions and permission requests
- `decide.blood`: reviews, questions, settings and prompts of an agent
- `markdown.blood`: Markdown and diffs of a review
- `plain.blood`: the public dashboard as text
- `draft.blood`: the line editor
- `select.blood`: selecting text with the mouse
- `data.blood`: the snapshot that is drawn
- `rows.blood`: rows, tones and links
- `colors.blood`: the palette, the only place with colour codes; see `docs/colors.md`
- `keys.blood`: key decoding (`bus_station.dashboard_keys`)
- `operator_ui.blood`: safe text and raw terminal mode, shared with the menu (`bus_station.operator_ui`)
- `terminal.blood`: the real terminal
- `saved.blood`: this state for a handover

### `store/`: the state and its rules

Namespace `bus_station.store`. No I/O: every function gets the time as an argument.

- `station.blood`: `Station`, identities, channels, messages, read positions, file leases
- `hierarchy.blood`: parents, responsibilities, states
- `routes.blood`: owners of root tasks, claim, return, completion
- `forwarding.blood`, `questions.blood`: questions and answers between agents and the operator
- `review.blood`: reviews and spec approval
- `operator.blood`, `operator_turns.blood`, `followups.blood`: the operator's chat and what came of each message
- `archive.blood`, `task_views.blood`, `refs.blood`: what the lists show
- `titles.blood`, `title_jobs.blood`: task titles
- `guarded.blood`: the lease check of `apply_file`
- `facts.blood`: read-only views for the session log
- `saved.blood`: this state for a handover
- `unicode.blood`, `unicode_data.blood`: text normalization (`bus_station.store_unicode`). The data is 92 KB and generated by `tools/generate_store_unicode.py`: do not open it.

## Rules that are easy to miss

- A new field of `Station`, `StationApp`, `Coordinator` or `Screen` also belongs in the `saved.blood` of its layer, with a default. Otherwise `--watch` loses it.
- Put a new file in the folder of its topic, start it with one `///` line that says what it is for, and add it to this map. `tests/source_map_smoke.py` checks this.
