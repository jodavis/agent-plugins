---
name: create-pr
user-invocable: false
description: Only use when instructed.
---

## Steps

### 1 — Determine repo coordinates

Parse `owner` and `repo` from the remote URL:

```bash
git remote get-url origin
```

Extract from formats like `https://github.com/owner/repo.git` or `git@github.com:owner/repo.git`.

### 2 — Create the draft PR

Use `mcp__plugin_github_github__create_pull_request` with:

- `owner` and `repo` from step 1
- `head`: the working branch name
- `base`: the base branch name
- `draft`: `true`
- `title`: `"<work-item-id>: <concise one-line description of what the implementation delivers>"`.
  For an untracked run (the context file's `tracked_work_item` is `false`, so `<work-item-id>`
  is a slug, not a tracker key), drop the `<work-item-id>: ` prefix and use the description
  alone.
- `body`: A well-structured description with these sections:
  - **Work item:** `<work-item-id>` with a one-sentence summary of what the task required. For
    an untracked run, write **Spec:** `<spec_path>` instead (from the context file), with the
    same one-sentence summary.
  - **Changes:** A bullet list drawn from the task brief or work summary — one bullet per logical change (new file, modified interface, new test scenario, etc.)
  - **Design decisions:** Any non-obvious choices made during implementation that a reviewer needs context for (omit if there are none)
  - If the work item ID matches `Issue-\d+` (a GitHub issue), append as the final line: `Closes #<number>` (e.g. `Issue-123` → `Closes #123`)
  - **Testing completed:** Any unit, automated, or agent-driven testing that was done as part of the development workflow.
  - Use the `message-attribution` skill on this draft body — it may append a trailing
    attribution line, and may show the draft to the human for confirmation/edits first — before
    using it as the actual `body` argument below.

The PR title and body are read by human reviewers — write them clearly and precisely.

### 3 — Return the PR URL

Return the URL of the newly created PR.
