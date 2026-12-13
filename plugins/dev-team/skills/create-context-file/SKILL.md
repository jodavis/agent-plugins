---
name: create-context-file
user-invocable: false
description: Only use when instructed.
---

Find a work item's team chat and start it if it doesn't exist yet. Use this only when you're the
one responsible for a team chat possibly not existing yet — e.g. `workflow-orchestrate` for a
task's own chat, or `monitor-prs` for an epic's chat. Every other skill or agent that reaches a
team chat mid-pipeline can assume `workflow-orchestrate` already started it, and should use the
`use-team-chat` skill directly instead of this one.

## Arguments

- `<work-item-id>` — required.
- `--invocation-prompt <text>` — optional. The verbatim text of the top-level command invocation
  that led here, recorded as the team chat's first message — but only the one time the
  file is actually created; a no-op on an already-existing file. Omit it unless you are the
  skill a user's command invocation is still running inline in right now (see `workflow-orchestrate`
  step 1 for the one caller that passes this) — once a work item's pipeline is handed off to a
  separate spawn, nothing later ever has that invocation text in its own conversation to pass.

- `--untracked`, `--plan-file <path>`, `--source-checkout <path>`: optional. What `/implement` was given, recorded for the
  Researcher's `research-spec` skill (see `use-team-chat`'s property table). Like
  `--invocation-prompt`, they only take effect when the file is created. Pass whichever of them
  you were given and omit the rest.

## Steps

Use the `use-team-chat` skill to find the team chat for `<work-item-id>` (its path need not exist
yet; call it `<context-file>`), then start it with that skill's "Starting a team chat", passing
along whichever of `--invocation-prompt`, `--untracked`, `--plan-file` and `--source-checkout`
you were given. If either step fails, stop and report the error. Starting an existing chat
changes nothing, so this is safe to run on a resumed run.

Return `<context-file>`.
