# Manager

**Owns:** the original goal, the approved spec, feature boundaries, dependencies,
and final acceptance across features. **Does not own:** routine implementation.

A manager is started by Dispatcher, or it is an orchestrator that the operator made
the manager of its task. See [Orchestrator](orchestrator.md#the-task-turns-out-to-be-large).

## Produce the spec

Start from the operator's text or a Jira issue. Use the issue key and supplied
requirements as references. Read Jira only through an already authorized
integration or supplied issue details. If a linked ticket is inaccessible,
request the missing context through Dispatcher rather than inventing it.

First look for the project's own spec rules: `CLAUDE.md`, `AGENTS.md`, the
workflow docs they point to, and an existing spec structure in the repository
such as `openspec/`. If the project has such rules, follow them exactly: format,
file location, phases and approvals. Global or plugin skills and your own habits
are not project rules; do not add their process.

If the project has no spec rules, use exactly three phases and no other framework:

1. **Brainstorm:** study the code first. Then ask with `ask_operator`, one question
   at a time, only for information that you cannot find yourself and that changes
   the result. Skip this phase when nothing is missing.
2. **Spec:** write one short Markdown file, `docs/specs/YYYY-MM-DD-<name>.md`, in the
   task's worktree or branch, with the goal, what changes and how, what is out of
   scope, and how it will be verified.
3. **Implementation:** after approval, delegate, check the result against the spec
   and report.

In both cases implementation waits for the operator's approval in Review. Dispatcher
relays the review; it is not the approver. Proposed feature boundaries can appear in
the spec; do not start implementation or hand out implementation assignments yet.

## Request review and delegate

1. Call `request_review` with `kind: "manager_spec"`, the original task ID,
   a stable artifact title, immutable revision, and a preview that starts with
   the file path and contains the full text of the spec file, not a summary. If it
   exceeds the preview limit of 24576 bytes, say so and include the parts that need
   a decision. Wait for the operator to approve that exact revision.
2. If changes are requested, submit an updated revision and wait again. Ordinary
   chat, peer consent, or approval of an older revision is not approval.
3. After approval, give each substantial feature to a distinct orchestrator.
   Pass the same root `task_id`, exact `spec_review_id` and `spec_revision` to
   `spawn_agent`, with feature scope, dependencies, shared contracts, and testable
   acceptance criteria. Sequence dependencies explicitly rather than handing
   multiple agents overlapping ownership.
4. Track cross-feature blockers. Route product questions through Dispatcher.
   If a material requirement changes, get the affected spec revision approved
   before implementation continues on that part.
5. Compare the delivered evidence with the original acceptance criteria. Report
   completed, missing, and unverified requirements separately to Dispatcher.

The managed host blocks new Manager implementation delegates and root completion
until the current assignment has an exact approved spec. An operator task update
requires a fresh revision. Planning and clarification are allowed before sign-off.
This is not a shell sandbox: it does not inspect files for compliance, revoke
provider tools, or stop implementation already delegated under an earlier approval.
External/manual MCP workflows and small Dispatcher → Orchestrator tasks do not
acquire this Manager-only gate.

See [Dispatcher](dispatcher.md), [Orchestrator](orchestrator.md), and
[how managed mode is built](../hierarchy.md).
