---
name: workflow-worker
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--context-file` — absolute path to the workflow context file (e.g. `~/.dev-team/org/repo/PROJ-123.md`)
- `--writer` — your unique writer identity for the context file: `<AgentType>-<6 hex>`, e.g. `Planner-3f9a1c` (see `use-context-file`)
- `--topic` — the activity ID (entry tag) the output belongs to, e.g. `brief`
- `--skill` — name of the skill to invoke
- `--skill-args` — (optional) arguments to pass to the skill

## Fresh spawn or resumed

You run in one of two ways, and your prompt says which:

- **Fresh spawn** (the prompt is the argument list above): you are a new agent with a new
  `--writer` identity. Your reader identity is that same identity; when `<skill>` reads the
  context file, it reads the whole history (the default `context_read.py` mode).
- **Resumed** (a short prompt telling you to run `<skill>` again for a new round): you are the
  same agent as before and keep the same `--writer` identity, which is also your reader
  identity. You already know the earlier discussion, so read only what is new, with
  `context_read.py --reader <writer> --since-last-read`, and apply `<skill>` to this round. If
  `<skill>` tells you to read the discussion, use that command for the read. Everything else
  (steps 1 and 2 below, writing with the same identity) is unchanged.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory
for this skill" path shown when this skill was invoked. Resolve it to that literal
path; it is not an environment variable.

## Steps

### 1 — Invoke the skill

Use the `Skill` tool to invoke `<skill>` with `<skill-args>` as arguments. Follow the skill's
instructions and complete all its steps.

`<skill>`'s own final step writes its deliverable straight into `<context-file>` with the
`use-context-file` write script (`context_write.py`), using `<writer>` and `<topic>` (this
skill's own arguments, above) — instead of returning it as chat text. They stay in scope for
`<skill>`'s own steps since `<skill>` runs inside this same session, not a separate one, so
there is nothing further for you to pass along explicitly. Keep the same `<writer>` identity
for every write you make in this session.

**Do not** write to `<context-file>` yourself with `Edit` or the write script — `<skill>`'s own
final step already did.

### 2 — Return status

This is the *only* step that returns a result. Return exactly `<skill>`'s own final chat output,
verbatim:
- `successful` — if `<skill>` completed and wrote its deliverable to the context file
- A detailed description of the failure — if `<skill>` itself failed to complete

**Never return intermediate messages, skill deliverable content, or your own summary of what
`<skill>` did.** The deliverable itself already went to the context file in step 1, not through
you.
