---
description: Run the dev-team implementation pipeline for a Jira task, an "up to" dependency target, or an explicit list of tasks.
argument-hint: <Jira task key, "up to <key>", or a comma/"and"-separated list>
---

## Request

$ARGUMENTS

## Steps

### 0 — Record the verbatim invocation

Before parsing anything, note `<invocation-prompt>` = the literal text of this command as the
user typed it, including the leading `/implement` (e.g. `/implement feature 1 from xyz_spec.md,
using the current branch as the base. There is no work item for it, so skip any work item
updating steps.`). Step 2 passes this through unchanged — it becomes the context file's first
section and supersedes every other step's own default instructions wherever it conflicts with
them (see `use-context-file`).

### 1 — Parse the argument

Check the arguments, in order:

1. **"up to" form** — the case-insensitive literal phrase `up to <key>` (e.g. `up to ADR-310`,
   `Up To adr-310`). Extract `<key>` (the `[A-Z]+-\d+` pattern immediately following "up to").
   Go to step 3, passing `--target-mode up-to --target <key>`.
2. **Explicit list form** — otherwise, extract every `[A-Z]+-\d+` occurrence anywhere in the
   arguments:
   - **Two or more matches**, however separated (commas, the word "and", or both — e.g.
     `ADR-310, ADR-311, and ADR-312`): go to step 3, passing
     `--target-mode list --target <key1,key2,...>` (comma-joined, in the order they appeared).
   - **Exactly one match**: a single work item, unchanged from today's behavior — go to step 2.
   - **No match**: tell the user:

     > Please provide a Jira task key (e.g. ADR-123), an "up to" target (e.g. "up to ADR-123"),
     > or an explicit list (e.g. "ADR-123, ADR-124, and ADR-125").

     Then stop.

### 2 — Run the single-task workflow

`workflow-orchestrate` runs as a freshly spawned `Agent` in its own isolated worktree (per its own
preflight check) — a separate context with no memory of this conversation or `<invocation-prompt>`
from step 0. So resolve and create the context file here, on this side of that spawn boundary,
while `<invocation-prompt>` is still something you actually have:

1. Use the `use-context-file` skill to resolve `<work-item-id>`'s context file path, then ensure
   it exists, passing `--invocation-prompt "<invocation-prompt>"`. Call the result `<context_file>`.
2. Invoke the `workflow-orchestrate` skill with arguments:
   `--work-item-id <work-item-id> --workflow implement-task-plan --context-file <context_file>`

Then stop.

### 3 — Run the concurrent workflow

Invoke the `concurrent-orchestrate` skill with arguments:
`--target-mode <up-to|list> --target <key, or comma-separated keys>`

`<invocation-prompt>` from step 0 is not currently threaded through this path — each target task
gets its own task-specific brief rather than one shared top-level prompt, and deciding how (or
whether) the two should combine is a separate design question from this one.
