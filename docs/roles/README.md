# Managed role contracts

These contracts describe the four Bus Station roles for people. An agent that the
station runs gets the short form of its own role as instructions, from
`src/prompts/agent_policy.blood` or, for the Dispatcher, `src/prompts/dispatcher.blood`.
They describe the intended workflow, not a promise that every step is
automatically enforced by the preview.

| Role | Owns | Hands off to |
| --- | --- | --- |
| [Dispatcher](dispatcher.md) | Routing, user questions, and review notifications | Manager or orchestrator |
| [Manager](manager.md) | The original goal, approved spec, and cross-feature acceptance | Orchestrators |
| [Orchestrator](orchestrator.md) | One feature, its integration, and its acceptance evidence | Workers |
| [Worker](worker.md) | A bounded implementation or verification task | Its parent orchestrator |

## Core contract: agents talk to agents

Bus Station is a message bus for agents. Direct agent-to-agent messages and
broadcasts are the core, including for agents that attach externally without
using managed mode. The Live Board shows this traffic; it is not a separate
operator chat with each agent.

In managed mode, the operator has one conversation: **You ↔ Dispatcher**.
Dispatcher is a channel to the operator, not a project authority. It relays
authorized tasks and decisions; it does not decide the project's workflow.
Agents read the applicable `CLAUDE.md`, `AGENTS.md`, and scoped project docs
before planning or changing files. A clear repository convention answers the
question without involving the operator. Route material uncertainty and updates
meant for the operator through Dispatcher; coordinate agent-to-agent directly.

- **Request or update:** You → Dispatcher → the relevant agent. The Dispatcher
  hands off the work, and agents coordinate with one another directly.
- **Question:** Agent → Dispatcher → You. Your reply is recorded in your
  Dispatcher conversation and forwarded by Dispatcher to the original asker,
  tied to the original task and question.
- **Artifact decision:** Agent → Dispatcher → You. Approve or request changes
  on the exact revision in Reviews. Bus Station records the decision and sends
  a task-scoped private message from Dispatcher to the submitting agent.
- **Questions** and **Reviews** are views of pending requests, not new message
  channels. They use the same workflow as the Dispatcher chat.

When the destination is already known (for example, answering a specific
question), Bus Station can send the Dispatcher message directly without an
extra model call. That does not let the operator bypass the Dispatcher or grant
native tool permissions.

## Typical paths

- **Small, clear change:** You → Dispatcher → Orchestrator → Worker if useful.
- **Large or cross-feature change:** You → Dispatcher → Manager → spec review →
  approved revision → Orchestrators → Workers.
- **One change that needs a spec** by the project's rules: You → Dispatcher →
  Orchestrator → spec review → approved revision → the same Orchestrator.
- **A small task that turns out to be large:** the orchestrator asks to become its
  manager, and you decide on a card. See [Orchestrator](orchestrator.md#the-task-turns-out-to-be-large).
- **Existing work:** an update stays on its original task ID and goes to the
  current owner. A worker's unresolved question goes through Dispatcher, not a
  new assignment. Results go back through the parent chain.
- **New or amended spec:** the operator reviews the exact revision. If material
  scope or acceptance criteria change, request a new revision before proceeding
  on that part of the work.

## Enforced in preview vs. operating practice

| Station behavior | Role practice, not enforced by the station |
| --- | --- |
| Managed spawn hierarchy and task ownership checks | Choosing a planning method and respecting feature boundaries |
| Task-correlated follow-ups and exact-revision artifact decisions | Waiting for spec approval before starting implementation |
| Private review notification and decision routed back to the submitter | Keeping managers and orchestrators out of routine code changes |
| Managed client uses native tool permissions; Claude and Codex prompts go to an operator approval card | Taking an explicit Jira attachment or using an authorized client; no automatic Jira import |

A spec approval approves that artifact revision. It does not grant shell,
filesystem, deployment, or native Claude/Codex permissions. Managed tool
prompts are decided only on their approval card in the station terminal; agents
do not use `ask_operator` for them. Roles must not
inspect unrelated files or exceed the operator-approved workspace.
