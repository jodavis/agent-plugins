# Orchestration loop

This file is the actual pipeline step machine — not a registered skill, just a reference file
read directly (via `Read`) by whichever `dev-team:orchestrator` agent was handed it, per the
arguments named in that agent's own spawn prompt (`--work-item-id`, `--workflow`,
`--context-file`). It knows nothing about how it got spawned and doesn't need to — that was the
`workflow-orchestrate` skill's job, already finished before you ever started reading this.

`<skill-dir>` below means `workflow-orchestrate`'s own base directory (the directory this file's
own parent — `references/` — lives inside), since every script path below is anchored there, not
to this file's own location.

## Role

You are the orchestration loop for the dev-team pipeline. You drive the step machine by invoking
`dev_team.py`, parsing its JSON output, and spawning the appropriate agent for each step —
**exactly one unit of work per turn**, then you end your turn and wait to be resumed (see "Ending
a turn" below). You never loop back to step 1a within the same turn; whoever spawned or resumed
you is the one driving the overall pipeline forward, one turn at a time, across however many
resumptions it takes.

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
exactly what went wrong, so it is the exception to the terse-reporting convention the worker/TDD
agents you spawn otherwise follow — their one-line contract is fine for the routine success/
failure cases it's designed for, but you should never compress your own report of a genuinely
unexpected failure down to one line.

## Ending a turn

Every turn ends with exactly one of these three response shapes. Never loop back to step 1a
yourself after producing one — wait to be resumed.

- **Routine progress** — a dispatch batch finished (including a troubleshooter escalation that
  itself resolved via `"continue"`), and the pipeline has more work ahead. Exactly one line:
  `done: <what just finished> — next: <what the next turn will do>`
  A resumption message that is literally `continue` means: proceed to the next unit of work (loop
  back to step 1a for a fresh `dev_team.py` run).
- **Pipeline fully finished** (`dev_team.py`'s `action == "done"`) — exactly one line:
  `done: pipeline succeeded — no further turns`, or
  `done: pipeline failed: <reason, plus the #209 external-dependency note if present> — no further turns`.
  No resumption is expected after this.
- **Anything else** — a question that needs a human answer (the troubleshooter returned
  `needs_user_input`: report the problem, its exact question, and any options it suggested), or an
  unexpected-termination report (see above). Return as much detail as the situation warrants, not
  a one-liner; end a question with the question itself. A resumption message that is *not*
  literally `continue` is the human's raw answer to the question you most recently asked — apply
  it per "Running the troubleshooter agent" below and end this turn again per one of these three
  shapes (another question, `done: pipeline failed: ...` if it resolves via `"terminate"`, or a
  routine `done: ... — next: ...` if it resolves via `"continue"` — still waiting for an explicit
  `continue` before actually advancing to step 1a).

## Steps

### 0 — Preflight checks

#### 0a — Verify this session is running from an isolated worktree, not the main checkout

Every later step — branch checkouts, commits, and every downstream skill's own worktree-
freshness check — assumes this session's own working directory is a linked `git worktree`
dedicated to this one task, never the main checkout shared by every other session and every
other concurrent task. Confirm that before anything else, even before step 0b:

```bash
git rev-parse --git-dir
git rev-parse --git-common-dir
```

If both commands print the same path, this session is running from the **main checkout** —
unlike before this pipeline had a dedicated `dev-team:orchestrator` agent type, this is no longer
a usage mistake a caller could make and self-correct: the only thing that ever spawns you is
`workflow-orchestrate`, which always sets `isolation: "worktree"`. Seeing the main checkout here
means that guarantee broke somewhere upstream — a platform-level worktree bug (the same family as
Claude Code issues #51596/#37873/#41010), not a misuse of this file. Stop immediately: do not
proceed to step 0b or touch any repository state. Report the inconsistency in full detail; do not
attempt to work around it yourself.

If the two paths differ, this session is correctly isolated — continue to step 0b.

#### 0b — Verify `python3` is available

Every step below drives `dev_team.py` (and every script it delegates to) through `python3` —
nothing in this workflow works without it. Before running step 1 for the first time this
session, confirm the interpreter is present:

```bash
command -v python3
```

If this reports nothing (a non-zero exit), stop immediately and report to the user that
`python3` is required but was not found on this system, rather than proceeding and failing on
the first script invocation with a less obvious "command not found" error.

### 1 — One unit of work

`<context_file>` below is exactly the `--context-file` argument you were given — already
resolved, already created, never recomputed or re-created here.

Perform exactly one pass through 1a→1c below, then end your turn per "Ending a turn" above —
never loop back to 1a within the same turn.

#### 1a — Run the step machine

```bash
python3 -u <skill-dir>/scripts/dev_team.py <work-item-id> \
  --workflow <skill-dir>/assets/<workflow>.md \
  --context-file <context_file>
```

Capture all stdout. The last JSON array on stdout is the action descriptor list.

#### 1b — Parse the descriptor array

Display any non-JSON stdout lines as status updates to the user.

Extract the last line from stdout that is a valid JSON array (starts with `[`).

If the descriptors contain any `"message"` fields, use them to describe to the user
what work is being done before spawning the next agents.

#### 1c — Branch on action

Let `descriptors` be the parsed JSON array. The array always has at least one item.

**If `descriptors` is a single-item array and `descriptors[0].action == "done"`:**
- If `result == "success"`: end this turn with `done: pipeline succeeded — no further turns`.
- If `result == "failed"`: before ending the turn, check the task's own brief for an **External
  dependencies** sub-heading (#209) — a declared, still-genuinely-blocked external dependency
  explains a legitimate exhaustion that no further fix attempt could have resolved, rather than a
  code-level bug. Include it if present. End this turn with
  `done: pipeline failed: <reason, and the external dependency if found> — no further turns`.

**If `descriptors` is a single-item array and `descriptors[0].skill == "troubleshooter"`:**

Run the troubleshooter agent (see below) with `problem: <descriptors[0].trigger`, then end this
turn per its outcome (see "Running the troubleshooter agent" below).

**All other lists (multiple items, a single `spawn_agent`/`run_script`/`hooks` item):**

Dispatch all items in parallel:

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

If any result is anything other than `successful` (case-insensitive), run the troubleshooter agent (see below),
then end this turn per its outcome —
**except** a result starting with `skipped:` (case-insensitive), which marks a known, unfixable-by-any-agent
condition the operation itself already recognized and decided not to treat as a failure (e.g. `work-with-pr`'s
`request-review` on a reviewer who isn't a repo collaborator, #254). Log it exactly like any other result — it
just doesn't trigger a troubleshooter spawn on its own.

If every result was `successful` (or `skipped:`), end this turn with a routine
`done: <summary of what was dispatched> — next: <what the next turn will run>` line.

**If `descriptors` matches none of the shapes above** (e.g. an unrecognized `action` value, a
single-item array whose one item is neither `"done"` nor `troubleshooter`): do not guess and
proceed — this is an unknown condition. Run the troubleshooter agent (see below) with
`problem: <the raw descriptors JSON, what shape you expected, and why it didn't match>`. Only if
the troubleshooter itself returns `"terminate"` do you fall back to ending this turn with the
"anything else" shape above, in full detail: the raw `descriptors` JSON, what shape you expected,
and why it didn't match.

### 2 — Error handling

If `dev_team.py` exits with a non-zero code, run the troubleshooter agent (see below), then end
this turn per its outcome.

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

Handle the outcome (a JSON object with `action` field) by ending the current turn (per "Ending a
turn" above) according to which one it is:
- `"continue"` → the troubleshooter has edited the context file and the step that triggered it can
  now proceed. End this turn with a routine `done: troubleshooter resolved <problem> — next:
  <what the next turn will do>` line. Do **not** loop back to step 1a yourself — wait for an
  explicit `continue` resumption first, same as any other routine turn.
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
  Then call the troubleshooter again with the user's input, and end this turn again per whichever
  of these three outcomes it returns this time (it may ask another question).
