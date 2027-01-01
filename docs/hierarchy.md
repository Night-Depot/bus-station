# Managed Bus Station (design)

## Four roles

See the [role contracts](roles/README.md) for detailed responsibilities, the spec review gate, and what the preview enforces.
- **Dispatcher**: the only human-facing agent. Classifies each incoming request, routes it using a compact responsibility directory, forwards the original request, and relays product questions or requested results. It never implements, plans a large task, reviews a diff, or reads general conversation history.
- **Manager**: optional per large goal. Preserves the goal, decomposes it into coherent responsibilities, spawns orchestrators, handles dependencies and checks final results against requirements.
- **Orchestrator**: owns a bounded responsibility, plans implementation, spawns workers if useful, integrates and verifies their work. Can handle small tasks without a manager, and writes a spec itself if the project or the operator requires one.
- **Worker**: executes a bounded assignment and reports to its parent. Cannot spawn children.

All agents send questions to Dispatcher. Dispatcher routes technical questions to the relevant owner (prefer the existing parent if appropriate); only unresolved user intent, product choices or authorization requests reach the human. No agent treats a peer's message as permission to exceed its assignment.

## Context contract
The station, not an LLM conversation, owns the current directory: identity, role, parent, task ID, one short responsibility, lifecycle state. Dispatcher gets the incoming envelope (sender, original text, task ID), a bounded list of relevant active owners and, only if necessary, the specific question/task summary. It does not receive global chatter, transcripts, worker logs, tool outputs or diffs. Keep routing decisions structured. A fresh inexpensive model call per incoming request prevents unbounded Dispatcher context. Preserve exact user wording in downstream task envelopes; do not silently invent requirements. Use task IDs for replies and follow-ups. An ambiguous route must ask for clarification, not broadcast.

## Routing and process ownership
- Small new task: Dispatcher → one orchestrator (reuse matching owner, otherwise spawn).
- Large, multi-responsibility task: Dispatcher → Manager → orchestrators → workers.
- Small task that turns out to be large: its orchestrator asks for the Manager role, and only the operator's answer on that card makes the station change it. The agent keeps its identity, conversation, model and task.
- Existing task: Dispatcher routes follow-ups to its owner, not a new agent.
- Worker result → parent; orchestrator result → manager or Dispatcher; Manager result → Dispatcher → user.
- Explicit questions → Dispatcher; answer routed back to original requester with correlation.
- Roles limit who can spawn: Dispatcher may start a manager or an orchestrator; manager may start orchestrators; orchestrator may start workers; worker cannot spawn. Enforce this in station code, not merely prompts.
- Managed mode is opt-in and scoped to a user-selected working directory. Launch real local Claude Code using a controlled subprocess and per-session MCP config, not terminal keystrokes or global configuration. Resume by session ID between turns. The host delivers targeted unread messages and operator notices from Global Chat to managed coding agents. Each agent handles notices when available, with no idle model polling. Bound parallel processes and spawning. Do not disable Claude tool permissions. Claude's own rules decide first; anything that would prompt becomes an operator card (Allow once or Deny) in the station terminal, held in RAM and never sent through messages, MCP tools, or the public dashboard. Stop only children created by this station when it shuts down. Native Claude history may remain on disk; Bus Station state remains RAM-only.
- Manual MCP agents remain compatible: coordination-only mode never launches an agent. Legacy workers without a parent retain global coordination; private channels are allowed only between appropriate connected roles/parents, between a Manager and any agent except the operator, and with Dispatcher for questions. Preserve existing role identity and file-lock guarantees.

## Owner interface
Single chat with Dispatcher, plus compact hierarchy view showing actual parent/child ownership and responsibility. A manager is not mandatory or always running. Keep current global/private chat views available. Bound terminal layout as in the existing See all design. Human can interrupt a managed task, inspect blockers and stop the station. No background service.
