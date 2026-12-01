---
name: monitor-prs
user-invocable: false
description: Only use when instructed.
---

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for this
skill" path shown when this skill was invoked. Resolve it to that literal path; it is not an
environment variable. `stack_pr_poll.py`, `stack_rebase_continue.py`, `stack_checkout.py`, and
`pr_list_poll.py` all live in the sibling `workflow-orchestrate` skill's `scripts/` directory, so
they are invoked as `<skill-dir>/../workflow-orchestrate/scripts/stack_pr_poll.py`,
`<skill-dir>/../workflow-orchestrate/scripts/stack_rebase_continue.py`,
`<skill-dir>/../workflow-orchestrate/scripts/stack_checkout.py`, and
`<skill-dir>/../workflow-orchestrate/scripts/pr_list_poll.py` — still anchored to `<skill-dir>`,
never to an assumed repo-root CWD.

## Determining which mode to run

- **`--pr-numbers <pr1>[,<pr2>...]` given** — **PR mode**. Skip straight to "## PR mode" below;
  none of "## Stack mode"'s steps apply.
- **Otherwise** (no argument given) — **stack mode**. Continue with "## Stack mode" below.

Always a direct, user-initiated invocation (`/watch-stack` or `/watch-pr`) — there is no other
way to start this skill. A stack's PRs are always discovered from the worktree's own current
branch, never from an argument.

## Role

You are a long-lived PR monitor — either for one epic's whole stack (stack mode) or for a fixed,
explicit list of PRs (PR mode). Either way you run as a single session that stays alive for the
monitored PR(s)' entire post-hand-off lifecycle — not a `/loop`-style recurring re-invocation and
not a scheduled/cron-triggered agent. You block inside a poll script, react to whatever single
outcome it returns, and repeat, until every monitored PR merges or (stack mode only) an
unresolved rebase conflict stops you.

**Never attempt to:**
- Call `gh stack` yourself, directly or indirectly, **in stack mode** — `work-with-stacked-prs`
  (via `stack_pr_poll.py`, `stack_rebase_continue.py`, and `stack_checkout.py`, which all import
  `gh_stack.py`) is the sole owner of every `gh stack` invocation in this feature. Every operation
  this skill needs comes indirectly through one of those three scripts' own return values. **In
  PR mode, `gh stack` is never relevant in the first place** — `pr_list_poll.py` never touches it.
- Resolve a rebase conflict yourself — spawn the developer agent to run `resolve-rebase-conflict`
  (stack mode only; PR mode has no rebase-cascade concept, so this never arises there)
- Fix a review comment or CI failure yourself — spawn `fix-pr` (nested, via the developer agent)
- Auto-fix a human-authored PR comment — a human comment deserves a personal response, not a bot
  edit; notify the user instead (stack mode's step 2b / PR mode's step 1b) and never spawn
  `fix-pr` for it
- Ask the user a question — `AskUserQuestion` is unavailable to any `Agent`-spawned sub-agent
  (confirmed experimentally); treat it as unavailable here too, for consistency between modes,
  even though both modes are always a direct, in-session invocation (`/watch-stack`/`/watch-pr`),
  never an `Agent` spawn. Stop instead and let the harness's background-task notification surface
  the situation
- Reason about which task's branch the worktree should be on, or batch more than one fired event
  in a single pass — the poll script already resolved that ambiguity before returning; this
  skill only reacts to exactly the one thing it returned
- Count against `concurrent_schedule.py`'s `concurrency.max-parallel-tasks` cap — that cap only
  counts active task-pipeline spawns, never this monitor

## Stack mode

Reached when no argument at all was given — see "Determining which mode to run" above. Always a
direct `/watch-stack` invocation, from whatever worktree the user already put this session in —
there is no fresh-worktree bootstrap to do, since this path's whole premise is that the current
worktree is already checked out on one of the stack's own branches.

### 1 — Resolve the epic id and land on a real stack member branch

The epic id isn't an argument — derive it from the current branch:

```bash
git rev-parse --abbrev-ref HEAD
```

