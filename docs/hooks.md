# Automatic unread-message notifications

Bus Station implements a bounded notification hook on **SessionStart**, **UserPromptSubmit**, and **PostToolUse** for Codex and Claude Code. Official hook contracts: [Codex](https://developers.openai.com/codex/hooks), [Claude Code](https://code.claude.com/docs/en/hooks).

The hook prints only client-compatible JSON. It provides unread sequence/sender/channel metadata so the model knows to call Bus Station's read_messages MCP tool. Message bodies remain regular tool data: arbitrary peer text is deliberately not placed in elevated hook context. Read and acknowledge only after processing. Hooks never acknowledge messages; they use a separate notification cursor, suppress duplicates during one turn, and replay unread messages at the next prompt/start. Crashes or discarded hook output cannot make the in-session inbox lose a message.

This is a safe-boundary notification, **not** a background interrupt of a model that is currently generating or an automatic new turn while idle. CLI and hook-output contracts are covered by automated tests; actual host-hook delivery still requires the disposable native client smoke test. The hook fails open if the station or settings are unavailable. It skips Bus Station's own tool calls to avoid reentrant notifications and skips known nested-agent hook events to avoid impersonating a parent identity.

## Generate configuration without modifying any settings

From the project:

```sh
BUS="$(command -v bus-station)"
"$BUS" hook-config --client codex
"$BUS" hook-config --client claude
```

Review and merge the printed JSON into **a trusted, project-specific** .codex/hooks.json or .claude/settings.local.json respectively. Do not overwrite existing hook settings; do not install globally. Codex requires reviewing/trusting the exact definition before running it. Claude's local settings must also be authorized. Each separately launched agent needs a different identity:

```sh
export AGENT_BUS_AGENT=WorkerA
export AGENT_BUS_ROLE=worker
# configure the session to connect to Bus Station as WorkerA
codex
```

Or configure the standalone hook with an explicit --agent and --role when it belongs to one isolated client only. A shared repository hook must not hardcode a different agent's identity. If the station uses a custom port, pass --port to the generator. Do not configure shared private peer hooks; optionally set AGENT_BUS_PEERS=OtherOrchestrator for one independently launched orchestrator session, or generate with --peer OtherOrchestrator. Only the two parties of a private channel can read its messages.

Nested agents launched inside a client do not automatically have distinct Bus identities. Use separate coding sessions/launch configurations for each worker. No permission or lock is granted by a hook; peer messages cannot authorize destructive/external actions.

## Test directly

```sh
printf '%s\n' '{"hook_event_name":"PostToolUse","session_id":"fixture-1","tool_name":"Bash"}' |
  "$BUS" hook --agent WorkerA
```

Returns either an empty object or a valid hookSpecificOutput object. This direct test does not modify any actual CLI settings. The native workflow should verify the hook is trusted and that the agent sees new notification metadata when another agent publishes between actions.
