---
name: create-pr-from-context
user-invocable: false
description: Only use when instructed.
---

You are reading from the team chat, creating a new pull request in GitHub, and updating the team chat.

## Steps

### 1 — Identify the work item

Use the `identify-work-item` skill to determine the `work-item-id` from the user's input or conversation context.

### 2 — Read the task brief

Use the `read-task-brief` skill with the `work-item-id` to load the task brief, ensure the working branch is set up, and retrieve the branch names from the team chat.

If the returned brief is empty, stop and report:

> No task brief was found in the team chat for `<work-item-id>`. Run the plan step before implementing.

### 3 — Check if PR already exists

If `pr_url` is already set in the team chat, the PR has already been created. Output the PR URL and stop:

```json
{"pr_url": "<pr_url>"}
```

### 4 — Create the PR

Use the `create-pr` skill, providing the `work-item-id`, working branch, `base_branch` (from the
team chat), and task brief content.

This task's branch is never automatically registered into a `gh stack` — that's a manual step a
human can do later (`gh stack link`, via `work-with-stacked-prs`), not something the pipeline
does. `base_branch` (written by `ensure-working-branch`) is the single source of truth for this PR's
base regardless of whether the task is part of a tracked epic at all: either the epic's feature
branch, or the working branch of whichever declared dependency sorts latest in the epic's
document order. This is what closes Issue-129 (PRs opening against the wrong base) — there is no
separate stack-relative code path here to drift out of sync with it.

### 5 — Report the PR to the team

Use the `use-team-chat` skill to read and write the team chat. Set the team chat's `pr_url`
property to the returned PR URL.

Post the following to the team chat as `<identity>` on `<topic>` (both come from
`workflow-worker`) instead of returning it as chat text:

```json
{"pr_url": "https://github.com/..."}
```