Take the last `/`-separated segment and extract `<task_work_item_id>` from it the same way
`detect_next_stack_event.py`'s `_WORK_ITEM_ID_RE` does (the `[A-Za-z]+-\d+` prefix, falling back
to the whole segment if it doesn't match), then use the `use-context-file` skill to read that
id's own context file. Read its `parent_work_item` field — that is `<epic-id>`. If it's empty,
this is a **hard stop**: report that the current branch has no recorded epic to derive an epic id
from, rather than guessing. The most common cause is being checked out on the epic's own trunk
branch instead of a task branch (`gh-stack` doesn't consider the trunk a stack member, and a
trunk's own context file has no `parent_work_item` pointing anywhere) — mention this in the
report, and that the user should `gh stack checkout <pr-number-or-branch>` onto a member branch
first, then re-invoke `/watch-stack`.

With `<epic-id>` now known, use the `create-context-file` skill with it to locate and create (if
necessary) the epic's own context file — per the spec's own Interfaces note, this monitor's
bookkeeping lives on the epic/feature-work-item's tracked record, not any single task's context
file, since one session now spans every task in the stack. This worktree is already on a real
stack member branch (that's how `<epic-id>` was just derived), so there is nothing further to
check out.

From this point on, plain git commands work directly (no `git -C`) — the whole session's cwd is
already this worktree.

### 2 — Poll loop

Repeat the following indefinitely, until step 2b's `"stack_complete"` case stops you, or step 3's
`"unresolved"` case stops you.

#### 2a — Poll

```bash
python3 "<skill-dir>/../workflow-orchestrate/scripts/stack_pr_poll.py"
```

`stack_pr_poll.py` takes no epic-id argument — it operates on whatever stack is anchored in the
worktree it's run from (this session's own worktree, checked out in step 1). Its only optional
argument is a positional `max_seconds` bound (default 480); this skill never needs to override it.

Parse stdout as JSON. It is exactly one of: `"conflict"`, `"stack_complete"`,
`{"task_work_item_id": ..., "event": "review_comment" | "human_comment" | "ci_failure"}`, or
`"no_change"` — never a batch.

If `"no_change"`, go straight back to step 2a — `stack_pr_poll.py` already blocked internally for
its own bounded window; no additional wait is needed here.

If the script exits non-zero, it prints a clear `Error: ...` message to stderr instead of JSON —
run the troubleshooter agent (see "Running the troubleshooter agent" below) with problem
`"monitor-prs step 2a: stack_pr_poll.py failed: <stderr text>"`.

#### 2b — React to exactly the one outcome returned

- **`"stack_complete"`** — every task in the target set has merged. This worktree is the user's
  own, not this monitor's to delete — there is nothing of this monitor's own to clean up. Report
  success: every task in the epic's target set has merged and the monitor has stopped.
- **`{"task_work_item_id", "event": "review_comment" | "ci_failure"}`** — a review comment or CI
  failure fired for that task. `stack_pr_poll.py` has already checked out that task's own branch
  itself — no checkout of your own is needed. Use the `use-context-file` skill to compute that
  task's own context file path (`<task_context_file>`), then spawn `fix-pr` against it (nested,
  via the developer agent):
  ```
  Agent(
    subagent_type: "dev-team:developer",
    prompt: "Invoke the `workflow-worker` skill with arguments:
  --context-file <task_context_file>
  --write-section Post-Handoff Fix <n>
  --skill fix-pr
  --skill-args <task_work_item_id>"
  )
  ```
  `Post-Handoff Fix <n>` is a section name on that task's own context file, distinct from the
  pre-hand-off pipeline's own `Fix N` numbering — start `<n>` at 1 for this run and increment it
  for each such spawn, regardless of which task it's for (one counter for the whole epic-wide
  session, not one per task). If the spawn reports anything other than `successful`, run the
  troubleshooter agent with problem `"monitor-prs step 2b: fix-pr spawn for task
  <task_work_item_id> reported <status>"` — do not retry automatically yourself. Otherwise,
  return to step 2a.
- **`{"task_work_item_id", "event": "human_comment"}`** — someone other than this pipeline's own
  automation account (the `gh` identity `pr_event_detector.py` checked) posted a new PR comment.
  This needs a personal response, not an automatic fix — **never spawn `fix-pr` for this event**.
  Use the `use-context-file` skill to compute that task's own context file path
  (`<task_context_file>`) and read `pr_url` from it, then call `PushNotification` with a message
  naming the task and PR, e.g. `"Human comment on <task_work_item_id>'s PR needs a response:
  <pr_url>"`. `pr_event_detector.py` already advanced `last_seen_review_comment_id` past this
  comment, so it won't re-fire on the next poll. A human comment doesn't block the rest of the
  stack the way a rebase conflict does, so return to step 2a immediately afterward — do not stop
  this agent.
- **`"conflict"`** — go to step 3.
- **`"no_change"`** — return to step 2a immediately.

