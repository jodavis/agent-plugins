---
name: concurrent-orchestrate
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--target-mode` — `up-to` (inclusive target — every task from the start of the epic's
  document order through the target key, expanded automatically) or `list` (an explicit task
  list — taken as-is, no expansion)
- `--target` — the single target key (`up-to` mode) or a comma-separated list of two or more
  keys (`list` mode)

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for this
skill" path shown when this skill was invoked. Resolve it to that literal path; it is not an
environment variable. `concurrent_schedule.py` lives in this skill's own `scripts/` directory,
so it is invoked as `<skill-dir>/scripts/concurrent_schedule.py` — still anchored to
`<skill-dir>`, never to an assumed repo-root CWD.

## Configuration

### `concurrency.max-parallel-tasks` — integer

The repo-wide cap on concurrently active task-pipeline spawns, enforced internally by
`concurrent_schedule.py` (via `get-project-configuration`'s merged config) — never something
this skill's own prose reads or reasons about directly. Counts only active (non-terminal)
`workflow-orchestrate` spawns tracked across every `concurrent-<target-slug>.json` file under
this repo's state directory — never a `dev-team:monitor-prs` monitor, which is idle almost all
the time it's running. Defaults to `3`; override in `.dev-team/config.yaml` for a machine with more
(or less) headroom for parallel agent sessions:

```yaml
concurrency:
  max-parallel-tasks: 5
