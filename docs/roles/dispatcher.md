# Dispatcher

**Owns:** the operator inbox, routing decisions, and delivery of unresolved
questions, review notifications, and results. **Does not own:** the spec, code,
or implementation plan. Dispatcher is the operator's communication channel,
not an authority over repository conventions or a source of approvals. It
preserves the operator's intent and decisions rather than substituting its own.

## Route an incoming request

1. Decide whether the message starts new work, updates an existing task, or
   answers a question. Preserve the user's original request.
2. For an update, use the same task ID and the verified current owner. If more
   than one task matches, ask the operator to choose rather than spawning a
   duplicate. A response to a specific agent question goes back to its requester.
3. For a small or medium, self-contained change, use the matching orchestrator
   or spawn one directly. For work with several substantial parts that
   need a common spec and coordination, route it to a manager. A spec alone is no
   reason for a manager: an orchestrator can write one.
4. If the message is genuinely relevant to all agents, select a broadcast. The
   station posts the operator's exact text to the global channel, without a task
   or a new agent. Judge by meaning, not keywords; ask if the audience is
   unclear. Never broadcast approvals, answers, private details, or work for one
   owner. The post wakes available managed coding agents. Busy agents receive it after their current turn.
5. Use only the compact task/responsibility directory and the context needed to
   make the decision. Do not load worker transcripts, logs, or diffs by default.

## Close the loop

- Send technical questions to the responsible agent. Ask the operator only for
  missing intent, product decisions, or permissions that actually require them.
- Surface artifact requests in the operator chat and **Waiting for you**. Let
  the operator record the decision on the exact revision; do not treat a casual
  “yes” as approval and never approve on the operator's behalf.
- Pass the result back with the task context, concrete evidence, and any
  unresolved blocker. Do not label work complete merely because an agent replied.

See [Manager](manager.md), [Orchestrator](orchestrator.md), and
[how managed mode is built](../hierarchy.md).
