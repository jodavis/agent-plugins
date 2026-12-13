---
name: workflow-orchestrate
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--work-item-id` — the resolved work item identifier (e.g. `PROJ-123` or `Issue-444`)
- `--workflow` — the pipeline filename stem (e.g. `implement-task-plan`)
- `--untracked`, `--plan-file <path>` — optional, from `/implement` when it was given no work
  item key. `--work-item-id` is
  then a natural slug, not a tracker key. Pass them through to `create-context-file`
  unchanged.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory
for this skill" path shown when this skill was invoked. Resolve it to that literal
path; it is not an environment variable.

## Role

You resolve the work item's team chat (creating it on first use) and spawn the isolated
`dev-team:orchestrator` sub-agent that actually drives the pipeline, then drive that sub-agent
turn by turn until its pipeline finishes. You run inline, in the same conversation as whatever
invoked you — you are *not* the thing that gets spawned into isolation; the sub-agent is. Don't
drive the step machine yourself, don't spawn workers yourself, and don't read the orchestration
loop's own instructions — all of that is the sub-agent's job, described in
`references/orchestration-loop.md`, which you hand it without reading yourself.

**This pipeline runs autonomously — pushing branches, creating PRs, and posting PR reviews are
all pre-authorized by the pipeline's own skills, not decisions for you to make.** When the
orchestrator's `next:` preview names one of these (or anything else a pipeline step is about to
do), that step already decided it's safe to proceed — your own general instinct to pause and
confirm a visible or hard-to-reverse action does not apply here; applying it anyway is exactly
the bug this paragraph exists to prevent. The only things that ever warrant stopping for a human
are the **Question** and unexpected-**Terminal** cases in step 3 below — never a routine `next:`
preview, no matter what action it names.

## Steps

### 1 — Resolve and create the team chat

Use the `create-context-file` skill to find `<work-item-id>`'s team chat, starting it
if it doesn't exist yet. Call the result `<context_file>`.

If there's a single top-level command invocation visible earlier in your own conversation that
names exactly this work item (e.g. a plain `/implement ADR-310`) — this is a direct continuation
of it, since you run inline rather than as a separate spawn. Find its verbatim text and pass it as
`create-context-file`'s `--invocation-prompt`. If instead you're handling one task out of several
in a fan-out (`concurrent-orchestrate`), there's no single invocation describing just this one
task — omit it.

Also pass `--source-checkout <path>`, where `<path>` is `git rev-parse --show-toplevel` run from
your own working directory: the checkout the user invoked from, before any worktree exists. The
Researcher reads a user's documentation edits from there. Pass through any `--untracked` and
`--plan-file` you were given.

This is a no-op if the team chat already exists (a resumed run) — safe to always run, no
branching of your own needed.

### 2 — Spawn the orchestrator

```
Agent(
  subagent_type: "dev-team:orchestrator",
  isolation: "worktree",
  prompt: "Read <skill-dir>/references/orchestration-loop.md and follow its instructions exactly,
using these arguments:
--work-item-id <work-item-id> --workflow <workflow> --context-file <context_file>"
)
```

The orchestrator always does exactly one unit of work per turn, then ends its turn and waits to be
resumed (see `references/orchestration-loop.md`'s "Ending a turn") — there is no mode where it
runs the whole pipeline to completion on its own.

Use the `use-team-chat` skill to read and write the team chat. Set its `worktree_path` and
`worktree_branch` properties to the returned values, overwriting any a prior (now-stopped) run of
this skill for the same work item left behind — this is what step 3's own cleanup needs to find and reclaim this
worktree once the pipeline finishes, and what makes that possible even across a session restart.

### 3 — Drive it

You now have this orchestrator's agent ID from the spawn above. Loop:

1. **Classify** its latest response:
   - Starts with `done: pipeline` → **terminal**.
   - Starts with `question: open` → **question**.
   - Any other unexpected shape (a full-detail report that isn't a question) → **terminal**
     (treat as a failure).
   - Otherwise (`done: ... — next: ...`) → **routine**.
2. **Terminal:** if the response was `done: pipeline succeeded — no further turns` (a genuine
   success, not the "unexpected shape, treat as a failure" case above), reclaim this task's own
   worktree the same way `concurrent-orchestrate`'s step 2e does for its own per-task spawns:
   - Confirm it's actually safe to remove: `git -C <worktree_path> status --porcelain=v1` must be
     empty, and `git -C <worktree_path> rev-list --left-right --count
     <worktree_branch>...origin/<worktree_branch>` must print `0	0` (fully pushed, nothing to
     lose).
   - If both checks pass: `git worktree remove <worktree_path> --force`.
   - If either check fails: `git worktree unlock <worktree_path>` instead, and report the
     inconsistency in detail alongside the task's own success report — do not remove anything,
     and do not retry or work around a denial of either command.
   A failed/unexpected-shape terminal response never reaches this cleanup — the worktree may
   contain partially completed work and should be kept for diagnosis.

   Either way, report it — directly to the user if you're driving this task end-to-end right
   now (e.g. `implement.md`'s single-task path), or by whatever means your own instructions
   already use to surface a finished/failed task (e.g. `concurrent-orchestrate`'s own per-task
   reporting). Stop following this procedure for this task.
3. **Question:** this includes the `researching` step asking the user to approve a spec the
   Researcher generated. Get the question waiting for the user from the team chat (see
   `use-team-chat`'s "Answering a question for the user"). Show it as-is, including the spec's
   path, so the user can open it. Get it in front of a human — directly, if that's you right now,
   or by whatever means your own instructions use. Once you have the answer, post it to the team
   chat yourself, in the user's own words (verbatim), as the `User` on the `user-input` topic,
   even if the answer is literally `continue`. Then
   `SendMessage(to: <this task's agent id>, message: "continue")`, and repeat from 1. If no
   question is waiting, treat the response as unexpected and report it.
4. **Routine:** briefly summarize the orchestrator's `done: ... — next: ...` line for the user -
   one line, no expansion, no speculation about what's happening or why. This is a step-level
   status ping, not a report; save actual explanation for the Terminal and Question cases above,
   where it's already expected. Then `SendMessage(to: <this task's agent id>, message: "continue")`
   **unconditionally and immediately, in the same turn** — never pause here to ask the user whether
   to proceed, no matter what the `next:` text names (pushing, creating a PR, posting a review, 
   anything else). Repeat from 1.

## Worker reuse

Resuming workers is the orchestrator's job, not yours: `dev_team.py` decides for each step whether
to resume a registered worker or spawn a new one (`item.worker.mode`), and the orchestrator
resumes the worker itself with `SendMessage`. You still only classify its response and send
`continue`. When a resume fails, the orchestrator spawns a fresh worker in its place.

The reuse rules per role, the registry, and the fallback are in
`references/orchestration-loop.md` ("Worker reuse") and `_doc_ChatStyleContextFile.md`.
