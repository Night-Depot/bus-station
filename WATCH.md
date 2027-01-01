# What `--watch` does

`--watch` is only for developing Bus Station itself. The station watches its own code, builds it and replaces itself with the new version while it runs. In other projects the program works as an ordinary Bus Station, without `--watch` and without a compiler.

## How the operator uses it

1. In the source folder, run `bus-station --watch --managed .` or just `bus-station --watch`. The second command first shows the usual Manual / Dispatcher menu.
2. Give the Dispatcher a task in the Bus Station window. Agents edit the code in this folder.
3. When files are saved, the station builds a new version. Once it is built and checked, it replaces the old one in the same window. You go on with the same agents.
4. If the build or the check fails, the old version goes on and the window shows the reason. The next save starts a new attempt.

The station looks for the compiler as `install.sh` does: `BLOOD_EXE`, then `PATH`, then `~/.blood/bin/blood`. It must be version 0.0.30. A wrong `BLOOD_EXE` is an error, not a reason to use another compiler. The folder and the compiler are checked before the menu.

## What is updated

The whole program: the dashboard, the input field, keys, HTTP and MCP, task rules, the Dispatcher and the instructions for agents.

## What stays

- The station process with the same PID, address, port and terminal window.
- MCP sessions, agent names, history, read marks, tasks, reservations and their expiry times.
- Running agents: their current turn goes on, and the new version reads its output.
- The log session. Records that still wait for the store move to the new version too.
- The draft with its cursor, the open dashboard view and the scroll position.

Which button was selected and which cards were unfolded is not kept.

## How the replacement works

1. The new version starts as a separate process and gets a copy of the state through a pipe in memory. The state is never written to disk.
2. It restores the state, draws one screen and checks that nothing was lost. If it cannot read the state, loses a field, crashes or does not answer within 5 seconds, the old version goes on.
3. When nothing is in the way, the check is repeated with the newest state, and the new code replaces the old in the same process.

The replacement waits while:

- a permission card has no answer. The station never decides it by itself;
- a request for the model list or the check of Codex permissions is running;
- a client is in the middle of a request. An open `wait_messages` may return early with an empty answer, and the client just asks again;
- part of a key sequence has arrived or text is being pasted.

## What the status line shows

| Text | Meaning |
| --- | --- |
| `Building station N`, `Checking station N` | A build or a check is running. |
| `Station N is ready` | The version waits for a good moment. |
| `Station update is ready and waits for your permission decision` | Answer the permission card first. |
| `Station N active` | The new version is running. |
| `Station build failed. See …` | The build failed. The file has its output. |
| `Station N was slow; checking it again` | The check ran out of time and is repeated. |
| `Station N was not started: …` | The new version did not pass the check. The old one goes on. |

## Limits

- **A crash after the replacement.** The check only proves that the new version reads the state and draws a screen. If it crashes later, the state in RAM is lost. After a crash in the first moments the terminal may stay in an unusual mode; `reset` helps then. Agents may still be running.
- **Changes of the state.** A new field of the state needs a default value. If a field is removed or renamed, the version does not pass the check, and the station has to be restarted by hand.
- **Delay.** The window can freeze for up to 5 seconds during the last check. Clients that reconnect all the time can postpone the replacement.
- **The Codex permission command.** A change of the command itself takes effect only after the station is restarted.
- **The first build.** After its start the station builds the current code and replaces the running program with it once.

Stopping the station ends its session and clears the RAM, as without `--watch`.

The top-level `--watch` controls rebuilding. The command `watch` listens for messages to an agent, and `dashboard --watch` refreshes the public snapshot.

## Verified

The tests run in a pseudo-terminal with fake Claude and Codex programs: `watch_station_smoke`, `managed_watch_smoke`, `watch_handover_smoke` and `watch_menu_smoke`. Verified on macOS. The commands are in [README.md](README.md#development).