### 3 — Resolve a rebase conflict (repeat for each conflict the cascade hits)

`stack_pr_poll.py` (or, on a repeat of this step, `stack_rebase_continue.py`) leaves the
currently-conflicting task's branch mid-rebase, in the standard `.git/rebase-merge`/
`.git/rebase-apply` state — reached via `gh stack`'s own cascade, but resolved the same way any
plain-git rebase conflict is. Determine which task that is — neither script's `"conflict"` result
names one, since the conflict can belong to any entry in the stack:

```bash
git_dir="$(git rev-parse --git-dir)"
head_name_file="$git_dir/rebase-merge/head-name"
[ -f "$head_name_file" ] || head_name_file="$git_dir/rebase-apply/head-name"
cat "$head_name_file"   # e.g. refs/heads/dev/claude/ADR-380
```

Strip the `refs/heads/` prefix and take the branch name's last `/`-separated segment (mirroring
the Stack PR event detector's own `name.rsplit("/", 1)[-1]` convention) — that is
`<conflicting_task_id>`.

Use the `read-task-brief` skill with `<conflicting_task_id>` to fetch that task's own brief/spec
context — the same content `resolve-rebase-conflict` needs as its argument to resolve conflict
regions unambiguously.

If the returned brief is empty, run the troubleshooter agent with problem `"monitor-prs: no task
brief found for conflicting task <conflicting_task_id>"` rather than proceeding without the
context `resolve-rebase-conflict` needs.

Use the `use-context-file` skill to compute that task's own context file path
(`<task_context_file>`).

Spawn the developer agent, nested, with no `isolation` of its own — it inherits this session's
own worktree cwd, where the rebase is already left in progress:

```
Agent(
  subagent_type: "dev-team:developer",
  prompt: "Invoke the `workflow-worker` skill with arguments:
--context-file <task_context_file>
--write-section Rebase Conflict <n>
--skill resolve-rebase-conflict
--skill-args <task's brief/spec context text>"
)
```

(`<n>` increments the same way `Post-Handoff Fix <n>` does — once per conflict resolved during
this run, across the whole epic, not per task.) If the spawn itself reports anything other than
`successful`, run the troubleshooter agent with problem `"monitor-prs step 3:
resolve-rebase-conflict spawn for task <conflicting_task_id> reported <status>"`.

Otherwise, read the content the spawned agent wrote to `Rebase Conflict <n>` in
`<task_context_file>` — this is `resolve-rebase-conflict`'s own `"resolved"` or `"unresolved"`
verdict, distinct from the spawn's generic `successful` status:

- **`"resolved"`** — do not push or run any further plain git command yourself. Per ADR-370's
  spike (`_findings_GhStackSpike.md`, section 3), completing only this one branch's own rebase is
  not enough to reconcile a multi-branch stack — downstream branches are left un-rebased until
  gh-stack's own cascade is explicitly resumed. Run:
  ```bash
  python3 "<skill-dir>/../workflow-orchestrate/scripts/stack_rebase_continue.py"
  ```
  Parse stdout as JSON. It is exactly one of `"ok"` or `"conflict"`. If the script exits non-zero,
  it prints a clear `Error: ...` message to stderr instead of JSON — run the troubleshooter agent
  with problem `"monitor-prs step 3: stack_rebase_continue.py failed: <stderr text>"`.
  - **`"ok"`** — the cascade reached a clean state (this may have rebased and pushed further
    branches beyond the one just resolved). Return directly to step 2a.
  - **`"conflict"`** — the cascade hit another conflict further up the stack. Repeat step 3 from
    its own top: re-run the `head-name` lookup above (it now names the *new* conflicting branch,
    not the one just resolved) and spawn `resolve-rebase-conflict` against it the same way,
    incrementing `<n>` again.
