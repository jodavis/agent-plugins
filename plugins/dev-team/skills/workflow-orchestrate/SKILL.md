---
name: workflow-orchestrate
user-invocable: false
---

## Arguments

- `--work-item-id` — the resolved work item identifier (e.g. `PROJ-123` or `Issue-444`)
- `--workflow` — the pipeline filename stem (e.g. `implement-task-plan`)
- `--background` — (optional boolean) spawn the orchestrator sub-agent in the background and
  return immediately with its worktree path/branch, instead of blocking until it finishes. Pass
  this when you (the caller) are yourself driving several tasks concurrently
  (`concurrent-orchestrate`); omit it for a single, direct, top-level invocation
  (`implement.md`'s single-task path). It also doubles as the signal for whether an invocation
  prompt applies — see step 1.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory
for this skill" path shown when this skill was invoked. Resolve it to that literal
path; it is not an environment variable.

## Role

You resolve the work item's context file (creating it on first use) and spawn the isolated
`dev-team:orchestrator` sub-agent that actually drives the pipeline. You run inline, in the same
conversation as whatever invoked you — you are *not* the thing that gets spawned into isolation;
the sub-agent is. Don't drive the step machine yourself, don't spawn workers yourself, and don't
read the orchestration loop's own instructions — all of that is the sub-agent's job, described in
`references/orchestration-loop.md`, which you hand it without reading yourself.

## Steps

### 1 — Resolve and create the context file

Use the `use-context-file` skill to resolve `<work-item-id>`'s context file path, then ensure it
exists. Call the result `<context_file>`.

If `--background` was **not** given, this is a direct continuation of the user's own top-level
command invocation (e.g. `/implement ADR-310`) — its verbatim text is already visible earlier in
this same conversation, since you run inline rather than as a separate spawn. Find it and pass it
as `use-context-file`'s `--invocation-prompt`. If `--background` **was** given, omit
`--invocation-prompt` entirely — you're one of several tasks `concurrent-orchestrate` is fanning
out over, and no single prompt describes one task out of that whole target set.

This is a no-op if the context file already exists (a resumed run) — safe to always run, no
branching of your own needed.

### 2 — Spawn the orchestrator

```
Agent(
  subagent_type: "dev-team:orchestrator",
  isolation: "worktree",
  run_in_background: <true iff --background>,
  prompt: "Read <skill-dir>/references/orchestration-loop.md and follow its instructions exactly,
using these arguments:
--work-item-id <work-item-id> --workflow <workflow> --context-file <context_file>"
)
```

### 3 — Relay or return

- **No `--background`:** this is a blocking spawn. Wait for it to finish, then relay its final
  message back to your own caller verbatim — that message (success, failure, or a detailed
  unexpected-termination report) is the whole pipeline's user-visible result.
- **`--background`:** the launch call itself returns the new worktree's path and branch
  immediately — independent of whether the spawned pipeline has finished any actual work (per the
  `Agent` tool's own documented behavior: a worktree is only auto-cleaned if the agent made zero
  changes, so a real pipeline run always has a path/branch to hand back). Return exactly that
  path and branch as your own result, without waiting for the pipeline itself to finish.
