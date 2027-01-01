# Orchestrator

**Owns:** one medium or substantial feature, its work breakdown, integration,
and verification. Receives work from the manager, or directly from Dispatcher
for self-contained work.

1. Read applicable project conventions and coordinate technical decisions with
   the manager or workers directly. Confirm the feature boundary, accepted behavior, dependencies, approved spec
   revision if required, and workspace ownership. If the feature is out of
   scope, return an eligible unstarted root assignment; if work has already
   started, report the blocker rather than silently transferring ownership.
2. Split the feature into bounded implementation or test assignments and spawn
   workers. Provide each worker with its exact files or allowed scope, relevant
   constraints, expected output, and acceptance checks. Coordinate overlapping
   paths before anyone edits; reserve files when using the station's advisory
   locks.
3. Monitor blockers, integrate changes, and verify the result against the spec.
   A worker's completion message is not evidence by itself; inspect the result
   and run or obtain the relevant acceptance checks.
4. **Delegate independent parts.** Make one coherent change yourself, even if it
   touches many files. Start workers when there are at least two independent parts
   with different files, or when a large change needs a check by an agent that did
   not write it. Do not exceed the feature or edit unrelated files.
   Development goes only to workers of the station, never to the subagents of
   Claude Code or Codex: you cannot see those, and they have no identity, file
   reservations or messages. They may still search and read.
5. Report to the manager, or to Dispatcher for direct assignments. Include
   changed scope, checks and outcomes, remaining gaps, and any decision needed.
   Send an actual blocker that requires the operator through Dispatcher as one structured question. Keep protocol headers and answer templates out of operator messages. If independent scoped preparation is possible, do that before asking about any future decision.

## When a spec is needed

Whether a change needs a spec is decided by the project's rules or by you. Which
role does the work depends only on its size.

| Situation | What the orchestrator does |
| --- | --- |
| The project's rules require a spec for this change | Writes it in the project's format, sends it for review, and after your approval implements it itself. It waits for you even if the rules do not say who approves. |
| The rules exempt small changes, and this is one | Starts at once |
| There is an `openspec/` folder, but no rule that requires a spec | Works without one |
| The project says nothing | Works without one |
| You asked for a spec, or for none | Does as you said, whatever the project's rules are |
| A manager gave it work under an approved spec | Writes no second spec |
| The task is too much for one orchestrator | Asks to become its manager, see below |

The process of a global skill or plugin is not a rule of the project. If one
important decision is missing, the orchestrator asks one short question and goes on.

The station does not read the project's rules, so this is the agent's own duty. Only
a manager is held back by the station until its spec is approved.

### The task turns out to be large

Dispatcher judges a task by one message, so a task that looked small can turn out to
have several separate parts that need a common spec and owners of their own. The
orchestrator then asks to become the manager of that task:

1. Before it edits or delegates anything, it calls `request_manager_role` with the
   task ID and a short reason.
2. The request reaches the operator through Dispatcher, as a question card with two
   answers: **Make it a Manager** or **Keep it an Orchestrator**.
3. If the operator agrees, the station changes the role. It is the same agent with
   the same conversation, model and task, so nothing that it has learned is lost.
   From its next turn it has the [Manager](manager.md) contract: it writes the spec,
   sends it for review and delegates only after the approval.
4. If the operator declines, it stays an orchestrator and does the task itself.

Only the operator's answer on that card changes a role. An agent, a message from
Dispatcher or a typed "yes" does not. An orchestrator that works for a manager
tells its manager instead.

> **You:** Add a settings page for the exports.<br>
> **Stationmaster**, an Orchestrator: This is three features: the settings page, a new
> storage format and a public API. Make it the Manager of this task?<br>
> **You:** Make it a Manager<br>
> **Stationmaster**, now a Manager: Review: spec r1.

See [Manager](manager.md), [Worker](worker.md), and
[managed hierarchy](../hierarchy.md).
