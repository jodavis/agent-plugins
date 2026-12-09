---
description: Run the dev-team implementation pipeline for a work item, an "up to" dependency target, a list of tasks, a Plan Mode plan, a plain request, or documentation edits.
argument-hint: <work item key | "up to <key>" | key list | plan file | what to build | (nothing, after Plan Mode or doc edits)>
---

## Request

$ARGUMENTS

## Steps

### 1 — Parse the argument

Check the arguments, in order:

1. **"up to" form** — the case-insensitive literal phrase `up to <key>` (e.g. `up to ADR-310`,
   `Up To adr-310`). Extract `<key>` (the `[A-Z]+-\d+` pattern immediately following "up to").
   Go to step 4, passing `--target-mode up-to --target <key>`.
2. **Explicit list form** — otherwise, extract every `[A-Z]+-\d+` occurrence anywhere in the
   arguments:
   - **Two or more matches**, however separated (commas, the word "and", or both — e.g.
     `ADR-310, ADR-311, and ADR-312`): go to step 4, passing
     `--target-mode list --target <key1,key2,...>` (comma-joined, in the order they appeared).
   - **Exactly one match**: a single work item — go to step 2. Whether its spec is in the repo,
     on Confluence, or nowhere yet is for the pipeline's Researcher to work out, not you.
   - **No match**: the run has no work item — go to step 3.

### 2 — Run the single-task workflow

Invoke the `workflow-orchestrate` skill with arguments:
`--work-item-id <work-item-id> --workflow implement-task-plan`

`workflow-orchestrate` runs inline, in this same conversation — it finds this command's own
verbatim invocation text itself (to record on the context file) and records it there; nothing
here needs to compute or pass it along.

Then stop.

### 3 — Run a workflow with no work item

The pipeline's Researcher turns the input into a spec. Your job here is only to say which kind
of input this is and to give the run a name.

#### 3a — Decide the input kind

- **`plan`** if either:
  - The arguments are empty and this conversation contains a plan the user approved by leaving
    Plan Mode. Use the plan file path shown when the plan was saved (normally under
    `~/.claude/plans/`). If you only have the plan text, write it to a new file with
    `mktemp --suffix=.md` and use that path.
  - The arguments are a path to an existing file under `~/.claude/plans/`.

  Call the path `<plan-file>`.
- **`request`** otherwise, if there's anything to go on: request text in the arguments (a
  plain prompt, or a description of documentation the user edited), or empty arguments with
  uncommitted changes in this checkout (`git status --porcelain` lists something outside
  `.claude/`, where earlier pipeline runs leave their worktrees). The
  Researcher works out whether a request is a prompt or a documentation edit, and finds the
  edit.
- **Nothing to go on** (empty arguments, no approved plan in this conversation, a clean
  checkout): tell the user the following, then stop.

  > Tell `/implement` what to build. Give it a work item key (e.g. ADR-123), "up to ADR-123", a
  > list of keys, a Plan Mode plan (run `/implement` right after approving one, or pass its
  > file path), a description of the change, or run it after editing the documentation.

#### 3b — Name the run

Choose a short, natural kebab-case slug (two to five words) describing the change, e.g.
`add-csv-export` or `retry-flaky-uploads`. Base it on the plan's title, the request text, or the
edited documentation files. Don't use generic words like `adhoc`, `task`, or `change`, and the
slug must not match `[A-Z]+-\d+`. It names the context file, the working branch, and the PR.

Check it's unused: compute the slug's context file path the way the `use-context-file` skill's
"Resolving the context file path" step does, without requiring the file to exist. If it already
exists, add `-2`, `-3`, and so on until it doesn't.

#### 3c — Run it

Invoke the `workflow-orchestrate` skill with arguments:
`--work-item-id <slug> --workflow implement-task-plan --untracked --input-kind <plan|request>`,
plus `--plan-file <plan-file>` for a plan.

As in step 2, `workflow-orchestrate` records this command's verbatim invocation text itself.
That text is the request the Researcher reads.

Then stop.

### 4 — Run the concurrent workflow

Invoke the `concurrent-orchestrate` skill with arguments:
`--target-mode <up-to|list> --target <key, or comma-separated keys>`

This command's own invocation text is not threaded through this path — each target task gets its
own task-specific brief rather than one shared top-level prompt, and deciding how (or whether)
the two should combine is a separate design question from this one.
