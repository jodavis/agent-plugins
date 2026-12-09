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

Every turn ends with exactly one of these three response shapes. Never start a new unit of work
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
- **Anything else** — a question that needs a human answer (the troubleshooter returned
  `needs_user_input`: report the problem, its exact question, and any options it suggested; or
  step 1c found an `ask_user` descriptor: report its `question` verbatim), or an
  unexpected-termination report (see above). Return as much detail as the situation warrants, not
  a one-liner; end a question with the question itself. A resumption message that is *not*
  literally `continue` is the human's raw answer to the question you most recently asked — apply
  it per "Running the troubleshooter agent" below, which resumes whichever sub-step asked it, or
  per "Answering an `ask_user` question" below if that's what you last asked. End this turn again
  per one of these three shapes once that sub-step (and step 1b/1c after it) has run.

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

#### 0c — Create the working branch and anchor this worktree against auto-cleanup

Without this step, your very first turn would end having made zero changes to this worktree's
tracked files — step 1a has nothing to dispatch yet (nothing was previewed by a "previous" turn),
and step 1b's `dev_team.py` call only reads the repo and writes to the context file, which lives
outside this worktree entirely. An isolated `Agent` worktree that looks unchanged when its turn
ends gets auto-cleaned as if the agent were finished — fatal here, since you are not finished,
only paused awaiting resumption (see #335).

First, create the branch. Spawn the planner directly — not through `workflow-worker`, since this
isn't one of `dev_team.py`'s own step-machine actions and `ensure-working-branch` reports
success/failure exactly the way a direct spawn expects, with no `--write-section` to mediate:

```
Agent(
  subagent_type="dev-team:planner",
  prompt="Invoke the `ensure-working-branch` skill with the work-item-id <work-item-id>."
)
```

If the result is anything other than `successful`, run the troubleshooter agent (see "Running
the troubleshooter agent" below) with `problem: <the exact failure text ensure-working-branch
reported>`. Its `"continue"` outcome means retry this same 0c spawn.

**The branch checkout alone does not prevent the auto-cleanup — confirmed empirically (#335):
only a real commit does, and only an uncommitted one risks tripping `ensure-working-branch`'s own
"worktree must be clean" staleness check on a later retry.** An empty commit satisfies both
constraints at once — it advances `HEAD` (which is what the cleanup check actually keys off, not
working-tree dirtiness alone) while leaving the tree itself identical, so it can never be mistaken
for real uncommitted work by any later check. Make one, but only if this branch doesn't already
have one (across a session restart, `ensure-working-branch`'s own idempotency means you may reach
this point again on an already-anchored branch):

```bash
git log --format=%s | grep -qF "<work-item-id>: anchor working branch" || \
  git commit --allow-empty -m "<work-item-id>: anchor working branch so an idle isolated worktree isn't auto-cleaned before real work begins (#335)"
```

Once this succeeds, continue to step 1 — and note it in this turn's eventual `done:` line (see
"Ending a turn" above): this is "what 0c just created" on your very first turn, since step 1a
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
  Agent(
    subagent_type=<item.agent>,
    prompt="Invoke the `workflow-worker` skill with arguments:
--context-file <context_file>
--write-section <item.write_section>
--skill <item.skill>
--skill-args <item.args>"
  )  if item.action == "spawn_agent"  else

  Agent(
    subagent_type="dev-team:script-runner",
    prompt="Invoke the `workflow-script` skill with arguments:
--context-file <context_file>
--write-section <item.write_section>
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

Omit `--skill-args` for `spawn_agent` items where `item.args` is empty.
Omit `--command` arguments that are empty.
A `hooks` item carries no `agent`/`skill`/`write_section` fields — it always dispatches to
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

`dev_team.py` merges any just-finished agent's pending scratch deliverable into the context file
before computing anything else — so if step 1a ran this turn, this call already reflects its
result; it is not a stale replay of what step 1a already knew.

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
Don't answer it yourself, and don't involve the troubleshooter. End this turn with the "anything
else" shape: `descriptors[0].question`, verbatim, as the whole response. When resumed, follow
"Answering an `ask_user` question" below.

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

## Answering an `ask_user` question

The resumption message is the human's raw answer. Hand it to the step machine through the same
pending-deliverable mechanism workers use. `dev_team.py` merges it into the context file's `User
Input` section on its next run, and the step that asked reads it there:

```bash
python3 -c "
from pathlib import Path; import sys
pending = Path('<context_file>').parent / '.pending'
pending.mkdir(parents=True, exist_ok=True)
(pending / '<work-item-id>__User_Input.md').write_text(sys.stdin.read().strip() + '\n', encoding='utf-8')
" <<'ANSWER_HEREDOC'
<user_answer>
ANSWER_HEREDOC
```

Then run step 1b and continue through 1c as usual. This applies even if the answer is literally
`continue`: an answer to an `ask_user` question is always written out, never treated as a
dispatch instruction.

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
- `"needs_user_input"` → end this turn with the "anything else" shape: report the problem and the
  troubleshooter's exact question (and any options it suggested), and wait. When resumed, the
  message you receive is the human's raw answer — it is *not* the literal word `continue`. Write
  it to the `troubleshooter_input` frontmatter key in the context file by passing it via stdin:
  ```bash
  python3 -c "
  from pathlib import Path; import re, sys
  path = Path('<context_file>')
  answer = sys.stdin.read().strip()
  text = path.read_text(encoding='utf-8')
  text = re.sub(r'troubleshooter_input:.*', lambda m: f'troubleshooter_input: {answer}', text)
  path.write_text(text, encoding='utf-8')
  " <<'ANSWER_HEREDOC'
  <user_answer>
  ANSWER_HEREDOC
  ```
  Then call the troubleshooter again with the user's input, and handle whichever of these three
  outcomes it returns this time (it may ask another question) the same way.
