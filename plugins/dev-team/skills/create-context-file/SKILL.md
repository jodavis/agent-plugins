---
name: create-context-file
user-invocable: false
description: Only use when instructed.
---

Resolve a work item's context file path and create it if it doesn't exist yet. Use this only when
you're the one responsible for a context file possibly not existing yet — e.g. `workflow-orchestrate`
for a task's own context file, or `monitor-prs` for an epic's context file. Every other skill or
agent that reaches a context file mid-pipeline can assume `workflow-orchestrate` already created
it, and should use the `use-context-file` skill directly instead of this one.

## Arguments

- `<work-item-id>` — required.
- `--invocation-prompt <text>` — optional. The verbatim text of the top-level command invocation
  that led here, recorded as the context file's first body section — but only the one time the
  file is actually created; a no-op on an already-existing file. Omit it unless you are the
  skill a user's command invocation is still running inline in right now (see `workflow-orchestrate`
  step 1 for the one caller that passes this) — once a work item's pipeline is handed off to a
  separate spawn, nothing later ever has that invocation text in its own conversation to pass.

- `--untracked`, `--input-kind <work-item|plan|request>`, `--plan-file <path>`,
  `--source-checkout <path>`: optional. What `/implement` was given, recorded for the
  Researcher's `research-spec` skill (see `use-context-file`'s field table). Like
  `--invocation-prompt`, they only take effect when the file is created. Pass whichever of them
  you were given and omit the rest.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for this
skill" path shown when this skill was invoked. Resolve it to that literal path; it is not an
environment variable.

## Steps

```bash
python3 "<skill-dir>/../use-context-file/scripts/compute-context-file.py" "<work-item-id>"
```

If this exits non-zero, stop and report the error. Otherwise call the printed path `<context-file>`.

```bash
python3 "<skill-dir>/../use-context-file/scripts/init-context-file.py" "<work-item-id>" "<context-file>"
```

Append `--invocation-prompt "<text>"` to that command only if you were given one, and likewise
each of `--untracked`, `--input-kind`, `--plan-file`, and `--source-checkout`.

If this exits non-zero, stop and report the error. It creates the file with default frontmatter
if missing (a no-op if it already exists), with the merged project configuration embedded as its
`<!-- section:Project Configuration -->` body section — computed once here so no later reader of
this context file needs to invoke `get-project-configuration` itself.

Return `<context-file>`.