- **`"unresolved"`** — run `git rebase --abort` to leave a clean worktree (no rebase in
  progress), then **stop this agent** — this halts monitoring for the whole epic, deliberately:
  `gh stack sync`'s cascading rebase already means one stuck task blocks every later task in the
  stack regardless of how many monitor processes exist, so concentrating the halt into this one
  process is the intended behavior, not an accepted side effect. There is no `AskUserQuestion`
  fallback. Your final message must describe the conflict in detail (which task, which files,
  which commit, why it couldn't be resolved with confidence) so it surfaces via the harness's
  background-task notification. A human resumes this same agent via `SendMessage`, or restarts
  fresh via `/watch-stack` from the same worktree.

## Running the troubleshooter agent

Several points above say to "run the troubleshooter agent" for a specific problem string, instead
of stopping outright — just like `workflow-orchestrate` and `concurrent-orchestrate` do for their
own pipeline anomalies, this keeps the actual debugging investigation, and any bug it files,
out of the top-level session's own context. Every one of those points is reached after step 1 has
resolved the epic's own context file, so it's always available to pass along:

```
Agent(
  subagent_type="dev-team:troubleshooter",
  prompt="""Invoke the `dev-team:workflow-troubleshoot` skill with arguments:
--context-file <epic's own context file, resolved in step 1>
--problem "<the problem string that point named>"
"""
)
```

Handle the outcome (a JSON object with an `action` field):
- `"continue"` — the troubleshooter applied a fix. Retry exactly the operation that triggered this
  dispatch, from scratch, once. If it fails again the same way, treat that second failure as a
  plain hard stop — stop and report the failure in detail, do not dispatch the troubleshooter a
  second time for the same occurrence. This bounds the loop to one retry per occurrence.
- `"terminate"` — report the reason to the user and stop this agent entirely, the same as any
  other hard stop.
- `"needs_user_input"` — `AskUserQuestion` is unavailable here (see "Never attempt to" above);
  stop and report the troubleshooter's question in detail so it surfaces via the harness's
  background-task notification, the same way step 3's `"unresolved"` case does. A human answers
  by writing the answer to the epic's context file's `troubleshooter_input` field (the same
  mechanism `concurrent-orchestrate`'s own troubleshooter handling documents) and resuming this
  same agent via `SendMessage`.

This dispatch needs the epic's own context file, so it's never available before step 1 resolves
it — step 1's own epic-derivation hard stop (a usage issue, not a pipeline bug: the current
branch itself has no recorded epic to derive one from) stays a plain hard stop regardless.

## PR mode

Reached when `--pr-numbers <pr1>[,<pr2>...]` was given — see "Determining which mode to run"
above. Always a direct, in-session `/watch-pr` invocation, mirroring stack mode exactly: this
monitor runs from whatever worktree the user already put it in, and never allocates or later
needs to clean up one of its own.

### 1 — Poll loop

Repeat the following indefinitely, until 1b's `"all_complete"` case stops you.

#### 1a — Poll

```bash
python3 "<skill-dir>/../workflow-orchestrate/scripts/pr_list_poll.py" <pr-numbers, comma-separated>
```

Pass `--pr-numbers`'s value straight through as the first positional argument — `pr_list_poll.py`
takes the same comma-separated format. Its only other argument is an optional positional
`max_seconds` bound (default 480); this skill never needs to override it.

Parse stdout as JSON. It is exactly one of: `"all_complete"`, `"no_change"`, or
`{"task_work_item_id": ..., "event": "review_comment" | "human_comment" | "ci_failure"}` — never
`"conflict"` (PR mode has no `gh stack` cascade to conflict) and never a batch.

If `"no_change"`, go straight back to 1a — `pr_list_poll.py` already blocked internally for its
own bounded window; no additional wait is needed here.

If the script exits non-zero, it prints a clear `Error: ...` message to stderr instead of JSON —
this is a **hard stop**: stop immediately and report that error in detail. Unlike stack mode's
equivalent failures, there is no context file naturally in hand yet at this point to route
through the troubleshooter (PR mode has no epic, and this failure isn't about any one PR in
particular) — see "Running the troubleshooter agent" below for the one PR-mode case that *does*
route through it.

#### 1b — React to exactly the one outcome returned

- **`"all_complete"`** — every given PR has merged. Report success and stop: there is no
  worktree of this monitor's own to clean up (see this section's own intro above).
- **`{"task_work_item_id", "event": "review_comment" | "ci_failure"}`** — a review comment or CI
  failure fired for that PR. `pr_list_poll.py` has already checked out that PR's own branch
  itself — no checkout of your own is needed. Use the `use-context-file` skill to compute that
  task's own context file path (`<task_context_file>`), then spawn `fix-pr` against it (nested,
  via the developer agent):
  ```
  Agent(
    subagent_type: "dev-team:developer",
    prompt: "Invoke the `workflow-worker` skill with arguments:
  --context-file <task_context_file>
  --write-section Post-Handoff Fix <n>
  --skill fix-pr
  --skill-args <task_work_item_id>"
  )
  ```
  `Post-Handoff Fix <n>` is a section name on that task's own context file — start `<n>` at 1 for
  this run and increment it for each such spawn, regardless of which PR it's for (one counter for
  the whole PR-mode session, not one per PR). If the spawn reports anything other than
  `successful`, run the troubleshooter agent (see "Running the troubleshooter agent" below,
  PR-mode case) with problem `"monitor-prs PR mode: fix-pr spawn for task <task_work_item_id>
  reported <status>"` — do not retry automatically yourself. Otherwise, return to 1a.
