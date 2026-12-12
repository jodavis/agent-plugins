---
name: research-spec
user-invocable: false
description: Only use when instructed.
---

Work out what the user wants `/implement` to build, and make sure there's one spec for it that the
rest of the pipeline can read. This is the `/implement` pipeline's `researching` state
(`ResearchStep` in `dev_team.py`). It runs first, before the working branch exists, and it's the
only step that looks for specs. Every later agent and skill reads `spec_path` from the context
file, so nothing downstream has to search or reach trackers and online documents itself.

The user's input is open-ended. It might be a work item key, a Plan Mode plan, a description of a
feature, a pointer to documentation they've edited, a link, or a mix of these. Don't sort it into
fixed categories. Read it, find out whether a spec or plan for it already exists, and if not,
follow the user's instructions to write one.

## Arguments

- `<work-item-id>`: the run's ID. It's a tracker key for a tracked work item, or a natural slug
  (e.g. `add-csv-export`) when `/implement` was given no work item.

This skill runs under `workflow-worker`, so `<context-file>`, `<writer>` and `<topic>` (`spec-research`) are already in scope for the final step.

## What you may change

The working branch doesn't exist yet, and your worktree is shared with the step that creates it.
**Don't modify, commit, or check out anything in the repo, and never push.** Everything you
produce goes outside it:

- A spec you write, and documentation edits to carry over, are **staged** under
  `<staged-dir>` = `<state-dir>/<work-item-id>.staged/`, in the layout
  [`references/staged-changes.md`](references/staged-changes.md) describes. `prepare-workspace`
  commits them onto the working branch after you finish.
- A copy of an online document goes next to the context file (see
  [`references/external-spec.md`](references/external-spec.md)).

`<state-dir>` is the context file's parent directory.

## Steps

### 1 — Read the context file

Use the `use-context-file` skill with `<work-item-id>`, but skip its "Confirming the working
branch" step. You run before the branch exists, and you only read the repo. Read:

- Frontmatter: `tracked_work_item`, `plan_file`, `source_checkout`, `spec_path`,
  `parent_work_item`.
- The `Invocation` section, which holds the user's request verbatim.
- The `Spec Feedback` section, if there is one.
- `documentation` and `git-repo` from the `Project Configuration` section.

### 2 — Pick up where the last round left off

`ResearchStep` runs you again after the user replies, and their reply is the latest
`### Feedback round N` in `Spec Feedback`. Earlier rounds are already reflected in your work.

- **A spec you wrote, plus feedback on it** (the round has no "Researcher asked:" line, and
  `spec_path` is set): revise the staged spec. Follow the "Revising" section of
  [`references/generate-spec.md`](references/generate-spec.md), then go to step 6.
- **An answer to a question you asked** ("Researcher asked: … User answered: …"): treat the
  answer as part of the request and carry on from step 3.

### 3 — Understand the request

Collect everything that says what to build:

- The request text in `Invocation` (everything after `/implement`).
- `plan_file`, if set: a plan the user approved in Plan Mode.
- For a tracked work item (`tracked_work_item` isn't `false`): the work item itself. Find its
  provider with `identify-project-work-items`, then read it through `work-with-Jira-tasks` or
  `work-with-github-issues`. Read the title, description, acceptance criteria, comments, linked
  documents and remote links, and its parent (epic). If it has a parent, record it as
  `<parent-work-item>`. If you can't read the work item because its tracker isn't reachable, go
  to step 5.

For a run with no work item (`tracked_work_item: false`), `<work-item-id>` is a slug. Never look
it up in a tracker, and never create a work item.

### 4 — Look for an existing spec or plan

Check these in order and stop at the first that gives you one:

1. **The context file.** If `spec_path` is set and the file exists (a resumed run), report it
   unchanged.
2. **The spec folder.** Search for a spec that covers this work. Substitute `<work-item-id>` into
   `documentation.dev-specs.search` for a tracked item, and also look for any spec the request
   names (e.g. "implement the CSV export spec"). If `dev-specs` isn't configured, grep
   `**/_spec_*.md` (skip `.git` and `.claude/worktrees`). Search the default branch, and also the
   parent epic's spec branch if there's a parent: `git fetch origin`, then `git grep -l
   <work-item-id> origin/<branch> -- <spec glob>`. The branch is named like `git-repo.working-
   branches.task` with `<task-work-item-id>` = `<parent-work-item>-spec`; see
   `ensure-working-branch` step 4d. If the spec names its parent epic (a `Parent:` field or an
   Epic heading) and you have no `<parent-work-item>` yet, record it.
   - Exactly one match: `status: located`, `spec_source: repo`, `spec_path` = its repo-relative
     path. If it only exists uncommitted in `<source_checkout>`, stage a copy of it (see
     `staged-changes.md`) so it's committed with the work.
   - Several matches: prefer the one with a task heading containing `<work-item-id>`. Otherwise
     go to step 5 and ask which one, listing them.
3. **Wherever the work item or request points.** This covers a `**Document Location:**` marker,
   or a document linked from the description, remote links, or comments (Confluence, another
   connected source, a file path). Follow
   [`references/external-spec.md`](references/external-spec.md).
4. **A plan.** `plan_file`, or a plan file the request points at. A plan isn't in spec form yet:
   go to step 5 and write the spec from it.

### 5 — Otherwise, follow the user's instructions to write one

If nothing above gave you a finished spec, write one from what the user asked for. Follow
[`references/generate-spec.md`](references/generate-spec.md). Some of the requests you'll see:

- **A plan** (`plan_file`): keep its decisions and scope, and reshape it into a spec.
  `spec_source: plan`.
- **A feature or change described in words**: `spec_source: request`.
- **Documentation they've edited**, so that the code should be changed to match: also follow
  [`references/documentation-edits.md`](references/documentation-edits.md) to carry the edits
  over. `spec_source: documentation`.
- **A work item with no spec anywhere**: write it from the work item's description, criteria,
  and comments. `spec_source: work-item`.
- **A broader document** (a Proposal or Detailed Design) that isn't a spec for this work:
  write the spec from it. `spec_source` names the document, e.g. `confluence-proposal`.

These are examples, not a list to choose from. Requests can combine them, or be something else
entirely. Use a short `spec_source` that says what you wrote the spec from. Use exactly `plan`
only when you wrote it from a Plan Mode plan the user approved, because only that skips the
user's approval.

**When there's nothing to go on**, don't guess and don't give up. Report `status: needs_input`
with a `question` for the user. Say what you looked at and what you need: what to build, which of
several specs to use, or a tool to connect (e.g. "AIP-10's tracker isn't reachable from this
session"). `ResearchStep` asks the user and runs you again with the answer. The pipeline only
moves on once there's a spec.

### 6 — Report

Use the `use-context-file` write script (`context_write.py --context-file <context-file> --writer <writer> --topic <topic>`, content on stdin; `<writer>` and `<topic>` come from `workflow-worker`) to write your deliverable. Write a short markdown summary first (two to six lines): what you found or wrote, from
what, and anything the user should know before approving. End with this JSON object on its own
line, as the last line:

```json
{"status": "located | generated | needs_input", "spec_path": "<repo-relative, or absolute outside the repo>", "spec_source": "<where it came from>", "summary": "<one or two sentences for the user>", "review_path": "<generated only: absolute path of the staged spec>", "task_count": 1, "parent_work_item": "<key, if known>", "question": "<needs_input only>"}
```

- `spec_path`: where the spec will be once the working branch is set up. For a spec you wrote,
  that's its repo-relative destination, and `review_path` is the staged copy the user can read
  now.
- `task_count`: for a spec you wrote, how many tasks it splits the work into (1 if it has no
  `## Tasks` section). More than one makes `ResearchStep` suggest splitting the work before
  `/implement` builds it.
- Omit fields that don't apply.

Then return `successful`. Your reply to the orchestrator carries nothing else: the summary and
JSON reach `ResearchStep` only through the deliverable.
