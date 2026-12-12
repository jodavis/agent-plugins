---
name: read-task-brief
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `work-item-id` — the task to read a brief for.

## Steps

### 1 — Resolve the context file and confirm the working branch

Use the `use-context-file` skill with the `work-item-id` to locate and read the context file,
including its "Confirming the working branch" step — this skill is about to read/write repository
files in the next steps.

### 2 — Read the task brief

Read the brief with the `use-context-file` read script: `context_read.py --context-file <context-file> --reader <your identity> --tag brief` (default mode, so you get it even if you read it before). Use the latest `Planner` entry it prints (header `## Planner (<DateTime>) - brief-<id>`). For an older context file, a `<!-- section:Researcher Brief -->` sentinel holds the brief instead.

Return the extracted content as the **task brief** — or empty content if no task brief section
is found. This skill never stops or reports an error on a missing brief itself: whether that's
expected (e.g. `fix-pr`, #233, has its own fallback for building context without one) or a real
problem (e.g. the plan step was skipped) depends entirely on what the caller needs, so it's the
caller's own job to check the returned content and decide — not this skill's.
