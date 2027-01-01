# Session logs

Only a station with `--watch`, which is for developing this project, records what happens. It sends that to a VictoriaLogs store on the same machine at `127.0.0.1:9428`. Every other station records nothing and makes no connection to the store. At its start the station prints a link that opens this session in the web UI; the Settings view shows it too. The link covers the first 24 hours of the session; change the time range for a longer one.

## What is logged

| `event` | Content |
|---|---|
| `operator_message`, `message` | Your messages, and those between agents, global and private (`channel`, `to`, `seq`) |
| `turn_start`, `output`, `turn_end` | A provider turn: model, each line of stdout and stderr with tool calls (`stream`, `type`, `tool`), and how it ended (`outcome`, `exit`) |
| `task`, `review` | Each new state of a task or a review, with the reviewed text |
| `permission_request`, `permission_decision` | A permission card with its full request, then `allowed`, `denied`, `expired` or `closed` |
| `file_reserved`, `file_renewed`, `file_released`, `file_expired` | File reservations (`path`, `generation`) |
| `agent_start`, `agent_status`, `agent_offline`, `agent_online`, `agent_exit`, `agent_role`, `agent_archived`, `agent_restored` | Agents |
| `station_start`, `station_stop`, `records_dropped` | The station itself |
| `reload` | A new version under `--watch` (`stage`, `version`): `build_started`, `build_failed` with up to 16 KiB of the compiler's output, `slow`, `refused` with the reason, `active` |

Common fields are `_time`, `_msg`, `session`, `project`, `agent`, `event`, and where known `task`, `provider` and `turn`. `_msg` is the readable part of an output event and `raw` its original JSON. Long text is split into records with `part` and `parts`; join `raw` in this order. A line over 2 MiB comes in pieces numbered by `piece`. Claude turns that only classify a message or name a task print one JSON document at their end, so they have a single `output` record.

Not logged:

- What external agents print. The station sees only their messages, reservations and status.
- Every station without `--watch`, `--test-data`, `ux-lab`, `stdio` and client commands such as `call`.
- The prompt that the station builds for a turn. The message that it handles is logged.
- The station's own tokens. They become `[redacted]`, also in what an agent printed.

If the store is down, the station works on, says so once, and keeps up to 32 MiB of records in RAM. Beyond that it drops the oldest and later logs how many in `records_dropped`. A request that times out is sent again, so a record can rarely appear twice, with the same `_time`. When the station stops, it waits about one second at most for the store.

When `--watch` replaces the station, the session goes on: the same ID and link, no second `station_start`, and the records that still wait move to the new version through a pipe. A request that the store has not answered within a second is given up and sent again by the new version.

## Query

In the web UI (<http://127.0.0.1:9428/select/vmui>) or with `curl`:

```sh
curl -s http://127.0.0.1:9428/select/logsql/query --data-urlencode 'query=_time:1d event:=station_start | fields _time, session, project'
```

```text
{session="ID"} | sort by (_time)                          one session in order
{session="ID"} event:in(operator_message, message)        the conversation
{session="ID",agent="Stationmaster"} event:=output        what one agent printed
_time:7d event:=turn_end outcome:=failed                  failed turns of a week
_time:1d event:=reload stage:in(build_failed, refused)    versions that --watch did not start
_time:7d tool:=Bash "git push"                            tool calls with these words
_time:30d event:=permission_decision | stats by (decision) count()
```

## Stop, start and delete

The station does not install or start the store. These commands are for a store that runs on macOS as the LaunchAgent `local.victoria-logs`, with its program and data in `~/.victoria-logs`.

```sh
launchctl bootout gui/$(id -u)/local.victoria-logs
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.victoria-logs.plist
```

Logs are kept for one year. The server runs without `-delete.enable`, so no process can delete logs through its port. To delete some, stop the LaunchAgent as above and run the server by hand on another port:

```sh
~/.victoria-logs/victoria-logs -storageDataPath="$HOME/.victoria-logs/data" -retentionPeriod=1y \
  -httpListenAddr=127.0.0.1:9429 -delete.enable
```

In another terminal, look at what the filter matches, delete it, and wait until the list of tasks is `[]`:

```sh
curl -s http://127.0.0.1:9429/select/logsql/query --data-urlencode 'query={session="ID"} | stats count()'
curl -s http://127.0.0.1:9429/delete/run_task --data-urlencode 'filter={session="ID"}'
curl -s http://127.0.0.1:9429/delete/active_tasks
```

Then stop it with Ctrl+C and start the LaunchAgent. Deleting cannot be undone. Keep `-retentionPeriod=1y`: without it the server drops everything older than a week.

## Privacy

The logs contain private messages and everything that the agents printed, which can include file contents and secrets that the station does not know. The store has no password: every process on the machine can read all of it through the port.
