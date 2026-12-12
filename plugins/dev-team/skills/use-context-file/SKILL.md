---
name: use-context-file
user-invocable: false
description: Only use when instructed.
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

The script will return the path to the context file. If that file does not exist, stop and
report the error.

## Reading the context file

The context file body is a discussion between the team members (User, Researcher, Planner, Hacker,
Developer, Reviewer, Script Runner). Read it as the project's chat history. Each entry looks like:

```
## <MemberName> (<DateTime>) - <tag>-<id>
> every line of the response is block-quoted,
> including blank lines (a bare `>`).
```

The first `User` entry (tag `invocation`) is the verbatim text the user typed to invoke the
command that started this workflow — e.g. `/implement feature 1 from xyz_spec.md, using the
current branch as the base. There is no work item for it, so skip any work item updating steps.`
**`User` entries take priority: read them before acting on any other part of the context file or
on your own skill's default role instructions, and treat them as superseding both whenever they
conflict** — e.g. an instruction there to skip work-item updates overrides a skill's own default
step that would otherwise create or update one. Later `User` entries (feedback, answers) are the
latest word and win over earlier agent entries. This applies to every skill and agent that reads
this context file, not just this one. An entry followed by `<!-- consumed -->` was already acted
on by the step machine; it is still history.

Context files from older runs may hold `<!-- section:Name -->` blocks instead; `dev_team.py`
converts them to entries the next time it saves.

Read `<context-file>` and extract these YAML frontmatter fields:

| Field | Meaning |
|---|---|
| `work_item_id` | The work item actively being worked on |
| `spec_path` | Path to the spec file: repo-relative, or absolute for a spec outside the repo such as a local copy of a Confluence page. Set only by the `/implement` pipeline's `researching` step, before any other step runs. Every other skill and agent reads the spec from here and never searches for one itself (may be empty outside that pipeline) |
| `working_branch` | The working branch for this task-work-item (may be empty) |
| `base_branch` | Base branch this task-work-item's working branch was created from (may be empty) |
| `parent_work_item` | The parent feature-work-item ID, if one was found (may be empty) |
| `pr_url` | URL of the GitHub PR (may be empty) |
| `state` | Current workflow state |
| `tracked_work_item` | `false` when `work_item_id` is a locally-generated slug, not a tracker key (see below). Missing or empty means `true` |
| `plan_file` | Path to a Plan Mode plan `/implement` was given (may be empty) |
| `source_checkout` | The checkout `/implement` was invoked from, where a documentation edit lives (may be empty) |
| `spec_source` | Where the Researcher found the spec, or what it wrote it from, e.g. `repo`, `confluence`, `plan`, `request` (may be empty) |

**Untracked runs (`tracked_work_item: false`).** `/implement` was given no work item key (e.g. a
Plan Mode plan or a description of the change). `work_item_id` is a natural slug (e.g.
`add-csv-export`) that names the context file, branch, and PR, but it isn't a tracker key. Every
skill and agent must skip any step that reads, updates, assigns, transitions, or comments on a
work item in Jira or GitHub Issues, and must not link a work item from commits or PRs. Treat
those steps as not applicable (succeed without doing them), not as failures. This takes
precedence over a skill's own defaults, the same way the `Invocation` section does.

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
repository file this turn. The Researcher's `research-spec` also skips it: it runs before the
working branch exists, and only reads the repo.

The context file also carries a `<!-- section:Project Configuration -->` body section: the full merged project
configuration (the same JSON `get-project-configuration` returns), computed once at the start
of the pipeline workflow. If this section exists, do not use the `get-project-configuration`
skill again, instead read it from the context file.

## Writing to the context file

Report to your teammates by adding a chat entry, never by editing an earlier one. Pipeline
agents do this through `write-scratch-deliverable` (the scratch file is appended as an entry by
`dev_team.py`). When writing directly, use `Edit` to append, after the last line of the file:

```
## <YourMemberName> (<ISO DateTime with timezone>) - <tag>-<short id>
> every line of what you are reporting,
>
> block-quoted, blank lines as a bare `>`
```

Phrase it as a progress report to the rest of the team. Always use `Edit`, never `Write` —
concurrent agents may share this file. The `Project Configuration` section stays right after the
frontmatter, ahead of the discussion; do not move it.

## Updating frontmatter fields

Use `Edit` to update the existing `field: value` line in the YAML frontmatter block.
