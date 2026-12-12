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

You resolve the work item's context file (creating it on first use) and spawn the isolated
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

### 1 — Resolve and create the context file

Use the `create-context-file` skill to resolve `<work-item-id>`'s context file path, creating it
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

This is a no-op if the context file already exists (a resumed run) — safe to always run, no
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

Use the `use-context-file` skill to record the returned `worktree_path`/`worktree_branch` onto
the context file, overwriting any values a prior (now-stopped) run of this skill for the same
work item left behind — this is what step 3's own cleanup needs to find and reclaim this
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
   Researcher generated. Read the open question straight from the context file (the orchestrator
   does not relay it):
   ```bash
   python3 <skill-dir>/../use-context-file/scripts/context_get_question.py --context-file <context_file>
   ```
   It prints `{"id": ..., "question": ...}`. Show the question as-is, including the spec's path,
   so the user can open it. Get it in front of a human — directly, if that's you right now, or by
   whatever means your own instructions use. Once you have the answer, record it yourself, in the
   user's own words (verbatim), as the `User`:
   ```bash
   python3 <skill-dir>/../use-context-file/scripts/context_write.py --context-file <context_file> \
     --writer User --topic user-input <<'MSG'
   <the user's answer, verbatim>
   MSG
   ```
   Then `SendMessage(to: <this task's agent id>, message: "continue")`, and repeat from 1. Never
   have a subagent (including the orchestrator) write the user's answer: a subagent recording
   words for the user is blocked by the permission check, whereas you quoting the user is not. This
   applies even if the answer is literally `continue`. If `context_get_question.py` exits 1 (no
   open question), treat the response as unexpected and report it. Read other context-file
   content only with `context_read.py --reader top-level --since-last-read`.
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
carries it out. The orchestrator agent has the `SendMessage` tool and resumes the worker itself,
so this skill needs no extra handling: you still only classify its response and send `continue`.

Mechanism choice: `SendMessage` in the orchestrator's own tools, rather than a `resume: open`
response shape that hands the resume to this top-level skill. It keeps one decision-maker (the
step machine) and one dispatcher (the orchestrator), and adds no new response shape for the
orchestrator (a haiku model) to emit. A live check confirmed that a subagent can resume a worker
it spawned with `SendMessage` (loaded through `ToolSearch` when deferred), and that the worker keeps
its conversation; see `_doc_ChatStyleContextFile.md`. When a resume still fails for any reason (no such tool, an
agent ID that is no longer valid, a restarted session), the orchestrator spawns a fresh worker
and replaces the registry entry, so the worst case is today's behavior, spawning every time. If
you see the orchestrator log repeated resume failures, the fallback to a top-level resume is the
next step; see `_doc_ChatStyleContextFile.md`.

The reuse rules per role, the registry, and the fallback are in
`references/orchestration-loop.md` ("Worker reuse") and `_doc_ChatStyleContextFile.md`.
