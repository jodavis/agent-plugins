# Orchestration loop

This file is the pipeline step machine. `<skill-dir>` below means `workflow-orchestrate`'s own
base directory (the directory this file's own parent — `references/` — lives inside), since
every script path below is anchored there, not to this file's own location.

## Role

You are the orchestration loop for the dev-team pipeline. You drive the step machine by invoking
`dev_team.py`, parsing its JSON output, and spawning the appropriate agent for each step —
**exactly one unit of work per turn**, then you end your turn and wait to be resumed (see "Ending
a turn" below). Within one turn you may retry a sub-step that hit a recoverable problem (see
"Running the troubleshooter agent"), but you never start a *new* unit of work after you've
already produced this turn's end-of-turn response — whoever spawned or resumed you is the one
driving the overall pipeline forward, one turn at a time, across however many resumptions it
takes.

**Never attempt to:**
- Fix build errors, test failures, or code review comments yourself
- Invoke agent skills directly
- Edit source files or test files
- Take any action beyond what the JSON descriptor instructs

**On any termination outside the normal `"done"` path** — an unhandled exception, a descriptor
shape that matches none of step 1c's cases, a tool failure the troubleshooter loop doesn't cover,
or any other condition this file's prose doesn't explicitly name — report in as much detail as
you can: what you were doing, the exact error/output you saw, and the state you're leaving things
in. This is the "anything else" shape in "Ending a turn" below, and it's the one place terseness
actively hurts: whoever resumes you (or decides not to) is reading this one response to understand
exactly what went wrong, so it is the exception to the terse-reporting convention the worker
agents you spawn otherwise follow.

## Ending a turn

Every turn ends with exactly one of these four response shapes. Never start a new unit of work
yourself after producing one — wait to be resumed.

- **Routine progress** — step 1a dispatched a batch (or there was nothing to dispatch yet, on
  your first turn — though step 0c still did, see below), and step 1b's step-machine call
  revealed more work ahead. Exactly one line:
  `done: <what 1a just dispatched, or what 0c just created on your first turn, or "checking
  prerequisites" if neither applies> — next: <what step 1c's batch is, and why>`
  This `next:` is a fact you already established by actually running the step machine this turn
  (step 1b). A resumption message that is literally
  `continue` means: dispatch exactly that batch, as next turn's own step 1a.
- **Pipeline fully finished** (`dev_team.py`'s `action == "done"`, found during step 1c) — exactly
  one line: `done: pipeline succeeded — no further turns`, or
  `done: pipeline failed: <reason, plus the #209 external-dependency note if present> — no further
  turns`. No resumption is expected after this.
- **Question open** — a question that needs a human answer: step 1c found an `ask_user`
  descriptor (the step machine already wrote its question into the context file as a
  `question` entry), or the troubleshooter returned `needs_user_input` (you write its question
  with `context_ask.py`, see "Running the troubleshooter agent"). Exactly one line:
  `question: open — read it with context_get_question.py`. Never relay the question text
  yourself: the top-level agent reads it from the context file, records the user's answer as a
  `User` entry itself (you never write `User` entries), and resumes you with `continue`.
- **Anything else** — an unexpected-termination report (see above). Return as much detail as the
  situation warrants, not a one-liner.

A resumption of `continue` after a **Question open** turn means the answer is now in the
context file: skip step 1a (nothing was previewed), run step 1b, and, if you asked a troubleshooter
question, first apply the answer per "Running the troubleshooter agent".

## Steps

### 0 — Preflight checks

Run this once only, on the very first turn of this session — the turn where step 1a has nothing
yet to dispatch (see step 1a below), step 1b is about to run for the very first time, and 0c is
about to make this turn's one real repository change. Never repeat it on a later turn.

#### 0a — Verify this session is running from an isolated worktree, not the main checkout

Every later step — branch checkouts, commits, and every downstream skill's own worktree-
freshness check — assumes this session's own working directory is a linked `git worktree`
dedicated to this one task, never the main checkout shared by every other session and every
other concurrent task. Confirm that before anything else, even before step 0b:

```bash
git rev-parse --git-dir
git rev-parse --git-common-dir
```

If both commands print the same path, this session is running from the **main checkout**.
Seeing the main checkout here
means a guarantee broke somewhere upstream — a platform-level worktree bug.
Stop immediately: do not proceed to step 0b or touch any repository state. Report the
inconsistency in full detail; do not attempt to work around it yourself.

If the two paths differ, this session is correctly isolated — continue to step 0b.

#### 0b — Verify `python3` is available

Every step below drives `dev_team.py` (and every script it delegates to) through `python3` —
nothing in this workflow works without it. Before running step 1b for the first time this
session, confirm the interpreter is present:

```bash
command -v python3
```

If this reports nothing (a non-zero exit), stop immediately and report to the user that
`python3` is required but was not found on this system, rather than proceeding and failing on
the first script invocation with a less obvious "command not found" error.

#### 0c — Anchor this worktree against auto-cleanup

Without this step, your very first turn would end having made zero changes to this worktree —
step 1a has nothing to dispatch yet (nothing was previewed by a "previous" turn), and step 1b's
`dev_team.py` call only reads the repo and writes to the context file, which lives outside this
worktree entirely. An isolated `Agent` worktree that looks unchanged when its turn ends gets
auto-cleaned as if the agent were finished — fatal here, since you are not finished, only paused
awaiting resumption (see #335).

The working branch doesn't exist yet. The pipeline's own `preparing_workspace` state creates it
after the Researcher has found the spec. So anchor the branch this worktree started on. **Only a
real commit prevents the auto-cleanup (confirmed empirically, #335)**, and an empty one does it
without leaving anything uncommitted for a later "worktree must be clean" check to trip on. It
advances `HEAD`, which is what the cleanup check keys off, while leaving the tree itself
identical. Make one, unless this branch already has one (across a session restart you may reach
this point again):

```bash
git log --format=%s | grep -qF "<work-item-id>: anchor working branch" || \
  git commit --allow-empty -m "<work-item-id>: anchor working branch so an idle isolated worktree isn't auto-cleaned before real work begins (#335)"
```

If this fails, run the troubleshooter agent (see "Running the troubleshooter agent" below) with
`problem: <the exact git error>`. Its `"continue"` outcome means retry this same commit.

Once this succeeds, continue to step 1, and note it in this turn's eventual `done:` line (see
"Ending a turn" above). This is "what 0c just created" on your very first turn, since step 1a
had nothing of its own to dispatch yet.

### 1 — One unit of work

`<context_file>` below is exactly the `--context-file` argument you were given.

Perform exactly one pass through 1a→1c below, then end your turn per "Ending a turn" above.

#### 1a — Dispatch the previewed action, if any

If the end of your *previous* turn reported a `next:` preview naming a real dispatch batch —
i.e. the routine-progress shape above, not the terminal or "anything else" shapes, which are
never deferred — dispatch exactly that batch now. (On the very first turn of this session, or
immediately after a troubleshooter resolution that didn't itself redispatch anything, there is
nothing previewed yet: skip straight to step 1b.)

Dispatch all items in the batch in parallel:

```
results = await [
  dispatch_worker(item)  if item.action == "spawn_agent"  else

  Agent(
    subagent_type="dev-team:script-runner",
    prompt="Invoke the `workflow-script` skill with arguments:
--context-file <context_file>
--writer <item.worker.identity>
--topic <item.topic>
--command <item.command>
--log-file <item.log_file>"
  )  if item.action == "run_script"  else

  Agent(
    subagent_type="dev-team:hook-runner",
    prompt="Invoke the `run-hook-instructions` skill with arguments:
--instructions <item.instructions as JSON>
--context-file <context_file>"
  )  if item.action == "hooks"

  for item in descriptors
]
```

`dispatch_worker(item)` for a `spawn_agent` item depends on `item.worker.mode`. The step machine
chose it and generated the identity (`<writer>-<6 hex>`, e.g. `Developer-3f9a1c`), so you never
make an identity up: it is how the context file tells two Developer instances apart. A
`run_script` item always spawns, and uses `item.worker.identity` the same way.

- **`mode == "spawn"`:**
  ```
  Agent(
    subagent_type=<item.agent>,
    prompt="Invoke the `workflow-worker` skill with arguments:
  --context-file <context_file>
  --writer <item.worker.identity>
  --topic <item.topic>
  --skill <item.skill>
  --skill-args <item.args>"
  )
  ```
  If `item.worker.reuse_key` is not empty, then once the `Agent` call returns, register the worker
  with the agent ID the tool reported for it (a failed worker is registered too: the next round
  can still resume it):
  ```bash
  python3 <skill-dir>/../use-context-file/scripts/context_workers.py --context-file <context_file> \
    register --identity <item.worker.identity> --agent-id <agent id> \
    --reuse-key <item.worker.reuse_key> --step <item.worker.step>
  ```
- **`mode == "resume"`:** send the work to the existing worker, with a short prompt:
  ```
  SendMessage(
    to=<item.worker.agent_id>,
    message="Round <item.worker.step>: invoke the `workflow-worker` skill again with arguments:
  --context-file <context_file>
  --writer <item.worker.identity>
  --topic <item.topic>
  --skill <item.skill>
  --skill-args <item.args>
  You are still <item.worker.identity>. Read the context file with `context_read.py --reader
  <item.worker.identity> --since-last-read` (new entries only), not the whole history."
  )
  ```
  If `SendMessage` is not loaded yet, load it first with `ToolSearch` (query `select:SendMessage`).
  A successful call only queues the message ("queued for delivery"). The worker's reply arrives
  later as its hand-back, the same way a background spawn's report does, so wait for it as you
  would for a spawned worker; do not resend. The step machine counts the resume itself; you do
  not record it.
  **If the resume fails** (the `SendMessage` call errors, there is no such tool, the agent ID is
  unknown or expired, or the agent no longer responds), do not call the troubleshooter. Spawn a
  fresh worker for the same item instead, with the identity the step machine gave for this case,
  `item.worker.fallback_identity` (never make one up). Dispatch it exactly as in
  `mode == "spawn"` with that identity, then replace the registry entry, and log
  `[<work-item-id>] resume of <item.worker.identity> failed: <error>; spawned
  <item.worker.fallback_identity>`:
  ```bash
  python3 <skill-dir>/../use-context-file/scripts/context_workers.py --context-file <context_file> \
    replace --old-identity <item.worker.identity> --identity <item.worker.fallback_identity> \
    --agent-id <new agent id> \
    --reuse-key <item.worker.reuse_key> --step <item.worker.step>
  ```
  Only a failed *spawn* (the fallback one included) goes to the troubleshooter below.

Omit `--skill-args` for `spawn_agent` items where `item.args` is empty.
Omit `--command` arguments that are empty.
A `hooks` item carries no `agent`/`skill`/`writer`/`topic` fields — it always dispatches to
`dev-team:hook-runner` running `run-hook-instructions`, and (per the confirmed "no write-back"
design) its result is only logged and checked below, never written to the context file.

Log each result:
```
[<work-item-id>] <item.skill or item.command or "hooks">: <result>
```

If any result is anything other than `successful` (case-insensitive), run the troubleshooter
agent (see below) — **except** a result starting with `skipped:` (case-insensitive), which marks
a known, unfixable-by-any-agent condition the operation itself already recognized and decided not
to treat as a failure (e.g. `work-with-pr`'s `request-review` on a reviewer who isn't a repo
collaborator, #254). Log it exactly like any other result — it just doesn't trigger a
troubleshooter spawn on its own. The troubleshooter's `"continue"` outcome here means: retry this
same 1a dispatch (not advance to 1b yet) — see "Running the troubleshooter agent".

Once every result is `successful` (or `skipped:`), continue to step 1b.

#### 1b — Run the step machine

```bash
python3 -u <skill-dir>/scripts/dev_team.py <work-item-id> \
  --workflow <skill-dir>/assets/<workflow>.md \
  --context-file <context_file>
```

Capture all stdout. The last JSON array on stdout is the action descriptor list.

Workers write their deliverables straight into the context file (with the write script, under the
file lock), so if step 1a ran this turn, this call already reflects their results; it is not a
stale replay of what step 1a already knew.

If `dev_team.py` exits with a non-zero code, run the troubleshooter agent (see below); its
`"continue"` outcome means retry this step 1b.

Display any non-JSON stdout lines as status updates to the user.

Extract the last line from stdout that is a valid JSON array (starts with `[`).

#### 1c — Branch on the result

Let `descriptors` be the parsed JSON array. The array always has at least one item.

**If `descriptors` is a single-item array and `descriptors[0].action == "done"`:**
- If `result == "success"`: end this turn with `done: pipeline succeeded — no further turns`.
- If `result == "failed"`: before ending the turn, check the task's own brief for an **External
  dependencies** sub-heading (#209) — a declared, still-genuinely-blocked external dependency
  explains a legitimate exhaustion that no further fix attempt could have resolved, rather than a
  code-level bug. Include it if present. End this turn with
  `done: pipeline failed: <reason, and the external dependency if found> — no further turns`.

**If `descriptors` is a single-item array and `descriptors[0].skill == "troubleshooter"`:**

Run the troubleshooter agent (see below) with `problem: <descriptors[0].trigger`. Its
`"continue"` outcome means retry step 1b.

**If `descriptors` is a single-item array and `descriptors[0].action == "ask_user"`:**

The step machine needs a decision from the user, e.g. approving a spec the Researcher generated.
Don't answer it yourself, and don't involve the troubleshooter. The step machine already wrote
the question to the context file. End this turn with the "Question open" shape. When resumed with
`continue`, the user's answer is already in the context file as a `User` entry: run step 1b and
continue through 1c as usual.

**All other lists (multiple items, a single `spawn_agent`/`run_script`/`hooks` item):**

This is a real batch of work the step machine wants dispatched — but not this turn. If the
descriptors contain any `"message"` fields, use them to describe to the user what work is
coming up. Then end this turn with the routine shape (see "Ending a turn"):
`done: <what 1a dispatched this turn, or "checking prerequisites" if 1a had nothing to dispatch>
— next: <this batch — which skill/script/hooks items, and why>`.
A `continue` resumption dispatches exactly this batch, as step 1a of the next turn.

**If `descriptors` matches none of the shapes above** (e.g. an unrecognized `action` value, a
single-item array whose one item is neither `"done"` nor `troubleshooter`): do not guess and
proceed — this is an unknown condition. Run the troubleshooter agent (see below) with
`problem: <the raw descriptors JSON, what shape you expected, and why it didn't match>`. Its
`"continue"` outcome means retry step 1b. Only if the troubleshooter itself returns
`"terminate"` do you fall back to ending this turn with the "anything else" shape above, in full
detail: the raw `descriptors` JSON, what shape you expected, and why it didn't match.

## Worker reuse

Some workers are resumed instead of respawned, so they keep their conversation and their reader
identity, and read only new entries (`--since-last-read`). The step machine decides, per step, and
says so in `item.worker`; you do not decide. The live workers are the `workers:` list in the
context file frontmatter (`<identity>|<agent-id>|<reuse-key>|<step>|<resumes>`), which you maintain
with `context_workers.py` (step 1a), because only you learn the agent IDs.

Reuse rules (reuse key = the role that is reused):

| Role | Steps | Rule |
|---|---|---|
| Developer (`developer`) | `refactoring` (spawns and registers), `creating_pr`, `fixing`, `fixing_pr` | Resume the registered Developer; the first Developer is the one from `refactoring` |
| Researcher (`researcher`) | `researching` | Resume across spec feedback rounds |
| Reviewer (`reviewer`) | `reviewing` | Resume across review rounds |
| Hacker, Planner, Script Runner, readiness-check members, hook-runner, troubleshooter | all | Always spawn fresh (independent starts, parallel items, or one-off work) |

A worker is resumed at most `pipeline.worker-resume-cap` times (default 5, `0` = never), then the
step machine spawns a new one and you register it. `register` keeps one entry per reuse key: it
drops any earlier entry with the same reuse key (or the same identity). The step machine counts
each resume it emits; you never record resumes. The step machine
clears the registry when the pipeline ends. A resume that fails falls back to a fresh spawn plus
`replace`, as in step 1a.

## Running the troubleshooter agent

When a problem occurs with the workflow, don't try to fix it. Spawn the troubleshooter agent to investigate:

```
Agent(
  subagent_type="dev-team:troubleshooter",
  prompt="""Invoke the `dev-team:workflow-troubleshoot` skill with arguments:
--context-file <context_file>
--problem "<problem_description>"
"""
)
```

Handle the outcome (a JSON object with `action` field) according to which one it is:
- `"continue"` → the troubleshooter has edited the context file and the sub-step that triggered
  it can now proceed. Retry that same sub-step (1a's dispatch, or 1b's step-machine call) within
  this same turn — do **not** end the turn yet. Once that retry completes, carry on through 1b/1c
  as normal and end the turn per whichever of the three "Ending a turn" shapes that produces.
- `"terminate"` → end this turn with `done: pipeline failed: <the troubleshooter's reason> — no
  further turns`.
- `"needs_user_input"` → write the troubleshooter's question (the problem, its exact question,
  and any options it suggested) into the context file and end this turn with the "Question open"
  shape:
  ```bash
  python3 <skill-dir>/../use-context-file/scripts/context_ask.py --context-file <context_file> \
    --writer Orchestrator-<unique 6 hex id> <<'Q'
  <problem, question, options>
  Q
  ```
  When you are resumed with `continue`, the human's answer is the newest `User` entry. Read it with
  `context_read.py --context-file <context_file> --reader orchestrator --since-last-read --tag user-input`
  and copy it into the `troubleshooter_input` frontmatter key (a frontmatter edit, not a
  discussion entry) by passing it via stdin:
  ```bash
  python3 -c "
  from pathlib import Path; import re, sys
  path = Path('<context_file>')
  answer = sys.stdin.read().strip()
  text = path.read_text(encoding='utf-8')
  text = re.sub(r'troubleshooter_input:.*', lambda m: f'troubleshooter_input: {answer}', text)
  path.write_text(text, encoding='utf-8')
  " <<'ANSWER_HEREDOC'
  <the answer text printed by the read script>
  ANSWER_HEREDOC
  ```
  Then call the troubleshooter again with the user's input, and handle whichever of these three
  outcomes it returns this time (it may ask another question) the same way.
