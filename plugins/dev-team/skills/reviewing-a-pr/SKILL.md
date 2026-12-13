---
name: reviewing-a-pr
user-invocable: false
description: Only use when instructed.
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
**security**, **code quality**, **design**, and **testing**, look at what kinds of files the diff
actually touches and decide whether each focus is relevant:

- **security** / **code quality** / **testing** — skip only when clearly inapplicable (e.g. a
  docs-only diff doesn't need a testing pass; a change with no new external input doesn't need a
  deep security pass).
- **design** — include when the diff adds a new module, abstraction, or public API, changes a
  schema, or touches multiple modules/packages; skip for small localized fixes or
  documentation-only changes.

Default toward including a focus when you're unsure: its own reference file concludes quickly and
cheaply if the diff genuinely doesn't touch anything relevant to it, so wrongly skipping a
relevant focus costs more than wrongly including an irrelevant one. Record, for every focus you
skip, the one-line reason — you'll report this in steps 9 and 10.

Read `testing.enable-review-probes` from the context file's `<!-- section:Project Configuration
-->` JSON (default `true` if the key is absent). You'll pass this to the testing sub-reviewer in
step 7.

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

`<focus>` is one of `security`, `code-quality`, `design`, `goal-fit`, `testing`. For the `testing`
focus specifically, append one line to its prompt: `Probe tests enabled: <true|false>` (step 6's
`testing.enable-review-probes` value).

Dispatch all selected sub-reviewers in parallel and await all of their findings reports before
continuing. If any spawn itself fails to return a valid findings report (errors, times out, or
returns something that doesn't follow the finding schema — as opposed to completing normally and
reporting no concerns), don't silently drop that focus: read its reference file yourself and
perform its checks directly against the diff. Note in step 8's merged list that this focus was
evaluated directly rather than by a dedicated sub-reviewer, and why.

### 8 — Merge findings

Combine every sub-reviewer's (or, per step 7's fallback, your own directly-evaluated) findings
into one deduped list, preserving each finding's severity/confidence/location/evidence/impact/
recommendation fields.

- If two findings are really about the same underlying gap — the same function, module, or
  behavior, even if worded differently or anchored to a slightly different line — merge them into
  one finding that cites both angles' evidence, keeping the higher severity and the higher
  confidence of the two. Don't require an exact file:line match; that will miss real overlaps
  where sub-reviewers approached the same root cause from different angles (e.g. a missing-input
  path flagged as a security gap, a production-robustness gap, and a test-coverage gap all at
  once).
- If two sub-reviewers reach an actual disagreement about the same code — not just different
  angles, but a conflict about severity, correctness, or whether something is even a problem —
  don't force a single verdict. Report both sides' evidence in one finding, tag it with the lower
  of the two confidences, and let the human developer resolve it.

This merged list, plus the selected/skipped focuses and reasons from step 6, is what step 9 posts
and step 10 summarizes.

### 9 — Post the review

Post one GitHub review made of individual comments, one comment per finding, so the Developer
picks each one up as its own review thread. Use the `work-with-pr` skill to:

1. Create a pending review.
2. Add one comment for every finding from step 8 with severity `blocker`, `high`, `medium` or
   `low`, whatever its confidence. Begin the comment with its severity tag — `[Blocker]`,
   `[High]`, `[Medium]` or `[Low]` — followed by its confidence (e.g.
   `[Medium] (confidence: high)`), then give the evidence, impact, and recommendation, not just
   the one-line description. If the confidence is `low`, say the finding needs verification. A
   `[Low]` comment is optional to fix: say so in the comment, so the Developer knows it may
   decline it with a justification.
   Anchor the comment:
   - on the changed line the finding is about (a line in the PR's diff, on the new side);
   - if the finding is about a file but no single changed line, as a file comment on that file;
   - if it names no file in the diff, as a file comment on the changed file closest to it, saying
     where the problem actually is.
   Never fold one of these findings into the summary instead of giving it a comment.
3. Submit the pending review as a comment-only review (`event: COMMENT`: you cannot approve or
   request changes on a PR opened from your own account). Its overall summary gives the
   `informational` findings (as notes, not comments), and which
   focuses from step 6 were checked vs. skipped, with the one-line reason for each skip. Don't
   repeat the commented findings there; a one-line count is enough.

Posting this review to the live PR is the expected, required completion of this skill — your job
is to review code and report the results as a real GitHub code review, not a private summary. Do
not stop to ask whether you should post it.

### 10 — Output

Compose a concise plain-text summary of all findings from step 8, most severe first, plus the
selected/skipped focuses from step 6 with reasons.

Then compose the following JSON object as the very last line, as a bare JSON object with no code
block or trailing text:

{"status": "approved|changes_requested", "pr_url": "https://github.com/..."}

Use `"changes_requested"` if step 9 posted any finding comment (any `blocker`, `high`,
`medium` or `low` finding), so the Developer works through those threads; `"approved"`
otherwise. Always include the PR URL.

Use the `write-scratch-deliverable` skill to write the summary and JSON object together in place
of returning them as chat text.
