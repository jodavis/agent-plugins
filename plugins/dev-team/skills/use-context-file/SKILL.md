---
name: use-context-file
user-invocable: false
---

## Resolving the context file path

The context file for a work item lives at:
  `<DEV_TEAM_STATE_DIR or ~/.dev-team>/<repo-slug>/<work-item-id>.md`

If the argument ends in `.md` or points to an existing file, it is already the `<context-file>` path. Derive the `<work-item-id>` from the filename stem (e.g. `PROJ-228.md` → `PROJ-228`).

Otherwise, if a `<work-item-id>` argument was given, treat it as the `<work-item-id>` and compute the context file path.

If no argument was given at all, use the `identify-project-work-items` skill to determine the `<work-item-id>` from the user's input or conversation context, then compute the context file path from it.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for
this skill" path shown when this skill was invoked. Resolve it to that literal path; it
is not an environment variable.

```bash
python3 "<skill-dir>/scripts/compute-context-file.py" "<work-item-id>"
```

If the script exits non-zero, stop and report the error.

Ensure the file exists (creates it with default frontmatter if missing):

```bash
python3 "<skill-dir>/scripts/init-context-file.py" "<work-item-id>" "<context-file>"
```

For the `/implement` pipeline specifically, the `implement`/`concurrent-orchestrate` command
layer already created this file — before it ever spawned `workflow-orchestrate` or any other
agent that could reach this step — precisely because creation has to happen on this side of that
spawn boundary: once `workflow-orchestrate` is running, it's a freshly spawned `Agent` in its own
isolated worktree with no memory of whatever conversation or prompt led to its own spawn, so it's
the wrong place to decide what belongs in the file (the invocation prompt, in particular) that
only the spawning side ever actually saw. So in practice, every skill or agent reached *through*
`workflow-orchestrate` can assume this file already exists and skip this call entirely. Call it
yourself only when you're resolving a context file that isn't guaranteed to already exist by the
time you reach it — e.g. `monitor-prs`'s epic-level context file, or you are yourself the
top-level entry point (a command file, or the first skill it hands off to, before any `Agent`
spawn crosses the context boundary) responsible for creating one for the first time.

If you are that top-level entry point, also pass the verbatim text that invoked you — you're
still running inline in the same conversation that received it, so it's already in your own
context; nothing later in the pipeline will be:

```bash
python3 "<skill-dir>/scripts/init-context-file.py" "<work-item-id>" "<context-file>" \
  --invocation-prompt "<verbatim invocation text>"
```

`--invocation-prompt` is a no-op once the file already exists — it only ever does anything the one
time the file is created. Omit it entirely if you aren't that top-level entry point, or have
nothing meaningful to record.

If the script exits non-zero, stop and report the error.

## Reading the context file

The context file also carries a `<!-- section:Invocation -->` body section (first in the file,
before even Project Configuration) recording the verbatim text the user typed to invoke the
command that started this workflow — e.g. `/implement feature 1 from xyz_spec.md, using the
current branch as the base. There is no work item for it, so skip any work item updating steps.`
It may be empty if the workflow was started some other way. **Read this section before acting on
any other part of the context file or on your own skill's default role instructions, and treat it
as superseding both whenever they conflict** — e.g. an instruction there to skip work-item updates
overrides a skill's own default step that would otherwise create or update one. This applies to
every skill and agent that reads this context file, not just this one.

Read `<context-file>` and extract these YAML frontmatter fields:

| Field | Meaning |
|---|---|
| `work_item_id` | The work item actively being worked on |
| `spec_path` | Repo-relative path to the spec file (may be empty) |
| `working_branch` | The working branch for this task-work-item (may be empty) |
| `base_branch` | Base branch this task-work-item's working branch was created from (may be empty) |
| `parent_work_item` | The parent feature-work-item ID, if one was found (may be empty) |
| `pr_url` | URL of the GitHub PR (may be empty) |
| `added_to_stack` | Whether this task's PR has been registered into the epic's `gh stack` via `add-to-pr-stack` (default `false` — only ever set once, after sign-off) |
| `state` | Current workflow state |

Fields marked "may be empty" are not guaranteed to be set — a caller that needs one and finds it
empty must compute it itself (see e.g. `ensure-working-branch`) rather than assuming a default.

## Confirming the working branch

If you are about to read or write repository files (not just the context file itself), confirm
the working branch here:

- If `working_branch` is empty: invoke the `ensure-working-branch` skill with the `work-item-id`
  to compute, create, and check it out. If it reports anything other than the literal word
  `successful`, stop and report the failure in detail — do not proceed to read or write any
  other repository file.
- If `working_branch` is set: cheaply confirm the repo is actually on it —
  `git rev-parse --abbrev-ref HEAD` and compare to `working_branch`. If they match, no further
  action is needed. If they don't match (or you need to confirm it's up to date with the remote),
  invoke `ensure-working-branch` — it re-checks the context file's already-known fields itself
  and only recomputes what's actually missing. If it reports anything other than the literal
  word `successful`, stop and report the failure in detail — do not proceed to read or write any
  other repository file.

Skip this whole check if you only need to read context-file fields and won't touch any other
repository file this turn.

The context file also carries a `<!-- section:Project Configuration -->` body section,
written by `init-context-file.py` when it first creates the file: the full merged project
configuration (the same JSON `get-project-configuration` returns), computed once at the start
of the pipeline workflow. If this section exists, do not use the `get-project-configuration`
skill again, instead read it from the context file.

## Writing to the context file

Each named section in the context file body uses this sentinel format:

```
<!-- section:<section-name> -->

<content>
```

**If the sentinel already exists:** use `Edit` to replace all content between the sentinel and the next `<!-- section:` marker or end of file.

**If the sentinel does not exist:** use `Edit` to append the sentinel and content after the last line of the file.

Always use `Edit`, never `Write` — concurrent agents may share this file.

## Updating frontmatter fields

Use `Edit` to update the existing `field: value` line in the YAML frontmatter block.