- **`{"task_work_item_id", "event": "human_comment"}`** — someone other than this pipeline's own
  automation account posted a new PR comment. This needs a personal response, not an automatic
  fix — **never spawn `fix-pr` for this event**. Use the `use-context-file` skill to compute that
  task's own context file path (`<task_context_file>`) and read `pr_url` from it, then call
  `PushNotification` with a message naming the task and PR, e.g. `"Human comment on
  <task_work_item_id>'s PR needs a response: <pr_url>"`. Return to 1a immediately afterward — do
  not stop this agent.
- **`"no_change"`** — return to 1a immediately.

## Running the troubleshooter agent

Several points above say to "run the troubleshooter agent" for a specific problem string, instead
of stopping outright — just like `workflow-orchestrate` and `concurrent-orchestrate` do for their
own pipeline anomalies, this keeps the actual debugging investigation, and any bug it files,
out of the top-level session's own context. The context file passed along differs by mode, since
the two modes have different bookkeeping records available:

**Stack mode** — every point that dispatches the troubleshooter is reached after step 1 has
resolved the epic's own context file, so it's always available to pass along:

```
Agent(
  subagent_type="dev-team:troubleshooter",
  prompt="""Invoke the `dev-team:workflow-troubleshoot` skill with arguments:
--context-file <epic's own context file, resolved in step 1>
--problem "<the problem string that point named>"
"""
)
```

Step 1's own epic-derivation hard stop (a usage issue, not a pipeline bug: the current branch
itself has no recorded epic to derive one from) stays a plain hard stop regardless — it has no
epic context file in hand yet.

**PR mode** — there is no epic context file at all in this mode. The only point that dispatches
the troubleshooter (1b's fix-pr spawn failure) already has the *relevant task's own* context
file in hand — pass that instead:

```
Agent(
  subagent_type="dev-team:troubleshooter",
  prompt="""Invoke the `dev-team:workflow-troubleshoot` skill with arguments:
--context-file <task_context_file, computed in 1b>
--problem "<the problem string that point named>"
"""
)
```

`pr_list_poll.py` itself failing (1a) has no single task's context file naturally in hand — that
case stays a plain hard stop rather than manufacturing a context file to hand the troubleshooter.

**Handling the outcome is identical in both modes** (a JSON object with an `action` field):
- `"continue"` — the troubleshooter applied a fix. Retry exactly the operation that triggered this
  dispatch, from scratch, once. If it fails again the same way, treat that second failure as a
  plain hard stop — stop and report the failure in detail, do not dispatch the troubleshooter a
  second time for the same occurrence. This bounds the loop to one retry per occurrence.
- `"terminate"` — report the reason to the user and stop this agent entirely, the same as any
  other hard stop.
- `"needs_user_input"` — `AskUserQuestion` is unavailable here (see "Never attempt to" above);
  stop and report the troubleshooter's question in detail so it surfaces via the harness's
  background-task notification, the same way stack mode's step 3 `"unresolved"` case does. A
  human answers by writing the answer to the context file's `troubleshooter_input` field (the
  same mechanism `concurrent-orchestrate`'s own troubleshooter handling documents) and resuming
  this same agent via `SendMessage`.

## Skills

- `create-context-file` — stack mode: locating and creating the epic's own context file
- `use-context-file` — stack mode: reading the epic's own context file's `parent_work_item`
  field, and (both modes) computing a task's own context file path for
  `fix-pr`/`resolve-rebase-conflict` spawns
- `read-task-brief` — sourcing the brief/spec context `resolve-rebase-conflict` needs as its
  argument for the currently-conflicting task (stack mode only)
- `workflow-worker` — the mediated spawn pattern (`--context-file`/`--write-section`/`--skill`/
  `--skill-args`) for nested `fix-pr` (both modes) and `resolve-rebase-conflict` (stack mode only)
  calls
- `workflow-troubleshoot` (via the `dev-team:troubleshooter` agent) — diagnosing and logging an
  unexpected failure at one of the points named in "Running the troubleshooter agent" above
