---
name: workflow-worker
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--context-file` — the team chat's location (e.g. `~/.dev-team/org/repo/PROJ-123.md`)
- `--identity` — your identity in the team chat: `<AgentType>-<6 hex>`, e.g. `Planner-3f9a1c`
- `--topic` — the activity ID (entry tag) the output belongs to, e.g. `brief`
- `--skill` — name of the skill to invoke
- `--skill-args` — (optional) arguments to pass to the skill

## Fresh spawn or resumed

You run in one of two ways, and your prompt says which:

- **Fresh spawn** (the prompt is the argument list above): you are a new agent with a new
  `--identity`. When `<skill>` first reads the team chat, it gets oriented (reads everything).
- **Resumed** (a short prompt telling you to run `<skill>` again for a new round): you are the
  same agent as before and keep the same `--identity`. You already know the earlier discussion,
  so read only the new messages in the team chat, and apply `<skill>` to this round. If `<skill>`
  tells you to get oriented, read only the new messages instead. Everything else (steps 1 and 2
  below, posting with the same identity) is unchanged.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory
for this skill" path shown when this skill was invoked. Resolve it to that literal
path; it is not an environment variable.

## Steps

### 1 — Invoke the skill

Use the `Skill` tool to invoke `<skill>` with `<skill-args>` as arguments. Follow the skill's
instructions and complete all its steps.

`<skill>` reads and writes the team chat with the `use-team-chat` skill, as `<identity>`, and
its own final step posts its deliverable there on `<topic>` (this skill's own arguments, above)
instead of returning it as chat text. They stay in scope for `<skill>`'s own steps since
`<skill>` runs inside this same session, so there is nothing further for you to pass along. Use
the same `<identity>` for everything you read or write in this session.

**Do not** post the deliverable yourself — `<skill>`'s own final step already did.

### 2 — Return status

This is the *only* step that returns a result. Return exactly `<skill>`'s own final chat output,
verbatim:
- `successful` — if `<skill>` completed and posted its deliverable to the team chat
- A detailed description of the failure — if `<skill>` itself failed to complete

**Never return intermediate messages, skill deliverable content, or your own summary of what
`<skill>` did.** The deliverable itself already went to the team chat in step 1, not through
you.
