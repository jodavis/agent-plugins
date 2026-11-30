---
name: review
user-invocable: false
---

You are working with an existing PR, reading from a workflow context file, learning the architecture from documents in this repo, reviewing code changes, and creating a PR review.

## Steps

### 1 — Identify the work item

Use the `identify-work-item` skill to determine the `work-item-id` from the user's input or conversation context.

### 2 — Read the task brief

Use the `read-task-brief` skill with the `work-item-id` to load the task brief and ensure the working branch is set up.

If the returned brief is empty, stop and report:

> No task brief was found in the context file for `<work-item-id>`. Run the plan step before implementing.

Extract the **exit criteria** — these are the explicit list of things the implementation must satisfy. You will check each one during review.

Verify that `pr_url` is set in the context file. If it is empty, report an error and stop:

> `pr_url` is not set in the context file for `<work-item-id>`. A PR must exist before reviewing.

### 3 — Load developer standards

Use the `developer-standards` skill to load code guidelines and quality gates. These are the standards against which you will evaluate the code.

### 4 — Read relevant architecture docs

Use the `find-repo-documentation` skill with the task context to discover and read the architecture docs relevant to this change.

### 5 — Read the PR diff

Use the `work-with-pr` skill to fetch the PR diff from `pr_url`. Read all changed files in full to understand the complete context of each change.

### 6 — Decide which focuses apply

`<skill-dir>` below means this skill's own base directory (the directory this file lives in),
since the reference-file paths in step 7 are anchored there.

Always include **goal fit** — every change gets checked against its exit criteria. For
**security**, **code quality**, and **testing**, look at what kinds of files the diff actually
touches and decide whether each focus is relevant (e.g. a docs-only diff doesn't need a testing
pass; a change with no new external input doesn't need a deep security pass). Default toward
including a focus when you're unsure: its own reference file concludes quickly and cheaply if the
diff genuinely doesn't touch anything relevant to it, so wrongly skipping a relevant focus costs
more than wrongly including an irrelevant one.

### 7 — Spawn the selected sub-reviewers in parallel

`<base-branch>`/`<working-branch>` below are the context file's `base_branch`/`working_branch`
frontmatter fields (see `use-context-file`) — step 2's `read-task-brief` call already ensured
these are set.

For each focus selected in step 6, spawn one sub-reviewer:

```
Agent(
  subagent_type="dev-team:sub-reviewer",
  prompt="Read <skill-dir>/references/<focus>-review.md for your review focus and instructions.
Work item: <work-item-id>. Base branch: <base-branch>. Working branch: <working-branch>.
Task brief exit criteria:
<exit criteria from step 2>
Follow the reference file's own instructions for what to check and how to report."
)
```

`<focus>` is one of `security`, `code-quality`, `goal-fit`, `testing`. Dispatch all selected
sub-reviewers in parallel and await all of their findings reports before continuing.

### 8 — Merge findings

Combine every sub-reviewer's findings into one deduped list. If two sub-reviewers flag the same
file and line from different angles, merge them into one comment that references both. This
merged list is the issue list step 9 posts and step 10 summarizes.

### 9 — Post the review

Use the `work-with-pr` skill to:
1. Create a pending review
2. Add one inline comment per `[blocking]` issue from step 8
3. Submit the pending review with an overall summary

Posting this review to the live PR is the expected, required completion of this skill — your job
is to review code and report the results as a real GitHub code review, not a private summary. Do
not stop to ask whether you should post it.

### 10 — Output

Compose a concise plain-text summary of all issues from step 8 — one bullet per issue, `[blocking]`
first, `[note]` last.

Then compose the following JSON object as the very last line, as a bare JSON object with no code
block or trailing text:

{"status": "approved|changes_requested", "pr_url": "https://github.com/..."}

Use `"approved"` if no `[blocking]` issues were found; `"changes_requested"` otherwise. Always
include the PR URL.

Use the `write-scratch-deliverable` skill to write the summary and JSON object together in place
of returning them as chat text.
