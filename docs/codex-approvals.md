# Approvals of Codex agents

A managed Codex agent asks for permission on the same **Allow once / Deny** cards as a Claude agent. `codex exec` has no prompt host, so the station adds one `PermissionRequest` hook to its own runs with `-c`. It changes no Codex setting or file, and the runs keep `--ignore-user-config`, `workspace-write` and `on-request`.

1. **Trust.** Codex runs a hook only with its accepted hash. When the first Codex agent appears, the station asks the local `codex app-server` once for the key and hash of this hook (`hooks/list`, no user turn, 5 s at most) and passes them as `hooks.state` with each run. The agent waits for this.
2. **Ask.** The hook posts the request with `curl` to `/approval/{token}/codex` on the station and waits. The token belongs to one turn. Codex gets it in the environment variable `BUS_STATION_APPROVAL_TOKEN`.
3. **Decide.** The card shows every field of the tool input and the directory. Waiting time does not count towards the turn limit.

Everything else is a denial: no answer within an hour, a closed turn, a stopped station, or any failure of the hook. `request_permissions` is denied without a card, because it would hold for the whole turn.

If the app-server does not answer, the agents run without the hook and Codex refuses by itself what needs permission. The operator window then says `Codex approvals unavailable`. The next station start tries again. The same applies without a terminal, where nobody could answer.

`tests/codex_approval_smoke.py` covers this with a fake Codex.