```

## Role

You are the orchestration loop for running several task-work-items concurrently, all bounded
by one target set. You run as a single long-lived session that stays alive for the whole run —
not a `/loop`-style recurring re-invocation and not a scheduled/cron-triggered agent. You drive
the loop by invoking `concurrent_schedule.py` repeatedly, spawning whatever it tells you to,
and stopping on `"complete"` or `"blocked"`.

**Never attempt to:**
- Compute the target task set, a task's eligibility, the concurrency cap, or whether the epic's
  spec branch exists yet, yourself — `concurrent_schedule.py` owns all of that
- Fix build errors, test failures, or code review comments yourself
- Invoke agent skills directly (other than invoking `workflow-orchestrate` itself, unmodified,
  per task, and spawning `dev-team:monitor-prs` once per epic — the moment the first task in that
  epic's target set reaches hand-off, not once per task)
- Edit source files or test files
- Take any action beyond what the script's JSON descriptor instructs

## Steps

### 0 — Verify `python3` is available

Every step below drives `concurrent_schedule.py` (and, transitively, every spawned
`workflow-orchestrate` run) through `python3` — nothing in this pipeline works without it.
Before running step 1 for the first time this session, confirm the interpreter is present:

```bash
command -v python3
```

If this reports nothing (a non-zero exit), stop immediately and report to the user that
`python3` is required but was not found on this system, rather than proceeding and failing on
the first script invocation with a less obvious "command not found" error.

### 1 — Reconcile against what's already running

Run once before entering the main loop (step 2) — the first thing this session does whether
it's a brand-new run or one resuming after a restart. A restart orphans whatever
`workflow-orchestrate` spawns were in flight: this session has no memory of them, and nothing
will ever notify it that they finished, so left unchecked they'd sit silently stalled forever.
This step detects that and respawns.

1. Take one non-blocking snapshot — `--max-poll-cycles 0` is a new invocation mode, distinct
   from step 2a's default ~5-minute polling behavior, that returns after exactly one poll
   instead of blocking until something becomes actionable:
   ```bash
   python3 "<skill-dir>/scripts/concurrent_schedule.py" --up-to "<target>" --max-poll-cycles 0
   ```
   or the `--list` form, matching whichever target mode this run uses.
2. For each `{task_id, status, last_updated, worktree_path}` entry in the returned `running`
   list, check whether this session already holds a live spawn handle for it — i.e. whether this
   session itself spawned it via step 2c, in this run or an earlier one before a restart. Keep
   this record only in this session's own memory, never written to any file, mirroring step 2e's
   own in-session record. A freshly started session holds none, so in practice every entry in
   this first snapshot is unclaimed; only a session resuming mid-run (rather than after a
   restart) would already track some.
3. For each unclaimed entry, judge it by `last_updated`: if more than 15 minutes have elapsed
   since it was last written, treat it as stalled — its `workflow-orchestrate` spawn silently
   died or its session was lost — and respawn `workflow-orchestrate` for it exactly the way step
   2c does. It's reentrant and resumes from the task's recorded `state`, so respawning a task
   that's actually still healthy, or one that already reached hand-off, is harmless. Record the
   respawn the same way step 2c does, so this session tracks it as its own from here on.
   Otherwise, leave it alone — it's within its expected staleness window.

Continue to step 2 once every entry in the snapshot has been checked.

### 2 — Orchestration loop

Repeat the following until the script reports `"complete"` or `"blocked"`.

#### 2a — Run the scheduler script

```bash
python3 "<skill-dir>/scripts/concurrent_schedule.py" --up-to "<target>"
```

or, for the explicit-list form:

```bash
python3 "<skill-dir>/scripts/concurrent_schedule.py" --list "<target>"
```

The script blocks internally rather than returning the instant it sees nothing to do.
Invoke this `Bash` call with an explicit `timeout` of at least `330000`
(5.5 minutes) — comfortably past the script's own ~5-minute default polling budget.

Capture stdout — a single JSON object
`{"status": ..., "spawn": [...], "blocked_tasks": [...], "running": [...], "human_tasks": [...]}`.
`human_tasks` lists any task the spec marked human-required (🧑) that is otherwise ready to go —
the script never includes such a task in `spawn`, since a human, not the Developer agent, must do
it. If the script exits non-zero, it prints a clear `Error: ...` message to stderr instead — stop
and report that error in detail (a dangling/cyclic spec, an explicit-list task whose dependency is
neither in the list nor already done, or the epic's spec branch not existing yet because
`/write-dev-spec` was never run for it); do not retry or fall back to guessing, and do not attempt
to bootstrap a branch yourself.

#### 2b — Branch on status

- **`"complete"`** — every task in the target set has reached hand-off and `spawn` is empty.
  Go to step 3 and stop.
- **`"blocked"`** — every currently-spawned task has also reached a terminal state, but some
  not-yet-started task's dependency chain includes a task that ended in `failed`, so it can
  never become eligible. Go to step 3 and stop — never keep polling once this fires.
- **`"waiting"`** — continue to step 2c for each entry in `spawn` (possibly empty this cycle:
  the cap is full, or nothing newly eligible), then to step 2d. `human_tasks` may also be
  non-empty here — those tasks are ready but require a human, not the Developer agent, to
  actually do; never treat a non-empty `human_tasks` as a reason to stop or as equivalent to
  `blocked_tasks`, it's simply reported so it isn't silently invisible while this loop keeps
  polling and waiting for that human's own progress by whatever means completes it.

#### 2c — Spawn each newly eligible task

`spawn` never includes a human-labeled (🧑) task — those are reported separately in
`human_tasks` (step 2b) instead, and this step never spawns anything for them.

For each `{task_id}` in `spawn`:

1. Follow the `workflow-orchestrate` skill's procedure for `<task_id>` (arguments:
   `--work-item-id <task_id> --workflow implement-task-plan`). It resolves/creates `task_id`'s own
   context file itself (no invocation prompt recorded — see its own step 1 for why: there's no
   single top-level invocation text that describes one task out of a whole target set the way
   there is for a plain single-task `/implement <key>`). Spawn its orchestrator sub-agent in the
   background — not because `workflow-orchestrate` says to, it has no opinion on that, but because
   this loop isn't blocked waiting on it before moving to the next task or the next poll. You'll
   have `agent_id`, `worktree_path`, and `worktree_branch` from your own spawn call — the
   orchestrator has not necessarily run any turns yet. This task's pipeline now needs ongoing
   turn-by-turn driving (step 2d), not a single fire-and-forget run — it only ever does one unit
   of work per turn, then waits to be resumed.
2. Use the `use-context-file` skill to record the returned path/branch into that task's context
   file as `worktree_path` / `worktree_branch` — the `Agent` tool only auto-cleans a worktree if
   the spawned agent made *no* changes, which never applies here, so this is what makes the
   worktree findable for cleanup later.
3. Add `task_id` and the returned `agent_id` to this session's own in-session "live spawn handle"
   record — the same one steps 1 and 2d check before treating a `running` entry as unclaimed, and
   the one step 2d uses to resume the right orchestrator by `agent_id`. Keep it only in this
   session's own memory, never written to any file, mirroring step 2e's own in-session record.
   This is what makes steps 1 and 2d's "not already held" check meaningful instead of vacuously
   true forever.

#### 2d — Wait, then re-invoke

If step 2c just spawned anything, or a spawned pipeline's completion notification is already
sitting in front of you, re-invoke the scheduler (step 2a) right away — no extra pause needed,
since the script's own internal polling (step 2a) already paces repeat calls for you.

Otherwise — step 2a returned `"waiting"` with an empty `spawn`, meaning its own internal ~5
minutes of polling turned up nothing new — use this natural pause to sanity-check that
previously spawned pipelines still look healthy. Apply the same staleness check step 1 uses: for
each entry in the most recent poll's `running` list that this session holds a live spawn handle
for, if more than 15 minutes have elapsed since its `last_updated`, treat it as a stall
discovered mid-run — its orchestrator died silently without ever reporting a single turn — and
respawn `workflow-orchestrate` for it exactly the way step 2c does, catching the stall immediately
rather than waiting for a restart to trigger step 1's own reconciliation. If everything else looks
healthy, wait 30 seconds and re-invoke step 2a again. If something else looks broken for a
specific task_id (not covered by the staleness check) — e.g. a `running` entry reports a state
that doesn't square with what's expected — run the troubleshooter agent (see "Running the
troubleshooter agent" below) against that task_id's own context file, resolved the same way step
2c already resolves it, rather than continuing to poll blindly. This is a secondary safety net for
a session that dies without ever sending a single turn notification at all — per-turn driving
(below) can't detect that on its own, but it catches most troubleshooting before it ever reaches
here. This applies only to anomalies tied to one task_id; an anomaly in `concurrent_schedule.py`'s
own scheduling logic, not tied to any task, is already covered by step 2a's existing
stop-and-report handling above — the scheduler's plain-JSON state file is incompatible with
`workflow-troubleshoot`'s YAML-frontmatter context-file convention, so it is never passed as
`--context-file`, and needs no new dispatch here.

**Driving each task's orchestrator turn-by-turn.** A background-agent completion notification now
arrives after *every* turn an orchestrator ends, not just when its whole pipeline finishes —
whether it arrives between cycles or while step 2a's `Bash` call is still in flight (in which case
you'll see it as soon as that call returns). For each one, classify it exactly as
`workflow-orchestrate/SKILL.md` step 3 describes (routine / question / terminal), keyed by which
task's `agent_id` it came from:

- **Routine:** log it (`[<task_id>] <progress text>`), `SendMessage(to: <agent_id>, message:
  "continue")`, and keep tracking the task as live.
- **Question:** ask the user directly, then `SendMessage(to: <agent_id>, message: <their answer>)`
  once they respond, and keep tracking the task as live.
- **Terminal, success:** run step 2e below for this task_id, then stop tracking it as live.
- **Terminal, failure or an unexpected report:** report it to the user in detail (task_id and the
  full response) immediately — don't wait for `concurrent_schedule.py`'s own later `blocked`/
  `complete` status to surface it — and stop tracking the task as live.

#### 2e — Auto-start `dev-team:monitor-prs` for the epic of a task that just reached hand-off

Keep your own in-session record of which epic_ids you've already spawned a
`dev-team:monitor-prs` monitor for (start empty; this record lives only in this session's own
memory, never written to any file — a restarted `concurrent-orchestrate` run has no spawned
pipelines finishing anew for an epic whose first task already handed off, so it never
re-triggers this step for one). This record is keyed by epic_id, not task_id —
`dev-team:monitor-prs` is spawned once per epic, the moment the *first* task in that epic's
target set reaches hand-off, not once per task.

A task's orchestrator ending a turn with the "terminal, success" classification (step 2d) means
that task's own state machine transitioned `handoff → done` in one pass — there is no separately
observable "reached hand-off" event apart from that. For each task_id step 2d just classified as
finished *successfully*:

1. Reclaim the task's own now-finished implement-phase worktree (#232), if `worktree_path` is
   recorded on the context file — unconditionally, before the `pr_url` check below, since
   reclaiming it has nothing to do with whether that check passes (a task that hits the `pr_url`
   anomaly still used a real worktree that needs freeing just as much as a normal hand-off does):

   - Confirm it's actually safe to remove: `git -C <worktree_path> status --porcelain=v1` must be
     empty, and `git -C <worktree_path> rev-list --left-right --count
     <worktree_branch>...origin/<worktree_branch>` must print `0	0` (fully pushed, nothing to
     lose). A task that just reported a successful hand-off is corroborating evidence this will
     be true, not a substitute for actually checking.
   - If both checks pass: `git worktree remove <worktree_path> --force` — this frees the branch
     for reuse immediately (not just clears the lock), closing the actual gap #232/#258 describe:
     unlocking alone leaves the worktree still registered, so `git checkout <branch>` elsewhere
     still collides with it until some later, unscheduled pass removes it. This is a different
     situation from #249's reactive-troubleshooter denial of the identical command: that
     classifier reasons from the *language* of the investigation surrounding the command (#249's
     own problem statement had called the worktree's contents "possibly uncommitted/unpushed"
     before the troubleshooter re-confirmed it was actually safe), not independently from the
     command's real safety. This step's own instructions assert confirmed-safe facts throughout
     ("fully pushed", "nothing to lose") rather than voicing any suspicion, so it never supplies
     the risk-sounding language #249 found the classifier latching onto. If a removal is denied
     anyway, treat that like any other step failure: report the inconsistency in detail and skip
     the rest of this step for this task_id — do not retry or work around the denial.
   - If either check fails (dirty, or not fully pushed) — unexpected for a task that just
     completed a clean hand-off — do not remove anything. `git worktree unlock <worktree_path>`
     instead (confirmed against a real `git worktree add`-created worktree: a single `--force`
     removes an *unlocked* worktree outright, so unlocking one that was never locked to begin
     with is simply a harmless no-op, not something that silently fails) and report the
     inconsistency in detail so a human can decide; this at least clears the lock on the rarer
     worktree that genuinely is locked, which would otherwise block a later manual
     `git worktree remove`/`prune` pass, even though it does not free the branch on its own.
2. Use the `use-context-file` skill to read that task's context file and confirm `pr_url` is
   set (it always will be, on a successful hand-off — this is a sanity check, not a retry loop).
   If `pr_url` is empty, report the inconsistency in detail (task_id and the fact that a
   successful hand-off left no `pr_url`) and skip the rest of this step for this task_id — do
   not spawn or record anything for it.
3. Read that same context file's `parent_work_item` field — the task's own epic id, recorded by
   `ensure-working-branch`'s existing step 4a/4c. If it's empty (e.g. a plain GitHub-issue-driven
   task, or a spec section with no parent heading, has no discoverable epic), report the
   inconsistency in detail (task_id and the fact that a successful hand-off left no
   `parent_work_item`) and skip the rest of this step for this task_id — do not spawn or record
   anything for it. If it's already in your in-session record, this epic already has a monitor
   running; skip the rest of this step for this task_id.
4. Otherwise, spawn `dev-team:monitor-prs` for the epic as a **local background `Agent`**
   (`run_in_background: true`, not a cloud routine) — this is a direct `Agent` spawn you make
   yourself (unlike step 2c's task spawns, which go through the `workflow-orchestrate` skill
   instead of a raw `Agent` call), since there's no equivalent wrapper skill for `monitor-prs`:
   ```
   Agent(
     subagent_type: "claude",
     isolation: "worktree",
     run_in_background: true,
     prompt: "Invoke the `monitor-prs` skill with arguments:
   --work-item-id <epic_id>"
   )
   ```
5. Add `epic_id` to your in-session record so this epic never gets a second monitor spawned for
   it, even if a later poll re-notices another of its tasks' pipelines as finished.

A pipeline that finished *unsuccessfully* (failed rather than handed off) never reaches this
step — there is no PR to monitor, so no `dev-team:monitor-prs` spawn is considered for it.

### 3 — Report

- **`"complete"`** — tell the user every task in the target set reached hand-off.
- **`"blocked"`** — tell the user the run stopped, naming `blocked_tasks` and the reason (each
  one's dependency chain includes a task that ended in `failed`, so it can never become
  eligible on its own).

Either way, if the most recent poll's `human_tasks` was non-empty, also tell the user which
task(s) are still waiting on a human before the rest of the stack can proceed — so a
human-required task never silently stalls the run without the user knowing to go do it.

## Running the troubleshooter agent

When step 2d notices something broken for a specific task_id that isn't covered by the staleness
check, don't try to fix it yourself. Spawn the troubleshooter agent to investigate, against that
task_id's own context file — resolved the same way step 2c/`use-context-file` already resolves it
for that task, never `concurrent_schedule.py`'s own scheduler state file (a different, plain-JSON
format, incompatible with `workflow-troubleshoot`'s YAML-frontmatter context-file convention):

```
Agent(
  subagent_type="dev-team:troubleshooter",
  prompt="""Invoke the `dev-team:workflow-troubleshoot` skill with arguments:
--context-file <task's own context_file>
--problem "<problem_description>"
"""
)
```

Handle the outcome (a JSON object with `action` field), identically to how
`workflow-orchestrate/references/orchestration-loop.md`'s own "Running the troubleshooter agent"
section handles it:
- `"continue"` → resume the poll loop at step 2a (the troubleshooter has edited that task's
  context file)
- `"terminate"` → report the reason to the user and stop
- `"needs_user_input"` →
  1. Ask the user the troubleshooter's question
  2. Write the user's answer to the `troubleshooter_input` frontmatter key in that task's context
     file by passing the answer via stdin:
     ```bash
     python3 -c "
     from pathlib import Path; import re, sys
     path = Path('<task's own context_file>')
     answer = sys.stdin.read().strip()
     text = path.read_text(encoding='utf-8')
     text = re.sub(r'troubleshooter_input:.*', lambda m: f'troubleshooter_input: {answer}', text)
     path.write_text(text, encoding='utf-8')
     " <<'ANSWER_HEREDOC'
     <user_answer>
     ANSWER_HEREDOC
     ```
  3. Call the troubleshooter again with the user's input

This dispatch is scoped to anomalies tied to one task_id. A scheduler-level anomaly — not tied to
any task (e.g. `concurrent_schedule.py` itself exiting non-zero) — is out of scope for this
section; step 2a's existing stop-and-report handling covers that case unchanged.

## Skills

- `use-context-file` — recording `worktree_path` / `worktree_branch` on a spawned task's
  context file; reading a handed-off task's `pr_url` and `parent_work_item` fields (step 2e)
