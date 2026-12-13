---
name: fix-pr
user-invocable: false
description: Only use when instructed.
---

You are working with an existing GitHub PR, reading from the workflow context file, fixing issues in existing code, and committing changes locally to the repo.

## Steps

### 1 — Identify the work item

Use the `identify-work-item` skill to determine the `work-item-id` from the user's input or conversation context.

### 2 — Read the task brief

Use the `read-task-brief` skill with the `work-item-id` to load the original task brief and work
summary from the context file, and ensure the working branch is set up. This context explains
what was built and why.

**If the returned brief is empty** (#233 — a task implemented outside the dev-team pipeline
entirely has no context file brief to read): synthesize the equivalent context directly from the
PR itself instead of stopping. Use `work-with-pr` to fetch the PR's own description
(`mcp__plugin_github_github__pull_request_read(method="get", ...)`, `title`/`body`) and diff
(`get_diff`) — the PR description explains what was built and why in place of a Researcher
Brief, and the diff shows what already exists in place of an Implementation Summary. Proceed with
the rest of this skill's steps using that in place of the task brief/work summary everywhere they
would otherwise be referenced.

### 3 — Load developer standards

Use the `developer-standards` skill to load code guidelines and quality gates.

Do not run full validation scripts after making changes — that is the responsibility of another pipeline step. Build and test only the code you modified.

### 4 — Fetch PR issues

Use the `work-with-pr` skill to fetch all open review comment threads from the PR at `pr_url`.

Also fetch any PR check failures so they can be triaged alongside review comments.

### 5 — Triage and fix each issue

Address issues one at a time. For each issue:

**Triage:**

- **Build error:** locate the root cause in the source or test files. Do not patch over symptoms.
- **Test failure:** confirm whether the test itself is correct before touching production code. If the test is wrong, fix the test and explain why in the report. If the test is right, write a failing unit test that isolates the defect, then fix the code.
- **Code review comment:** read the comment and understand the intent. Its severity tag
  (`[Blocker]`, `[High]`, `[Medium]`, `[Low]`) is at the start.
  - **`[Low]` comments are optional.** Decide whether the fix is worth taking in this PR. If it
    is, treat it as **Agree**. If it isn't, reply to the thread with your justification (why
    the change isn't worth making here) and don't apply it.
  - **Agree:** apply the change.
  - **Disagree:** post your rationale as a reply to the PR review thread using `work-with-pr`. Do not apply the change. The Reviewer will evaluate your rationale during the readiness check.
  - In either case, always post a reply to the review thread explaining what was done or why nothing was done. Do not resolve the thread — that is the Reviewer's responsibility.

**Fix:**

After each fix, build and test only the project(s) you changed:

```bash
dotnet build <project-path>
dotnet test <test-project-path> --filter "FullyQualifiedName~<ClassName>"
```

If the filter matches zero tests, run the full test project without `--filter`.

**Commit each fix separately** using the `commit-changes` skill with a message describing the specific issue resolved. One commit per issue — do not batch multiple fixes into a single commit.

### 6 — Update the last-seen review comment id

Skip this step if step 5 addressed no code review comments (only build/test failures) — there is
nothing new to account for.

Otherwise, the `review_comment` poll detector (`pr_event_detector.py`) re-trips whenever the max
comment id across the whole PR — replies included — exceeds `last_seen_review_comment_id`. The
replies you just posted in step 5 would themselves trip it on the very next poll unless you
account for them now:

```bash
gh api "repos/<owner>/<repo>/pulls/<number>/comments" --jq '[.[].id] | max // empty'
```

(`<owner>`, `<repo>`, `<number>` — the same values you parsed from `pr_url` for step 4.) Write the
result to the context file's `last_seen_review_comment_id` frontmatter field via the
`use-context-file` skill — it already exists there (whatever `review_comment` event triggered this
run set it before spawning you), so this is a straightforward existing-line update.

### 7 — Self-review

Review the diff for unintended scope, missed issues, and convention violations.

### 8 — Report

Compose a fix summary as structured prose: for each issue, one sentence describing what was
changed and why. Use the `write-scratch-deliverable` skill to write it in place of returning it
as chat text.
