---
name: read-task-brief
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `work-item-id` — the task to read a brief for.

## Steps

### 1 — Find the team chat and confirm the working branch

Use the `use-team-chat` skill to read and write the team chat for the `work-item-id`, including
its "Confirming the working branch" step — this skill is about to read/write repository files in
the next steps.

### 2 — Read the task brief

Read every message on the `brief` topic from the team chat, including ones you have read before.
The task brief is the latest of them.

Return the extracted content as the **task brief** — or empty content if no task brief section
is found. This skill never stops or reports an error on a missing brief itself: whether that's
expected (e.g. `fix-pr`, #233, has its own fallback for building context without one) or a real
problem (e.g. the plan step was skipped) depends entirely on what the caller needs, so it's the
caller's own job to check the returned content and decide — not this skill's.
